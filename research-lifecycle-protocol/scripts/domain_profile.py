#!/usr/bin/env python3
"""domain_profile.py — optional domain research profiles for RLP (loader + validator).

A domain profile extends the Research Lifecycle Protocol with field-specific rules
(currently ``mri-reconstruction``). Three properties are load-bearing:

1. **Explicit activation.** A profile is used only when the project or route declares it
   in a machine-readable config under ``<route>/domain/<profile>.json`` or
   ``<project-root>/domain/<profile>.json`` (route wins). No declaration means plain
   RLP Core behaviour; nothing is inferred from file names or keywords.
2. **Rules, not a second truth.** The config declares which rules apply (frozen
   components, GT boundary, metric thresholds). It never overrides canonical state,
   evidence qualification or the R7/R8/R9.O/R10/R11 gates.
3. **Fail closed when declared.** A declared but invalid config is a hard error (exit 3):
   a domain contract that cannot be parsed must not silently degrade to "no domain rules".

Storage roots are resolved through :mod:`rlp_paths`. New projects use
``.research-lifecycle-protocol/`` exclusively; a legacy-only project is a migration
source (MIGRATION_REQUIRED) and its configs are read only by the migration/audit
tools.

Rules (``DP1``–``DP8``, ``DP10``–``DP11``) below are mechanical scientific
correctness rules. Anything that cannot be decided mechanically is left to the
agent and the existing gates. Process artefacts (frozen receipts, GPU budgets,
stage labels, preregistration signatures) are deliberately not required here.

CLI::

    python3 scripts/domain_profile.py load --state <route>/research-state.json \
        --profile mri-reconstruction
    python3 scripts/domain_profile.py check --state <route>/research-state.json
    python3 scripts/domain_profile.py check --project <project-root>

Exit codes: 0 valid / inactive, 1 usage, 3 invalid config / storage layout, 4 environment.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import rlp_paths as rlp

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_HARD = 3
EXIT_ENV = 4

#: Storage-layout failure (ambiguous / invalid dual root). Same code as ``rlp_paths``:
#: it is a layout refusal, not a parse refusal, so callers can tell them apart by text.
EXIT_LAYOUT = rlp.EXIT_LAYOUT

#: Frozen protocol namespace (see references/identity-and-compatibility.md). The domain
#: schema id keeps the historical namespace on purpose: it is a data contract, not a brand.
PROFILE_SCHEMA = "research-idea-pipeline/domain-profile@1"
PROFILE_SCHEMA_VERSION = 1

#: Registered domain profiles. A new id must ship with contract docs, validation and tests.
PROFILE_IDS: Tuple[str, ...] = ("mri-reconstruction",)

PROFILE_DOC_DIR = "domain-profiles"

SSL_TYPES = ("ssdu", "noise2noise", "noise2void", "self_deq", "supervised",
             "other_declared")
GT_USAGES = ("none", "audit_only", "validation_only", "development", "full")
SPLIT_ROLES = ("input", "loss", "held_out_validation")


@dataclass
class Finding:
    rule: str
    path: str
    message: str
    severity: str = "hard"          # hard | warning

    def render(self) -> str:
        return f"[{self.rule}] {self.path}: {self.message}"


@dataclass
class ProfileReport:
    profile: str
    state_path: Optional[str] = None
    active: bool = False
    config: Dict[str, Any] = field(default_factory=dict)
    config_path: Optional[str] = None
    level: str = "route"            # route | project | none
    doc: str = ""
    findings: List[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(item.severity == "hard" for item in self.findings)

    def hard_messages(self) -> List[str]:
        return [item.render() for item in self.findings if item.severity == "hard"]

    def to_dict(self) -> Dict[str, Any]:
        return {"profile": self.profile, "active": self.active, "ok": self.ok,
                "config_path": self.config_path, "level": self.level,
                "doc": self.doc, "findings": [
                    {"rule": item.rule, "path": item.path, "message": item.message,
                     "severity": item.severity} for item in self.findings],
                "config": self.config}


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _finding(rule: str, path: str, message: str, severity: str = "hard") -> Finding:
    return Finding(rule, path, message, severity)


def profile_doc(profile: str) -> str:
    return f"{PROFILE_DOC_DIR}/{profile}/PROFILE.md"


def config_candidates(route_dir: pathlib.Path, profile: str) -> List[Tuple[str, pathlib.Path]]:
    """Route-level config first, then the project-level one (dual-root aware)."""
    out: List[Tuple[str, pathlib.Path]] = []
    route = pathlib.Path(route_dir).expanduser()
    out.append(("route", route / "domain" / f"{profile}.json"))
    try:
        # The canonical state name is fixed by the Research State policy; using it lets the
        # resolver honour both the new and the legacy storage root. A project carrying
        # both roots raises: two roots are two competing canonical states, never resolved
        # silently here.
        project = rlp.project_root_from_state(route / "research-state.json")
    except (rlp.LayoutError, OSError):
        project = None
    if project is not None:
        # Control-plane location (documented): inside the project's storage root, for
        # both the current and the legacy root.
        for root_name in (rlp.STORAGE_ROOT, rlp.LEGACY_STORAGE_ROOT):
            out.append(("project", project / root_name / "domain" / f"{profile}.json"))
        # Compatibility fallback: the 2.0.x flat project-level location
        # (<project>/domain/). Still read, but not the documented default.
        out.append(("project", project / "domain" / f"{profile}.json"))
    return out


def discover(route_dir: Any, profile: str) -> Tuple[Optional[pathlib.Path], str]:
    """Return (existing config path, level) or (None, "none")."""
    for level, path in config_candidates(pathlib.Path(route_dir), profile):
        if path.is_file():
            return path, level
    return None, "none"


def _load_json(path: pathlib.Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise ValueError(f"无法解析 {path}: {exc}") from exc


METRIC_DIRECTIONS = ("lower_is_better", "higher_is_better")


def _check_metric(metric: Any, path: str, findings: List[Finding]) -> None:
    """DP7/DP8 — a metric declaration needs a name, a numeric threshold and a direction.

    Only the scientific meaning of the metric is checked. Whether a threshold was
    frozen in some receipt, and at which state version, is a process question and is
    not required here.
    """
    if not isinstance(metric, dict):
        findings.append(_finding("DP7", path, "指标声明必须是对象"))
        return
    if not _text(metric.get("name")):
        findings.append(_finding("DP7", path, "缺少指标名 name"))
    threshold = metric.get("threshold")
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
        findings.append(_finding("DP7", path, "缺少数值阈值 threshold"))
    direction = _text(metric.get("direction"))
    if direction not in METRIC_DIRECTIONS:
        findings.append(_finding(
            "DP7", path,
            "缺少 direction（lower_is_better / higher_is_better）："
            "不得用数值正负推断改善方向"))


def validate(config: Any, *, state: Optional[Dict[str, Any]] = None,
             profile: str = "mri-reconstruction") -> List[Finding]:
    """Mechanical scientific rules DP1–DP8, DP10–DP11 for a domain profile config.

    ``state`` is accepted for call-site compatibility but no longer gates validity:
    a scientific contract must be checkable without any preregistration, receipt,
    EIG record, budget or stage label in the state.
    """
    findings: List[Finding] = []
    if profile not in PROFILE_IDS:
        return [_finding("DP1", "profile", f"未注册的领域 profile：{profile!r}")]
    if not isinstance(config, dict):
        return [_finding("DP1", "<root>", "配置顶层必须是对象")]
    if config.get("_schema") != PROFILE_SCHEMA:
        findings.append(_finding(
            "DP1", "_schema", f"必须是 {PROFILE_SCHEMA!r}（冻结协议命名空间，见 "
            "references/identity-and-compatibility.md）"))
    if config.get("profile") != profile:
        findings.append(_finding(
            "DP2", "profile", f"声明值 {config.get('profile')!r} 与文件所属 profile {profile!r} 不一致"))

    # DP3 — acquisition contract
    acq = config.get("acquisition")
    if not isinstance(acq, dict):
        findings.append(_finding("DP3", "acquisition", "缺少 acquisition 契约"))
        acq = {}
    operators = acq.get("forward_operators")
    if not isinstance(operators, list) or not operators or \
            not all(_text(item) for item in operators):
        findings.append(_finding(
            "DP3", "acquisition.forward_operators",
            "必须逐项列出已确认的物理算子；不得留空或隐式假定"))
    noise = acq.get("noise")
    if not isinstance(noise, dict) or not _text(noise.get("model")):
        findings.append(_finding("DP3", "acquisition.noise.model", "必须声明噪声模型"))
    under = acq.get("undersampling")
    if not isinstance(under, dict) or not _text(under.get("pattern")):
        findings.append(_finding("DP3", "acquisition.undersampling.pattern",
                                 "必须声明欠采样模式"))
    coils = acq.get("coils")
    if coils is not None and (not isinstance(coils, int) or isinstance(coils, bool)
                              or coils < 1):
        findings.append(_finding("DP3", "acquisition.coils", "coils 必须是正整数（单线圈可省略）"))

    # DP3a — MRI-10：灵敏度来源声明（仅在声明时校验，未声明不改变既有行为）
    coil = acq.get("coil_sensitivity")
    if coil is not None:
        if not isinstance(coil, dict):
            findings.append(_finding("DP3", "acquisition.coil_sensitivity", "必须是对象"))
        else:
            mode = coil.get("mode")
            if mode not in ("dataset_stored", "joint_estimation", "not_applicable"):
                findings.append(_finding(
                    "DP3", "acquisition.coil_sensitivity.mode",
                    "必须为 dataset_stored、joint_estimation 或 not_applicable"))
            elif mode == "joint_estimation" and not _text(coil.get("protocol_ref")):
                findings.append(_finding(
                    "DP3", "acquisition.coil_sensitivity.protocol_ref",
                    "联合估计灵敏度必须指明启动前冻结的方法协议"))
            elif mode == "dataset_stored" and not _text(coil.get("source")):
                findings.append(_finding(
                    "DP3", "acquisition.coil_sensitivity.source",
                    "dataset_stored 必须声明 CSM 的真实存储来源"))
            if mode == "not_applicable" and isinstance(coils, int) \
                    and not isinstance(coils, bool) and coils > 1:
                findings.append(_finding(
                    "DP3", "acquisition.coil_sensitivity.mode",
                    f"not_applicable 只适用于单线圈；声明 coils={coils} 时不得使用该模式"))

    # DP4 — GT boundary
    gt = config.get("gt")
    if not isinstance(gt, dict):
        findings.append(_finding("DP4", "gt", "缺少 gt 信息边界声明"))
        gt = {}
    available = gt.get("available")
    if not isinstance(available, bool):
        findings.append(_finding("DP4", "gt.available", "必须是布尔值"))
        available = None
    usage = _text(gt.get("usage"))
    if usage not in GT_USAGES:
        findings.append(_finding("DP4", "gt.usage", f"usage 必须是 {GT_USAGES} 之一"))
    if available is False and usage in ("validation_only", "development", "full"):
        findings.append(_finding(
            "DP4", "gt.usage", "gt.available=false 时 usage 不得是 validation_only/development/full"))

    # DP5 — SSL information boundary
    ssl = config.get("ssl")
    if not isinstance(ssl, dict):
        findings.append(_finding("DP5", "ssl", "缺少 ssl 自监督信息边界"))
        ssl = {}
    ssl_type = _text(ssl.get("type"))
    if ssl_type not in SSL_TYPES:
        findings.append(_finding("DP5", "ssl.type", f"type 必须是 {SSL_TYPES} 之一"))
    split = ssl.get("split")
    if not isinstance(split, dict):
        findings.append(_finding("DP5", "ssl.split", "必须声明 Θ/Λ/Ω_val 拆分"))
        split = {}
    roles = {role: _text(split.get(role)) for role in SPLIT_ROLES}
    for role in ("input", "loss", "held_out_validation"):
        if not roles[role]:
            findings.append(_finding("DP5", f"ssl.split.{role}", "缺少拆分声明"))
    if roles["input"] and roles["loss"] and roles["input"] == roles["loss"]:
        findings.append(_finding("DP5", "ssl.split", "训练输入与损失留出必须是不同测量集合"))
    if roles["loss"] and roles["held_out_validation"] and \
            roles["loss"] == roles["held_out_validation"]:
        findings.append(_finding(
            "DP5", "ssl.split", "损失测量不得兼任独立验证集合（hidden leakage 风险）"))
    acs = ssl.get("acs")
    if not isinstance(acs, dict) or not _text(acs.get("usage")):
        findings.append(_finding("DP5", "ssl.acs.usage", "必须声明 ACS 处理协议"))
    # DP5a — measurement-identity semantics. Different subjects may share k-space
    # mask coordinates without being the same measurement sample, so isolation is
    # judged on declared identity (subject/slice/volume/acquisition + mask role),
    # never on raw coordinate overlap.
    identity = split.get("measurement_identity")
    if not isinstance(identity, dict) or \
            not _text(identity.get("fields")) or \
            not isinstance(identity.get("mask_sharing_allowed"), bool):
        findings.append(_finding(
            "DP5a", "ssl.split.measurement_identity",
            "必须声明测量同一性（fields：subject/slice/volume/acquisition 等）与 "
            "mask_sharing_allowed；不得以 k-space 坐标是否重合判定样本同一性"))

    # DP6 — model selection isolation
    selection = config.get("model_selection")
    if not isinstance(selection, dict):
        findings.append(_finding("DP6", "model_selection", "缺少模型选择协议"))
        selection = {}
    if not _text(selection.get("protocol")):
        findings.append(_finding("DP6", "model_selection.protocol", "必须声明选择协议"))
    uses_gt = selection.get("uses_gt")
    if not isinstance(uses_gt, bool):
        findings.append(_finding("DP6", "model_selection.uses_gt", "必须是布尔值"))
    elif available is False and uses_gt:
        findings.append(_finding(
            "DP6", "model_selection.uses_gt",
            "严格 GT-free 项目不得用 GT 做模型选择（独立离线 GT 评价只能作为外部审计）"))
    if selection.get("uses_loss_measurements") is True:
        findings.append(_finding(
            "DP6", "model_selection.uses_loss_measurements",
            "模型选择不得使用损失留出测量（hidden leakage）"))
    # DP6a — Contract v1.0：两种合法选模协议必须与 GT 边界一致，GT-free 必须自带指标与方向
    protocol = _text(selection.get("protocol")) and selection.get("protocol").strip()
    if protocol == "gt_free_frozen":
        if not _text(selection.get("metric")):
            findings.append(_finding(
                "DP6", "model_selection.metric",
                "GT-free 选模必须声明无 GT 的 metric（与训练配置的 selection_metric 一致）"))
        if selection.get("direction") not in ("maximize", "minimize"):
            findings.append(_finding(
                "DP6", "model_selection.direction",
                "GT-free 选模必须声明 direction 为 maximize 或 minimize"))
        if uses_gt is True:
            findings.append(_finding(
                "DP6", "model_selection.protocol",
                "protocol 为 gt_free_frozen 时不得声明 uses_gt: true"))
    elif uses_gt is True and protocol == "full_val_gt" and available is False:
        findings.append(_finding(
            "DP6", "model_selection.protocol",
            "gt.available=false 时不得声明 full_val_gt 选模"))

    # DP7/DP8 — metric declarations and thresholds
    metrics = config.get("metrics")
    if not isinstance(metrics, dict):
        findings.append(_finding("DP8", "metrics", "缺少 metrics 评价契约"))
        metrics = {}
    primary = metrics.get("primary")
    if primary is None:
        findings.append(_finding("DP8", "metrics.primary", "必须声明主指标"))
    else:
        _check_metric(primary, "metrics.primary", findings)
        primary_name = _text(primary.get("name")) if isinstance(primary, dict) else ""
        if primary_name and primary_name in [str(m) for m in
                                             (metrics.get("measurement_domain") or [])]:
            findings.append(_finding(
                "DP8", "metrics.primary",
                "主指标属于测量域目标（measurement_domain）：图像重建结论需要图像指标，"
                "测量域目标只能作辅助"))
    structural = metrics.get("structural", [])
    if not isinstance(structural, list):
        findings.append(_finding("DP8", "metrics.structural", "必须是数组"))
        structural = []
    for index, item in enumerate(structural):
        _check_metric(item, f"metrics.structural[{index}]", findings)
    measurement_domain = metrics.get("measurement_domain", [])
    if not isinstance(measurement_domain, list) or \
            not all(_text(item) for item in measurement_domain):
        findings.append(_finding("DP11", "metrics.measurement_domain",
                                 "必须是字符串列表（哪些指标属于测量域目标）"))

    # DP10 — closed top-level sections (typo protection; the config is small by design)
    allowed = {"_schema", "profile", "acquisition", "gt", "ssl", "model_selection",
               "frozen", "metrics", "resources", "notes"}
    unknown = sorted(set(config) - allowed)
    if unknown:
        findings.append(_finding("DP10", "<root>",
                                 f"未知顶层字段：{', '.join(unknown)}"))
    return findings


def load(route_dir: Any, profile: str, *,
         state: Optional[Dict[str, Any]] = None) -> ProfileReport:
    """Load and validate one profile for a route. Inactive is a normal result."""
    report = ProfileReport(profile=profile, doc=profile_doc(profile))
    if profile not in PROFILE_IDS:
        report.findings.append(_finding("DP1", "profile",
                                        f"未注册的领域 profile：{profile!r}"))
        return report
    path, level = discover(pathlib.Path(route_dir), profile)
    if path is None:
        return report
    report.active = True
    report.level = level
    report.config_path = str(path)
    try:
        config = _load_json(path)
    except ValueError as exc:
        report.findings.append(_finding("DP1", str(path), str(exc)))
        return report
    report.config = config if isinstance(config, dict) else {}
    report.findings.extend(validate(report.config, state=state, profile=profile))
    return report


def active_profile(state_path: Any,
                   state: Optional[Dict[str, Any]] = None) -> Tuple[str, ProfileReport]:
    """The declared profile for a state's route, or ("", inactive report).

    The declaration is the config file itself. Multiple declared profiles are not
    supported: the first registered profile with a config wins, deterministically.
    ``state`` is accepted for call-site compatibility; the scientific config rules do
    not depend on any preregistration, receipt, EIG, budget or stage in the state.
    """
    route_dir = pathlib.Path(state_path).expanduser().parent
    for profile in PROFILE_IDS:
        report = load(route_dir, profile, state=state)
        if report.active:
            return profile, report
    return "", ProfileReport(profile=PROFILE_IDS[0] if PROFILE_IDS else "",
                             doc="", active=False)


# ---------------------------------------------------------------------------
# Scientific outcome checks (DP12–DP14): what a result may and may not claim
# ---------------------------------------------------------------------------
# These checks are scientific, not an execution gate. They are callable directly on
# a Research State plus a metric observation and require **no** receipt, packet,
# preregistration, EIG record, budget or stage label. ``packet`` and ``analysis`` are
# optional convenience carriers; a plain metrics mapping may be passed in their place.

SUPPORTED_STATUSES = ("SUPPORTED", "partially-supported")


def _metric_sources(packet: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Structured metric results from either a packet or a direct metrics mapping.

    Packet form: ``{"sources": [{"kind": "metric", "content": "<json>"}]}`` — the
    historical artifact-bound carrier. Direct form: ``{"nmse": 0.01}`` or
    ``{"nmse": {"value": 0.01, "baseline": 0.02}}`` — enough for an analysis script
    or a test to call the science check without manufacturing an artifact.
    """
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(packet, dict):
        return out
    if "sources" not in packet:
        for name, value in packet.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                out[str(name)] = {"value": value}
            elif isinstance(value, dict) and isinstance(value.get("value"), (int, float)) \
                    and not isinstance(value.get("value"), bool):
                out[str(name)] = dict(value)
        return out
    for source in packet.get("sources") or []:
        if not isinstance(source, dict) or source.get("kind") != "metric":
            continue
        try:
            content = json.loads(source.get("content") or "")
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(content, dict) and _text(content.get("metric")) and \
                isinstance(content.get("value"), (int, float)) and \
                not isinstance(content.get("value"), bool):
            out[str(content["metric"])] = {**content, "source_id": source.get("id")}
    return out


def _improved(direction: str, value: float, baseline: Optional[float],
              minimum: Optional[float] = None) -> Optional[bool]:
    """Direction-aware improvement. None = cannot be judged (never guessed)."""
    if direction not in METRIC_DIRECTIONS:
        return None
    if baseline is None:
        return None
    delta = (baseline - value) if direction == "lower_is_better" else (value - baseline)
    if minimum is not None:
        return delta >= minimum
    return delta > 0


def _active_config(report: Any) -> Tuple[bool, Dict[str, Any]]:
    """Accept a ProfileReport, a raw config dict, or None."""
    if isinstance(report, dict):
        return True, report
    if report is None:
        return False, {}
    return bool(getattr(report, "active", False)), dict(getattr(report, "config", None) or {})


def domain_outcome_errors(state: Dict[str, Any],
                          packet: Optional[Dict[str, Any]] = None,
                          analysis: Optional[Dict[str, Any]] = None,
                          report: Any = None) -> List[str]:
    """Scientific outcome checks (DP12–DP14); callable directly on a state.

    Direction-aware improvement, measurement-vs-image objective mismatch, false
    structure and the strict GT-free model-selection boundary. Nothing here requires
    a receipt, packet or audit artifact: ``packet`` may be a direct metrics mapping
    and ``analysis`` a plain ``{"claim_updates": [...]}`` dict. A caller with only a
    state and a metric observation can invoke it directly.
    """
    problems: List[str] = []
    active, config = _active_config(report)
    if not active:
        return problems
    if isinstance(report, ProfileReport) and not report.ok:
        # fail-closed：配置本身非法时不能当作「没有规则」，否则最需要拦住的结果会被放行。
        return problems + ["DPC0 领域配置非法：先修复配置，结果校验不跳过"]
    metrics = config.get("metrics") or {}
    primary = metrics.get("primary") or {}
    structural = metrics.get("structural") or []
    measurement_domain = [str(m) for m in (metrics.get("measurement_domain") or [])]
    metric_sources = _metric_sources(packet)
    directions: Dict[str, str] = {}
    if isinstance(primary, dict) and _text(primary.get("name")):
        directions[_text(primary["name"])] = _text(primary.get("direction"))
    for item in structural:
        if isinstance(item, dict) and _text(item.get("name")):
            directions[_text(item["name"])] = _text(item.get("direction"))

    supports = [u for u in (analysis or {}).get("claim_updates") or []
                if isinstance(u, dict) and u.get("new_status") in SUPPORTED_STATUSES]
    if not supports:
        return problems

    primary_name = _text(primary.get("name"))

    # DPC3 — direction-aware improvement for the primary metric (DP12).
    if primary_name and primary_name not in metric_sources:
        # Not a receipt requirement: a SUPPORTED update simply has no primary metric
        # value to judge, so its direction cannot be established.
        problems.append(
            f"domain/DPC3: 主指标 {primary_name} 缺少结果值；"
            "SUPPORTED 结论缺少方向判定依据，只能写 inconclusive")
    if primary_name and primary_name in metric_sources:
        result = metric_sources[primary_name]
        direction = _text(directions.get(primary_name))
        value = result.get("value")
        baseline = result.get("baseline", primary.get("baseline"))
        minimum = primary.get("minimum_improvement")
        if not direction:
            problems.append(
                f"domain/DPC3: 指标 {primary_name} 未声明改善方向；"
                "不得以数值正负推断改善，结论降为 inconclusive")
        else:
            improved = _improved(direction, value, baseline, minimum)
            if improved is False:
                problems.append(
                    f"domain/DPC3: 主指标 {primary_name} 按声明方向未达到改善"
                    f"（direction={direction}）；SUPPORTED 不成立")
            elif improved is None:
                problems.append(
                    f"domain/DPC3: 指标 {primary_name} 缺少 baseline/minimum_improvement，"
                    "无法按声明方向判定改善；结论只能写 inconclusive")
        # DP12 — a measurement-domain objective improving cannot carry image
        # improvement when the primary image metric is absent or not improved.
        if primary_name in measurement_domain:
            problems.append(
                f"domain/DP12: 主指标 {primary_name} 属于测量域目标；"
                "测量域改善不能作为图像重建改善的证据（配置错误，见 DP8）")
        for aux in measurement_domain:
            aux_result = metric_sources.get(aux)
            if aux_result is None or primary_name == aux:
                continue
            aux_direction = (_text(directions.get(aux))
                             or _text(aux_result.get("direction")))
            aux_improved = _improved(aux_direction, aux_result.get("value"),
                                     aux_result.get("baseline"))
            primary_improved = _improved(
                _text(directions.get(primary_name)) or _text(primary.get("direction")),
                metric_sources.get(primary_name, {}).get("value"),
                metric_sources.get(primary_name, {}).get("baseline",
                                                         primary.get("baseline"))
            ) if primary_name in metric_sources else None
            if aux_improved and primary_improved is False:
                problems.append(
                    f"domain/DP12: objective mismatch —— {aux} 改善而主指标 "
                    f"{primary_name} 未改善；不得宣称图像重建改善，"
                    "必须作为 R9.O 的 objective mismatch 分析对象")

    # DPC4 — structural recovery (DP13): a structural metric that is absent or worse
    # cannot support a structure claim, and false-structure evidence is required.
    for item in structural:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"))
        if not name or name not in metric_sources:
            continue
        direction = _text(directions.get(name)) or _text(item.get("direction"))
        result = metric_sources[name]
        improved = _improved(direction, result.get("value"),
                             result.get("baseline", item.get("baseline")),
                             item.get("minimum_improvement"))
        if improved is False:
            problems.append(
                f"domain/DP13: 结构指标 {name} 按声明方向未改善；"
                "不得宣称目标结构恢复成功（全局指标改善不能替代）")
        false_rate = metric_sources.get("false_structure_rate")
        if false_rate is None:
            problems.append(
                f"domain/DP13: 结构恢复结论必须同时提供虚假结构率（false_structure_rate）"
                "的 kind=metric 来源或可追溯审查证据；幻觉不得计为恢复成功")
        elif isinstance(false_rate.get("value"), (int, float)) and \
                not isinstance(false_rate.get("value"), bool):
            threshold = item.get("false_structure_max")
            if isinstance(threshold, (int, float)) and \
                    false_rate["value"] > threshold:
                problems.append(
                    f"domain/DP13: 虚假结构率 {false_rate['value']} 超过声明上限 "
                    f"{threshold}；新增细节不得计为恢复成功")

    # DP14 — machine-verifiable GT contradiction inside the packet sources.
    if isinstance(config.get("gt"), dict) and config["gt"].get("available") is False:
        for source in (packet or {}).get("sources") or []:
            if not isinstance(source, dict) or source.get("kind") not in ("config", "protocol"):
                continue
            try:
                content = json.loads(source.get("content") or "")
            except (json.JSONDecodeError, TypeError):
                continue
            selection = content.get("model_selection") if isinstance(content, dict) else None
            if isinstance(selection, dict) and selection.get("uses_gt") is True:
                problems.append(
                    f"domain/DP14: 来源 {source.get('id')} 记录了 uses_gt=true 的模型选择；"
                    "严格 GT-free 项目不得用 GT 选择模型（GT-assisted 结论需单独记录）")
    return problems


def _selftest() -> int:
    import tempfile
    failures: List[str] = []

    def expect(name: str, condition: bool, detail: str = "") -> None:
        print(f"  {'ok  ' if condition else 'FAIL'} {name}"
              + (f" —— {detail}" if detail and not condition else ""))
        if not condition:
            failures.append(name)

    minimal = {
        "_schema": PROFILE_SCHEMA, "profile": "mri-reconstruction",
        "acquisition": {"forward_operators": ["fourier", "undersampling_mask"],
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
        "metrics": {"primary": {"name": "nmse", "threshold": 0.02,
                                "direction": "lower_is_better"},
                    "structural": [{"name": "vessel", "threshold": 0.05,
                                    "direction": "higher_is_better"}]},
    }
    # No preregistration, receipt, EIG, budget or stage anywhere: the scientific
    # contract must be checkable on its own.
    state5 = {"state_version": 5,
              "experiments": [{"id": "X1", "status": "running"}]}
    expect("最小合法配置在无预注册/预算/阶段状态下通过",
           not validate(minimal, state=state5))
    expect("非对象配置被拒", any(f.rule == "DP1" for f in validate([])))
    expect("未知 profile 被拒", any(f.rule == "DP1" for f in validate(minimal, profile="nope")))
    broken = json.loads(json.dumps(minimal))
    broken["_schema"] = "research-lifecycle-protocol/domain-profile@1"
    broken["gt"]["usage"] = "full"
    broken["ssl"]["split"]["loss"] = broken["ssl"]["split"]["input"]
    broken["model_selection"]["uses_gt"] = True
    broken["metrics"]["primary"].pop("direction")
    broken["metrics"]["primary"]["threshold"] = "越小越好"
    broken["extra_section"] = {}
    found = validate(broken, state=state5)
    rules = {f.rule for f in found}
    expect("协议命名空间改名被拒", "DP1" in rules)
    expect("GT 矛盾被拒", "DP4" in rules)
    expect("输入=损失被拒", "DP5" in rules)
    expect("GT-free 却用 GT 选择被拒", "DP6" in rules)
    expect("缺方向/非数值阈值被拒", "DP7" in rules or "DP8" in rules)
    expect("未知顶层字段被拒", "DP10" in rules)

    # The scientific outcome check must also be callable with no receipt or packet.
    outcome = domain_outcome_errors(
        state5,
        {"nmse": {"value": 0.01, "baseline": 0.02}},
        {"claim_updates": [{"new_status": "SUPPORTED"}]},
        minimal)
    expect("结果结论检查无需任何 receipt/packet 即可直接调用", outcome == [])

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        legacy_route = root / rlp.LEGACY_STORAGE_ROOT / "routes" / "A"
        route_conf = legacy_route / "domain" / "mri-reconstruction.json"
        route_conf.parent.mkdir(parents=True)
        route_conf.write_text(json.dumps(minimal, ensure_ascii=False), encoding="utf-8")
        (legacy_route / "research-state.json").write_text("{}", encoding="utf-8")
        path, level = discover(legacy_route, "mri-reconstruction")
        expect("旧根项目可发现 route 级配置", path == route_conf and level == "route")
        project_conf = root / "domain" / "mri-reconstruction.json"
        project_conf.parent.mkdir(parents=True)
        project_conf.write_text(json.dumps(minimal, ensure_ascii=False), encoding="utf-8")
        route_conf.unlink()
        path, level = discover(legacy_route, "mri-reconstruction")
        expect("回退到项目级配置", path == project_conf and level == "project")
        report = load(legacy_route, "mri-reconstruction", state=state5)
        expect("旧根配置可加载且合法", report.active and report.ok)
        both = root / "no-such-root"
        none_report = load(both, "mri-reconstruction")
        expect("未声明 = 不激活", not none_report.active and none_report.ok)

    if failures:
        print(f"[FAIL] {len(failures)} selftest failures")
        return EXIT_ERROR
    print("[ok] domain_profile selftest")
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RLP domain profile loader")
    parser.add_argument("--selftest", action="store_true")
    sub = parser.add_subparsers(dest="command")
    load_p = sub.add_parser("load", help="load one profile for a route")
    load_p.add_argument("--state", required=True)
    load_p.add_argument("--profile", default=PROFILE_IDS[0] if PROFILE_IDS else "")
    load_p.add_argument("--json", action="store_true")
    check_p = sub.add_parser("check", help="fail closed on a declared-but-invalid profile")
    target = check_p.add_mutually_exclusive_group(required=True)
    target.add_argument("--state")
    target.add_argument("--project")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.command == "load":
        state_path = pathlib.Path(args.state)
        if not state_path.is_file():
            print(f"[env] state 文件不存在：{state_path}", file=sys.stderr)
            return EXIT_ENV
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            print(f"[env] state 不可读：{exc}", file=sys.stderr)
            return EXIT_ENV
        try:
            report = load(state_path.parent, args.profile,
                          state=state if isinstance(state, dict) else None)
        except rlp.AmbiguousStorageRoot as exc:
            print(f"[FAIL] {exc}", file=sys.stderr)
            return EXIT_LAYOUT
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return EXIT_OK if report.ok else EXIT_HARD
    if args.command == "check":
        if args.state:
            state_path = pathlib.Path(args.state)
            if not state_path.is_file():
                print(f"[env] state 文件不存在：{state_path}", file=sys.stderr)
                return EXIT_ENV
            try:
                profiles = [(profile, load(state_path.parent, profile))
                            for profile in PROFILE_IDS]
            except rlp.AmbiguousStorageRoot as exc:
                print(f"[FAIL] {exc}", file=sys.stderr)
                return EXIT_LAYOUT
        else:
            project = pathlib.Path(args.project)
            if not project.is_dir():
                print(f"[env] 项目目录不存在：{project}", file=sys.stderr)
                return EXIT_ENV
            # 用统一的加载器：它会按 config_candidates 找项目级、控制根级和路线级配置。
            # 只探 `<project>/domain/` 会让写在控制根里的配置被当成「未声明」，从而 fail-open。
            profiles = [(profile, load(project, profile)) for profile in PROFILE_IDS]
        declared = [(profile, report) for profile, report in profiles if report.active]
        if not declared:
            print("[ok] 未声明领域 profile：RLP Core 行为")
            return EXIT_OK
        failed = False
        for profile, report in declared:
            for item in report.hard_messages():
                print(f"[FAIL] {item}", file=sys.stderr)
                failed = True
        if failed:
            print("[FAIL] 已声明的领域配置非法：先修复配置，不得当作无领域规则继续",
                  file=sys.stderr)
            return EXIT_HARD
        for profile, report in declared:
            print(f"[ok] {profile}（{report.level}）：{report.config_path}")
        return EXIT_OK
    parser.error("需要子命令或 --selftest")
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())


# ---------------------------------------------------------------------------
# Outcome-claim checks (DP12–DP14): what a result may and may not claim
# ---------------------------------------------------------------------------

def outcome_claim_errors(claim: Any, observation: Any,
                         config: Optional[Dict[str, Any]]) -> List[str]:
    """Analysis helper (DP12–DP14): what a result claim may and may not assert.

    This is a pure analysis helper, not an execution gate: it takes a claim and a
    metric observation and returns the scientific objective-mismatch / false-structure
    / GT-selection violations. It requires no state, receipt, packet or audit artifact.

    ``claim``:  {"metric": <name>, "conclusion": <str>, "model_selection_uses_gt": bool,
                 "structural_recovery": {"structure": <str>, "counts_false_structures": bool}}
    ``observation``: {"metrics": {<name>: <number>, ...}} — the measured values.

    The classic failure this exists for: "the SSL loss went down, therefore the
    reconstruction improved" — and, in wave tasks, "the global NMSE went down, therefore
    the micro-vessels were recovered". Both are objective mismatches, not successes.
    """
    problems: List[str] = []
    if not isinstance(claim, dict) or not isinstance(observation, dict):
        return ["DP12: claim 与 observation 都必须是对象"]
    metrics = (config or {}).get("metrics") or {}
    observation_metrics = observation.get("metrics") if isinstance(
        observation.get("metrics"), dict) else {}
    measurement_domain = [str(item) for item in
                          (metrics.get("measurement_domain") or [])]
    primary = metrics.get("primary") or {}
    primary_name = str(primary.get("name") or "")
    structural_names = [str((item or {}).get("name") or "")
                        for item in (metrics.get("structural") or [])]

    claimed_metric = str(claim.get("metric") or "")
    conclusion = str(claim.get("conclusion") or "")

    # DP12 — a measurement-domain objective cannot claim whole-image improvement.
    # `asserts_image_improvement` is an explicit boolean the reporter declares; the guard
    # never parses prose to decide what a sentence "meant".
    if claimed_metric in measurement_domain and observation_metrics and \
            claim.get("asserts_image_improvement") is True:
        image_metrics = {name: observation_metrics.get(name)
                         for name in ([primary_name] + structural_names) if name}
        improved = [name for name, value in image_metrics.items()
                    if isinstance(value, (int, float))
                    and not isinstance(value, bool) and value < 0]
        if not improved:
            problems.append(
                "DP12: objective mismatch —— 测量域目标改善不能宣称图像重建改善"
                "（ΔL_SSL < 0 ⇏ ΔE_image < 0）；必须作为 R9.O 分析对象")
        elif primary_name and observation_metrics.get(primary_name) is None:
            problems.append(
                "DP12: 结论引用了图像改善但观测中缺少主指标 "
                f"{primary_name}；缺指标只能写 inconclusive")

    # DP13 — a global metric cannot claim structural recovery, and structural recovery
    # must report the false-structure count.
    recovery = claim.get("structural_recovery")
    if isinstance(recovery, dict) and str(recovery.get("structure") or ""):
        if claimed_metric and claimed_metric not in structural_names and \
                claimed_metric == primary_name:
            problems.append(
                "DP13: Lower global NMSE ⇏ Better structure recovery —— 全局指标不得"
                "单独支撑结构恢复结论；必须引用冻结的结构指标")
        if recovery.get("counts_false_structures") is not True:
            problems.append(
                "DP13: 结构恢复结论必须同时报告虚假结构率（幻觉不得计为恢复成功）")

    # DP14 — GT-free model selection boundary at claim time.
    uses_gt = claim.get("model_selection_uses_gt")
    gt_config = (config or {}).get("gt") or {}
    if uses_gt is True and gt_config.get("available") is False:
        problems.append(
            "DP14: 严格 GT-free 项目不得用 GT 做模型选择；该结论只能以 GT-assisted 名义"
            "单独记录，不得进入 GT-free 流程")

    return problems
