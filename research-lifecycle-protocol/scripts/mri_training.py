#!/usr/bin/env python3
"""Install the MRI training policy in AGENTS.md and validate managed launches.

两种合法的选模协议（MRI Research Contract v1.0 §2）：

    full_val_gt      有完整 val GT，按 PSNR（越大越好）或 complex_NMSE（越小越好）选 best_val
    gt_free_frozen   真正 GT-free，事前冻结无 GT 的选择指标、方向、来源、范围、停止准则

本模块做两件事：把受管段同步进项目根 `AGENTS.md`，以及用 `validate_report()` 校验一份
`mri_training` 报告与领域 profile 的选模 / CSM 协议是否一致。它**不**判断科学结论，也不启动
训练、不签发 receipt。`validate_report()` 是保留下来的科学校验入口，v3 的 run/report 工具
必须直接调用它（旧的 `execution_binding()` 已随执行门禁一起删除）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import domain_profile

POLICY = (Path(__file__).resolve().parents[1]
          / domain_profile.profile_doc("mri-reconstruction")).with_name("training-policy.md")
BEGIN = "<!-- BEGIN RLP MRI TRAINING -->"
END = "<!-- END RLP MRI TRAINING -->"

#: 训练前报告必须覆盖的字段（Contract v1.0 §10）。
#: v3.0：`budget` 改为 `compute`（实际算力条件：卡数/时长/迭代数），不是额度，也不参与许可。
REPORT_FIELDS = ("compute", "learning_rate", "optimizer", "input", "output",
                 "mask", "normalization", "checkpoint")
#: v3.0：`report_ref` 与 GT-free 的 `selection_source_ref` 都是**可选**引用。
#: 条件直接写在配置里同样有效；不再要求独立报告文件或独立预注册文件。
LEGACY_REPORT_FIELDS = ("budget",)   # 历史报告仍可读：写了 budget 就当 compute 用
#: 有 GT 时的合法主指标。`NMSE` 不再默认等同 `complex_NMSE`（Contract §6.1）。
GT_METRICS = ("PSNR", "complex_NMSE")


def _is_gt_metric(name: Any) -> bool:
    """指标名是否**需要全采样参考**。

    只看名字是不够的，但名字是最便宜的第一道闸：`psnr`、`NMSE`、`magnitude_NMSE`、
    `SSIM` 都需要 GT。真正的信息泄漏仍由输入/损失/代码流检查负责（DP5/DP6）。
    """
    if not isinstance(name, str):
        return False
    text = name.strip().casefold().replace("_", "").replace("-", "").replace(" ", "")
    # 明确指出「不依赖全采样参考」的限定词：测量域残差、留出集残差、一致性损失等。
    # 这些即使名字里带 nmse/residual，也不能按名字判成 GT 指标。
    qualifiers = ("holdout", "residual", "measurement", "lambda", "consistency",
                  "loss", "self", "proxy")
    if any(token in text for token in qualifiers):
        return False
    # 规范图像域指标（大小写、下划线、连字符不敏感）
    canonical = ("psnr", "ssim", "complexnmse", "magnitudenmse", "nmse",
                 "mse", "rmse", "mae", "snr")
    return text in canonical
#: GT-free 选模必须事前冻结的字段（Contract §2.3）。
GT_FREE_FIELDS = ("selection_metric", "metric_direction", "metric_source",
                  "selection_scope", "stop_rule")
#: 可选引用：写了就必须存在；不写就用配置本身承载条件。
GT_FREE_OPTIONAL_REFS = ("selection_source_ref",)
DIRECTIONS = ("maximize", "minimize")
#: MRI-10：灵敏度来源。默认 dataset_stored；joint_estimation 是唯一方法类别例外。
CSM_MODES = ("dataset_stored", "joint_estimation", "not_applicable")
#: 评价参考若沿用项目冻结口径，不需要额外的授权文件。
FROZEN_EVAL_REFERENCES = ("stored", "frozen_protocol")


def project_section(text: str) -> str:
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) >= text.index(END):
        raise ValueError("MRI_TRAINING_AGENTS: 管理章节标记缺失或重复")
    return text[text.index(BEGIN):text.index(END) + len(END)]


def sync_agents(project: Path) -> bool:
    agents = project / "AGENTS.md"
    original = agents.read_bytes() if agents.exists() else b""
    text = original.decode("utf-8")
    newline = "\r\n" if b"\r\n" in original else "\n"
    section = project_section(POLICY.read_text(encoding="utf-8")).replace("\n", newline)
    if BEGIN in text or END in text:
        updated = text.replace(project_section(text), section, 1)
    else:
        separator = "" if not text or text.endswith(newline * 2) else (
            newline if text.endswith(newline) else newline * 2
        )
        updated = text + separator + section + newline
    if text == updated:
        return False
    agents.write_bytes(updated.encode("utf-8"))
    return True


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _resolve_source(project: Path, reference: str) -> Optional[Path]:
    """`selection_source_ref` 必须指向真实存在的文件（预注册 / 冻结协议）。"""
    candidate = Path(reference)
    path = candidate if candidate.is_absolute() else project / candidate
    return path if path.is_file() else None



def validate_csm(report: Dict[str, Any], project: Path, profile: Any = None) -> Dict[str, Any]:
    """MRI-10：校验灵敏度来源。

    默认强制使用数据集存储的 CSM。`joint_estimation` 是唯一方法类别例外，它必须能指回一份
    启动前冻结的方法协议，并写明评价时的线圈合并口径 —— 例外**不**延长到跨方法比较的参考，
    否则每个方法的参考随方法漂移，表内数字不再可比。
    """
    csm = report.get("csm")
    if not isinstance(csm, dict):
        raise ValueError(
            "MRI_TRAINING_CSM: csm 必须是对象，含 mode 字段"
            "（dataset_stored / joint_estimation / not_applicable）")
    mode = csm.get("mode")
    if mode not in CSM_MODES:
        raise ValueError(
            "MRI_TRAINING_CSM: csm.mode 必须为 dataset_stored、joint_estimation 或 "
            "not_applicable")
    summary: Dict[str, Any] = {"mode": mode}

    if mode == "not_applicable":
        # 单线圈例外必须核对线圈数：`not_applicable` 不能用作多线圈项目的逃生门。
        coils = coil_count(profile, csm)
        if coils is None:
            raise ValueError(
                "MRI_TRAINING_CSM: not_applicable 需要可核对的线圈数："
                "在领域 profile 声明 acquisition.coils，或在本配置写 csm.coil_count")
        if coils != 1:
            raise ValueError(
                f"MRI_TRAINING_CSM: not_applicable 只适用于单线圈；"
                f"本项目线圈数为 {coils}，必须使用 dataset_stored 或 joint_estimation")
        summary.update({"declared": "not_applicable", "coil_count": coils})
    elif mode == "dataset_stored":
        for field in ("source", "sample_identity"):
            if not _text(csm.get(field)):
                raise ValueError(
                    f"MRI_TRAINING_CSM: dataset_stored 必须声明 csm.{field}"
                    "（真实存储来源与样本配对键）")
        summary.update({"source": csm["source"], "sample_identity": csm["sample_identity"]})
    else:  # joint_estimation
        protocol = csm.get("protocol_ref")
        if not _text(protocol):
            raise ValueError(
                "MRI_TRAINING_CSM: joint_estimation 必须给出 csm.protocol_ref"
                "（实验启动前冻结的方法协议）")
        if _resolve_source(project, protocol) is None:
            raise ValueError(
                "MRI_TRAINING_CSM: csm.protocol_ref 必须指向已存在的冻结方法协议")
        evaluation = csm.get("eval_reference")
        if not _text(evaluation):
            raise ValueError(
                "MRI_TRAINING_CSM: joint_estimation 必须声明 csm.eval_reference"
                "（评价时的线圈合并口径；例外不覆盖评估参考）")
        if evaluation.strip() not in FROZEN_EVAL_REFERENCES:
            reference = csm.get("eval_reference_ref")
            if not _text(reference) or _resolve_source(project, reference) is None:
                raise ValueError(
                    "MRI_TRAINING_CSM: csm.eval_reference 不是项目冻结口径时，"
                    "必须给出指向冻结协议的 csm.eval_reference_ref")
            summary["eval_reference_ref"] = reference
        summary.update({"protocol_ref": protocol, "eval_reference": evaluation})

    if profile is not None and getattr(profile, "active", False):
        declared = csm_declared_in_profile(profile.config)
        if declared is not None and declared != mode:
            raise ValueError(
                "MRI_TRAINING_CSM: 领域 profile 的 acquisition.coil_sensitivity.mode "
                f"是 {declared}，与训练配置的 {mode} 相反")
    return summary


def coil_count(profile: Any, csm: Dict[str, Any]) -> Optional[int]:
    """线圈数来源：领域 profile 的 acquisition.coils，其次训练配置的 csm.coil_count。

    两处都没有时返回 None —— 调用方必须把「无法确认线圈数」当作拒绝条件，
    不得默认成单线圈。
    """
    candidates = []
    if profile is not None and getattr(profile, "active", False):
        acquisition = (profile.config or {}).get("acquisition")
        if isinstance(acquisition, dict):
            candidates.append(acquisition.get("coils"))
    candidates.append(csm.get("coil_count"))
    for value in candidates:
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            return value
    return None


def csm_declared_in_profile(config: Any) -> Optional[str]:
    """领域 profile 若声明了 `acquisition.coil_sensitivity.mode`，返回它。"""
    if not isinstance(config, dict):
        return None
    acquisition = config.get("acquisition")
    if not isinstance(acquisition, dict):
        return None
    csm = acquisition.get("coil_sensitivity")
    if not isinstance(csm, dict):
        return None
    mode = csm.get("mode")
    return mode if isinstance(mode, str) else None


def report_lint_status(text: str) -> Dict[str, Any]:
    """把报告交给已有的结构 lint 检查一次，结果进入绑定摘要。

    这是**调用既有 lint**，不新增科研门禁：它只报告结构与字段完整性（`REP-01`—`REP-07`），
    不判断科学结论。`status` 随报告内容变化，因此报告被改写会让 receipt 的绑定摘要变化。
    """
    try:
        import report_lint
    except ImportError:  # 安装副本缺该模块时如实降级，不假装检查过
        return {"status": "UNAVAILABLE", "blocks": 0, "warns": 0, "rules": []}
    result = report_lint.lint(text, "training-report")
    return {"status": result["status"], "blocks": result["blocks"],
            "warns": result["warns"],
            "rules": sorted({f["rule"] for f in result["findings"]})}


def validate_report_ref(report: Dict[str, Any], project: Path,
                        selection: str, csm_mode: str) -> Dict[str, Any]:
    """训练前报告**可选**：给了就必须真实存在且与配置一致。

    v3.0：不再强制独立编号报告，也不要求哈希绑定才能跑实验。若项目确实写了一份
    报告文件（`report_ref`），才检查它存在、可读，并提到本次 `selection` 与
    `csm.mode`——避免「写了报告却描述另一套配置」。没有 `report_ref` 时返回
    `{"path": None, "declared_in_config": True}`，即条件由配置本身承载。
    """
    raw_ref = report.get("report_ref")
    if raw_ref is not None and not isinstance(raw_ref, str):
        raise ValueError(
            "MRI_TRAINING_REPORT_REF: report_ref 必须是路径字符串或省略"
            f"（当前是 {type(raw_ref).__name__}）")
    if not _text(raw_ref):
        return {"path": None, "sha256": None, "bytes": 0, "lint": None,
                "declared_in_config": True}
    reference = report["report_ref"]
    path = _resolve_source(project, reference)
    if path is None:
        raise ValueError(
            "MRI_TRAINING_REPORT_REF: report_ref 必须指向已存在的训练前报告文件")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(
            f"MRI_TRAINING_REPORT_REF: 报告文件不可读（{type(exc).__name__}）") from None
    missing = [token for token in (selection, csm_mode) if token not in text]
    if missing:
        raise ValueError(
            "MRI_TRAINING_REPORT_REF: 报告内容与配置不一致，缺少 "
            + "、".join(missing) + "；报告须与绑定配置描述同一套设置")
    return {"path": reference, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "bytes": len(text.encode("utf-8")),
            "lint": report_lint_status(text)}


#: 表示「测试划分」的词。`validation` 里不含 `test`，`test`/`测试`/`held-out test` 都命中。
TEST_SCOPE_WORDS = ("test", "测试", "holdout_test", "held_out_test")


def _reject_test_selection_scope(report: Dict[str, Any]) -> None:
    """选模范围落在测试划分上时拒绝（full_val_gt 与 gt_free_frozen 都适用）。"""
    scope = str(report.get("selection_scope") or "")
    folded = scope.casefold().replace("-", "_").replace(" ", "_")
    if any(word in folded for word in TEST_SCOPE_WORDS):
        raise ValueError(
            "MRI_TRAINING_SELECTION: selection_scope 不得包含测试划分"
            f"（当前为 {scope!r}）；选模只能在验证划分（或冻结的无 GT 规则）上做，"
            "测试集只在选模冻结之后评估一次")


def validate_report(report: Dict[str, Any], project: Path,
                    profile: Any) -> Tuple[str, Dict[str, Any]]:
    """校验一份绑定配置的 `mri_training` 报告，返回 (selection, 归一化摘要)。

    失败时抛 ValueError，错误码前缀即规则来源，便于直接贴回执行者。
    """
    if not isinstance(report, dict):
        raise ValueError("MRI_TRAINING_REPORT: mri_training 必须是对象")
    for legacy in LEGACY_REPORT_FIELDS:
        if _text(report.get(legacy)) and not _text(report.get("compute")):
            report = dict(report, compute=report[legacy])
            break
    missing = [field for field in REPORT_FIELDS if not _text(report.get(field))]
    if missing:
        raise ValueError("MRI_TRAINING_REPORT: 缺少 " + ", ".join(missing))
    csm = validate_csm(report, project, profile)
    selection = report.get("selection")
    if selection not in ("full_val_gt", "gt_free_frozen"):
        raise ValueError(
            "MRI_TRAINING_SELECTION: selection 必须为 full_val_gt 或 gt_free_frozen")
    summary: Dict[str, Any] = {"selection": selection, "csm": csm,
                               "report_ref": validate_report_ref(
                                   report, project, selection, csm["mode"])}
    # 选模范围不得落在测试划分上 —— 两种协议都适用。
    # 用测试集挑模型等于用测试 GT 调参，full_val_gt 也不例外。
    _reject_test_selection_scope(report)

    model_selection = (getattr(profile, "config", {}) or {}).get("model_selection") \
        if getattr(profile, "active", False) else None
    if isinstance(model_selection, dict) and \
            model_selection.get("uses_loss_measurements") is True:
        raise ValueError(
            "MRI_TRAINING_SELECTION: model_selection.uses_loss_measurements 必须为 false"
            "（用留出测量损失选模会造成信息泄漏）")

    if selection == "full_val_gt":
        metric = report.get("best_val_metric")
        if metric not in GT_METRICS:
            raise ValueError(
                "MRI_TRAINING_REPORT: best_val_metric 必须为 PSNR 或 complex_NMSE"
                "（幅度 NMSE 须单列 magnitude_NMSE，不得用 NMSE 含糊代替）")
        summary["best_val_metric"] = metric
        if profile.active:
            gt = profile.config.get("gt")
            model = profile.config.get("model_selection")
            if (not isinstance(gt, dict) or gt.get("available") is not True
                    or gt.get("usage") not in ("validation_only", "development", "full")):
                raise ValueError(
                    "MRI_TRAINING_GT: full_val_gt 要求领域 profile 声明 gt.available: true"
                    " 且 gt.usage 为 validation_only / development / full")
            if (not isinstance(model, dict) or model.get("uses_gt") is not True):
                raise ValueError(
                    "MRI_TRAINING_GT: full_val_gt 要求 model_selection.uses_gt: true")
            if model.get("protocol") != "full_val_gt":
                raise ValueError(
                    "MRI_TRAINING_SELECTION: 训练配置是 full_val_gt，但领域 profile 的"
                    f" model_selection.protocol 是 {model.get('protocol')!r}；两者必须一致")
        return selection, summary

    # gt_free_frozen —— 事前冻结的无 GT 选择方案
    missing = [field for field in GT_FREE_FIELDS if not _text(report.get(field))]
    if missing:
        raise ValueError(
            "MRI_TRAINING_SELECTION: GT-free 选模缺少冻结字段 " + ", ".join(missing))
    if report.get("metric_direction") not in DIRECTIONS:
        raise ValueError("MRI_TRAINING_SELECTION: metric_direction 必须为 maximize 或 minimize")
    reference = report.get("selection_source_ref")
    if _text(reference):
        source = _resolve_source(project, reference)
        if source is None:
            raise ValueError(
                "MRI_TRAINING_SELECTION: selection_source_ref 指向的文件不存在"
                "（可指向实验配置、实验计划或方法说明；也可以不写）")
    if _text(report.get("best_val_metric")):
        raise ValueError(
            "MRI_TRAINING_SELECTION: GT-free 训练不得声明 best_val_metric"
            "（GT 指标不参与无 GT 选模）")
    # GT-free 选模指标本身不能是需要 GT 的指标（PSNR / NMSE 等）。否则「无 GT 选模」
    # 只是一句声明，实际仍在用 GT 调参。
    if _is_gt_metric(report["selection_metric"]):
        raise ValueError(
            "MRI_TRAINING_SELECTION: GT-free 的 selection_metric 不能是 "
            f"{report['selection_metric']}（PSNR/SSIM/NMSE 这类指标需要全采样参考，"
            "不能用于无 GT 选模）")
    if profile.active:
        gt = profile.config.get("gt")
        model = profile.config.get("model_selection")
        if not isinstance(gt, dict) or gt.get("available") is not False:
            raise ValueError(
                "MRI_TRAINING_GT: gt_free_frozen 要求领域 profile 声明 gt.available: false")
        if not isinstance(model, dict) or model.get("uses_gt") is not False:
            raise ValueError(
                "MRI_TRAINING_GT: gt_free_frozen 要求 model_selection.uses_gt: false")
        if model.get("metric") != report["selection_metric"]:
            raise ValueError(
                "MRI_TRAINING_GT: 领域 profile 的 model_selection.metric 必须与"
                " selection_metric 一致")
        if model.get("direction") not in (None, report["metric_direction"]):
            raise ValueError(
                "MRI_TRAINING_GT: 领域 profile 的 model_selection.direction 与"
                " metric_direction 不一致")
        if model.get("protocol") != "gt_free_frozen":
            raise ValueError(
                "MRI_TRAINING_SELECTION: 训练配置是 gt_free_frozen，但领域 profile 的"
                f" model_selection.protocol 是 {model.get('protocol')!r}；两者必须一致")
    summary.update({field: report[field] for field in GT_FREE_FIELDS})
    return selection, summary


# NOTE (v3.0): ``execution_binding()`` was deleted together with the execution gate it
# fed. ``validate_report()`` above is an **optional, callable** science check: it validates a
# training configuration against the domain profile and the two legal selection protocols.
# No production path is required to call it (running an experiment needs no approval), and
# any report or analysis step that wants the check may call it directly. It must not be
# turned back into a receipt-shaped gate.


def op_validate(config_path: Path, project: Path) -> int:
    """`validate`：对一个真实训练配置跑一次科学检查（可选的、可执行的入口）。

    这是 SKILL 所说「报告/分析阶段调用领域检查」的那条命令。它不做许可：
    配置通过不授予执行权，不通过也不阻止训练，只是把错误码贴给研究者。
    """
    try:
        payload = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[env] 配置不可读：{exc}", file=sys.stderr)
        return 3
    report = payload.get("mri_training") if isinstance(payload, dict) else None
    if not isinstance(report, dict):
        report = payload if isinstance(payload, dict) else {}
    profile_id, profile = _active_profile_for(project)
    try:
        selection, summary = validate_report(report, Path(project), profile)
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 3
    print(json.dumps({"profile": profile_id or None, "selection": selection,
                      "summary": summary}, ensure_ascii=False, indent=2))
    return 0


def _active_profile_for(project: Path):
    """项目级领域 profile（没有就返回不激活的报告）——只用于本 CLI。"""
    import domain_profile as dp
    for profile_id in dp.PROFILE_IDS:
        report = dp.load(Path(project), profile_id)
        if getattr(report, "active", False):
            return profile_id, report
    return "", dp.ProfileReport(profile="")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["sync-agents", "validate"])
    parser.add_argument("project", type=Path, help="项目根")
    parser.add_argument("--config", type=Path, default=None,
                        help="validate：要检查的训练配置 JSON")
    args = parser.parse_args()
    if args.action == "validate":
        if args.config is None:
            parser.error("validate 需要 --config <配置.json>")
        return op_validate(args.config, args.project)
    try:
        updated = sync_agents(args.project)
    except (OSError, ValueError) as exc:
        parser.exit(3, f"{exc}\n")
    print("已同步 MRI 训练规则" if updated else "MRI 训练规则已是最新")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
