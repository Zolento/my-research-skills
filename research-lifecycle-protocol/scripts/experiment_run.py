#!/usr/bin/env python3
"""experiment_run.py — 实验编号、运行记录与结果目录的**可选**辅助工具。

它**不是**许可检查器，也不是科研执行的必经入口。项目原有命令可以直接跑：

    python train.py --config configs/X73.yaml

这个脚本只把三件事做整齐：新实验编号分配、已有实验定位、每次运行一条独立记录。

设计边界：

- 只阻止会损坏数据的事：覆盖已有运行目录、XID 与其他路线冲突、目标命令无法启动、
  路径参数非法（`..`、绝对路径、分隔符）。
- 不检查 receipt、预注册、EIG、证据事务、实验等级、GPU 时预算或重试次数。
- 运行记录是「运行事实」，不是科学结论；科学结论写进 Research State。

编号语义（v3.0）：

- 实验编号一律 `X<n>`：`X1`、`X9`、`X40`、`X73`、`X10000`；保留历史零填充写法
  （`X040`）但新编号默认不补零。
- 路线（A/D/F）是**独立**编号空间，绝不出现在实验编号里。
- 历史遗留的 `F040` 这类名字仍可读取与续用，但工具不再生成同类新名字。

用法：

    experiment_run.py new  --project . --route D --title "zero-correction sweep"
    experiment_run.py run  X73 --project . --route D --variant F3 -- python train.py
    experiment_run.py list --project . [--route D]
    experiment_run.py mark X73 <run-id> --project . --route D --status stopped --note "..."
    experiment_run.py selftest
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import rlp_paths

SCHEMA = "research-lifecycle-protocol/experiment-run@1"
STATUSES = ("planned", "queued", "running", "completed", "failed", "stopped",
            "interrupted", "unknown")

#: 编号口径与 layout_guard / rlp_paths 共用一份，避免多套正则各自漂移。
XID_RE = rlp_paths.XID_RE
LEGACY_XID_RE = rlp_paths.LEGACY_XID_RE
ROUTE_RE = rlp_paths.ROUTE_RE      # 已排除 X：X 只用于实验编号
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

EXIT_OK = 0
EXIT_PROBLEM = 3
EXIT_ENV = 4


class StorageError(RuntimeError):
    """控制根不可用（歧义或损坏）。按环境错误处理，不抛裸异常。"""


# ---------------------------------------------------------------------------
# 编号
# ---------------------------------------------------------------------------

def xid_number(name: str) -> Optional[int]:
    """编号的数字部分。`X040` 与 `X40` 数字等价，但名称各自保留。"""
    return rlp_paths.parse_xid(name)


def is_experiment_id(name: str) -> bool:
    return rlp_paths.parse_xid(name) is not None


def _padded(names: Sequence[str]) -> bool:
    """项目历史是否使用零填充（`X040`）。新编号沿用该书写习惯。"""
    padded = [name for name in names if XID_RE.match(name)
              and XID_RE.match(name).group(1).startswith("0")]
    return bool(padded) and len(padded) * 2 >= len(names)


def format_xid(number: int, padded: bool = False) -> str:
    return f"X{number:03d}" if padded else f"X{number}"


# ---------------------------------------------------------------------------
# 路径：新旧控制根都直接用，不迁移
# ---------------------------------------------------------------------------

def control_root(project: Path, create: bool = False) -> Path:
    """控制根：只有旧根就直接用旧根。**只读操作不得创建任何目录。**"""
    project = Path(project).expanduser().resolve()
    report = rlp_paths.runtime_status(project)
    status = report["status"]
    if status in (rlp_paths.RUNTIME_STATUS_AMBIGUOUS, rlp_paths.RUNTIME_STATUS_INVALID):
        raise StorageError(str(report["reason"]))
    if report["new_root_exists"]:
        return Path(report["new_root"])
    if report["legacy_root_exists"]:
        # 旧项目不因为升级 RLP 就被要求迁移：继续用旧根读写。
        return Path(report["legacy_root"])
    if not create:
        return Path(report["new_root"])
    root = Path(report["new_root"])
    (root / "project").mkdir(parents=True, exist_ok=True)
    return root


def route_root(project: Path, route: str, create: bool = False) -> Path:
    return control_root(project, create=create) / "routes" / route


#: 任何情况下都不允许把运行记录写进去的地方。
_FORBIDDEN_RESULT_ROOTS = ("experiments", ".research-lifecycle-protocol",
                          ".research-idea-pipeline")


def _forbidden_result_target(project: Path, route: str, real: Path) -> Optional[str]:
    """`real` 是否是禁止写入的位置；是就返回原因。"""
    def inside(path: Path) -> bool:
        return real == path or str(real).startswith(str(path) + os.sep)

    for name in _FORBIDDEN_RESULT_ROOTS:
        if inside(project / name):
            return f"{project / name}（代码/控制目录）"
    # 其他路线的结果目录：一个实验的运行记录不能落到另一个实验的目录里。
    routes = project / "results"
    if routes.is_dir() and not routes.is_symlink():
        for entry in routes.iterdir():
            if entry.is_dir() and entry.name != route and inside(entry):
                return f"{entry}（另一条路线的结果目录）"
    return None


def results_root(project: Path, route: str) -> Path:
    """结果目录：`<project>/results/<route>`。

    默认是项目内的 `results/<route>`。项目**明确**把 `results` 或 `results/<route>`
    指到外部数据盘是允许的：外部结果存储不是非法运行环境。
    仍然拒绝写入代码目录（`experiments/`）、控制根，以及其他路线/实验的目录。
    """
    project = Path(project).expanduser().resolve()
    # 逐级检查：`results` 本身也可能被换成符号链接，只看叶子目录会被绕过。
    for candidate in (project / "results", project / "results" / route):
        if not candidate.is_symlink():
            continue
        real = candidate.resolve()
        reason = _forbidden_result_target(project, route, real)
        if reason:
            raise StorageError(
                f"结果目录是符号链接且指向不可写位置：{candidate} -> {real}；"
                f"拒绝原因：{reason}")
    return project / "results" / route


def results_dir(project: Path, route: str, name: str) -> Path:
    """该实验的结果目录：`results/<route>/<name>/`。

    选择顺序（先精确、后等价，绝不由排序决定身份）：

    1. 同名目录 `X40/` —— 精确身份，直接复用；
    2. 明确的 slug 归属 `X40-slug/`、`X40_slug/`（头部就是该编号）—— 唯一时复用；
    3. 数字等价目录 `X040/`、`X040-old/` —— 唯一时复用；
    4. 以上都不唯一 → 报歧义并列出候选，不静默挑一个。

    永远不会返回 `experiments/` 或控制根——那两处只是身份登记，不是结果存放地。
    """
    root = results_root(project, route)
    plain = root / name
    if plain.exists():
        return plain
    if not root.is_dir():
        return plain
    number = xid_number(name)
    slug: List[Path] = []
    numeric: List[Path] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        head = re.split(r"[-_]", entry.name, maxsplit=1)[0]
        if entry.name == name:
            continue
        if head == name:
            slug.append(entry)
        elif xid_number(head) == number:
            numeric.append(entry)
    if slug:
        if len(slug) > 1:
            raise StorageError(
                f"实验 {name} 有多个 slug 结果目录："
                + "、".join(str(item) for item in slug)
                + "；请把运行记录写到哪一个说清楚（改目录名或指定编号）")
        return slug[0]
    if numeric:
        if len(numeric) > 1:
            raise StorageError(
                f"实验 {name} 有多个数字等价的历史结果目录："
                + "、".join(str(item) for item in numeric)
                + "；它们可能是不同身份，按编号无法唯一确定，请先确认归属")
        return numeric[0]
    return plain


def experiments_root(project: Path, route: str) -> Path:
    """实验代码目录。只读取，不写入运行结果。"""
    return Path(project).expanduser().resolve() / "experiments" / route


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def _write_json(path: Path, value: Any) -> None:
    """原子写：每次写入独立临时文件，同目录内 `os.replace`。

    固定 `.tmp` 名字在并发下会让两个进程互相踩，这里用 `mkstemp` 生成唯一名字。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _git(project: Path, *args: str) -> Optional[str]:
    try:
        proc = subprocess.run(["git", *args], cwd=str(project), capture_output=True,
                              text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def code_state(project: Path) -> Dict[str, Any]:
    """代码版本：commit + dirty 摘要。**不要求先提交 Git。**

    dirty 时保存 diff 摘要与文件名，便于事后追溯；不生成签发哈希，也不阻断调试。
    """
    commit = _git(project, "rev-parse", "HEAD")
    if commit is None:
        return {"available": False, "reason": "not a git repository"}
    status = _git(project, "status", "--porcelain") or ""
    diff = _git(project, "diff", "--stat", "HEAD") or ""
    return {"available": True, "commit": commit,
            "dirty": bool(status.strip()),
            "dirty_files": status.splitlines()[:40],
            "diff_stat": diff.splitlines()[-1] if diff.strip() else ""}


def environment() -> Dict[str, Any]:
    """环境元数据。只作记录，**不构成运行资格**。"""
    info: Dict[str, Any] = {"host": socket.gethostname(), "python": platform.python_version(),
                            "platform": platform.platform()}
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            proc = subprocess.run([smi, "--query-gpu=index,name,memory.total",
                                   "--format=csv,noheader"], capture_output=True,
                                  text=True, timeout=10)
            if proc.returncode == 0:
                info["gpus"] = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.SubprocessError):
            pass
    return info


def wall_time_hours(started: float, finished: float) -> float:
    """墙钟时长（小时）。**不是 GPU hours**：CPU 命令、多卡、异步提交都会偏。"""
    return round(max(0.0, finished - started) / 3600.0, 3)


# ---------------------------------------------------------------------------
# 扫描与解析
# ---------------------------------------------------------------------------

def _scan(project: Path, route: str) -> Dict[str, Path]:
    """一条路线上已存在的实验编号 → 路径。只扫实验身份相关路径。

    文件也算已占用：一个名叫 `X1` 的普通文件不能既挡路又不被编号器看见。
    """
    found: Dict[str, Path] = {}
    for base in (results_root(project, route), experiments_root(project, route),
                 route_root(project, route) / "experiments"):
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            name = entry.name
            candidate = name if is_experiment_id(name) else None
            if candidate is None:
                # XID-slug：`X73-zero-correction` / `X073-zero`
                head = re.split(r"[-_]", name, maxsplit=1)[0]
                candidate = head if is_experiment_id(head) else None
            if candidate:
                found.setdefault(candidate, entry)
    return found


def routes_in(project: Path) -> List[str]:
    project = Path(project).expanduser().resolve()
    names = set()
    for base in (project / "results", project / "experiments"):
        if base.is_dir():
            names |= {p.name for p in base.iterdir() if p.is_dir() and ROUTE_RE.match(p.name)}
    control = control_root(project)
    if (control / "routes").is_dir():
        names |= {p.name for p in (control / "routes").iterdir()
                  if p.is_dir() and ROUTE_RE.match(p.name)}
    return sorted(names)


def _state_experiments(project: Path, route: str) -> Dict[str, str]:
    """Research State 里登记过的实验编号（含只有状态、没有结果目录的实验）。"""
    found: Dict[str, str] = {}
    state = route_root(project, route) / "research-state.json"
    if not state.is_file():
        return found
    try:
        payload = _read_json(state)
    except (OSError, ValueError):
        return found
    for item in payload.get("experiments", []) or []:
        xid = item.get("id") if isinstance(item, dict) else None
        if isinstance(xid, str) and is_experiment_id(xid) and str(item.get("route") or route) == route:
            found.setdefault(xid, "state")
    return found


def existing_experiments(project: Path, route: str) -> Dict[str, Path]:
    """一条路线上所有已占用编号（目录 + 状态登记）。"""
    found = _scan(project, route)
    for xid in _state_experiments(project, route):
        found.setdefault(xid, results_root(project, route) / xid)
    return found


def known_numbers(project: Path, route: Optional[str] = None) -> Dict[int, List[Tuple[str, str]]]:
    """数字 → [(route, 实际名称)]。零填充不同名但数字相同的编号都算已占用。"""
    used: Dict[int, List[Tuple[str, str]]] = {}
    routes = [route] if route else routes_in(project)
    for name in routes:
        for xid in existing_experiments(project, name):
            number = xid_number(xid)
            if number is not None:
                used.setdefault(number, []).append((name, xid))
    return used


def next_xid(project: Path, route: str, scope: str = "route") -> str:
    """分配下一个 `X<n>`。数字已占用（含零填充写法）就跳过，绝不复用。

    `scope="route"`：每条路线各自编号（新项目默认）。
    `scope="project"`：全项目连续编号（沿用 SSDU-theorem 这类已有项目的既有习惯）。
    作用域不靠推断：由项目约定或用户显式选择。
    """
    used = known_numbers(project, None if scope == "project" else route)
    number = (max(used) + 1) if used else 1
    if number > 99999:
        raise SystemExit(f"[env] 路线 {route} 的实验编号已用尽")
    pool = (existing_experiments(project, route) if scope != "project" else
            {xid: path for name in routes_in(project)
             for xid, path in existing_experiments(project, name).items()})
    padded = _padded(list(pool))
    candidate = format_xid(number, padded)
    while xid_number(candidate) in used:                     # 理论上不会发生，保证不复用
        number += 1
        candidate = format_xid(number, padded)
    return candidate


class XidError(RuntimeError):
    """编号解析失败：未知编号或多路线同名。"""


def resolve_identity(project: Path, xid: str, route: Optional[str] = None
                     ) -> Tuple[str, str]:
    """把 XID 解析成 (route, 历史实际名称)。

    **只回答「这是哪个实验」。** 身份可能来自 Research State、代码目录或控制根登记，
    那些位置都不是结果目录；写运行时用 :func:`results_dir` 决定写到哪里。

    XID 首字母**不是**路线。用户显式给了 route 就用它；否则只在唯一归属时自动选择，
    多路线同名就报歧义，绝不猜，也绝不新建 `Route X`。数字等价（`X40` = `X040`）
    定位到历史实际目录，不再另建一个。
    """
    if not is_experiment_id(xid):
        raise XidError(f"编号必须形如 X73（历史 F040 仍可读写）：{xid!r}")
    legacy = LEGACY_XID_RE.match(xid)
    if legacy and route and xid[0] != route:
        raise XidError(f"{xid} 是 Route {xid[0]} 的历史编号，不属于 Route {route}")
    number = xid_number(xid)
    matches: List[Tuple[str, Path, str]] = []
    candidates = [route] if route else routes_in(project)
    for name in candidates:
        if not ROUTE_RE.match(name):
            raise XidError(f"路线编号必须是单个大写字母：{name!r}")
        found = existing_experiments(project, name)
        if xid in found:
            matches.append((name, found[xid], xid))
            continue
        same = sorted(entry for entry in found if xid_number(entry) == number)
        if len(same) > 1:
            raise XidError(f"路线 {name} 上有多个数字等价的编号：{'、'.join(same)}；"
                           "先确认哪一个才是该实验")
        if same:
            matches.append((name, found[same[0]], same[0]))
    if route and not matches:
        raise XidError(f"路线 {route} 上没有实验 {xid}")
    if not matches:
        raise XidError(f"没有找到实验 {xid}；新建实验请用 `new`，不要用 `run`")
    if len(matches) > 1:
        where = "、".join(f"Route {name}" for name, _, _ in matches)
        raise XidError(f"实验 {xid} 同时存在于 {where}；请用 --route 指定归属")
    route_name, _found, stored = matches[0]
    return route_name, stored


def experiment_file(project: Path, route: str, xid: str) -> Path:
    return results_dir(project, route, xid) / "experiment.json"


def load_experiment(project: Path, route: str, xid: str) -> Optional[Dict[str, Any]]:
    path = experiment_file(project, route, xid)
    if not path.is_file():
        return None
    try:
        return _read_json(path)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------

def _require_route(route: str) -> Optional[int]:
    if not ROUTE_RE.match(route or ""):
        print(f"[env] 路线编号必须是单个大写字母：{route!r}", file=sys.stderr)
        return EXIT_ENV
    return None


def cmd_new(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    if _require_route(args.route) is not None:
        return EXIT_ENV
    scope = getattr(args, "scope", "route") or "route"
    if scope not in ("route", "project"):
        print(f"[env] --scope 只能是 route 或 project：{scope!r}", file=sys.stderr)
        return EXIT_ENV
    if scope == "project":
        # project scope 下编号要全项目唯一，扫描与创建必须在同一段短时互斥里完成，
        # 否则两条路线并发自动分配会各建一个同号目录。只锁分配这一段，不锁训练。
        with _record_lock(project / "results", ".xid.lock"):
            return _new_locked(args, project, scope)
    return _new_locked(args, project, scope)


def _new_locked(args: argparse.Namespace, project: Path, scope: str) -> int:
    existing = existing_experiments(project, args.route)
    series = sorted(existing, key=lambda name: (xid_number(name) or 0, name))
    xid = args.xid or next_xid(project, args.route, scope)
    if not is_experiment_id(xid):
        print(f"[env] 编号必须形如 X73（历史 F040 仍可读写）：{xid!r}", file=sys.stderr)
        return EXIT_ENV
    number = xid_number(xid)
    if LEGACY_XID_RE.match(xid) and xid not in existing:
        print(f"[env] {xid} 是历史字母编号：只能续用已存在的实验，新编号必须是 X<n>",
              file=sys.stderr)
        return EXIT_ENV
    # 同一身份已经以任何形式存在（state 登记、代码目录、控制根、结果目录）时，
    # 不允许再「新建」一次：那是同一个科学实验，应该直接 run。
    if xid in existing and not args.reuse:
        print(f"[block] 实验 {xid} 已存在（Route {args.route}）：直接 "
              f"`run {xid} --route {args.route}`，不要重复新建", file=sys.stderr)
        return EXIT_PROBLEM
    # 同一路线内，编号只要在任何来源出现过（state / 代码目录 / 控制根 / 结果目录），
    # 它就是一个已存在的实验身份，不能再被「新建」成另一个科学实验。
    same_route = [name for name in existing_experiments(project, args.route)
                  if xid_number(name) == number and name != xid]
    if same_route:
        other = same_route[0]
        print(f"[env] Route {args.route} 上 {other} 已占用数字 {number}："
              f"请直接复用 `run {other} --route {args.route}`，不要新建同号实验",
              file=sys.stderr)
        return EXIT_ENV
    # 别的路线用同一数字：route scope 下合法（只是解析时要带 --route）；
    # project scope 下编号全项目唯一，必须挡住，否则就出现了重复编号。
    cross_route = [f"{route_name}:{other}"
                   for entry in known_numbers(project, None).get(number, [])
                   if entry[0] != args.route for route_name, other in [entry]]
    if scope == "project" and cross_route:
        owner = cross_route[0]
        print(f"[block] project scope 下编号全项目唯一：X{number} 已属于 {owner}。"
              f"直接 `run {owner.split(':')[1]} --route {owner.split(':')[0]}`，"
              "或换一个未使用的编号", file=sys.stderr)
        return EXIT_PROBLEM
    # 编号分配与目录创建之间可能被别的进程插队：冲突就重新扫描并再分配，
    # 不用分布式服务，也不设次数上限式的“配额”，只是保证编号唯一。
    directory = results_root(project, args.route) / xid
    if args.xid:
        try:
            directory.mkdir(parents=True, exist_ok=args.reuse)
        except FileExistsError:
            print(f"[block] {directory} 已存在：不覆盖已有实验。换一个编号，或用 --reuse 追加。",
                  file=sys.stderr)
            return EXIT_PROBLEM
        except (OSError, StorageError) as exc:
            print(f"[env] 无法创建结果目录：{exc}", file=sys.stderr)
            return EXIT_ENV
    else:
        for _attempt in range(100):
            try:
                directory.mkdir(parents=True, exist_ok=False)
                break
            except FileExistsError:
                xid = next_xid(project, args.route, scope)
                directory = results_root(project, args.route) / xid
            except (OSError, StorageError) as exc:
                print(f"[env] 无法创建结果目录：{exc}", file=sys.stderr)
                return EXIT_ENV
        else:
            print("[env] 编号一直被别人抢走；重试一次即可（不是配额限制）", file=sys.stderr)
            return EXIT_ENV
    record = load_experiment(project, args.route, xid) or {
        "_schema": SCHEMA, "id": xid, "route": args.route,
        "created_at": _now(), "title": "", "notes": [],
    }
    if args.title:
        record["title"] = args.title
    _write_json(experiment_file(project, args.route, xid), record)

    payload = {"xid": xid, "route": args.route, "directory": str(directory),
               "experiment": str(directory / "experiment.json"),
               "scope": scope, "existing_series": series,
               "also_numbered_elsewhere": cross_route}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(f"{xid}  Route {args.route}  {directory}")
    return EXIT_OK


def _run_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S", time.localtime()) + "-" + secrets.token_hex(4)


def _record_lock(directory: Path, name: str = ".mark.lock"):
    """短时互斥（本机 fcntl）。不跨机器，也不覆盖整个训练过程。

    `cmd_mark` 用它保护一次记录更新；`cmd_new` 在 project scope 下复用它保护
    「扫描编号 + 创建目录」这一小段，保证同一文件系统上不同路线不会拿到同一编号。
    """
    import contextlib
    import fcntl

    @contextlib.contextmanager
    def locked():
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / name).open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
    return locked()


def _publish_record(run_dir: Path, record: Dict[str, Any]) -> None:
    """在运行目录锁内写回记录，保留运行期间的人工状态与人工备注。

    训练不持锁：只有「读磁盘 → 合并 → 原子写」这一小段在锁内。
    """
    with _record_lock(run_dir):
        try:
            on_disk = _read_json(run_dir / "run.json")
        except (OSError, ValueError):
            on_disk = {}
        if isinstance(on_disk, dict):
            manual = on_disk.get("status")
            known = [note for note in on_disk.get("notes") or []
                     if note not in record["notes"]]
            record["notes"] = list(record["notes"]) + known
            if manual and manual != record["status"] and manual in (
                    "stopped", "interrupted", "failed"):
                # 人工终态优先保留，但进程退出事实也写进记录，不伪装成同一件事。
                record["manual_status"] = manual
                record["notes"].append(
                    f"进程状态为 {record['status']}"
                    f"（exit_code={record.get('exit_code')}），人工标记为 {manual}；两者都保留")
                record["status"] = manual
            elif manual == "completed" and record["status"] != "completed":
                record["manual_status"] = manual
        _write_json(run_dir / "run.json", record)


def _check_run_id(run_id: str) -> bool:
    return bool(RUN_ID_RE.match(run_id)) and run_id not in (".", "..")


def cmd_run(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    try:
        route, stored = resolve_identity(project, args.xid, args.route)
    except XidError as exc:
        print(f"[env] {exc}", file=sys.stderr)
        return EXIT_ENV
    xid = stored
    # 身份可能来自 state / 代码目录 / 控制根登记；结果一律写到结果目录。
    directory = results_dir(project, route, stored)
    run_id = args.run_id or _run_id()
    if not _check_run_id(run_id):
        print(f"[env] Run ID 只能包含字母、数字、点、下划线、短横线：{run_id!r}", file=sys.stderr)
        return EXIT_ENV
    runs_dir = directory / "runs"
    run_dir = runs_dir / run_id
    try:
        runs_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[env] 无法创建运行目录：{exc}", file=sys.stderr)
        return EXIT_ENV
    try:
        run_dir.mkdir(exist_ok=False)
    except FileExistsError:
        print(f"[block] 运行目录已存在：{run_dir}", file=sys.stderr)
        return EXIT_PROBLEM

    command = list(args.command or [])
    record: Dict[str, Any] = {
        "_schema": SCHEMA, "experiment": xid, "route": route, "run_id": run_id,
        "variant": args.variant or "", "status": "starting" if command else "planned",
        "started_at": _now(), "command": command, "code": code_state(project),
        "environment": environment(), "seed": args.seed,
        "config": [str(Path(p)) for p in (args.config or [])],
        "checkpoint": {"from": args.resume_from} if args.resume_from else None,
        "logs": {"run": str(run_dir / "run.log")},
        "result_dir": str(run_dir), "notes": [],
        "pid": None, "host": socket.gethostname(),
    }
    _write_json(run_dir / "run.json", record)
    if not (directory / "experiment.json").is_file():
        _write_json(directory / "experiment.json", {
            "_schema": SCHEMA, "id": xid, "route": route, "title": "",
            "created_at": _now(), "notes": []})

    if not command:
        print(f"{xid} {run_id}  planned  {run_dir}")
        return EXIT_OK

    started = time.time()
    log_path = run_dir / "run.log"
    try:
        with log_path.open("w", encoding="utf-8") as log:
            log.write(f"# {_now()} {socket.gethostname()} :: {' '.join(command)}\n")
            log.flush()
            child = subprocess.Popen(command, cwd=args.cwd or str(project), stdout=log,
                                     stderr=subprocess.STDOUT)
            record["pid"] = child.pid
            record["status"] = "running"
            _publish_record(run_dir, record)
            returncode = child.wait()
        status, exit_code = ("completed" if returncode == 0 else "failed"), returncode
    except FileNotFoundError as exc:
        status, exit_code = "failed", None
        log_path.write_text(f"# launch failed: {exc}\n", encoding="utf-8")
        record["notes"].append(f"无法启动：{exc}")
    except KeyboardInterrupt:
        try:
            child.terminate()
            child.wait(timeout=10)
        except (NameError, OSError, subprocess.TimeoutExpired):
            pass
        status, exit_code = "interrupted", None
    except OSError as exc:
        status, exit_code = "failed", None
        log_path.write_text(f"# launch failed: {exc}\n", encoding="utf-8")
        record["notes"].append(f"无法启动：{exc}")
    finished = time.time()
    record.update({"status": status, "exit_code": exit_code, "finished_at": _now(),
                   "duration_seconds": round(finished - started, 1),
                   "wall_time_hours": wall_time_hours(started, finished)})
    # 运行期间可能有人 `mark` 过这次运行：在锁内合并，两个事实都保留，互相不覆盖。
    _publish_record(run_dir, record)
    final_status = record["status"]
    print(f"{xid} {run_id}  {final_status}  {run_dir}")
    # 退出码跟最终记录一致：人工叫停或失败不被报成 0（同步命令结束 ≠ 训练成功完成）。
    return EXIT_OK if final_status in ("completed", "planned") else EXIT_PROBLEM


def _process_alive(pid: Any, host: Any) -> Optional[bool]:
    """本机上进程是否还在。跨机或信息不足时返回 None（= 无法确定）。"""
    if not isinstance(pid, int) or pid <= 0:
        return None
    if host and host != socket.gethostname():
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def _runs_of(directory: Path) -> List[Dict[str, Any]]:
    runs: List[Dict[str, Any]] = []
    runs_dir = directory / "runs"
    if not runs_dir.is_dir():
        return runs
    for run_dir in sorted(runs_dir.iterdir()):
        record = run_dir / "run.json"
        if not record.is_file():
            runs.append({"run_id": run_dir.name, "variant": "", "status": "unknown",
                         "command": "", "duration_seconds": None, "wall_time_hours": None,
                         "note": "目录存在但缺少 run.json（启动中断）"})
            continue
        try:
            value = _read_json(record)
        except (OSError, ValueError):
            runs.append({"run_id": run_dir.name, "variant": "", "status": "unknown",
                         "command": "", "duration_seconds": None, "wall_time_hours": None,
                         "note": "run.json 不可读"})
            continue
        if not isinstance(value, dict):
            continue
        status = value.get("status") or "unknown"
        note = ""
        if status in ("running", "starting"):
            alive = _process_alive(value.get("pid"), value.get("host"))
            if alive is False:
                status, note = "unknown", "进程已不在，终态未知（可用 mark 补记）"
            elif alive is None:
                # 跨主机或没有 pid：只能报告最后记录的状态，不声称它还在跑。
                note = (f"最后记录状态（{value.get('host') or '未知主机'}，本机无法核实）；"
                        "同步命令结束不等于训练完成")
        runs.append({"run_id": value.get("run_id") or run_dir.name,
                     "variant": value.get("variant") or "",
                     "status": status,
                     "command": " ".join(value.get("command") or []),
                     "duration_seconds": value.get("duration_seconds"),
                     "wall_time_hours": value.get("wall_time_hours"),
                     "note": note})
    return runs


def cmd_list(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    if args.route is not None and _require_route(args.route) is not None:
        return EXIT_ENV
    routes = [args.route] if args.route else routes_in(project)
    rows: List[Dict[str, Any]] = []
    for route in routes:
        for xid, directory in sorted(existing_experiments(project, route).items()):
            experiment = load_experiment(project, route, xid) or {}
            runs = _runs_of(directory)
            subs: Dict[str, List[Dict[str, Any]]] = {}
            for run in runs:
                subs.setdefault(run["variant"] or "-", []).append(run)
            rows.append({"route": route, "xid": xid, "title": experiment.get("title", ""),
                         "directory": str(directory), "runs": runs,
                         "sub_experiments": [
                             {"sub": name, "runs": len(items),
                              "status": sorted({item["status"] for item in items})}
                             for name, items in sorted(subs.items())]})
    if args.json:
        print(json.dumps({"_schema": SCHEMA, "experiments": rows}, ensure_ascii=False, indent=2))
        return EXIT_OK
    if not rows:
        print("没有实验记录")
        return EXIT_OK
    for row in rows:
        print(f"{row['xid']}  Route {row['route']}  {row['title'] or '(无标题)'}")
        for sub in row["sub_experiments"]:
            print(f"    子实验 {sub['sub']:<10s} 运行 {sub['runs']} 次  {'/'.join(sub['status'])}")
        for run in row["runs"]:
            extra = f"  ({run['note']})" if run.get("note") else ""
            print(f"    {run['run_id']}  {str(run['status']):11s} "
                  f"{str(run['variant']):8s} {run['command'][:60]}{extra}")
    return EXIT_OK


def cmd_mark(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    if args.status not in STATUSES:
        print(f"[env] 状态必须是 {', '.join(STATUSES)}", file=sys.stderr)
        return EXIT_ENV
    try:
        route, stored = resolve_identity(project, args.xid, args.route)
    except XidError as exc:
        print(f"[env] {exc}", file=sys.stderr)
        return EXIT_ENV
    if not _check_run_id(args.run_id):
        print(f"[env] Run ID 非法：{args.run_id!r}", file=sys.stderr)
        return EXIT_ENV
    directory = results_dir(project, route, stored)
    record_path = directory / "runs" / args.run_id / "run.json"
    if not record_path.is_file():
        print(f"[env] 没有这次运行：{record_path}", file=sys.stderr)
        return EXIT_ENV
    with _record_lock(record_path.parent):
        record = _read_json(record_path)
        started = record.get("pid") is not None or record.get("exit_code") is not None
        if args.status in ("completed", "failed") and not started:
            print(f"[env] 这次运行从未真正启动（没有进程也没有退出码），不能标记为 "
                  f"{args.status}；请用 planned / stopped / interrupted / unknown",
                  file=sys.stderr)
            return EXIT_ENV
        record["status"] = args.status
        if args.note:
            record.setdefault("notes", []).append(args.note)
        record["updated_at"] = _now()
        _write_json(record_path, record)
    print(f"{stored} {args.run_id} -> {args.status}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def selftest() -> int:
    checks: List[Tuple[str, bool]] = []
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "proj"
        project.mkdir()
        (project / "results" / "D").mkdir(parents=True)

        checks.append(("新项目分配 X1 而不是 F001",
                       next_xid(project, "D") == "X1"))
        checks.append(("X040 与 X40 数字等价",
                       xid_number("X040") == 40 == xid_number("X40")))
        (project / "results" / "D" / "X40").mkdir()
        checks.append(("已占用的数字 40 不再发放（含零填充写法）",
                       xid_number(next_xid(project, "D")) == 41))

        rc = cmd_new(argparse.Namespace(project=str(project), route="D", title="t",
                                        xid=None, reuse=False, json=True))
        checks.append(("new 返回 0", rc == EXIT_OK))
        checks.append(("编号是 X 前缀",
                       (project / "results" / "D" / "X41" / "experiment.json").is_file()))

        rc = cmd_run(argparse.Namespace(project=str(project), xid="X41", route="D",
                                        run_id="r1", variant="F3", seed=1, config=None,
                                        resume_from=None, cwd=None, json=True,
                                        command=[sys.executable, "-c", "print('ok')"]))
        run_dir = project / "results" / "D" / "X41" / "runs" / "r1"
        checks.append(("运行成功记为 completed", rc == EXIT_OK))
        checks.append(("运行记录带墙钟时长",
                       _read_json(run_dir / "run.json")["status"] == "completed"
                       and "wall_time_hours" in _read_json(run_dir / "run.json")))
        checks.append(("日志写入 run.log", (run_dir / "run.log").is_file()))

        rc = cmd_run(argparse.Namespace(project=str(project), xid="X999", route="D",
                                        run_id="r9", variant="F3", seed=None, config=None,
                                        resume_from=None, cwd=None, json=True,
                                        command=[sys.executable, "-c", "print(1)"]))
        checks.append(("未知编号不会被 run 静默创建", rc == EXIT_ENV))
        checks.append(("也不产生 Route X",
                       not (project / "results" / "X").exists()))

        rc = cmd_mark(argparse.Namespace(project=str(project), xid="X41", route=None,
                                         run_id="r1", status="stopped", note="occlum"))
        checks.append(("mark 自动解析到 Route D", rc == EXIT_OK))

        (project / "results" / "F" / "X41").mkdir(parents=True)
        rc = cmd_run(argparse.Namespace(project=str(project), xid="X41", route=None,
                                        run_id="r2", variant="", seed=None, config=None,
                                        resume_from=None, cwd=None, json=True, command=[]))
        checks.append(("多路线同名编号报歧义而不是乱选", rc == EXIT_ENV))

        rc = cmd_run(argparse.Namespace(project=str(project), xid="X41", route="D",
                                        run_id="../escape", variant="", seed=None,
                                        config=None, resume_from=None, cwd=None, json=True,
                                        command=[]))
        checks.append(("带分隔符的 Run ID 被拒绝", rc == EXIT_ENV))

    failures = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(("ok   " if ok else "FAIL ") + name)
    print(f"selftest: {len(failures)} failure(s)")
    return 0 if not failures else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="实验编号、运行记录与结果目录（可选辅助）")
    sub = parser.add_subparsers(dest="command_name", required=True)

    new = sub.add_parser("new", help="分配 X<n> 并准备比较目录（真正的新实验系列才用）")
    new.add_argument("--project", default=".")
    new.add_argument("--route", required=True)
    new.add_argument("--title", default="")
    new.add_argument("--xid", default=None, help="显式指定 XID")
    new.add_argument("--reuse", action="store_true", help="允许向已有目录追加")
    new.add_argument("--scope", choices=("route", "project"), default="route",
                     help="编号作用域：route=每路线各自编号（默认）；"
                          "project=全项目连续编号（沿用已有项目习惯）")
    new.add_argument("--json", action="store_true")
    new.set_defaults(func=cmd_new)

    run = sub.add_parser("run", help="为已有实验记录并启动一次运行")
    run.add_argument("xid")
    run.add_argument("--project", default=".")
    run.add_argument("--route", default=None, help="XID 在多路线同名时必填")
    run.add_argument("--run-id", default=None)
    run.add_argument("--variant", default="", help="子实验名（F0、F3、T1…）")
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("--config", action="append", default=[])
    run.add_argument("--resume-from", default=None)
    run.add_argument("--cwd", default=None)
    run.add_argument("--json", action="store_true")
    run.add_argument("command", nargs="*", default=[],
                     help="留空只登记；真实命令写在 `--` 之后")
    run.set_defaults(func=cmd_run)

    listing = sub.add_parser("list", help="按实验系列汇总运行")
    listing.add_argument("--project", default=".")
    listing.add_argument("--route", default=None)
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=cmd_list)

    mark = sub.add_parser("mark", help="更新一次运行的状态")
    mark.add_argument("xid")
    mark.add_argument("run_id")
    mark.add_argument("--project", default=".")
    mark.add_argument("--route", default=None)
    mark.add_argument("--status", required=True)
    mark.add_argument("--note", default=None)
    mark.set_defaults(func=cmd_mark)

    sub.add_parser("selftest", help="自检").set_defaults(func=lambda _a: selftest())
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command: List[str] = []
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    args = build_parser().parse_args(argv)
    args.command = command or getattr(args, "command", []) or []
    try:
        return args.func(args)
    except StorageError as exc:
        print(f"[env] {exc}", file=sys.stderr)
        return EXIT_ENV


if __name__ == "__main__":
    raise SystemExit(main())
