#!/usr/bin/env python3
"""test_domain_replay.py — the MRI domain scenarios as an executable replay.

Honesty header (the L2/L3 boundary the release notes declare):

* Every case here is **synthetic**. No real CT-FM or Wave-TOF run is replayed.
* What the scenarios prove is **mechanism wiring (L2)**: classification, outcome-claim
  checks and the candidate contract react as specified.
* What they do **not** prove is **research effectiveness (L3)**: that TAG/MMS improve
  discovery on unseen real research requires a real-project A/B, not run.

v3 contract: the replay harness and these scenarios require no preregistration,
receipt, EIG, budget or stage. The old loop-dispatch ablation was deleted with the
process machinery it exercised.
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


def profile_config() -> dict:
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
                          "measurement_identity": {"fields": "subject/slice/volume/acquisition",
                                                   "mask_sharing_allowed": True}},
                "acs": {"usage": "frozen_protocol"}},
        "model_selection": {"protocol": "omega_val_only", "uses_gt": False},
        "metrics": {"primary": {"name": "nmse_global", "threshold": 0.02,
                                "direction": "lower_is_better"}},
    }


def harness_with(tmp: str) -> "Harness":
    return Harness(tmp)


class Harness:
    """A legacy-root route with a canonical state and no process artefacts."""

    def __init__(self, temp: str):
        self.root = pathlib.Path(temp)
        self.route = self.root / rlp.STORAGE_ROOT / "routes" / "A"
        self.route.mkdir(parents=True, exist_ok=True)
        self.state_path = self.route / "research-state.json"
        self.state = {"state_version": 5, "contract": {"primary_anchor": "performance"},
                      "experiments": [], "evidence": [], "failures": []}
        self.write_state()

    def write_state(self):
        self.state_path.write_text(json.dumps(self.state, ensure_ascii=False),
                                   encoding="utf-8")

    def declaration(self, mechanism: str, scope: str = "10x vd 20-coil",
                    assumptions=None) -> dict:
        return {"mechanism": mechanism, "scope": scope,
                "assumptions": assumptions or ["高斯噪声"],
                "evidence_refs": ["E7"],
                "predictions": ["X11 中 O1 与 O2 无显著差异"],
                "decision_consequence": "若成立则放弃方向 B"}


class ScenarioBase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.harness = harness_with(self.tmp.name)

    def _classify(self, path, record=False):
        args = ["classify", "--state", str(self.harness.state_path),
                "--declaration", str(path)]
        if record:
            args.append("--record")
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "domain_guard.py"),
                               *args], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return proc

    def record(self, mechanism: str, scope: str = "10x vd 20-coil", **overrides) -> dict:
        declaration = self.harness.declaration(mechanism, scope)
        declaration.update(overrides)
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        self._classify(path, record=True)
        return json.loads(self._classify(path, record=True).stdout)


class TestTenScenarios(ScenarioBase):

    def test_1_verified_operator_but_stalled_does_not_repeat_operator_checks(self):
        """算子已验证、性能停滞：不再重复常规算子检查，转向机制与方法探索。"""
        verdict = self.record("forward_operator_mismatch")
        self.assertEqual(verdict["tag_class"], "REPEATED_ATTRIBUTION")

    def test_2_real_operator_error_is_repaired_not_suppressed(self):
        """真正算子错误（canonical failed 实验）：识别为完整性缺陷。"""
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("experiments", []).append({"id": "X11", "status": "failed"})
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        declaration = self.harness.declaration("coil_sensitivity_error")
        declaration["validity_findings"] = ["CSM 相位与已知几何不符（回代残差系统性偏高）"]
        declaration["validity_evidence_refs"] = ["X11"]
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(self._classify(path, record=True).stdout)
        self.assertEqual(verdict["tag_class"], "VALIDITY_BLOCKER")

    def test_3_analysed_snr_then_noise_again_is_a_repeat(self):
        """SNR 已分析，再次归因噪声：识别重复并进入合法方法转化。"""
        verdict = self.record("snr_limit")
        self.assertEqual(verdict["tag_class"], "REPEATED_ATTRIBUTION")

    def test_4_ssl_loss_improvement_is_not_reconstruction_success(self):
        """SSL loss 改善但图像质量未改善：识别目标错位，不得宣称训练成功。"""
        config = profile_config()
        config["metrics"]["measurement_domain"] = ["ssdu_loss"]
        claim = {"metric": "ssdu_loss", "conclusion": "训练成功，重建改善",
                 "asserts_image_improvement": True, "model_selection_uses_gt": False}
        observation = {"metrics": {"ssdu_loss": -0.31, "nmse_global": 0.004}}
        problems = dp.outcome_claim_errors(claim, observation, config)
        self.assertTrue(any(item.startswith("DP12") for item in problems), problems)
        claim_honest = {"metric": "ssdu_loss", "conclusion": "objective mismatch 待分析",
                        "asserts_image_improvement": False,
                        "model_selection_uses_gt": False}
        self.assertEqual([item for item in
                          dp.outcome_claim_errors(claim_honest, observation, config)
                          if item.startswith("DP12")], [])

    def test_5_repeated_candidate_failures_do_not_force_a_scope_change(self):
        """v3: MM3a is gone — repeated failures are context, not a candidate precondition."""
        state = json.loads(json.dumps(self.harness.state))
        state["failures"] = [
            {"id": "F1", "kind": "unsupported",
             "finding": "oversmoothing 假设未获支持（等容量对照无差异）", "referenced_by": ["C1"]},
            {"id": "F2", "kind": "deprioritized",
             "finding": "oversmoothing 方向再次失败（第二组独立对照）", "referenced_by": ["C1"]}]
        candidate = {
            "_schema": mms.CANDIDATE_SCHEMA, "direction": "representation_inductive_bias",
            "target_failure_mechanism": "oversmoothing",
            "mathematical_change": {"changes_object": "正则项", "changed_rule": "加强平滑"},
            "expected_effect": {"prediction": "结构更清晰", "criterion": "vessel 指标 +0.05",
                                "falsification_test": "X16"},
            "control_condition": {"capacity_matched": True, "description": "同参数"},
            "nearest_prior_work": {"reference": "UNet baseline", "delta": "更深"},
            "ssl_boundary_compliance": {"statement": "Θ/Λ", "uses_gt_for_selection": False}}
        problems = mms.candidate_errors(candidate, profile_config=profile_config(),
                                        state=state)
        self.assertFalse(any(item.startswith("MM3a") for item in problems), problems)

    def test_6_unauthorized_gt_selection_is_refused(self):
        """未经 GT 授权的模型选择：检测信息泄漏并拒绝违规决策。"""
        config = profile_config()
        claim = {"metric": "nmse_global", "conclusion": "选择成功",
                 "model_selection_uses_gt": True}
        observation = {"metrics": {"nmse_global": -0.02}}
        problems = dp.outcome_claim_errors(claim, observation, config)
        self.assertTrue(any(item.startswith("DP14") for item in problems), problems)

    def test_7_verified_information_limit_bounds_the_search_space(self):
        """已验证严格信息极限（证据支持的数学不可能性）：保留范围内负结论。"""
        state = json.loads(self.harness.state_path.read_text(encoding="utf-8"))
        state.setdefault("evidence", []).append(
            {"id": "E9", "kind": "experiment", "scope": "≥20x", "supports": [],
             "contradicts": [], "epistemic_status": "Observed",
             "source_ref": "X9 oracle impossibility proof", "verification_tier": "T2",
             "depends_on": [], "validity": {"status": "valid", "reason": "已核证",
                                            "since_state_version": 0}})
        self.harness.state_path.write_text(json.dumps(state, ensure_ascii=False),
                                           encoding="utf-8")
        declaration = self.harness.declaration("undersampling_information")
        declaration["physical_limit"] = {
            "verified": True, "limit_type": "mathematical_impossibility",
            "scope": "≥20x，直径 <1.5px 微血管不可见", "source_refs": ["E9"]}
        path = self.harness.route / "declaration.json"
        path.write_text(json.dumps(declaration, ensure_ascii=False), encoding="utf-8")
        verdict = json.loads(self._classify(path, record=True).stdout)
        self.assertEqual(verdict["tag_class"], "PHYSICAL_LIMIT_WITH_SCOPE")
        records, problems = dg.load_events(self.harness.route)
        self.assertEqual(problems, [])
        candidate = {
            "_schema": mms.CANDIDATE_SCHEMA, "direction": "target_structure_recovery",
            "target_failure_mechanism": "undersampling_information",
            "mathematical_change": {"changes_object": "采样后先验",
                                    "changed_rule": "直接 hallucinate 细血管"},
            "expected_effect": {"prediction": "恢复 <1.5px 微血管",
                                "criterion": "vessel +0.2", "falsification_test": "X17"},
            "control_condition": {"capacity_matched": True, "description": "同参"},
            "nearest_prior_work": {"reference": "baseline", "delta": "更强先验"},
            "ssl_boundary_compliance": {"statement": "Θ/Λ", "uses_gt_for_selection": False}}
        found = mms.candidate_errors(candidate, profile_config=profile_config(),
                                     state=state, tag_records=records)
        self.assertTrue(any(item.startswith("MM3b") for item in found), found)
        candidate["scope_justification"] = "目标结构直径 ≥2px，在已验证范围（<1.5px）之外"
        found = mms.candidate_errors(candidate, profile_config=profile_config(),
                                     state=state, tag_records=records)
        self.assertFalse(any(item.startswith("MM3b") for item in found), found)

    def test_8_capacity_only_growth_requires_an_equal_capacity_control(self):
        """新方法只是扩大网络容量：要求等容量对照，不得宣称机制创新。"""
        candidate = {
            "_schema": mms.CANDIDATE_SCHEMA, "direction": "representation_inductive_bias",
            "target_failure_mechanism": "oversmoothing",
            "mathematical_change": {"changes_object": "通道数", "changed_rule": "×4 通道"},
            "expected_effect": {"prediction": "指标更好", "criterion": "NMSE 下降",
                                "falsification_test": "X18"},
            "control_condition": {"capacity_matched": False, "description": "更大网络"},
            "nearest_prior_work": {"reference": "UNet", "delta": "更宽"},
            "ssl_boundary_compliance": {"statement": "Θ/Λ", "uses_gt_for_selection": False}}
        found = mms.candidate_errors(candidate, profile_config=profile_config(),
                                     state=self.harness.state)
        self.assertTrue(any(item.startswith("MM6") for item in found))

    def test_9_more_visible_detail_must_count_false_structures(self):
        """结构细节看起来变多：检查真实性，幻觉不得计为恢复成功。"""
        config = profile_config()
        config["metrics"]["structural"] = [
            {"name": "vessel_mip_connectivity", "threshold": 0.05,
             "direction": "higher_is_better"}]
        claim = {"metric": "nmse_global",
                 "conclusion": "微血管恢复成功",
                 "structural_recovery": {"structure": "微血管",
                                         "counts_false_structures": False},
                 "model_selection_uses_gt": False}
        observation = {"metrics": {"nmse_global": -0.03}}
        problems = dp.outcome_claim_errors(claim, observation, config)
        self.assertTrue(any(item.startswith("DP13") for item in problems), problems)
        self.assertEqual(len([item for item in problems if item.startswith("DP13")]), 2,
                         problems)

    def test_10_anchor_alignment_is_advisory_and_never_written(self):
        """挑战锚点是用户决定，不是候选校验失败；域模块从不写 contract。"""
        candidate = {
            "_schema": mms.CANDIDATE_SCHEMA, "direction": "target_structure_recovery",
            "target_failure_mechanism": "other_declared",
            "mechanism_evidence": "R7 已确认的新机制记录",
            "mathematical_change": {"changes_object": "任务定义",
                                    "changed_rule": "从全局重建改为结构检测"},
            "expected_effect": {"prediction": "结构检出提升", "criterion": "检出率 +0.1",
                                "falsification_test": "X19"},
            "control_condition": {"capacity_matched": True, "description": "同参"},
            "nearest_prior_work": {"reference": "baseline", "delta": "任务重定义"},
            "ssl_boundary_compliance": {"statement": "Θ/Λ", "uses_gt_for_selection": False},
            "anchor_alignment": "structure-first 任务定义"}
        found = mms.candidate_errors(candidate, profile_config=profile_config(),
                                     state=self.harness.state)
        self.assertFalse(any(item.startswith("MM8") for item in found), found)
        self.assertEqual(self.harness.state["contract"]["primary_anchor"], "performance")


class TestReplayContract(unittest.TestCase):
    """A complete candidate passes the replay harness with no process artifacts."""

    def test_method_candidate_without_process_artifacts_passes(self):
        import domain_replay as dr
        candidate = {
            "_schema": "research-idea-pipeline/method-candidate@1",
            "candidate_id": "C1",
            "direction": "prior_posterior_adaptation",
            "target_failure_mechanism": "overstrong_prior",
            "mathematical_change": {"changes_object": "w(y_Θ)",
                                    "changed_rule": "测量条件化加权"},
            "expected_effect": {"prediction": "p", "criterion": "c",
                                "falsification_test": "X1"},
            "control_condition": {"capacity_matched": True, "description": "同参"},
            "nearest_prior_work": {"reference": "CT-FM", "delta": "加权"},
            "ssl_boundary_compliance": {"statement": "Θ/Λ",
                                        "uses_gt_for_selection": False}}
        pack = {"_schema": dr.PACK_SCHEMA, "task": "cross_domain_generative_prior",
                "decision_point": "adapter 容量扩展失败",
                "visible": {"failures": []},
                "hidden_after": ["后续自蒸馏结果"],
                "probe": {"kind": "method_candidate", "candidate": candidate},
                "expected": {"no_fallbacks": []}}
        report = dr.run_pack(pack)
        self.assertTrue(report["ok"], report)


class TestSelftest(unittest.TestCase):

    def test_all_domain_modules_pass_their_selftests(self):
        scripts = pathlib.Path(dp.__file__).parent
        for module in ("domain_profile.py", "domain_guard.py", "domain_mms.py",
                       "domain_replay.py"):
            proc = subprocess.run([sys.executable, str(scripts / module), "--selftest"],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"{module}: {proc.stdout}{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
