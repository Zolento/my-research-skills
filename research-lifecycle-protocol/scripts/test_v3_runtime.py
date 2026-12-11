#!/usr/bin/env python3
"""test_v3_runtime.py — 并发记录、路径安全、零迁移与编号边界。

对应 v3.0 第二轮任务书 §14.1—§14.7。全部使用临时目录与 CPU 轻量命令：
这里验证的是**单机真实进程行为**与**路径语义**，不是多服务器实测。
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import experiment_run as er    # noqa: E402
import layout_guard as lg      # noqa: E402
import rlp_paths as rlp        # noqa: E402
import state_check as sc       # noqa: E402

from test_v3_workflow import Project, run   # noqa: E402


def spawn(args, cwd, results=None, index=None):
    """并发用：Popen 启动，结果写进共享列表。"""
    def target():
        proc = subprocess.run([sys.executable, str(SCRIPTS / "experiment_run.py"), *args],
                              cwd=str(cwd), capture_output=True, text=True,
                              env=dict(os.environ, PYTHONPATH=str(SCRIPTS)))
        results[index] = proc
    return threading.Thread(target=target)


def socket_hostname() -> str:
    import socket
    return socket.gethostname()


class RuntimeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project(pathlib.Path(self.tmp.name) / "proj")

    def tearDown(self):
        self.tmp.cleanup()


class TestConcurrentNumbers(RuntimeBase):
    """§14.1：并发创建必须全部成功、编号唯一、不覆盖已有目录。"""

    def test_concurrent_creation_is_complete_and_unique(self):
        procs = [None] * 6
        threads = [spawn(["new", "--project", ".", "--route", "D", "--title", f"p{i}",
                          "--json"], self.project.root, procs, i) for i in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=90)
        self.assertTrue(all(p is not None for p in procs), "有子进程没有返回")
        bad = [(p.returncode, p.stderr[-200:]) for p in procs if p.returncode != 0]
        self.assertEqual(bad, [], f"并发创建失败：{bad}")
        ids = [json.loads(p.stdout)["xid"] for p in procs]
        self.assertEqual(len(ids), 6)
        self.assertEqual(len(set(ids)), 6, f"编号重复：{ids}")
        self.assertEqual(len(os.listdir(self.project.root / "results" / "D")), 6)

    def test_concurrent_creation_never_rewrites_an_existing_experiment(self):
        first = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "keep", "--json").stdout)
        marker = pathlib.Path(first["experiment"])
        before = marker.read_bytes()
        procs = [None] * 4
        threads = [spawn(["new", "--project", ".", "--route", "D", "--title", "other",
                          "--json"], self.project.root, procs, i) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=90)
        self.assertEqual(marker.read_bytes(), before, "已有实验记录被改写")
        self.assertEqual(json.loads(before)["title"], "keep")


class TestConcurrentRuns(RuntimeBase):
    """§14.2：同一 XID 并发追加运行不得丢记录、不得产生临时文件竞争。"""

    def setUp(self):
        super().setUp()
        self.xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "series", "--json").stdout)["xid"]

    def test_parallel_runs_all_land(self):
        procs = [None] * 5
        threads = [spawn(["run", self.xid, "--project", ".", "--route", "D",
                          "--variant", f"F{i}", "--json", "--", sys.executable, "-c",
                          f"print({i})"], self.project.root, procs, i) for i in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)
        self.assertTrue(all(p is not None for p in procs))
        failures = [(p.returncode, p.stderr[-200:]) for p in procs if p.returncode != 0]
        self.assertEqual(failures, [], f"并发运行失败：{failures}")
        runs = self.project.root / "results" / "D" / self.xid / "runs"
        run_dirs = sorted(p for p in runs.iterdir() if p.is_dir())
        self.assertEqual(len(run_dirs), 5)
        for run_dir in run_dirs:
            record = json.loads((run_dir / "run.json").read_text())
            self.assertEqual(record["status"], "completed")
            self.assertEqual(record["experiment"], self.xid)
            self.assertTrue((run_dir / "run.log").is_file())
        self.assertEqual(sorted(p.name for p in runs.iterdir() if p.name.endswith(".tmp")), [],
                         "留下了临时文件")

    def test_list_aggregates_only_real_run_files(self):
        self.project.experiment("run", self.xid, "--project", ".", "--route", "D",
                                "--variant", "F0", "--json", "--", sys.executable, "-c", "print(1)")
        listing = json.loads(self.project.experiment("list", "--project", ".", "--json").stdout)
        series = [row for row in listing["experiments"] if row["xid"] == self.xid]
        self.assertEqual(len(series), 1)
        self.assertEqual(len(series[0]["runs"]), 1)
        record = json.loads((pathlib.Path(series[0]["directory"]) / "experiment.json").read_text())
        self.assertNotIn("runs", record, "实验记录不应再保存一份重复的 runs 列表")


class TestNumberingEdgeCases(RuntimeBase):
    """§14.3：编号兼容与边界。"""

    def make(self, route, name):
        (self.project.root / "results" / route / name).mkdir(parents=True)

    def test_numbering_covers_padding_and_length(self):
        self.make("D", "X1")
        self.make("D", "X9")
        self.make("D", "X040")
        self.make("D", "X10000")
        self.assertEqual(er.xid_number("X040"), 40)
        self.assertEqual(er.next_xid(self.project.root, "D"), "X10001")
        self.assertFalse(er.XID_RE.match("F001"), "路线字母不得作为新编号前缀")

    def test_xid_slug_counts_as_registered(self):
        self.make("D", "X73-zero-correction")
        self.assertEqual(er.next_xid(self.project.root, "D"), "X74")

    def test_state_only_experiment_occupies_its_number(self):
        self.project.write_state()
        state = self.project.state_path
        payload = json.loads(state.read_text())
        payload["experiments"] = [{"id": "X42", "status": "done"}]
        state.write_text(json.dumps(payload))
        self.assertEqual(er.next_xid(self.project.root, "F"), "X43")

    def test_experiments_code_dir_occupies_its_number(self):
        (self.project.root / "experiments" / "F" / "X55").mkdir(parents=True)
        self.assertEqual(er.next_xid(self.project.root, "F"), "X56")

    def test_control_root_experiments_dir_occupies_its_number(self):
        (self.project.control / "routes" / "F" / "experiments" / "X60").mkdir(parents=True)
        self.assertEqual(er.next_xid(self.project.root, "F"), "X61")

    def test_same_number_different_padding_is_one_experiment(self):
        """`X073` 与 `X73` 数字等价：解析到历史实际目录，不再另建。"""
        self.make("F", "X73")
        route, stored = er.resolve_identity(self.project.root, "X073", None)
        self.assertEqual((route, stored), ("F", "X73"))
        self.assertEqual(er.results_dir(self.project.root, route, stored).name, "X73")
        self.assertEqual(er.next_xid(self.project.root, "F"), "X74")
        # 名称各自保留，不自动重命名
        self.assertTrue((self.project.root / "results" / "F" / "X73").is_dir())

    def test_legacy_letter_numbering_is_readable_but_never_generated(self):
        self.make("F", "F040")
        self.assertEqual(er.next_xid(self.project.root, "F"), "X41")
        route, stored = er.resolve_identity(self.project.root, "F040", None)
        self.assertEqual((route, stored), ("F", "F040"))
        self.assertEqual(er.results_dir(self.project.root, route, stored).name, "F040")
        # 数字等价的 X40 也定位到同一个历史实验，而不是另建一个
        self.assertEqual(er.resolve_identity(self.project.root, "X40", None)[1], "F040")

    def test_new_project_uses_unpadded_x(self):
        (self.project.root / "results" / "F").mkdir(parents=True, exist_ok=True)
        self.assertEqual(er.next_xid(self.project.root, "F"), "X1")

    def test_padded_project_keeps_its_style(self):
        for name in ("X001", "X002", "X003"):
            self.make("F", name)
        self.assertEqual(er.next_xid(self.project.root, "F"), "X004")


class TestRouteResolution(RuntimeBase):
    """§14.4：XID 首字母不是路线。"""

    def make(self, route, name):
        (self.project.root / "results" / route / name).mkdir(parents=True)

    def test_unique_owner_is_used(self):
        self.make("D", "X73")
        self.assertEqual(er.resolve_identity(self.project.root, "X73")[0], "D")

    def test_explicit_route_wins(self):
        self.make("D", "X73")
        self.assertEqual(er.resolve_identity(self.project.root, "X73", "D")[0], "D")

    def test_multiple_routes_are_an_error_not_a_guess(self):
        self.make("A", "X73")
        self.make("D", "X73")
        with self.assertRaises(er.XidError) as caught:
            er.resolve_identity(self.project.root, "X73")
        self.assertIn("--route", str(caught.exception))

    def test_unknown_xid_is_an_error(self):
        with self.assertRaises(er.XidError):
            er.resolve_identity(self.project.root, "X999")

    def test_wrong_explicit_route_is_an_error(self):
        self.make("D", "X73")
        with self.assertRaises(er.XidError):
            er.resolve_identity(self.project.root, "X73", "A")

    def test_run_and_mark_share_the_resolution(self):
        self.make("D", "X73")
        proc = self.project.experiment("run", "X73", "--project", ".", "--run-id", "r1",
                                       "--variant", "F3", "--json", "--",
                                       sys.executable, "-c", "print(1)")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((self.project.root / "results" / "D" / "X73" / "runs" / "r1" /
                         "run.json").is_file())
        mark = self.project.experiment("mark", "X73", "r1", "--project", ".",
                                       "--status", "stopped", "--note", "x")
        self.assertEqual(mark.returncode, 0, mark.stderr)
        self.assertFalse((self.project.root / "results" / "X").exists(), "不得创建 Route X")

    def test_run_on_unknown_xid_creates_nothing(self):
        proc = self.project.experiment("run", "X404", "--project", ".", "--run-id", "r1",
                                       "--json", "--", sys.executable, "-c", "print(1)")
        self.assertEqual(proc.returncode, 4)
        self.assertFalse((self.project.root / "results" / "X").exists())


class TestZeroMigration(unittest.TestCase):
    """§14.5：只测公共解析器与真实依赖它的工具，不测单个辅助脚本。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def legacy_project(self):
        root = self.root / "legacy"
        route = root / rlp.LEGACY_STORAGE_ROOT / "routes" / "A"
        route.mkdir(parents=True)
        state = {"_schema": "research-idea-pipeline/research-state@1", "state_version": 4,
                 "contract": {"goal": "g", "anchor": "A001"}, "claims": [], "evidence": [],
                 "assumptions": [], "hypotheses": [], "literature": [], "failures": [],
                 "uncertainties": [], "assurance": [], "repairs": [], "experiments": [],
                 "reviews": [], "decision": {"verdict": "continue"}}
        (route / "research-state.json").write_text(json.dumps(state, ensure_ascii=False))
        return root, route / "research-state.json"

    def test_public_resolver_accepts_every_real_layout(self):
        legacy_root, _ = self.legacy_project()
        self.assertTrue(rlp.resolve_runtime_root(legacy_root).is_legacy)

        new_root = self.root / "new"
        (new_root / rlp.STORAGE_ROOT / "routes" / "A").mkdir(parents=True)
        (new_root / rlp.STORAGE_ROOT / "routes" / "A" / "research-state.json").write_text("{}")
        self.assertFalse(rlp.resolve_runtime_root(new_root).is_legacy)

        both = self.root / "both"
        for name in (rlp.STORAGE_ROOT, rlp.LEGACY_STORAGE_ROOT):
            (both / name / "routes" / "A").mkdir(parents=True)
            (both / name / "routes" / "A" / "research-state.json").write_text("{}")
        with self.assertRaises(rlp.AmbiguousStorageRoot):
            rlp.resolve_runtime_root(both)

        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(rlp.resolve_runtime_root(empty).kind, "new")

        broken = self.root / "broken"
        (broken / rlp.STORAGE_ROOT).mkdir(parents=True)
        with self.assertRaises(rlp.InvalidStorageRoot):
            rlp.resolve_runtime_root(broken)

    def test_read_only_resolution_creates_nothing(self):
        for name in ("legacy", "new", "empty"):
            if name == "legacy":
                root, _ = self.legacy_project()
            else:
                root = self.root / name
                root.mkdir()
                if name == "new":
                    (root / rlp.STORAGE_ROOT / "routes" / "A").mkdir(parents=True)
                    (root / rlp.STORAGE_ROOT / "routes" / "A" / "research-state.json").write_text("{}")
            before = sorted(str(p) for p in root.rglob("*"))
            try:
                rlp.resolve_runtime_root(root)
            except rlp.InvalidStorageRoot:
                pass
            self.assertEqual(sorted(str(p) for p in root.rglob("*")), before, name)

    def test_legacy_project_reads_runs_and_analyses_without_migration(self):
        root, state = self.legacy_project()
        before = state.read_bytes()

        # 公共路径解析 + 状态读取 + 布局检查 + 认知投影 + 状态摘要
        self.assertTrue(rlp.resolve_runtime_root(root).is_legacy)
        payload = json.loads(state.read_text())
        self.assertEqual(sc.check_state(payload).violations, [])
        # 布局检查在旧根上照常工作（state 文件属于控制面，不是 research 资产）
        control = root / rlp.LEGACY_STORAGE_ROOT
        kind, reason = lg.classify(f"{control.name}/routes/A/research-state.json", root,
                                   control, lg.load_policy(root, control))
        self.assertEqual(kind, "control", reason)

        for script, args in (("cognition.py", ["build", "--state", str(state)]),
                             ("render_status.py", [str(state), "--route", "A"])):
            proc = run(script, *args, cwd=root)
            self.assertIn(proc.returncode, (0, 3), f"{script}: {proc.stderr[-300:]}")
            self.assertNotIn("MIGRATION_REQUIRED", proc.stderr)

        # 新实验与已有实验记录都直接落在旧根派生目录之外，不需要迁移脚本
        new = run("experiment_run.py", "new", "--project", str(root), "--route", "A",
                  "--title", "continue", "--json", cwd=root)
        self.assertEqual(new.returncode, 0, new.stderr)
        xid = json.loads(new.stdout)["xid"]
        again = run("experiment_run.py", "run", xid, "--project", str(root), "--route", "A",
                    "--run-id", "r1", "--json", "--", sys.executable, "-c", "print(1)",
                    cwd=root)
        self.assertEqual(again.returncode, 0, again.stderr)

        self.assertEqual(state.read_bytes(), before, "历史状态被改写")
        self.assertFalse((root / rlp.STORAGE_ROOT).exists(), "不应新建第二个控制根")

    def test_list_is_read_only(self):
        root, _ = self.legacy_project()
        before = sorted(str(p) for p in root.rglob("*"))
        proc = run("experiment_run.py", "list", "--project", str(root), "--json", cwd=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(str(p) for p in root.rglob("*")), before)


class TestPathSafety(RuntimeBase):
    """§14.6：非法输入必须被拒绝，合法外部路径不被误判。"""

    def test_bad_ids_are_rejected(self):
        for xid in ("../../etc", "X", "X-1", "x73", "X73/../X74"):
            with self.assertRaises(er.XidError):
                er.resolve_identity(self.project.root, xid)

    def test_bad_route_is_rejected(self):
        proc = self.project.experiment("new", "--project", ".", "--route", "../D",
                                       "--title", "x", "--json")
        self.assertEqual(proc.returncode, 4)

    def test_run_id_cannot_escape(self):
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        for run_id in ("../escape", "a/b", ".", ".."):
            proc = self.project.experiment("run", xid, "--project", ".", "--route", "D",
                                           "--run-id", run_id, "--json", "--",
                                           sys.executable, "-c", "print(1)")
            self.assertEqual(proc.returncode, 4, run_id)
        self.assertFalse((self.project.root / "results" / "D" / "escape").exists())

    def test_existing_run_dir_is_not_overwritten(self):
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        first = self.project.experiment("run", xid, "--project", ".", "--route", "D",
                                        "--run-id", "r1", "--json", "--",
                                        sys.executable, "-c", "print('first')")
        self.assertEqual(first.returncode, 0)
        again = self.project.experiment("run", xid, "--project", ".", "--route", "D",
                                        "--run-id", "r1", "--json", "--",
                                        sys.executable, "-c", "print('second')")
        self.assertEqual(again.returncode, 3)
        log = (self.project.root / "results" / "D" / xid / "runs" / "r1" / "run.log").read_text()
        self.assertIn("first", log)
        self.assertNotIn("second", log)

    def test_results_never_fall_back_into_the_code_directory(self):
        (self.project.root / "experiments" / "D").mkdir(parents=True, exist_ok=True)
        self.assertEqual(er.results_root(self.project.root, "D"),
                         self.project.root / "results" / "D")
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        self.assertTrue((self.project.root / "results" / "D" / xid).is_dir())
        self.assertFalse((self.project.root / "experiments" / "D" / xid).exists())

    def test_xid_prefix_does_not_register_a_longer_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "p"
            (root / "results" / "D" / "X10").mkdir(parents=True)
            control = root / rlp.STORAGE_ROOT
            (root / "routes" / "D").mkdir(parents=True)
            self.assertFalse(lg.xid_registered(root, control, "D", "X1")[0])
            self.assertTrue(lg.xid_registered(root, control, "D", "X10")[0])
            (root / "results" / "D" / "X073-zero").mkdir()
            self.assertTrue(lg.xid_registered(root, control, "D", "X73")[0])
            self.assertFalse(lg.xid_registered(root, control, "D", "X730")[0])

    def test_external_storage_paths_are_not_privileged(self):
        external = pathlib.Path(self.tmp.name) / "external"
        external.mkdir()
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        proc = self.project.experiment("run", xid, "--project", ".", "--route", "D",
                                       "--resume-from", str(external / "model.pt"),
                                       "--json", "--", sys.executable, "-c", "print(1)")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        run_dir = next((self.project.root / "results" / "D" / xid / "runs").iterdir())
        record = json.loads((run_dir / "run.json").read_text())
        self.assertEqual(record["checkpoint"], {"from": str(external / "model.pt")})




class TestReviewFindings(RuntimeBase):
    """第二轮独立审查发现的缺陷：每条一个反例。"""

    def test_explicit_xid_under_concurrency_keeps_one_winner(self):
        """P1-1：`new --xid` 也必须独占创建，不能六个进程都成功。"""
        procs = [None] * 5
        threads = [spawn(["new", "--project", ".", "--route", "D", "--xid", "X9",
                          "--title", f"p{i}", "--json"], self.project.root, procs, i)
                   for i in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        codes = sorted(p.returncode for p in procs if p)
        self.assertEqual(codes, [0, 3, 3, 3, 3], f"应只有一个成功：{codes}")
        record = json.loads((self.project.root / "results" / "D" / "X9" /
                             "experiment.json").read_text())
        self.assertIn(record["title"], {f"p{i}" for i in range(5)}, "记录被写坏")
        self.assertEqual(len(list((self.project.root / "results" / "D").iterdir())), 1,
                         "同一个编号只应有一个目录")
        self.assertEqual(record["id"], "X9")

    def test_a_mark_during_the_run_is_not_reverted(self):
        """P1-2：运行期间的人工状态不能被结束时的旧内存记录覆盖。"""
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "experiment_run.py"), "run", xid,
             "--project", ".", "--route", "D", "--run-id", "r1", "--json", "--",
             sys.executable, "-c", "import time; time.sleep(2)"],
            cwd=str(self.project.root), stdout=subprocess.PIPE, text=True,
            env=dict(os.environ, PYTHONPATH=str(SCRIPTS)))
        record = self.project.root / "results" / "D" / xid / "runs" / "r1" / "run.json"
        for _ in range(100):
            if record.is_file() and json.loads(record.read_text()).get("pid"):
                break
            time.sleep(0.05)
        mark = self.project.experiment("mark", xid, "r1", "--project", ".", "--route", "D",
                                       "--status", "stopped", "--note", "手动停止")
        self.assertEqual(mark.returncode, 0, mark.stderr)
        proc.communicate(timeout=30)
        final = json.loads(record.read_text())
        self.assertEqual(final["status"], "stopped")
        self.assertIn("手动停止", final["notes"])

    def test_a_dead_launcher_is_not_reported_as_running(self):
        """P1-3：launcher 被杀后，list 不能继续显示 running。"""
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        run_dir = self.project.root / "results" / "D" / xid / "runs" / "r1"
        run_dir.mkdir(parents=True)
        dead = subprocess.Popen([sys.executable, "-c", "pass"]).pid
        for _ in range(50):
            try:
                os.kill(dead, 0)
                time.sleep(0.02)
            except ProcessLookupError:
                break
        (run_dir / "run.json").write_text(json.dumps({
            "_schema": "research-lifecycle-protocol/experiment-run@1",
            "experiment": xid, "route": "D", "run_id": "r1", "status": "running",
            "command": ["python", "train.py"], "pid": dead, "host": socket_hostname(),
            "variant": "F0"}), encoding="utf-8")
        listing = json.loads(self.project.experiment("list", "--project", ".", "--json").stdout)
        row = [item for item in listing["experiments"] if item["xid"] == xid][0]
        self.assertEqual(row["runs"][0]["status"], "unknown")
        self.assertIn("进程已不在", row["runs"][0]["note"])

    def test_an_orphan_run_directory_is_visible(self):
        """P2-8：只有目录、没有 run.json 的运行要报出来，而不是消失。"""
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        (self.project.root / "results" / "D" / xid / "runs" / "r1").mkdir(parents=True)
        listing = json.loads(self.project.experiment("list", "--project", ".", "--json").stdout)
        row = [item for item in listing["experiments"] if item["xid"] == xid][0]
        self.assertEqual(len(row["runs"]), 1)
        self.assertEqual(row["runs"][0]["status"], "unknown")

    def test_a_plain_file_blocking_a_number_is_reported(self):
        """P2-1：编号被一个普通文件占用时，别说「并发冲突」，也别重试 100 次。"""
        (self.project.root / "results" / "D").mkdir(parents=True, exist_ok=True)
        (self.project.root / "results" / "D" / "X1").write_text("x")
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        self.assertEqual(xid, "X2")

    def test_list_rejects_a_bad_route(self):
        """P2-3：list 也不能接受绝对路径或 ..。"""
        for route in ("/etc", "../..", "d", ""):
            proc = self.project.experiment("list", "--project", ".", "--route", route, "--json")
            self.assertEqual(proc.returncode, 4, route)

    def test_results_symlink_to_an_external_disk_is_allowed(self):
        """v3.0：项目明确把 results 指到外部数据盘是合法的，不是非法运行环境。"""
        outside = pathlib.Path(self.tmp.name) / "outside"
        outside.mkdir()
        (self.project.root / "results").mkdir(parents=True, exist_ok=True)
        (self.project.root / "results" / "D").symlink_to(outside, target_is_directory=True)
        proc = self.project.experiment("new", "--project", ".", "--route", "D",
                                       "--title", "t", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((outside / "X1" / "experiment.json").is_file())

    def test_results_symlink_into_the_code_directory_is_refused(self):
        """仍然拒绝把运行记录写进 experiments/。"""
        (self.project.root / "experiments" / "D").mkdir(parents=True)
        (self.project.root / "results").mkdir(parents=True, exist_ok=True)
        (self.project.root / "results" / "D").symlink_to(
            self.project.root / "experiments" / "D", target_is_directory=True)
        proc = self.project.experiment("new", "--project", ".", "--route", "D",
                                       "--title", "t", "--json")
        self.assertEqual(proc.returncode, 4, proc.stderr)
        self.assertEqual(list((self.project.root / "experiments" / "D").iterdir()), [])

    def test_a_planned_run_cannot_be_marked_completed(self):
        """P2-12：从未启动的运行不能直接标成 completed。"""
        xid = json.loads(self.project.experiment(
            "new", "--project", ".", "--route", "D", "--title", "t", "--json").stdout)["xid"]
        self.project.experiment("run", xid, "--project", ".", "--route", "D",
                                "--run-id", "r1", "--json")
        proc = self.project.experiment("mark", xid, "r1", "--project", ".", "--route", "D",
                                       "--status", "completed")
        self.assertEqual(proc.returncode, 4)
        proc = self.project.experiment("mark", xid, "r1", "--project", ".", "--route", "D",
                                       "--status", "stopped")
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
