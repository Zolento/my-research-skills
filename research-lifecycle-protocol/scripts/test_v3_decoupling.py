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
from unittest import mock

import cognition as cg
import decision_trajectory as dt
import legacy_handoff as lh
import policy_evolution as pe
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
        store = pe.candidates_path(self.state_path)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_bytes(b"\xff\xfe not utf-8")
        before = store.read_bytes()
        payload, _, code = pr.run_preset("research-loop", self.state_path)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)
        self.assertFalse(payload["observed"]["scoped_policy"]["applied"])
        self.assertEqual(payload["observed"]["scoped_policy"]["source"], "no_strategy",
                         "普通科研不应因历史策略文件存在而进入策略消费")
        self.assertEqual(store.read_bytes(), before, "损坏策略文件不得被覆盖")

    def test_corrupt_policy_store_in_explicit_evaluation_is_reported(self):
        store = pe.candidates_path(self.state_path)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_bytes(b"\xff\xfe not utf-8")
        payload, _, code = pr.run_preset("research-loop", self.state_path,
                                         strategy_evaluation=True)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)
        self.assertFalse(payload["observed"]["scoped_policy"]["applied"])
        self.assertTrue(any("策略" in note for note in payload["observed"]["notes"]),
                        "显式策略评价中损坏策略必须被诊断")

    def test_corrupt_trajectory_is_recorded_but_does_not_block_research(self):
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        state["experiments"] = []
        state["assurance"] = []
        self.state_path.write_text(json.dumps(state), encoding="utf-8")
        version = state.get("state_version")
        scheduler = {
            "state_version": version,
            "next_actions": [
                {"action": "R1", "type": "repair", "target": "C1", "eig": "high", "cost": "low"},
                {"action": "R2", "type": "repair", "target": "C1", "eig": "high", "cost": "low"},
            ],
            "strategy_decisions": [{"state_version": version, "dispatch": {"action": "R2"}}],
        }
        (self.route / cg.SCHEDULER_NAME).write_text(json.dumps(scheduler), encoding="utf-8")
        dispatch = {
            "applied": True, "action": "R2", "policy_id": "P-RSI", "level": "L3",
            "advice": {"scope": {"scope_kind": "local"}}, "decision": None,
            "conditions_ok": True, "unmet": [], "source": "active_scoped_policy",
            "tampered": False, "diagnostics": [],
        }
        with mock.patch.object(pr, "strategy_dispatch", return_value=dispatch), \
                mock.patch.object(dt, "append_record",
                                  side_effect=dt.TrajectoryError("disk full")) as append:
            payload, _, code = pr.run_preset("research-loop", self.state_path,
                                             apply=True, strategy_evaluation=True)
        self.assertTrue(append.called, "必须真正尝试写入轨迹")
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertEqual(code, pr.EXIT_OK)
        self.assertTrue(any("轨迹" in note for note in payload["observed"]["notes"]))
        self.assertFalse((self.route / dt.TRAJECTORY_NAME).exists(),
                         "写盘失败不得留下虚假成功记录")


    def test_corrupt_scheduler_does_not_discard_valid_cards_or_audits(self):
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        with mock.patch.object(cg, "load_insight_cards",
                               return_value=([{"id": "CARD-1"}], [])), \
                mock.patch.object(cg, "load_scheduler", side_effect=ValueError("bad scheduler")), \
                mock.patch("prediction_compare.load_audits",
                           return_value=({"A-1": {"verdict": "PASS"}}, [])):
            cards, scheduler, audits = cg.projection_inputs(state, self.route)
        self.assertEqual(cards, [{"id": "CARD-1"}], "Scheduler 损坏不得丢弃合法 insight cards")
        self.assertIsNone(scheduler)
        self.assertIn("A-1", audits)

    def test_minimal_research_loop_does_not_run_extra_capabilities(self):
        # A historical policy file and scheduler strategy telemetry must not drag an ordinary
        # research loop into Skill-RSI evaluation.
        store = pe.candidates_path(self.state_path)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text("{}", encoding="utf-8")
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        (self.route / cg.SCHEDULER_NAME).write_text(json.dumps({
            "state_version": state.get("state_version"),
            "next_actions": [{"action": "R1"}],
            "strategy_decisions": [{"state_version": state.get("state_version")}],
        }), encoding="utf-8")
        with mock.patch.object(cg, "full_index", wraps=cg.full_index) as full, \
                mock.patch("context_planner.plan") as cplan_plan, \
                mock.patch("source_freeze.SourceFreeze") as freeze, \
                mock.patch.object(pe, "load_records") as load_records, \
                mock.patch.object(pr, "strategy_dispatch") as strategy_dispatch, \
                mock.patch.object(pr, "load_ledger") as load_ledger:
            for apply in (False, True):
                payload, _, code = pr.run_preset("research-loop", self.state_path, apply=apply)
                self.assertEqual(code, pr.EXIT_OK)
                self.assertEqual(full.call_count, 0, "最小科研不应构建完整认知索引")
                cplan_plan.assert_not_called()
                freeze.assert_not_called()
                load_records.assert_not_called()
                strategy_dispatch.assert_not_called()
                load_ledger.assert_not_called()
        self.assertEqual(code, pr.EXIT_OK)
        self.assertEqual(full.call_count, 0, "最小科研不应构建完整认知索引")
        cplan_plan.assert_not_called()
        freeze.assert_not_called()
        load_records.assert_not_called()
        load_ledger.assert_not_called()


class TestLazyContextBoundaries(DecouplingBase):
    def test_index_failure_returns_empty_dict_not_none(self):
        context = pr.project_context(self.state_path)
        with mock.patch.object(cg, "full_index", side_effect=OSError("bad index")):
            index = context["index"]
        self.assertEqual(index, {})
        self.assertIsInstance(index.get("counts", {}), dict)

    def test_records_failure_returns_list_not_none(self):
        context = pr.project_context(self.state_path)
        with mock.patch.object(pr, "load_ledger", side_effect=ValueError("bad ledger")):
            records = context["records"]
        self.assertEqual(records, [])
        self.assertTrue(any(getattr(d, "rule", "") == "PR14" for d in context["diagnostics"]))

    def test_programming_error_in_loader_is_not_swallowed(self):
        context = pr.project_context(self.state_path)
        with mock.patch.object(cg, "load_insight_cards", side_effect=TypeError("bug")):
            with self.assertRaises(TypeError):
                _ = context["cards"]

    def test_cards_and_revisions_return_consistent_empty_types(self):
        context = pr.project_context(self.state_path)
        with mock.patch.object(cg, "load_insight_cards", side_effect=ValueError("bad cards")), \
                mock.patch.object(cg, "load_revisions", side_effect=ValueError("bad revisions")):
            self.assertEqual(context["cards"], [])
            self.assertEqual(context["revisions"], [])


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


class TestCanonicalIntegrity(DecouplingBase):
    def _ok_payload(self, preset_id="research-review"):
        preset = pr.presets_by_id()[preset_id]
        return pr._result(preset, "OK", observed={}, decision={}, steps=[],
                          writes=[], changed_decision=None, next_action=None)

    def test_readonly_call_does_not_modify_canonical(self):
        before = self.state_path.read_bytes()
        payload, _, code = pr.run_preset("research-review", self.state_path)
        self.assertEqual(code, pr.EXIT_OK)
        self.assertEqual(self.state_path.read_bytes(), before)
        self.assertEqual(payload["canonical_state"], "unchanged")
        self.assertTrue(payload["canonical_untouched"])

    def test_readonly_handler_modification_is_reported_not_hidden(self):
        original = pr.HANDLERS["research-review"]

        def mutating(context, apply):
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            state["state_version"] = int(state.get("state_version") or 0) + 1
            self.state_path.write_text(json.dumps(state), encoding="utf-8")
            return self._ok_payload()

        pr.HANDLERS["research-review"] = mutating
        try:
            payload, diagnostics, code = pr.run_preset("research-review", self.state_path)
        finally:
            pr.HANDLERS["research-review"] = original
        self.assertEqual(payload["canonical_state"], "modified")
        self.assertFalse(payload["canonical_untouched"])
        self.assertEqual(payload["status"], "BLOCKED")
        self.assertTrue(any(d.rule == "PR9" for d in diagnostics))

    def test_before_digest_is_captured_before_handler_mutates_state(self):
        original_before = cg.digest_of(cg.load_state(self.state_path))
        original = pr.HANDLERS["research-review"]

        def mutating(context, apply):
            context["state"]["state_version"] = 999
            self.state_path.write_text(json.dumps(context["state"]), encoding="utf-8")
            return self._ok_payload()

        pr.HANDLERS["research-review"] = mutating
        try:
            payload, _, _ = pr.run_preset("research-review", self.state_path)
        finally:
            pr.HANDLERS["research-review"] = original
        self.assertEqual(payload["canonical_digest_before"], original_before,
                         "before 必须是 handler 执行前的状态摘要")
        self.assertEqual(payload["canonical_state"], "modified")

    def test_unreadable_after_state_is_unverified_not_unchanged(self):
        original = pr.HANDLERS["research-review"]

        def corrupting(context, apply):
            self.state_path.write_text("{not json", encoding="utf-8")
            return self._ok_payload()

        pr.HANDLERS["research-review"] = corrupting
        try:
            payload, diagnostics, code = pr.run_preset("research-review", self.state_path)
        finally:
            pr.HANDLERS["research-review"] = original
        self.assertEqual(payload["canonical_state"], "unverified")
        self.assertIsNone(payload["canonical_untouched"])
        self.assertEqual(payload["status"], "HOLD")
        self.assertTrue(any(d.rule == "PR9" for d in diagnostics))

    def test_normal_write_call_has_no_extra_management_precondition(self):
        payload, _, code = pr.run_preset("research-loop", self.state_path, apply=True)
        self.assertEqual(code, pr.EXIT_OK)
        self.assertIn(payload["canonical_state"], ("unchanged", "modified"))
