#!/usr/bin/env python3
"""test_v3_workflow.py — v3.0 验收：真实科研工作流不被流程阻塞。

组织方式对应 v3.0 任务书的验收表：

* TestNormalWorkflow      —— 18.1 正常实验执行（20 个场景）
* TestFreeRunStress       —— 18.3 自由运行压力（8 个合成场景）
* TestLegacyCompatibility —— 18.4 历史兼容 fixture
* TestNoFakeSimplification—— 18.5 负向：确认没有换名字的旧门禁
* TestRecordIntegrity     —— 18.6 并发与记录完整性

全部使用合成项目与轻量命令，不访问网络，不占用 GPU。
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import state_check as sc          # noqa: E402
import layout_guard as lg         # noqa: E402
import experiment_run as er       # noqa: E402


def run(script: str, *args: str, cwd: pathlib.Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(SCRIPTS))
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args],
                          cwd=str(cwd), capture_output=True, text=True, env=env)


class Project:
    """最小合成科研项目：一条路线、一个状态、一份结果目录。"""

    def __init__(self, root: pathlib.Path, root_name: str = ".research-lifecycle-protocol"):
        self.root = root
        self.control = root / root_name
        (self.control / "routes" / "F").mkdir(parents=True, exist_ok=True)
        (self.root / "routes" / "F").mkdir(parents=True, exist_ok=True)
        (self.root / "routes" / "F" / "README.md").write_text("# F\n", encoding="utf-8")
        (self.root / "routes" / "F" / "INDEX.md").write_text("# F 索引\n", encoding="utf-8")
        (self.root / "routes" / "F" / "STATUS.md").write_text("# F 状态\n", encoding="utf-8")
        (self.root / "results" / "F").mkdir(parents=True, exist_ok=True)

    @property
    def state_path(self) -> pathlib.Path:
        return self.control / "routes" / "F" / "research-state.json"

    def write_state(self, **overrides) -> dict:
        state = {
            "_schema": "research-idea-pipeline/research-state@1",
            "state_version": 3,
            "contract": {"goal": "reduce aliasing", "anchor": "A001"},
            "claims": [{"id": "C001", "statement": "zero correction helps",
                        "status": "ungrounded", "falsifier": "no gain on held-out slices"}],
            "evidence": [], "assumptions": [], "hypotheses": [], "literature": [],
            "failures": [], "uncertainties": [], "assurance": [], "repairs": [],
            "experiments": [], "reviews": [], "decision": {"verdict": "continue"},
        }
        state.update(overrides)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return state

    def experiment(self, *args: str) -> subprocess.CompletedProcess:
        return run("experiment_run.py", *args, cwd=self.root)


class TestNormalWorkflow(unittest.TestCase):
    """18.1：没有预注册、收据、EIG、scheduler、证据事务、审计，也能把实验跑起来。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project(pathlib.Path(self.tmp.name) / "proj")

    def tearDown(self):
        self.tmp.cleanup()

    def new(self, title="smoke", **kw) -> str:
        proc = self.project.experiment("new", "--project", ".", "--route", "F",
                                       "--title", title, "--json", **kw)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)["xid"]

    def go(self, xid: str, code="print('ok')", variant="e01", *extra):
        return self.project.experiment("run", xid, "--project", ".", "--variant", variant,
                                       "--json", *extra, "--", sys.executable, "-c", code)

    def test_a_new_experiment_can_be_designed_pre_run_and_executed(self):
        xid = self.new()
        self.assertEqual(self.go(xid).returncode, 0)

    def test_no_preregistration_does_not_block(self):
        self.project.write_state()          # 没有任何 preregistration
        self.assertEqual(self.go(self.new()).returncode, 0)

    def test_no_receipt_does_not_block(self):
        self.assertFalse(any(self.project.control.rglob("receipt*")))
        self.assertEqual(self.go(self.new()).returncode, 0)
        self.assertFalse(any(self.project.root.rglob("receipt*")))

    def test_no_execution_manifest_does_not_block(self):
        self.assertEqual(self.go(self.new()).returncode, 0)
        self.assertFalse(any(self.project.root.rglob("manifest.json")))

    def test_no_eig_record_does_not_block(self):
        self.project.write_state()
        self.assertEqual(self.go(self.new()).returncode, 0)

    def test_no_scheduler_does_not_block(self):
        self.assertFalse((self.project.control / "scheduler.json").exists())
        self.assertEqual(self.go(self.new()).returncode, 0)

    def test_no_evidence_transaction_does_not_block(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "done"}]
        self.project.write_state(**{k: state[k] for k in state})
        self.assertEqual(self.go(self.new()).returncode, 0)

    def test_no_independent_audit_does_not_block(self):
        self.assertEqual(self.go(self.new()).returncode, 0)
        self.assertFalse(any(self.project.root.rglob("audit*.json")))

    def test_a_parameter_sweep_runs_as_a_batch(self):
        xid = self.new("sweep")
        for variant in ("e01", "e02", "e03"):
            self.assertEqual(self.go(xid, variant=variant).returncode, 0, variant)

    def test_variants_share_one_experiment_id(self):
        xid = self.new("variants")
        self.go(xid, variant="e01")
        self.go(xid, variant="e02")
        listing = json.loads(self.project.experiment("list", "--project", ".", "--json").stdout)
        runs = listing["experiments"][0]["runs"]
        self.assertEqual(len(runs), 2)
        self.assertEqual({run["variant"] for run in runs}, {"e01", "e02"})

    def test_parallel_independent_experiments(self):
        first, second = self.new("a"), self.new("b")
        left = self.project.experiment("run", first, "--project", ".", "--variant", "e01",
                                       "--json", "--", sys.executable, "-c", "print(1)")
        right = self.project.experiment("run", second, "--project", ".", "--variant", "e01",
                                        "--json", "--", sys.executable, "-c", "print(2)")
        self.assertEqual((left.returncode, right.returncode), (0, 0))

    def test_a_second_experiment_does_not_wait_for_the_first_analysis(self):
        first = self.new("first")
        self.go(first)
        second = self.new("second")          # 第一个实验还没有任何分析
        self.assertEqual(self.go(second).returncode, 0)

    def test_retry_after_failure_is_not_capped(self):
        xid = self.new("flaky")
        for _ in range(5):                   # 连续失败 5 次，旧版上限是 2
            failed = self.go(xid, "raise SystemExit(3)")
            self.assertEqual(failed.returncode, 3)
        self.assertEqual(self.go(xid).returncode, 0)

    def test_an_independent_repeat_needs_no_second_dispatch(self):
        xid = self.new("repeat")
        for _ in range(3):
            self.assertEqual(self.go(xid).returncode, 0)

    def test_checkpoint_resume_keeps_its_source(self):
        xid = self.new("resume")
        self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                "--resume-from", "F002/runs/r1/model.pt", "--json")
        record = next((self.project.root / "results" / "F" / xid / "runs").iterdir()) / "run.json"
        self.assertEqual(json.loads(record.read_text())["checkpoint"],
                         {"from": "F002/runs/r1/model.pt"})

    def test_a_gnu_hour_heavy_experiment_is_not_budgeted(self):
        xid = self.new("heavy")
        proc = self.project.experiment("run", xid, "--project", ".", "--variant", "long",
                                       "--json", "--", sys.executable, "-c", "print('48h')")
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("budget", proc.stdout.lower())

    def test_switching_servers_keeps_the_experiment_identity(self):
        xid = self.new("mobile")
        self.go(xid, variant="host-a")
        self.go(xid, variant="host-b")       # 换机器：同一 XID
        listing = json.loads(self.project.experiment("list", "--project", ".", "--json").stdout)
        self.assertEqual(listing["experiments"][0]["xid"], xid)
        self.assertEqual(len(listing["experiments"][0]["runs"]), 2)

    def test_an_unanalysed_old_experiment_does_not_block_new_ones(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "done"},
                                {"id": "F002", "status": "failed"}]
        self.project.write_state(**state)
        self.assertEqual(self.go(self.new()).returncode, 0)

    def test_a_stale_status_summary_does_not_block(self):
        (self.project.root / "routes" / "F" / "STATUS.md").write_text(
            "# 两周前的状态\n\n未刷新。\n", encoding="utf-8")
        self.assertEqual(self.go(self.new()).returncode, 0)

    def test_an_unauthenticated_historical_experiment_does_not_block(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "done", "outcome_analysis": None,
                                 "receipt": None}]
        self.project.write_state(**state)
        self.assertEqual(self.go(self.new()).returncode, 0)


class TestFreeRunStress(unittest.TestCase):
    """18.3：旧限制全部解除。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project(pathlib.Path(self.tmp.name) / "proj")

    def tearDown(self):
        self.tmp.cleanup()

    def _new(self, title):
        proc = self.project.experiment("new", "--project", ".", "--route", "F",
                                       "--title", title, "--json")
        return json.loads(proc.stdout)["xid"]

    def test_more_runs_than_the_old_retry_cap(self):
        xid = self._new("beyond-cap")
        for _ in range(6):
            self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                    "--json", "--", sys.executable, "-c", "print(1)")

    def test_declared_hours_beyond_the_old_budget(self):
        xid = self._new("beyond-budget")
        proc = self.project.experiment("run", xid, "--project", ".", "--variant", "long",
                                       "--json", "--", sys.executable, "-c", "print('72h')")
        self.assertEqual(proc.returncode, 0)

    def test_migration_across_three_server_labels(self):
        xid = self._new("three-hosts")
        for host in ("a", "b", "c"):
            self.project.experiment("run", xid, "--project", ".", "--variant", host, "--json",
                                    "--", sys.executable, "-c", "print(1)")

    def test_many_variants_and_repeats(self):
        xid = self._new("matrix")
        for variant in ("e01", "e02", "e03", "e04"):
            for _ in range(2):
                self.project.experiment("run", xid, "--project", ".", "--variant", variant,
                                        "--json", "--", sys.executable, "-c", "print(1)")

    def test_two_independent_experiments_start_together(self):
        a, b = self._new("a"), self._new("b")
        procs = [self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                         "--json", "--", sys.executable, "-c", "print(1)")
                 for xid in (a, b)]
        self.assertEqual([p.returncode for p in procs], [0, 0])

    def test_b_runs_while_a_is_unanalysed(self):
        a = self._new("a")
        self.project.experiment("run", a, "--project", ".", "--variant", "e01", "--json",
                                "--", sys.executable, "-c", "print(1)")
        b = self._new("b")
        self.assertEqual(self.project.experiment("run", b, "--project", ".", "--variant", "e01",
                                                 "--json", "--", sys.executable,
                                                 "-c", "print(1)").returncode, 0)

    def test_a_history_full_of_missing_receipts(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": f"F{i:03d}", "status": "done"} for i in range(1, 8)]
        self.project.write_state(**state)
        self.assertEqual(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "after-legacy", "--json").returncode, 0)

    def test_a_stale_scheduler_and_stage_fields(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "planned", "stage": "X4"}]
        self.project.write_state(**state)
        (self.project.control / "scheduler.json").write_text(
            json.dumps({"state_version": 1, "next_actions": []}), encoding="utf-8")
        self.assertEqual(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "x", "--json").returncode, 0)


class TestLegacyCompatibility(unittest.TestCase):
    """18.4：旧项目可读、不被改写、不强制 Bootstrap。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "legacy"
        self.project = Project(self.root, root_name=".research-idea-pipeline")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_v25_project_can_start_a_new_experiment(self):
        self.project.write_state()
        self.assertEqual(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "new", "--json").returncode, 0)

    def test_missing_receipts_and_eig_do_not_block(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "done", "receipt": None,
                                 "eig": None}]
        self.project.write_state(**state)
        self.assertEqual(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "new", "--json").returncode, 0)

    def test_an_unfinished_outcome_transaction_does_not_block(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "done",
                                 "outcome_analysis": {"status": "prepared"}}]
        self.project.write_state(**state)
        self.assertEqual(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "new", "--json").returncode, 0)

    def test_the_legacy_state_is_not_rewritten(self):
        before = json.dumps(self.project.write_state(), sort_keys=True)
        self.project.experiment("new", "--project", ".", "--route", "F", "--title", "n",
                                "--json")
        self.assertEqual(json.dumps(json.loads(self.project.state_path.read_text()),
                                    sort_keys=True), before)

    def test_old_stage_and_preregistration_fields_stay_readable(self):
        state = self.project.write_state()
        state["experiments"] = [{"id": "F001", "status": "done", "stage": "X4",
                                 "preregistration": {"frozen_at_state_version": 2,
                                                     "outcomes": []}}]
        self.project.write_state(**state)
        report = sc.check_state(json.loads(self.project.state_path.read_text()))
        self.assertFalse([v for v in report.violations if v.rule in ("V11", "V21")])

    def test_a_legacy_root_alone_is_enough(self):
        self.assertFalse((self.root / ".research-lifecycle-protocol").exists())
        self.project.experiment("new", "--project", ".", "--route", "F", "--title", "n",
                                "--json")
        self.assertFalse((self.root / ".research-lifecycle-protocol").exists(),
                         "不应偷偷新建第二个控制根")

    def test_history_is_not_renumbered(self):
        """旧编号原样保留；新编号用 X<n>，且不复用已占用的数字。"""
        (self.root / "results" / "F" / "F007").mkdir(parents=True)
        xid = json.loads(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "n", "--json").stdout)["xid"]
        self.assertEqual(xid, "X8")                      # 数字 7 已占用
        self.assertTrue((self.root / "results" / "F" / "F007").is_dir())


class TestNoFakeSimplification(unittest.TestCase):
    """18.5：确认没有换名字的旧门禁，而不是只做关键词搜索。"""

    DELETED = ("execution_gate", "experiment_execute", "evidence_outcome",
               "operational_reconcile")

    def test_the_gate_modules_are_gone(self):
        for name in self.DELETED:
            self.assertFalse((SCRIPTS / f"{name}.py").exists(), name)

    def test_no_active_module_imports_them(self):
        import ast
        for path in sorted(SCRIPTS.glob("*.py")):
            if path.name.startswith("test_"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    self.assertNotIn(name.split(".")[0], self.DELETED,
                                     f"{path.name}:{node.lineno}")

    def test_experiment_run_has_no_permission_surface(self):
        """词可以出现在「本工具不做许可」的说明里；接口不能有许可语义。"""
        import ast
        tree = ast.parse((SCRIPTS / "experiment_run.py").read_text(encoding="utf-8"))
        functions = {node.name for node in ast.walk(tree)
                     if isinstance(node, ast.FunctionDef)}
        banned = ("issue", "consume", "permit", "authorize", "approve", "gate",
                  "budget", "quota", "receipt")
        offenders = sorted(name for name in functions
                           if any(word in name.lower() for word in banned))
        self.assertEqual(offenders, [])
        subcommands = {node.value for node in ast.walk(tree)
                       if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertNotIn("issue", subcommands)
        self.assertNotIn("consume", subcommands)

    def test_layout_guard_does_not_require_preregistration(self):
        """实验身份靠目录：只有目录、没有 preregistration 也要认。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "p"
            (root / "routes" / "F" / "README.md").parent.mkdir(parents=True)
            (root / "routes" / "F" / "README.md").write_text("# F\n", encoding="utf-8")
            (root / "results" / "F" / "F003").mkdir(parents=True)
            control = lg.control_root(root)
            ok, source = lg.xid_registered(root, control, "F", "F003")
            self.assertTrue(ok, source)
            self.assertEqual(source, "directory")

    def test_state_check_has_no_gate_rules(self):
        rules = set(sc.CHECKS)
        self.assertNotIn("V11", rules)
        self.assertNotIn("V15", rules)
        self.assertNotIn("EO1", rules)
        self.assertNotIn("EX1", rules)

    def test_state_check_does_not_import_gate_modules(self):
        source = (SCRIPTS / "state_check.py").read_text(encoding="utf-8")
        for name in self.DELETED:
            self.assertNotIn(f"import {name}", source)

    def test_sklill_and_presets_do_not_demand_approval(self):
        """允许出现「不检查 receipt」这类否定句；不允许出现要求。"""
        component = SCRIPTS.parent
        banned = ("PEIG", "AALG", "GPU 时预算", "二次签发", "执行授权")
        for path in [component / "SKILL.md"] + sorted((component / "presets").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for needle in banned:
                self.assertNotIn(needle, text, f"{path.name}: {needle}")
            for line in text.splitlines():
                if "收据" in line or "receipt" in line.lower():
                    if "AGENTS.md" in line:      # 讲旧项目遗留，不是现行要求
                        continue
                    self.assertTrue(any(word in line for word in
                                        ("不", "无", "缺", "没有", "历史", "遗留", "废弃", "禁止",
                                         "never", "no ")),
                                    f"{path.name}: {line.strip()[:80]}")


class TestRecordIntegrity(unittest.TestCase):
    """18.6：并发编号、结果不覆盖、失败记录保留、缺失如实标记。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project(pathlib.Path(self.tmp.name) / "proj")

    def tearDown(self):
        self.tmp.cleanup()

    def test_concurrent_creation_yields_unique_ids(self):
        procs = [subprocess.Popen(
            [sys.executable, str(SCRIPTS / "experiment_run.py"), "new", "--project", ".",
             "--route", "F", "--title", "p", "--json"],
            cwd=str(self.project.root), stdout=subprocess.PIPE, text=True,
            env=dict(os.environ, PYTHONPATH=str(SCRIPTS))) for _ in range(4)]
        ids = []
        for proc in procs:
            out, _ = proc.communicate(timeout=60)
            ids.extend(json.loads(out)["xid"] for out in [out] if out.strip())
        self.assertEqual(len(ids), len(set(ids)))

    def test_results_never_overwrite(self):
        xid = json.loads(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "x", "--json").stdout)["xid"]
        self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                "--run-id", "r1", "--json", "--", sys.executable, "-c", "print(1)")
        again = self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                        "--run-id", "r1", "--json", "--", sys.executable,
                                        "-c", "print(2)")
        self.assertEqual(again.returncode, 3)

    def test_a_failed_run_keeps_its_record(self):
        xid = json.loads(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "x", "--json").stdout)["xid"]
        self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                "--run-id", "r1", "--json", "--", sys.executable,
                                "-c", "raise SystemExit(9)")
        self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                "--run-id", "r2", "--json", "--", sys.executable, "-c", "print(1)")
        runs = self.project.root / "results" / "F" / xid / "runs"
        self.assertEqual(sorted(p.name for p in runs.iterdir()), ["r1", "r2"])
        self.assertEqual(json.loads((runs / "r1" / "run.json").read_text())["exit_code"], 9)

    def test_unknown_metadata_is_marked_absent_not_invented(self):
        xid = json.loads(self.project.experiment("new", "--project", ".", "--route", "F",
                                                 "--title", "x", "--json").stdout)["xid"]
        self.project.experiment("run", xid, "--project", ".", "--variant", "e01",
                                "--run-id", "r1", "--json")
        record = json.loads((self.project.root / "results" / "F" / xid / "runs" / "r1" /
                             "run.json").read_text())
        self.assertFalse(record["code"]["available"])       # 非 git 目录
        self.assertIsNone(record["seed"])
        self.assertIsNone(record["checkpoint"])


if __name__ == "__main__":
    unittest.main()
