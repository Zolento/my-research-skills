#!/usr/bin/env python3
"""test_v3_freedom.py — 执行自由、Agent 指令面、编号作用域与结果路径分离。

对应 v3.0 第三轮任务书 §15.1—§15.5：

* TestGpuHoursFreedom    —— 历史 GPU 预算/配额不得阻止任何科研动作
* TestAgentInstructions  —— Preset Router 实际返回的指令不含旧门禁
* TestNumberingScope     —— route / project 两种编号作用域与既有身份识别
* TestResultPath         —— 身份发现位置不等于结果写入位置
* TestZeroMigration      —— 缺 scheduler/cognition/receipt/EIG 的旧项目直接继续

全部使用临时目录与 CPU 轻量命令：验证的是单机真实行为，不是多服务器实测。
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import experiment_run as er     # noqa: E402
import preset_router as pr      # noqa: E402
import state_check as sc        # noqa: E402

from test_v3_workflow import Project, run   # noqa: E402

#: 允许出现在 Agent 指令里的旧术语白名单：只允许「明确说它不存在」的措辞。
FORBIDDEN_INSTRUCTIONS = ("PEIG", "AALG", "预算耗尽", "配额耗尽", "刷新 AALG",
                          "receipt", "收据", "实验签发", "重试上限")


def _preset_fields(preset: dict) -> str:
    fields = ("requires", "allowed", "forbidden", "writes", "stops", "outputs",
              "intent_zh", "intent_en", "applies_when")
    return " ".join(str(preset.get(field) or "") for field in fields)


class FreedomBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project(pathlib.Path(self.tmp.name) / "proj")
        self.base_state = self.project.write_state()
        self.project.state_path.write_text(
            json.dumps(self.base_state, ensure_ascii=False, indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write_state(self, state: dict) -> None:
        self.project.state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def new(self, *args: str) -> subprocess.CompletedProcess:
        return self.project.experiment("new", "--project", ".", "--route", "F",
                                       "--json", *args)

    def legacy_budget_state(self) -> dict:
        """在真实状态上叠加旧资源字段：预算为零、已超额、配额耗尽、失败记录写着耗尽。"""
        state = json.loads(json.dumps(self.base_state))
        state["state_version"] = 9
        state["contract"]["resources"] = {"gpu_hours_budget": 0, "gpu_hours_used": 96,
                                          "diagnostic_quota": 0, "remaining_gpu_hours": 0}
        state["stage"] = "X3"
        state["experiments"] = []
        state["claims"][0]["known_flaws"] = ["F001"]
        state["failures"] = [{"id": "F001", "kind": "engineering_failure",
                              "what": "训练超时", "why": "budget exhausted，GPU 时不足",
                              "referenced_by": ["X1"], "depends_on": [],
                              "validity": {"status": "valid", "reason": "记录",
                                           "since_state_version": 9},
                              "source_review": None}]
        return state


class TestGpuHoursFreedom(FreedomBase):
    """§15.1：历史 GPU 预算不得阻止科研。"""

    def setUp(self):
        super().setUp()
        self.state = self.legacy_budget_state()
        self.project.state_path.write_text(json.dumps(self.state, ensure_ascii=False),
                                           encoding="utf-8")
        self.scheduler = self.project.control / "routes" / "F" / "scheduler.json"
        self.scheduler.write_text(json.dumps({
            "state_version": 9, "budget": {"gpu_hours_remaining": 0, "exhausted": True},
            "next_actions": []}), encoding="utf-8")

    def test_a_zero_budget_state_passes_the_state_gate(self):
        code = sc.main(["--check", str(self.project.state_path)])
        self.assertEqual(code, 0, "历史预算字段不应让状态不可用")

    def test_an_over_budget_project_can_start_and_run_an_experiment(self):
        first = self.new()
        self.assertEqual(first.returncode, 0, first.stderr)
        xid = json.loads(first.stdout)["xid"]
        proc = self.project.experiment("run", xid, "--project", ".", "--route", "F",
                                       "--run-id", "r1", "--json", "--",
                                       sys.executable, "-c", "print('train')")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        record = json.loads((self.project.root / "results" / "F" / xid / "runs" / "r1" /
                             "run.json").read_text())
        self.assertEqual(record["status"], "completed")

    def test_retries_are_not_capped(self):
        xid = json.loads(self.new().stdout)["xid"]
        for index in range(6):
            proc = self.project.experiment("run", xid, "--project", ".", "--route", "F",
                                           "--run-id", f"retry-{index}", "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
        runs = list((self.project.root / "results" / "F" / xid / "runs").iterdir())
        self.assertEqual(len(runs), 6, "重试次数不是 RLP 的配额")

    def test_the_loop_does_not_stop_on_the_recorded_budget(self):
        payload, _, code = pr.run_preset("research-loop", self.project.state_path)
        self.assertEqual(code, pr.EXIT_OK)
        self.assertNotEqual(payload["status"], "HOLD")
        self.assertFalse(any("预算" in str(item) or "配额" in str(item)
                             for item in payload.get("stops") or []))
        decision = pr.trigger(json.loads(self.project.state_path.read_text()))
        decision = decision[0] if isinstance(decision, tuple) else decision
        chosen = (decision.get("selected") or {}).get("preset_id")
        self.assertNotEqual(chosen, "resource-recovery",
                            "历史预算文字不能当作当前资源不可用")

    def test_a_real_oom_still_routes_to_resource_recovery(self):
        """真实环境故障仍然要能被识别（不是所有资源信号都关掉）。"""
        state = json.loads(self.project.state_path.read_text())
        state["failures"][0].update({"what": "训练 OOM", "why": "显存不足"})
        self.project.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        decided = pr.trigger(json.loads(self.project.state_path.read_text()))
        decided = decided[0] if isinstance(decided, tuple) else decided
        self.assertEqual((decided.get("selected") or {}).get("preset_id"), "resource-recovery")


class TestAgentInstructions(FreedomBase):
    """§15.2：Agent 实际收到的指令里不得残留旧门禁。"""

    def test_no_preset_injects_a_deleted_mechanism(self):
        for preset in pr.PRESETS:
            text = _preset_fields(preset)
            for token in FORBIDDEN_INSTRUCTIONS:
                self.assertNotIn(token, text, f"{preset['id']} 仍注入 {token}")

    def test_the_loop_requires_only_the_research_state(self):
        preset = pr.presets_by_id()["research-loop"]
        self.assertNotIn("requires", preset, "不再用元数据声明强制前置文件")
        payload, _, code = pr.run_preset("research-loop", self.project.state_path)
        self.assertEqual(code, pr.EXIT_OK)

    def test_the_loop_cli_returns_a_research_loop_not_a_stage_machine(self):
        payload, _, code = pr.run_preset("research-loop", self.project.state_path)
        self.assertEqual(code, pr.EXIT_OK)
        steps = [step["step"] for step in payload["steps"]]
        self.assertEqual(steps, ["Read", "Choose", "Design", "Check", "Run", "Analyse", "Next"])
        joined = " ".join(str(step.get("command")) for step in payload["steps"])
        for old in ("PEIG", "AALG", "R8", "R9.O", "EIG", "预算"):
            self.assertNotIn(old, joined, f"loop 步骤仍要求 {old}")
        # 预测与证据核对是按需能力，不是每周目固定关卡
        self.assertTrue("可选" in joined or "按需" in joined)
        self.assertNotIn("for_transition", joined)

    def test_the_documented_step_table_matches_the_cli(self):
        doc = (SCRIPTS.parent / "presets" / "research-loop.md").read_text(encoding="utf-8")
        for step in ("Read", "Choose", "Design", "Check", "Run", "Analyse", "Next"):
            self.assertIn(f"| {step} |", doc, f"文档缺少步骤 {step}")
        self.assertNotIn("| 9 | Loop |", doc)

    def test_no_preset_blocks_on_a_missing_scheduler_or_index(self):
        for preset in pr.PRESETS:
            requires = " ".join(str(item) for item in preset.get("requires") or ())
            self.assertNotIn("scheduler", requires, preset["id"])
            self.assertNotIn("cognition/index.json", requires, preset["id"])


class TestNumberingScope(FreedomBase):
    """§15.3：编号作用域与既有身份识别。"""

    def test_project_scope_continues_across_routes(self):
        ids = []
        for route, count in (("F", 2), ("D", 2)):
            (self.project.root / "results" / route).mkdir(parents=True, exist_ok=True)
            for _ in range(count):
                proc = self.project.experiment("new", "--project", ".", "--route", route,
                                               "--scope", "project", "--json")
                self.assertEqual(proc.returncode, 0, proc.stderr)
                ids.append(json.loads(proc.stdout)["xid"])
        self.assertEqual(ids, ["X1", "X2", "X3", "X4"])

    def test_route_scope_restarts_per_route(self):
        (self.project.root / "results" / "D").mkdir(parents=True, exist_ok=True)
        first = json.loads(self.new().stdout)["xid"]
        payload = json.loads(self.project.experiment("new", "--project", ".", "--route", "D",
                                                     "--json").stdout)
        self.assertEqual((first, payload["xid"]), ("X1", "X1"))
        self.assertTrue(any("F:X1" in item for item in payload["also_numbered_elsewhere"]))
        # 同号跨路线时，解析必须带 --route，绝不猜
        with self.assertRaises(er.XidError):
            er.resolve_identity(self.project.root, "X1")

    def test_an_experiment_recorded_only_in_state_cannot_be_recreated(self):
        state = json.loads(self.project.state_path.read_text())
        state["experiments"] = [{"id": "X40", "status": "done"}]
        self.project.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        proc = self.new("--xid", "X40")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn("X40", proc.stderr)

    def test_an_experiment_with_only_a_code_directory_is_recognised(self):
        (self.project.root / "experiments" / "F" / "X55-sweep").mkdir(parents=True)
        route, stored = er.resolve_identity(self.project.root, "X55", "F")
        self.assertEqual((route, stored), ("F", "X55"))
        self.assertEqual(er.next_xid(self.project.root, "F"), "X56")

    def test_padding_variants_stay_distinct_identities(self):
        for name in ("X73", "X073"):
            (self.project.root / "results" / "F" / name).mkdir(parents=True)
        # 精确名优先：X73 就是 X73，不被并进 X073
        self.assertEqual(er.resolve_identity(self.project.root, "X73", "F")[1], "X73")
        self.assertEqual(er.resolve_identity(self.project.root, "X073", "F")[1], "X073")
        # 数字 73 已占用：新编号不得复用（书写习惯可能仍是零填充）
        fresh = er.next_xid(self.project.root, "F")
        self.assertEqual(er.xid_number(fresh), 74)
        self.assertNotIn(fresh, ("X73", "X073"))

    def test_a_letter_id_is_never_merged_with_the_same_number(self):
        (self.project.root / "results" / "F" / "F40").mkdir(parents=True)
        route, stored = er.resolve_identity(self.project.root, "F40", "F")
        self.assertEqual((route, stored), ("F", "F40"))
        # 数字等价仍然可定位，但不会把 F40 与 X40 合并成同一身份
        self.assertEqual(er.resolve_identity(self.project.root, "X40", "F")[1], "F40")

    def test_a_genuinely_new_question_gets_a_new_xid(self):
        first = json.loads(self.new().stdout)["xid"]
        second = json.loads(self.new().stdout)["xid"]
        self.assertNotEqual(first, second)


class TestResultPath(FreedomBase):
    """§15.4：身份发现位置不是结果写入位置。"""

    def _run(self, xid: str, route: str = "F"):
        return self.project.experiment("run", xid, "--project", ".", "--route", route,
                                       "--run-id", "r1", "--json")

    def test_a_code_directory_experiment_writes_results_outside_the_code(self):
        code = self.project.root / "experiments" / "F" / "X7-ablation"
        code.mkdir(parents=True)
        proc = self._run("X7")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.project.root / "results" / "F" / "X7" / "runs" / "r1" /
                         "run.json").is_file())
        self.assertEqual(sorted(p.name for p in code.iterdir()), [],
                         "运行记录不能写进代码目录")

    def test_a_state_only_experiment_writes_into_results(self):
        state = json.loads(self.project.state_path.read_text())
        state["experiments"] = [{"id": "X9", "status": "done"}]
        self.project.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        proc = self._run("X9")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.project.root / "results" / "F" / "X9" / "runs" / "r1" /
                         "run.json").is_file())

    def test_a_control_root_experiment_does_not_pollute_the_control_plane(self):
        registered = self.project.control / "routes" / "F" / "experiments"
        registered.mkdir(parents=True)
        (registered / "X11").mkdir()
        beforeEach = sorted(str(p.relative_to(self.project.control))
                            for p in self.project.control.rglob("*") if p.is_file())
        proc = self._run("X11")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = sorted(str(p.relative_to(self.project.control))
                       for p in self.project.control.rglob("*") if p.is_file())
        self.assertEqual(beforeEach, after, "运行记录不能写进控制根")
        self.assertTrue((self.project.root / "results" / "F" / "X11" / "runs" / "r1" /
                         "run.json").is_file())

    def test_an_existing_slug_result_directory_is_reused(self):
        slug = self.project.root / "results" / "F" / "X40-zero-correction"
        slug.mkdir(parents=True)
        proc = self._run("X40")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((slug / "runs" / "r1" / "run.json").is_file())
        self.assertFalse((self.project.root / "results" / "F" / "X40").exists())

    def test_results_never_land_in_the_experiments_tree(self):
        xid = json.loads(self.new().stdout)["xid"]
        self.assertEqual(self._run(xid).returncode, 0)
        experiments = self.project.root / "experiments"
        self.assertFalse(experiments.exists() and any(experiments.rglob("run.json")))


class TestZeroMigration(FreedomBase):
    """§15.5：缺派生视图、旧认证材料的项目直接继续。"""

    def _legacy_project(self, root_name: str) -> Project:
        project = Project(pathlib.Path(self.tmp.name) / root_name, root_name=root_name)
        state = project.write_state()
        state.pop("assurance", None)
        project.state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return project

    def test_an_old_project_without_cognition_or_scheduler_continues(self):
        for index, root_name in enumerate((".research-idea-pipeline",
                                           ".research-lifecycle-protocol")):
            project = Project(pathlib.Path(self.tmp.name) / f"p{index}", root_name=root_name)
            project.write_state()
            self.assertFalse((project.control / "routes" / "F" / "cognition").exists())
            first = project.experiment("new", "--project", ".", "--route", "F", "--json")
            self.assertEqual(first.returncode, 0, first.stderr)
            xid = json.loads(first.stdout)["xid"]
            proc = project.experiment("run", xid, "--project", ".", "--route", "F",
                                      "--run-id", "r1", "--json", "--",
                                      sys.executable, "-c", "print(1)")
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_a_legacy_state_with_receipts_and_stage_still_runs(self):
        state = self.project.state_path.read_text()
        state = json.loads(state)
        state["experiments"] = [{"id": "F001", "status": "done",
                                 "receipt": {"id": "old"}, "stage": "X4"}]
        self.project.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        self.assertEqual(sc.main(["--check", str(self.project.state_path)]), 0)
        proc = self.project.experiment("run", "F001", "--project", ".", "--route", "F",
                                       "--run-id", "r1", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)


class TestReviewFollowUps(FreedomBase):
    """第三轮独立复核提出的反例（回归锁定）。"""

    def test_results_parent_symlink_is_refused(self):
        """`results` 本身指向 experiments/ 时不能把结果写进代码目录。"""
        (self.project.root / "experiments" / "F").mkdir(parents=True)
        results = self.project.root / "results"
        for entry in sorted(results.rglob("*"), reverse=True):
            entry.unlink() if entry.is_file() else entry.rmdir()
        results.rmdir()
        (self.project.root / "results").symlink_to(self.project.root / "experiments",
                                                   target_is_directory=True)
        proc = self.project.experiment("new", "--project", ".", "--route", "F", "--json")
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)

    def test_a_legacy_letter_id_cannot_be_moved_to_another_route(self):
        """`F40` 属于 Route F；带 --route D 时不能按数字硬套成 D 的 40。"""
        (self.project.root / "results" / "F" / "F40").mkdir(parents=True)
        proc = self.project.experiment("run", "F40", "--project", ".", "--route", "D",
                                       "--run-id", "r1", "--json")
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        self.assertFalse((self.project.root / "results" / "D").exists())

    def test_a_numerically_equal_history_directory_is_reused(self):
        """已有 `X040-old` 时，`run X40` 必须写进它，而不是再建一个 X40。"""
        history = self.project.root / "results" / "F" / "X040-old"
        history.mkdir(parents=True)
        proc = self.project.experiment("run", "X40", "--project", ".", "--route", "F",
                                       "--run-id", "r1", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((history / "runs" / "r1" / "run.json").is_file())
        self.assertFalse((self.project.root / "results" / "F" / "X40").exists())

    def test_concurrent_marks_keep_every_note(self):
        xid = json.loads(self.new().stdout)["xid"]
        self.project.experiment("run", xid, "--project", ".", "--route", "F",
                                "--run-id", "r1", "--json", "--",
                                sys.executable, "-c", "print(1)")
        procs = []
        threads = []
        for index in range(6):
            procs.append(None)
            thread = threading.Thread(target=lambda i=index: procs.__setitem__(
                i, self.project.experiment("mark", xid, "r1", "--project", ".",
                                           "--route", "F", "--status", "stopped",
                                           "--note", f"n{i}")))
            threads.append(thread)
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        record = json.loads((self.project.root / "results" / "F" / xid / "runs" / "r1" /
                             "run.json").read_text())
        self.assertEqual(len(record["notes"]), 6, record["notes"])
        self.assertEqual(record["status"], "stopped")

    def test_a_never_started_run_cannot_be_marked_completed(self):
        xid = json.loads(self.new().stdout)["xid"]
        self.project.experiment("run", xid, "--project", ".", "--route", "F",
                                "--run-id", "r1", "--json", "--", "/nonexistent/binary")
        proc = self.project.experiment("mark", xid, "r1", "--project", ".", "--route", "F",
                                       "--status", "completed")
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)


class TestProjectScopeUniqueness(FreedomBase):
    """project scope 下编号全项目唯一；route scope 保持原行为。"""

    def test_an_explicit_id_taken_in_another_route_is_refused(self):
        self.assertEqual(self.project.experiment(
            "new", "--project", ".", "--route", "A", "--xid", "X5", "--json").returncode, 0)
        proc = self.project.experiment("new", "--project", ".", "--route", "B",
                                       "--xid", "X5", "--scope", "project", "--json")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn("project scope", proc.stderr)
        self.assertFalse((self.project.root / "results" / "B" / "X5").exists())

    def test_route_scope_still_allows_the_same_number_in_another_route(self):
        self.assertEqual(self.project.experiment(
            "new", "--project", ".", "--route", "A", "--xid", "X5", "--json").returncode, 0)
        proc = self.project.experiment("new", "--project", ".", "--route", "B",
                                       "--xid", "X5", "--scope", "route", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_concurrent_project_scope_allocation_never_duplicates(self):
        results = []
        threads = [threading.Thread(target=lambda r=route: results.append(
            self.project.experiment("new", "--project", ".", "--route", r,
                                    "--scope", "project", "--json")))
                   for route in "ABCDEF"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        xids = [json.loads(proc.stdout)["xid"] for proc in results if proc.returncode == 0]
        self.assertEqual(len(xids), 6, [proc.stderr for proc in results])
        self.assertEqual(len(set(xids)), 6, xids)
        # 每个编号只有一个目录，不出现同号两份
        all_dirs = [path.name for path in (self.project.root / "results").rglob("X*")
                    if path.is_dir()]
        self.assertEqual(len(all_dirs), 6, all_dirs)


class TestAmbiguousHistory(FreedomBase):
    """不同历史身份并存时不得静默挑一个。"""

    def test_two_numeric_equivalents_without_an_exact_name_are_reported(self):
        route = self.project.root / "results" / "F"
        # 两个都不是 X43 的精确 slug：一个零填充、一个是历史字母身份
        (route / "X043-alpha").mkdir(parents=True)
        (route / "F43-beta").mkdir(parents=True)
        self.write_state({**self.base_state, "experiments": [
            {"id": "X43", "status": "planned"}]})
        proc = self.project.experiment("run", "X43", "--project", ".", "--route", "F",
                                       "--run-id", "r1", "--json")
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        self.assertIn("数字等价", proc.stderr)
        self.assertFalse((route / "X043-alpha" / "runs").exists())
        self.assertFalse((route / "F43-beta" / "runs").exists())

    def test_an_explicit_slug_directory_wins_over_a_padded_one(self):
        route = self.project.root / "results" / "F"
        (route / "X44-slug").mkdir(parents=True)
        (route / "X044").mkdir(parents=True)
        self.write_state({**self.base_state, "experiments": [
            {"id": "X44", "status": "planned"}]})
        proc = self.project.experiment("run", "X44", "--project", ".", "--route", "F",
                                       "--run-id", "r1", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((route / "X44-slug" / "runs" / "r1" / "run.json").is_file())
        self.assertFalse((route / "X044" / "runs").exists())


class TestRunRecordMerge(FreedomBase):
    """运行结束与人工备注同时发生：两个事实都保留。"""

    def test_a_mark_during_the_run_survives_the_final_write(self):
        xid = json.loads(self.new().stdout)["xid"]
        finished = {}

        def launch():
            finished["proc"] = self.project.experiment(
                "run", xid, "--project", ".", "--route", "F", "--run-id", "r1",
                "--json", "--", sys.executable, "-c",
                "import time; time.sleep(2.0)")

        runner = threading.Thread(target=launch)
        runner.start()
        import time as _time
        _time.sleep(0.8)
        self.project.experiment("mark", xid, "r1", "--project", ".", "--route", "F",
                                "--status", "stopped", "--note", "人工叫停")
        runner.join(timeout=60)
        # 人工叫停不被报成成功：退出码反映最终记录，而不是进程自己的 0
        self.assertEqual(finished["proc"].returncode, 3, finished["proc"].stderr)
        record = json.loads((self.project.root / "results" / "F" / xid / "runs" / "r1" /
                             "run.json").read_text())
        self.assertEqual(record["status"], "stopped")
        self.assertIn("人工叫停", record["notes"])
        # 进程退出事实没有被抹掉
        self.assertEqual(record["exit_code"], 0)
        self.assertEqual(record["manual_status"], "stopped")


if __name__ == "__main__":
    unittest.main()
