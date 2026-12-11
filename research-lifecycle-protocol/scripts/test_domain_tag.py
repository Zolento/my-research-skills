#!/usr/bin/env python3
"""test_domain_tag.py — the Trivial Attribution Guard as an advisory science check.

The v3 contract: TAG classifies attributions and keeps an append-only evidence/event
chain. It does **not** hold, preempt or reorder any dispatch, and it never requires a
preregistration, receipt, EIG record, budget or stage. Every classification below runs
through the real domain_guard CLI or the real module API.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

import domain_guard as dg
import domain_profile as dp
import rlp_paths as rlp

ROOT = pathlib.Path(__file__).resolve().parent.parent
GOOD_STATE = {"state_version": 5, "experiments": [], "evidence": []}
VALID_E7 = {"id": "E7", "kind": "experiment", "scope": "10x VD", "supports": [],
            "contradicts": [], "epistemic_status": "Observed", "source_ref": "X7",
            "verification_tier": "T2", "depends_on": [],
            "validity": {"status": "valid", "reason": "已按预注册",
                         "since_state_version": 4}}


def run_guard(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "domain_guard.py"),
                           *map(str, args)], capture_output=True, text=True, cwd=str(ROOT))


def profile_config() -> dict:
    """A valid MRI config; deliberately carries no freeze/prereg/budget artefacts."""
    return {
        "_schema": dp.PROFILE_SCHEMA, "profile": "mri-reconstruction",
        "acquisition": {"forward_operators": ["coil_sensitivity", "fourier",
                                              "undersampling_mask", "wave_encoding"],
                        "coils": 20,
                        "undersampling": {"pattern": "variable_density"},
                        "noise": {"model": "gaussian"}},
        "gt": {"available": False, "usage": "none"},
        "ssl": {"type": "ssdu",
                "split": {"input": "theta", "loss": "lambda",
                          "held_out_validation": "omega_val",
                          "measurement_identity": {"fields": "subject/slice/volume/acquisition", "mask_sharing_allowed": True}},
                "acs": {"usage": "frozen_protocol"}},
        "model_selection": {"protocol": "omega_val_only", "uses_gt": False},
        "metrics": {"primary": {"name": "nmse_global", "threshold": 0.02,
                                "direction": "lower_is_better"}},
    }


class Harness:
    """A legacy-root route with a canonical state and no process artefacts."""

    def __init__(self, temp: str):
        self.root = pathlib.Path(temp)
        self.route = self.root / rlp.STORAGE_ROOT / "routes" / "A"
        self.route.mkdir(parents=True, exist_ok=True)
        self.state_path = self.route / "research-state.json"
        self.state = json.loads(json.dumps(GOOD_STATE))
        self.write_state()

    def write_state(self):
        self.state_path.write_text(json.dumps(self.state, ensure_ascii=False),
                                   encoding="utf-8")

    def record_repeat(self, mechanism: str, scope: str, assumptions=None) -> dict:
        """Classify an attribution twice through the real CLI: first NOVEL/repeat seed,
        then REPEATED. No preregistration/receipt/EIG/budget/stage is involved."""
        declaration = self.declaration(mechanism, scope, assumptions)
        path = self.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        first = run_guard("classify", "--state", self.state_path,
                          "--declaration", path, "--record")
        assert first.returncode == 0, first.stderr
        second = run_guard("classify", "--state", self.state_path,
                           "--declaration", path, "--record")
        assert second.returncode == 0, second.stderr
        verdict = json.loads(second.stdout)
        assert verdict["tag_class"] == "REPEATED_ATTRIBUTION", verdict
        return verdict

    def repeat_history(self, fingerprint: str) -> dict:
        records, problems = dg.load_events(self.route)
        assert problems == [], problems
        return dg.history_for(records, fingerprint)

    @staticmethod
    def declaration(mechanism: str, scope: str = "10x vd 20-coil", assumptions=None) -> dict:
        return {"mechanism": mechanism, "scope": scope,
                "assumptions": assumptions or ["高斯噪声"],
                "evidence_refs": ["E7"],
                "predictions": ["X11 中 O1 与 O2 无显著差异"],
                "decision_consequence": "若成立则放弃方向 B"}


class TestClassification(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = Harness(self.tmp.name)

    def test_snr_repeated_attribution_is_detected(self):
        verdict = self.harness.record_repeat("snr_limit", "10x vd 20-coil")
        self.assertEqual(verdict["tag_class"], "REPEATED_ATTRIBUTION")
        # repeat_count counts the repeats recorded *before* this classification.
        self.assertEqual(verdict["repeat_count"], 0)
        history = self.harness.repeat_history(verdict["fingerprint"])
        self.assertEqual(history["repeat_count"], 1)
        records, problems = dg.load_events(self.harness.route)
        self.assertEqual(problems, [])
        self.assertEqual(len(records), 2)

    def test_new_evidence_breaks_the_repeat(self):
        self.harness.record_repeat("snr_limit", "10x vd 20-coil")
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("evidence", []).append(
            {"id": "E9", "kind": "experiment", "scope": "10x VD", "supports": [],
             "contradicts": [], "epistemic_status": "Observed",
             "source_ref": "X9（seed=1）", "verification_tier": "T2",
             "depends_on": [], "validity": {"status": "valid", "reason": "已按预注册",
                                            "since_state_version": 4}})
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        declaration = self.harness.declaration("snr_limit", "10x vd 20-coil")
        declaration["evidence_refs"] = ["E7", "E9"]
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        proc = run_guard("classify", "--state", self.harness.state_path,
                         "--declaration", path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        verdict = json.loads(proc.stdout)
        self.assertEqual(verdict["tag_class"], "NOVEL_DECISION_RELEVANT_DIAGNOSIS")
        self.assertEqual(verdict["new_evidence_refs"], ["E9"])

    def test_a_fresh_evidence_id_with_identical_content_is_not_novelty(self):
        """T04：同一归因更换证据 ID、内容等价 → 不得视为研究进展。"""
        self.harness.record_repeat("snr_limit", "10x vd 20-coil")
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        base = {"kind": "experiment", "scope": "10x VD", "supports": [],
                "contradicts": [], "epistemic_status": "Observed",
                "source_ref": "X9（seed=1）", "verification_tier": "T2",
                "depends_on": [],
                "validity": {"status": "valid", "reason": "已按预注册",
                             "since_state_version": 4}}
        state.setdefault("evidence", []).append({"id": "E9", **base})
        state["evidence"].append({"id": "E10", **base})   # same content, new id
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        path = self.harness.route / "declaration.json"
        first = self.harness.declaration("snr_limit", "10x vd 20-coil")
        first["evidence_refs"] = ["E7", "E9"]
        path.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
        verdict1 = json.loads(run_guard("classify", "--state", self.harness.state_path,
                                        "--declaration", path, "--record").stdout)
        self.assertEqual(verdict1["tag_class"], "NOVEL_DECISION_RELEVANT_DIAGNOSIS")
        second = self.harness.declaration("snr_limit", "10x vd 20-coil")
        second["evidence_refs"] = ["E7", "E10"]          # fresh id, same content
        path.write_text(json.dumps(second, ensure_ascii=False), encoding="utf-8")
        verdict2 = json.loads(run_guard("classify", "--state", self.harness.state_path,
                                        "--declaration", path).stdout)
        self.assertEqual(verdict2["tag_class"], "REPEATED_ATTRIBUTION", str(verdict2))
        self.assertTrue(any("不构成科研增量" in n for n in verdict2["notes"]))

    def test_operator_defect_is_never_suppressed_by_repetition(self):
        """T05：真实算子失败（canonical failed 实验）→ VALIDITY_BLOCKER 优先于重复。"""
        verdict = self.harness.record_repeat("noise_level", "10x vd 20-coil")
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("experiments", []).append(
            {"id": "X11", "status": "failed"})
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        declaration = self.harness.declaration("noise_level", "10x vd 20-coil")
        declaration["validity_findings"] = ["adjoint consistency check failed on X11"]
        declaration["validity_evidence_refs"] = ["X11"]
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        proc = run_guard("classify", "--state", self.harness.state_path,
                         "--declaration", path)
        verdict = json.loads(proc.stdout)
        self.assertEqual(verdict["tag_class"], "VALIDITY_BLOCKER", str(verdict))
        self.assertIn("X11", verdict["reason"])

    def test_an_unproven_validity_risk_gets_a_safety_review_not_a_verified_defect(self):
        """T05b：纯文本“可能存在算子错误”→ 安全审查，不得登记为已验证故障。"""
        self.harness.record_repeat("noise_level", "10x vd 20-coil")
        declaration = self.harness.declaration("noise_level", "10x vd 20-coil")
        declaration["validity_findings"] = ["adjoint consistency check failed on X11"]
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", self.harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "INSUFFICIENT_EVIDENCE", str(verdict))
        self.assertTrue(verdict["review_required"])
        self.assertEqual(verdict["safety"], "hold_pending_verification")

    def test_physical_limit_requires_evidence_scope_and_limit_type(self):
        """T01/T02：verified 标签本身不再决定结论；证据解析 + limit_type 决定。"""
        harness = self.harness
        state = json.loads(harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("evidence", []).append(
            {"id": "E9", "kind": "experiment", "scope": "20x VD", "supports": [],
             "contradicts": [], "epistemic_status": "Observed",
             "source_ref": "X9 oracle power run", "verification_tier": "T2",
             "depends_on": [], "validity": {"status": "valid", "reason": "已按预注册",
                                            "since_state_version": 4}})
        harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                      encoding="utf-8")
        path = harness.route / "declaration.json"
        declaration = harness.declaration("undersampling_information", "10x vd 20-coil")
        declaration["physical_limit"] = {"verified": True, "scope": ">=20x，微血管直径 <1.5px"}
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", harness.state_path,
                                       "--declaration", path).stdout)
        # T01: "verified": true without limit_type/sources must NOT self-certify.
        self.assertEqual(verdict["tag_class"], "INSUFFICIENT_EVIDENCE", str(verdict))
        self.assertTrue(verdict["review_required"])
        declaration["physical_limit"] = {"verified": True,
                                         "limit_type": "detection_power_limit",
                                         "scope": ">=20x，微血管直径 <1.5px",
                                         "source_refs": ["E9"]}
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "PHYSICAL_LIMIT_WITH_SCOPE", str(verdict))
        self.assertIn("条件性结论", verdict["reason"])
        self.assertTrue(any("不得虚构可行改进" in note for note in verdict["notes"]))
        # An unverified interpretation never self-upgrades.
        declaration["physical_limit"] = {"verified": True, "limit_type":
                                         "physical_interpretation",
                                         "scope": ">=20x", "source_refs": ["E9"]}
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "INSUFFICIENT_EVIDENCE", str(verdict))

    def test_a_revoked_evidence_stops_backing_a_recorded_limit(self):
        """T03：证据被撤销后，既有物理限制不得继续作为可靠结论。"""
        harness = self.harness
        state = {"state_version": 5, "evidence": [
            {"id": "E9", "kind": "experiment", "scope": "20x VD", "supports": [],
             "contradicts": [], "epistemic_status": "Observed",
             "source_ref": "X9 oracle power run", "verification_tier": "T2",
             "depends_on": [], "validity": {"status": "valid", "reason": "已按预注册",
                                            "since_state_version": 4}}]}
        harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                      encoding="utf-8")
        path = harness.route / "declaration.json"
        declaration = harness.declaration("undersampling_information", "10x vd 20-coil")
        declaration["physical_limit"] = {"verified": True,
                                         "limit_type": "detection_power_limit",
                                         "scope": ">=20x", "source_refs": ["E9"]}
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "PHYSICAL_LIMIT_WITH_SCOPE")
        state["evidence"][0]["validity"]["status"] = "invalid"   # later revoked
        harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                      encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "INSUFFICIENT_EVIDENCE", str(verdict))
        self.assertIn("不可用", verdict["reason"])

    def test_incomplete_declaration_is_insufficient_evidence(self):
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps({"mechanism": "conditioning"}), encoding="utf-8")
        proc = run_guard("classify", "--state", self.harness.state_path,
                         "--declaration", path)
        self.assertEqual(proc.returncode, 3, proc.stdout)
        self.assertIn("INSUFFICIENT_EVIDENCE", proc.stderr)

    def test_reworded_mechanism_is_not_a_new_fingerprint(self):
        """换了说法不等于新机制：指纹由结构决定，与自由文本无关。"""
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("evidence", []).append(dict(VALID_E7))
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        first = self.harness.declaration("conditioning", "3d wave 20-coil slab")
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
        run_guard("classify", "--state", self.harness.state_path,
                  "--declaration", path, "--record")
        run_guard("classify", "--state", self.harness.state_path,
                  "--declaration", path, "--record")
        reworded = self.harness.declaration("conditioning", "3D Wave 20-Coil Slab")
        reworded["assumptions"] = ["高斯噪声", "固定 mask"]     # assumptions differ → new fp
        path.write_text(json.dumps(reworded, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", self.harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "NOVEL_DECISION_RELEVANT_DIAGNOSIS",
                         "different structural assumptions are a different fingerprint")
        same_struct = self.harness.declaration("conditioning", "3D WAVE 20-COIL SLAB")
        path.write_text(json.dumps(same_struct, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", self.harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "REPEATED_ATTRIBUTION",
                         "same structure under different prose is still a repeat")

    def test_a_declared_prediction_difference_keeps_novelty_honest(self):
        """新证据 + 相同预测 → 记录判别力不足的提示，不得自动宣称机制推进。"""
        self.harness.record_repeat("snr_limit", "10x vd 20-coil")
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("evidence", []).append(
            {"id": "E9", "kind": "experiment", "scope": "10x VD", "supports": [],
             "contradicts": [], "epistemic_status": "Observed",
             "source_ref": "X9（seed=1）", "verification_tier": "T2",
             "depends_on": [], "validity": {"status": "valid", "reason": "已按预注册",
                                            "since_state_version": 4}})
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        declaration = self.harness.declaration("snr_limit", "10x vd 20-coil")
        declaration["evidence_refs"] = ["E7", "E9"]     # same predictions as history
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(run_guard("classify", "--state", self.harness.state_path,
                                       "--declaration", path).stdout)
        self.assertEqual(verdict["tag_class"], "NOVEL_DECISION_RELEVANT_DIAGNOSIS")
        self.assertTrue(any("预测与历史相同" in n for n in verdict["notes"]), str(verdict))


class TestScientificContract(unittest.TestCase):
    """Scientific validity never depends on preregistration/receipt/EIG/budget/stage."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = Harness(self.tmp.name)

    def test_valid_state_without_any_process_artifact_passes(self):
        state = {"state_version": 9,
                 "evidence": [dict(VALID_E7)]}     # no experiments, prereg, receipt, EIG
        self.harness.state = state
        self.harness.write_state()
        declaration = self.harness.declaration("conditioning", "3d wave 20-coil slab")
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        proc = run_guard("classify", "--state", self.harness.state_path,
                         "--declaration", path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        verdict = json.loads(proc.stdout)
        self.assertEqual(verdict["tag_class"], "NOVEL_DECISION_RELEVANT_DIAGNOSIS")
        self.assertFalse(verdict["review_required"])
        # ... and the classification never writes canonical state.
        before = self.harness.state_path.read_bytes()
        run_guard("classify", "--state", self.harness.state_path,
                  "--declaration", path, "--record")
        self.assertEqual(self.harness.state_path.read_bytes(), before)


class TestEventStore(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = Harness(self.tmp.name)

    def test_guard_cli_check_validates_the_chain(self):
        self.harness.record_repeat("snr_limit", "10x vd 20-coil")
        proc = run_guard("check", "--route", self.harness.route)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("链完整", proc.stdout)

    def test_recovery_is_explicit_and_never_automatic(self):
        path = self.harness.route / "domain" / "tag-events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json\n", encoding="utf-8")
        proc = run_guard("recover", "--route", str(self.harness.route))
        self.assertEqual(proc.returncode, dg.EXIT_ENV, proc.stdout + proc.stderr)
        self.assertIn("--archive", proc.stderr)
        proc = run_guard("recover", "--route", str(self.harness.route), "--archive")
        self.assertEqual(proc.returncode, dg.EXIT_OK, proc.stdout + proc.stderr)
        archived = list((self.harness.route / "domain").glob("tag-events.jsonl.corrupt-*"))
        self.assertEqual(len(archived), 1, "the damaged log must be archived, not deleted")
        records, problems = dg.load_events(self.harness.route)
        self.assertEqual((records, problems), ([], []))
        event = dg.append_event(self.harness.route, {"fingerprint": "fp", "mechanism": "m",
                                                     "scope": "s", "assumptions": [],
                                                     "evidence_refs": ["E1"],
                                                     "tag_class": "NOVEL_DECISION_RELEVANT_DIAGNOSIS",
                                                     "review_required": False,
                                                     "source": "test"})
        self.assertEqual(event["seq"], 1)

    def test_multiprocess_appends_keep_the_chain_consistent(self):
        """T06：多进程并发追加——seq 唯一、哈希链完整、无交叉损坏。"""
        import multiprocessing as mp
        harness = Harness(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(harness.root, ignore_errors=True))
        with mp.get_context("fork").Pool(4) as pool:
            results = pool.map(_mp_append_worker, [(harness.route, w) for w in range(4)])
        seqs = sorted(s for batch in results for s in batch)
        self.assertEqual(seqs, list(range(1, 17)),
                         "16 concurrent appends must produce unique seqs 1..16")
        records, problems = dg.load_events(harness.route)
        self.assertEqual(problems, [])
        self.assertEqual(len(records), 16)
        self.assertEqual([r["seq"] for r in records], list(range(1, 17)))

    def test_multiprocess_idempotent_appends_collapse_to_one_event(self):
        import multiprocessing as mp
        harness = Harness(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(harness.root, ignore_errors=True))
        with mp.get_context("fork").Pool(6) as pool:
            statuses = pool.map(_mp_idempotent_worker, [harness.route] * 6)
        self.assertEqual(statuses.count("APPENDED"), 1, statuses)
        self.assertEqual(statuses.count("DUPLICATE"), 5, statuses)
        records, problems = dg.load_events(harness.route)
        self.assertEqual(problems, [])
        self.assertEqual(len(records), 1)


def _mp_append_worker(args):
    """Module-level so multiprocessing can pickle it (T06)."""
    route, worker_id = args
    appended = []
    for i in range(4):
        record = dg.append_event(route, {
            "fingerprint": f"fp-{worker_id}-{i}", "mechanism": "noise_level",
            "scope": "s", "assumptions": [], "evidence_refs": ["E1"],
            "tag_class": "NOVEL_DECISION_RELEVANT_DIAGNOSIS",
            "review_required": False, "source": f"w{worker_id}"})
        appended.append(record["seq"])
    return appended


_MP_KEY = {"route": "A", "state_version": 7, "action": "X13",
           "fingerprint": "fp-fixed", "tag_class": "REPEATED_ATTRIBUTION",
           "event_kind": "guard_check"}


def _mp_idempotent_worker(route):
    record, status = dg.append_event_once(
        route, {"fingerprint": "fp-fixed", "mechanism": "snr_limit",
                "scope": "s", "assumptions": [], "evidence_refs": ["E1"],
                "tag_class": "REPEATED_ATTRIBUTION", "review_required": False,
                "source": "worker", "event_kind": "guard_check"},
        idempotency_key=_MP_KEY)
    return status


class TestSelftest(unittest.TestCase):

    def test_module_selftest_passes(self):
        proc = run_guard("--selftest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[ok] domain_guard selftest", proc.stdout)


if __name__ == "__main__":
    unittest.main()
