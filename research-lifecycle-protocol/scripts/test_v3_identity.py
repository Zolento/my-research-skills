#!/usr/bin/env python3
"""test_v3_identity.py — 实验身份语义：一个 X = 一个科研实验系列。

对应 v3.0 补充任务书的测试 A—K。全部使用合成项目与 `python -c` 级命令。
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import experiment_run as er  # noqa: E402
import layout_guard as lg    # noqa: E402

from test_v3_workflow import Project, run  # noqa: E402


class IdentityBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project(pathlib.Path(self.tmp.name) / "proj")

    def tearDown(self):
        self.tmp.cleanup()

    # --- helpers ---------------------------------------------------------
    def new(self, title="series") -> str:
        proc = self.project.experiment("new", "--project", ".", "--route", "F",
                                       "--title", title, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)["xid"]

    def go(self, xid, sub="F0", code="print(1)", *extra):
        proc = self.project.experiment("run", xid, "--project", ".", "--variant", sub,
                                       "--json", *extra, "--", sys.executable, "-c", code)
        return proc

    def series(self) -> list[dict]:
        payload = json.loads(self.project.experiment("list", "--project", ".",
                                                     "--json").stdout)
        return payload["experiments"]

    def xids(self) -> list[str]:
        return [row["xid"] for row in self.series()]


class TestOneSeriesManyTasks(IdentityBase):

    def test_a_ten_sub_experiments_share_one_xid(self):
        xid = self.new("ten-subs")
        for index in range(10):
            self.assertEqual(self.go(xid, f"F{index}").returncode, 0)
        self.assertEqual(self.xids(), [xid])
        self.assertEqual(len(self.series()[0]["sub_experiments"]), 10)

    def test_a_twenty_config_sweep_adds_no_xid(self):
        xid = self.new("sweep")
        for index in range(20):
            self.assertEqual(self.go(xid, f"cfg{index:02d}").returncode, 0)
        self.assertEqual(self.xids(), [xid])

    def test_repeated_retries_keep_one_xid_and_all_runs(self):
        xid = self.new("flaky")
        for _ in range(4):
            self.assertEqual(self.go(xid, "F3", "raise SystemExit(2)").returncode, 3)
        self.assertEqual(self.go(xid, "F3").returncode, 0)
        self.assertEqual(self.xids(), [xid])
        self.assertEqual(len(self.series()[0]["runs"]), 5)

    def test_server_labels_do_not_change_the_identity(self):
        xid = self.new("multi-host")
        for host in ("host-a", "host-b", "host-c"):
            self.assertEqual(self.go(xid, host).returncode, 0)
        self.assertEqual(self.xids(), [xid])

    def test_supplementary_diagnostics_stay_in_the_series(self):
        xid = self.new("diag")
        self.go(xid, "F0")
        for probe in ("T0", "T1", "T2"):
            self.assertEqual(self.go(xid, probe).returncode, 0)
        self.assertEqual(self.xids(), [xid])

    def test_a_finished_series_accepts_new_ablations(self):
        xid = self.new("done-series")
        self.go(xid, "F0")
        record = self.project.root / "results" / "F" / xid / "experiment.json"
        data = json.loads(record.read_text())
        data["status"] = "done"
        record.write_text(json.dumps(data))
        self.assertEqual(self.go(xid, "ablation-1").returncode, 0)
        self.assertEqual(self.xids(), [xid])

    def test_a_dataset_expansion_keeps_the_series(self):
        xid = self.new("scale-up")
        self.go(xid, "dev-set")
        self.assertEqual(self.go(xid, "full-set").returncode, 0)
        self.assertEqual(self.xids(), [xid])

    def test_a_genuinely_new_question_may_get_a_new_xid(self):
        first = self.new("aliasing")
        self.go(first, "F0")
        second = self.new("acceleration-limit")
        self.assertEqual(sorted(self.xids()), sorted([first, second]))

    def test_two_independent_questions_are_not_merged(self):
        a, b = self.new("question-a"), self.new("question-b")
        self.go(a, "F0")
        self.go(b, "F0")
        self.assertEqual(sorted(self.xids()), sorted([a, b]))

    def test_parallel_sub_agents_do_not_grab_new_xids_or_overwrite(self):
        xid = self.new("parallel")
        procs = [subprocess.Popen(
            [sys.executable, str(SCRIPTS / "experiment_run.py"), "run", xid,
             "--project", ".", "--variant", f"agent{i}", "--json", "--",
             sys.executable, "-c", "print(1)"],
            cwd=str(self.project.root), stdout=subprocess.PIPE, text=True) for i in range(4)]
        for proc in procs:
            out, _ = proc.communicate(timeout=60)
            self.assertIn(xid, out)
        self.assertEqual(self.xids(), [xid])
        self.assertEqual(len(self.series()[0]["runs"]), 4)

    def test_new_does_not_recommend_a_reuse_target_by_number(self):
        """v3.0 §6.5：不再按最大编号推荐复用对象；新 X 仍可创建。"""
        first = self.new("hinted")
        proc = self.project.experiment("new", "--project", ".", "--route", "F",
                                       "--title", "another", "--json")
        payload = json.loads(proc.stdout)
        self.assertIn(first, payload["existing_series"])
        self.assertNotIn("reuse_hint", payload)
        self.assertNotEqual(payload["xid"], first)


class TestLegacyIdentity(unittest.TestCase):
    """测试 I：旧项目不迁移、不重编号、不修复历史记录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "legacy"
        self.project = Project(self.root, root_name=".research-idea-pipeline")

    def tearDown(self):
        self.tmp.cleanup()

    def test_legacy_series_keep_their_numbers_and_gain_new_runs(self):
        for xid in ("X003", "X007", "X007-b"):
            (self.root / "results" / "F" / xid).mkdir(parents=True)
        state = {
            "_schema": "research-idea-pipeline/research-state@1", "state_version": 9,
            "contract": {"goal": "g", "anchor": "A001"},
            "claims": [], "evidence": [], "assumptions": [], "hypotheses": [],
            "literature": [], "failures": [], "uncertainties": [], "assurance": [],
            "repairs": [], "reviews": [], "decision": {"verdict": "continue"},
            "experiments": [{"id": "X003", "status": "done", "stage": "X4",
                             "preregistration": None,
                             "outcome_analysis": {"status": "prepared"}}],
        }
        path = self.root / ".research-idea-pipeline" / "routes" / "F" / "research-state.json"
        path.write_text(json.dumps(state), encoding="utf-8")
        before = path.read_text(encoding="utf-8")

        proc = self.project.experiment("run", "X003", "--project", ".", "--variant", "F9",
                                       "--json", "--", sys.executable, "-c", "print(1)")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(path.read_text(encoding="utf-8"), before, "历史状态被改写")
        listing = json.loads(self.project.experiment("list", "--project", ".", "--json").stdout)
        self.assertIn("X003", [row["xid"] for row in listing["experiments"]])
        self.assertFalse((self.root / ".research-lifecycle-protocol").exists())

    def test_next_number_does_not_reuse_or_renumber(self):
        (self.root / "results" / "F" / "X012").mkdir(parents=True)
        proc = self.project.experiment("new", "--project", ".", "--route", "F",
                                       "--title", "n", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        xid = json.loads(proc.stdout)["xid"]
        # 该路线历史使用零填充，新编号沿用同一书写习惯；数字 12 已占用，续号不重排
        self.assertEqual(xid, "X013")
        self.assertTrue((self.root / "results" / "F" / "X012").is_dir())
        self.assertTrue((self.root / "results" / "F" / "X012").is_dir())


if __name__ == "__main__":
    unittest.main()
