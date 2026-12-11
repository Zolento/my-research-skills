#!/usr/bin/env python3
"""test_domain_mms.py — the Mechanism-to-Method Search contract.

MMS is advisory by design: the menu changes what the agent *sees*; it does not reorder
the scheduler or write state. The candidate contract (MM1–MM8) is the mechanical part:
a vague candidate is refused, while scope-relationship notes (MM3b-review) are advisory
and never fail a candidate. No preregistration, receipt, EIG, budget or stage is
required by any check here.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import domain_guard as dg
import domain_mms as mms
import domain_profile as dp
import rlp_paths as rlp

ROOT = pathlib.Path(__file__).resolve().parent.parent


def run_mms(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "domain_mms.py"),
                           *map(str, args)], capture_output=True, text=True, cwd=str(ROOT))


def profile_config() -> dict:
    return {
        "_schema": dp.PROFILE_SCHEMA, "profile": "mri-reconstruction",
        "acquisition": {"forward_operators": ["fourier"], "coils": 2,
                        "undersampling": {"pattern": "vd"}, "noise": {"model": "gaussian"}},
        "gt": {"available": False, "usage": "none"},
        "ssl": {"type": "ssdu", "split": {"input": "theta", "loss": "lambda",
                                          "held_out_validation": "omega_val",
                                          "measurement_identity": {"fields": "subject/slice/volume/acquisition", "mask_sharing_allowed": True}},
                "acs": {"usage": "frozen"}},
        "model_selection": {"protocol": "omega_val", "uses_gt": False},
        "metrics": {"primary": {"name": "nmse", "threshold": 0.02,
                                "direction": "lower_is_better"}},
    }


def good_candidate() -> dict:
    return {
        "_schema": mms.CANDIDATE_SCHEMA,
        "direction": "prior_posterior_adaptation",
        "target_failure_mechanism": "overstrong_prior",
        "mathematical_change": {
            "changes_object": "先验加权 w(y_Θ)",
            "changed_rule": "FBS 近端步中的固定先验替换为测量条件化加权"},
        "expected_effect": {
            "prediction": "弱对比度结构恢复提升且全局 NMSE 不劣化",
            "criterion": "vessel_mip_connectivity ≥ +0.05 且 ΔNMSE ≤ 0.02",
            "falsification_test": "X15 等容量对照上无差异则否定该机制"},
        "control_condition": {"capacity_matched": True,
                              "description": "同参数量 adapter 与同训练预算"},
        "nearest_prior_work": {"reference": "CT-FM prior baseline",
                               "delta": "引入测量条件化先验加权，而非仅域微调"},
        "ssl_boundary_compliance": {"statement": "只用 Θ 输入与 Λ 损失；Ω_val 只做选择",
                                    "uses_gt_for_selection": False},
    }


class Harness:
    """A legacy-root route with a canonical state and no process artefacts."""

    def __init__(self, temp: str):
        self.root = pathlib.Path(temp)
        self.route = self.root / rlp.STORAGE_ROOT / "routes" / "A"
        self.route.mkdir(parents=True, exist_ok=True)
        self.state_path = self.route / "research-state.json"
        self.state = {"state_version": 2,
                      "contract": {"primary_anchor": "structure recovery"},
                      "experiments": [{"id": "X1", "status": "running"}]}
        self.write_state()

    def write_state(self):
        self.state_path.write_text(json.dumps(self.state, ensure_ascii=False),
                                   encoding="utf-8")

    def declare_profile(self, config: dict = None):
        path = self.route / "domain" / "mri-reconstruction.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config or profile_config(), ensure_ascii=False),
                        encoding="utf-8")


class TestCandidateContract(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = Harness(self.tmp.name)
        self.state = self.harness.state
        self.profile = profile_config()

    def errors(self, candidate, **kw):
        return mms.candidate_errors(candidate, profile_config=self.profile,
                                    state=self.state, **kw)

    def test_a_concrete_candidate_passes(self):
        self.assertEqual(self.errors(good_candidate()), [])

    def test_vague_directions_are_rejected(self):
        for direction in ("融合注意力", "增加频域特征", "提高网络表达能力", ""):
            candidate = good_candidate()
            candidate["direction"] = direction
            found = self.errors(candidate)
            self.assertTrue(any(item.startswith("MM2") for item in found), direction)

    def test_capacity_only_improvement_is_refused(self):
        candidate = good_candidate()
        candidate["control_condition"] = {"capacity_matched": False,
                                          "description": "加大网络"}
        found = self.errors(candidate)
        self.assertTrue(any(item.startswith("MM6") for item in found))

    def test_missing_falsification_is_refused(self):
        candidate = good_candidate()
        candidate["expected_effect"].pop("falsification_test")
        self.assertTrue(any(item.startswith("MM5") for item in self.errors(candidate)))

    def test_prior_work_without_delta_is_refused(self):
        candidate = good_candidate()
        candidate["nearest_prior_work"]["delta"] = ""
        self.assertTrue(any(item.startswith("MM7") for item in self.errors(candidate)))

    def test_gt_free_boundary_is_enforced(self):
        candidate = good_candidate()
        candidate["ssl_boundary_compliance"]["uses_gt_for_selection"] = True
        self.assertTrue(any(item.startswith("MM8") for item in self.errors(candidate)))
        candidate = good_candidate()
        candidate.pop("ssl_boundary_compliance")
        self.assertTrue(any(item.startswith("MM8") for item in self.errors(candidate)))
        # A GT-available project does not demand the SSL-boundary statement.
        gt_profile = profile_config()
        gt_profile["gt"] = {"available": True, "usage": "development"}
        candidate = good_candidate()
        candidate.pop("ssl_boundary_compliance")
        found = mms.candidate_errors(candidate, profile_config=gt_profile, state=self.state)
        self.assertFalse(any(item.startswith("MM8") and "ssl_boundary" in item
                             for item in found))

    def test_unknown_gt_boundary_fails_closed(self):
        """No profile config: GT status is unknown, so the boundary is required."""
        candidate = good_candidate()
        candidate.pop("ssl_boundary_compliance")
        found = mms.candidate_errors(candidate, state=self.state)
        self.assertTrue(any(item.startswith("MM8") for item in found), found)

    def test_other_declared_mechanism_needs_confirmation_evidence(self):
        candidate = good_candidate()
        candidate["target_failure_mechanism"] = "other_declared"
        found = self.errors(candidate)
        self.assertTrue(any(item.startswith("MM3") for item in found))
        candidate["mechanism_evidence"] = "R7 已确认的新机制记录见 F3"
        self.assertEqual(self.errors(candidate), [])

    def test_anchor_alignment_is_not_a_process_gate(self):
        """MM8 anchor alignment is gone: an unrelated anchor is prose, not an error."""
        candidate = good_candidate()
        candidate["anchor_alignment"] = "完全不同的一条路线"
        self.assertEqual(self.errors(candidate), [])
        self.assertEqual(self.state["contract"]["primary_anchor"], "structure recovery")

    def test_mm3a_scope_change_requirement_is_gone(self):
        """Repeated failures no longer force a scope_change_justification field."""
        state = json.loads(json.dumps(self.state))
        state["failures"] = [
            {"id": "F1", "kind": "unsupported", "finding": "oversmoothing 未获支持"},
            {"id": "F2", "kind": "deprioritized", "finding": "oversmoothing 再次失败"}]
        candidate = good_candidate()
        candidate["target_failure_mechanism"] = "oversmoothing"
        found = mms.candidate_errors(candidate, profile_config=self.profile,
                                     state=state)
        self.assertFalse(any(item.startswith("MM3a") for item in found), found)

    def test_no_prereg_receipt_eig_budget_or_stage_is_needed(self):
        candidate = good_candidate()
        state = {"state_version": 11, "experiments": [{"id": "X1", "status": "running"}]}
        found = mms.candidate_errors(candidate, profile_config=self.profile, state=state)
        self.assertEqual(found, [])


class TestMenu(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = Harness(self.tmp.name)

    def test_failure_memory_links_directions(self):
        state = json.loads(json.dumps(self.harness.state))
        state["failures"] = [{"id": "F1", "kind": "unsupported",
                              "finding": "conditioning 不佳的假设未被支持，弱结构被压制",
                              "referenced_by": ["C1"]}]
        menu = mms.recommend_directions(state, self.harness.route)
        top = menu["menu"][0]
        self.assertIn("conditioning", top["linked_failure_mechanisms"])
        self.assertEqual(menu["menu"][0]["direction"], "optimization_dynamics")

    def test_crowding_counts_existing_candidates(self):
        (self.harness.route / "methods").mkdir(parents=True, exist_ok=True)
        candidate = good_candidate()
        candidate["direction"] = "target_structure_recovery"
        (self.harness.route / "methods" / "candidate-c1.json").write_text(
            json.dumps(candidate, ensure_ascii=False), encoding="utf-8")
        menu = mms.recommend_directions(self.harness.state, self.harness.route)
        crowded = {item["direction"]: item["existing_candidates"] for item in menu["menu"]}
        self.assertEqual(crowded["target_structure_recovery"], 1)

    def test_no_aggregate_score_exists(self):
        menu = mms.recommend_directions(self.harness.state, self.harness.route)
        blob = json.dumps(menu)
        for forbidden in ("score", "weighted", "overall"):
            self.assertNotIn(forbidden, blob)

    def test_cli_menu_runs_against_a_real_state(self):
        proc = run_mms("menu", "--state", self.harness.state_path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(len(payload["menu"]), 6)


class TestAdvisoryMM3b(unittest.TestCase):
    """MM3b-review must be advisory in the CLI, not a failure."""

    MECHANISM = "undersampling_information"
    LIMIT = {"mechanism": MECHANISM, "tag_class": "PHYSICAL_LIMIT_WITH_SCOPE",
             "physical_limit": {"scope": ">=20x microvessel"},
             "scope": ">=20x microvessel"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = Harness(self.tmp.name)
        self.harness.declare_profile()
        dg.append_event(self.harness.route, dict(self.LIMIT))

    def candidate(self, scope: str) -> pathlib.Path:
        candidate = good_candidate()
        candidate["target_failure_mechanism"] = self.MECHANISM
        candidate["scope"] = scope
        path = self.harness.route / "candidate.json"
        path.write_text(json.dumps(candidate, ensure_ascii=False), encoding="utf-8")
        return path

    def test_disjoint_scope_is_an_advisory_note_not_a_failure(self):
        proc = run_mms("validate", "--candidate", str(self.candidate(
            "6x cortex large vessels")), "--state", str(self.harness.state_path))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[note]", proc.stderr)
        self.assertIn("MM3b-review", proc.stderr)
        self.assertIn("[ok]", proc.stdout)

    def test_overlapping_scope_is_still_a_hard_violation(self):
        proc = run_mms("validate", "--candidate", str(self.candidate(
            ">=20x microvessel")), "--state", str(self.harness.state_path))
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn("MM3b:", proc.stderr)


class TestSelftest(unittest.TestCase):

    def test_module_selftest_passes(self):
        proc = run_mms("--selftest")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[ok] domain_mms selftest", proc.stdout)


if __name__ == "__main__":
    unittest.main()
