#!/usr/bin/env python3
"""test_v3_decoupling.py — RLP 3.0 控制平面解耦与最小副作用回归。

保护的是行为，不是固定文本：
- 最小科研项目（只有 state）可以继续科研，不被可选辅助缺失阻塞；
- 损坏的 Scheduler / 认知索引 / 策略存储 / 决策轨迹不传播为全局 HOLD；
- 普通科研调用不默认运行 context planner、SourceFreeze 或写管理文件；
- 没有 handoff 记录的历史项目直接 Research Resume。
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

import cognition as cg
import legacy_handoff as lh
import preset_router as pr

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "research-state.template.json"


class DecouplingBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.route = pathlib.Path(self.temp.name) / ".research-lifecycle-protocol" / "routes" / "A"
        self.route.mkdir(parents=True)
        self.state_path = self.route / cg.STATE_NAME
        self.state_path.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def aux_files(self):
        return sorted(str(p.relative_to(self.route)) for p in self.route.rglob("*")
                      if p.is_file() and p != self.state_path)


class TestMinimalProject(DecouplingBase):
    def test_minimal_project_runs_without_optional_aux(self):
        for preset in ("research-loop", "research-recovery", "research-audit",
                       "research-review", "loop-health-check"):
            payload, _, code = pr.run_preset(preset, self.state_path)
            self.assertNotEqual(payload.get("status"), "HOLD", (preset, payload.get("hold_reason")))
            self.assertIn(code, (pr.EXIT_OK,), preset)
            # A normal call never runs the context planner or source freeze chain.
            self.assertEqual((payload.get("context_plan") or {}).get("status"), "SKIPPED", preset)
            self.assertEqual((payload.get("source_integrity") or {"status": "SKIPPED"}).get("status"),
                             "SKIPPED", preset)

    def test_read_only_does_not_create_management_files(self):
        before = set(self.aux_files())
        pr.run_preset("research-review", self.state_path)
        after = set(self.aux_files())
        self.assertEqual(after, before, "只读科研不应生成 Scheduler/认知/轨迹/完整性文件")
        for forbidden in ("scheduler.json", cg.INDEX_NAME, "decision-trajectory.jsonl",
                          "source-integrity.jsonl"):
            self.assertNotIn(forbidden, after)


class TestOptionalInputFailureLocality(DecouplingBase):
    def test_corrupt_scheduler_does_not_block_research(self):
        (self.route / cg.SCHEDULER_NAME).write_text('{"broken\n', encoding="utf-8")
        context = pr.project_context(self.state_path)
        self.assertIsNone(context["scheduler"])
        payload, _, code = pr.run_preset("research-loop", self.state_path)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)

    def test_corrupt_cognition_inputs_do_not_block_research(self):
        cdir = self.route / cg.COGNITION_DIRNAME
        cdir.mkdir()
        (cdir / cg.INDEX_NAME).write_text("{not json", encoding="utf-8")
        (cdir / cg.REVISIONS_NAME).write_bytes(b"\xff\xfe not utf-8")
        payload, _, code = pr.run_preset("research-recovery", self.state_path)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)

    def test_corrupt_policy_store_does_not_block_research(self):
        store = self.route / "policy-candidates.jsonl"
        store.write_bytes(b"\xff\xfe not utf-8")
        payload, _, code = pr.run_preset("research-loop", self.state_path)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)

    def test_corrupt_trajectory_does_not_block_research(self):
        (self.route / "decision-trajectory.jsonl").write_text("{broken\n", encoding="utf-8")
        payload, _, code = pr.run_preset("research-loop", self.state_path, apply=True)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)


class TestLegacyResume(DecouplingBase):
    def test_history_without_handoff_resumes(self):
        history = self.route / "history"
        history.mkdir()
        (history / "0001.json").write_text(json.dumps({"state_version": 1}), encoding="utf-8")
        decision = lh.resume_decision(self.state_path)
        self.assertIn("Research Resume", decision["route"])
        self.assertTrue(decision["bootstrap_forbidden"])
        self.assertIsNone(decision["handoff_record"])


class TestContextPlannerNavigation(DecouplingBase):
    def test_missing_document_is_reported_not_blocking(self):
        import context_planner as cplan
        payload = cplan.plan(entry="continue-research", preset_id="research-loop")
        payload["required"].append({"path": "references/absent.md",
                                    "doc": "references/absent.md", "layer": "L1",
                                    "kind": "document", "reason": "probe", "exists": False,
                                    "chars": 0, "bytes": 0, "digest": None, "full_chars": 0})
        executed = cplan.execute(payload)
        self.assertTrue(executed["missing"])
        for gone in ("can_proceed", "gates_remaining", "budget", "plan_digest",
                     "blocked_missing", "authorization"):
            self.assertNotIn(gone, executed)


if __name__ == "__main__":
    unittest.main()
