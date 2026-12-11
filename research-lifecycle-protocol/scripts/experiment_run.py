#!/usr/bin/env python3
"""experiment_run.py — 实验编号、结果目录、运行元数据与日志。

它**不是**许可检查器。任何实验都可以直接用项目自己的命令跑；这个脚本只帮助需要编号、
结果路径、运行记录与日志汇总的项目把这几件事做整齐。

设计边界：

- 只阻止会损坏数据的事：覆盖已有运行目录、XID 与已有实验重名、目标命令无法启动。
- 不检查 receipt、预注册、EIG、证据事务、实验等级、GPU 时预算或重试次数。
- 运行记录是「运行事实」，不是科学结论；科学结论写进 Research State。

用法：

    experiment_run.py new  --project . --route F --title "zero-correction sweep"
    experiment_run.py run  F040 --project . --variant e03 -- python train.py --config c.yaml
    experiment_run.py list --project . [--route F]
    experiment_run.py mark F040 <run-id> --status stopped --note "手动停止，显存不足"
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
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCHEMA = "research-lifecycle-protocol/experiment-run@1"
NEW_ROOT = ".research-lifecycle-protocol"
LEGACY_ROOT = ".research-idea-pipeline"
STATUSES = ("planned", "queued", "running", "completed", "failed", "stopped",
            "interrupted", "unknown")
XID_RE = re.compile(r"^([A-Z])(\d{2,4})$")

EXIT_OK = 0
EXIT_PROBLEM = 3
EXIT_ENV = 4


# ---------------------------------------------------------------------------
# 路径：优先新控制根，旧根继续可用，不强制迁移
# ---------------------------------------------------------------------------

def control_root(project: Path) -> Path:
    project = Path(project).expanduser().resolve()
    new = project / NEW_ROOT
    legacy = project / LEGACY_ROOT
    if new.is_dir():
        return new
    if legacy.is_dir():
        # 旧项目不因为升级 RLP 就被要求迁移：继续用旧根读写。
        return legacy
    new.mkdir(parents=True, exist_ok=True)
    (new / "project").mkdir(exist_ok=True)
    return new


def route_root(project: Path, route: str) -> Path:
    return control_root(project) / "routes" / route


def results_root(project: Path, route: str) -> Path:
    """结果目录：项目已有 `results/<route>/` 就用它，否则放在项目根下新建。"""
    project = Path(project).expanduser().resolve()
    for base in (project / "results", project / "experiments"):
        if (base / route).is_dir():
            return base / route
    target = project / "results" / route
    return target


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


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
    """代码版本：commit + dirty 摘要。**不要求先提交 Git。**"""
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


def gpu_hours(started: float, finished: float) -> float:
    """记录实际耗时，供科研效率统计。**不参与任何资格判断。**"""
    return round(max(0.0, finished - started) / 3600.0, 3)


# ---------------------------------------------------------------------------
# 编号
# ---------------------------------------------------------------------------

def existing_experiments(project: Path, route: str) -> Dict[str, Path]:
    """XID → 结果目录。以文件系统为唯一事实来源，不维护第二份登记表。"""
    found: Dict[str, Path] = {}
    for base in (results_root(project, route), Path(project) / "experiments" / route):
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if entry.is_dir() and XID_RE.match(entry.name):
                found.setdefault(entry.name, entry)
    state = route_root(project, route) / "research-state.json"
    if state.is_file():
        try:
            for item in _read_json(state).get("experiments", []) or []:
                xid = item.get("id")
                if isinstance(xid, str) and XID_RE.match(xid):
                    found.setdefault(xid, results_root(project, route) / xid)
        except (OSError, ValueError):
            pass
    return found


def next_xid(project: Path, route: str) -> str:
    """同一前缀内取 max+1。前缀沿用该路线已有实验的写法（旧项目是 X，新路线可以是路线字母）。"""
    existing = existing_experiments(project, route)
    prefixes = {XID_RE.match(name).group(1) for name in existing}
    prefix = route if (not prefixes or route in prefixes) else sorted(prefixes)[0]
    used = [int(XID_RE.match(name).group(2)) for name in existing
            if XID_RE.match(name).group(1) == prefix]
    number = (max(used) + 1) if used else 1
    if number > 9999:
        raise SystemExit(f"[env] 路线 {route} 的 {prefix} 编号已用尽")
    return f"{prefix}{number:03d}"


# ---------------------------------------------------------------------------
# 记录
# ---------------------------------------------------------------------------

def experiment_file(project: Path, route: str, xid: str) -> Path:
    return results_root(project, route) / xid / "experiment.json"


def load_experiment(project: Path, route: str, xid: str) -> Optional[Dict[str, Any]]:
    path = experiment_file(project, route, xid)
    if not path.is_file():
        return None
    try:
        return _read_json(path)
    except ValueError:
        return None


def cmd_new(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    route = args.route
    if not re.fullmatch(r"[A-Z]", route):
        print(f"[env] 路线编号必须是单个大写字母：{route!r}", file=sys.stderr)
        return EXIT_ENV
    xid = args.xid or next_xid(project, route)
    if not XID_RE.match(xid):
        print(f"[env] XID 必须形如 F040：{xid!r}", file=sys.stderr)
        return EXIT_ENV
    directory = results_root(project, route) / xid
    if directory.exists() and not args.reuse:
        print(f"[block] {directory} 已存在：不覆盖已有实验。换一个 XID，或用 --reuse 追加配置。",
              file=sys.stderr)
        return EXIT_PROBLEM
    directory.mkdir(parents=True, exist_ok=True)
    record = load_experiment(project, route, xid) or {
        "_schema": SCHEMA, "id": xid, "route": route, "title": args.title or "",
        "created_at": _now(), "variants": [], "runs": [],
    }
    if args.title:
        record["title"] = args.title
    if args.variant and args.variant not in record["variants"]:
        record["variants"].append(args.variant)
    _write_json(experiment_file(project, route, xid), record)
    known = sorted(existing_experiments(project, route))
    payload = {"xid": xid, "route": route, "directory": str(directory),
               "experiment": str(experiment_file(project, route, xid)),
               "existing_series": known,
               "reuse_hint": ("如果这次只是变体、重试、换机器、补诊断或扩数据集，"
                              f"用 `run {known[-1]} --variant <子实验>` 更符合实验身份语义"
                              if known else "")}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(f"{xid}  {directory}")
        if known and payload["reuse_hint"]:
            print("提示：" + payload["reuse_hint"])
    return EXIT_OK


def _run_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S", time.localtime()) + "-" + secrets.token_hex(2)


def cmd_run(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    xid = args.xid
    route = args.route or xid[0]
    directory = results_root(project, route) / xid
    directory.mkdir(parents=True, exist_ok=True)
    runs_dir = directory / "runs"
    run_id = args.run_id or _run_id()
    run_dir = runs_dir / run_id
    try:
        run_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        print(f"[block] 运行目录已存在：{run_dir}", file=sys.stderr)
        return EXIT_PROBLEM

    command = list(args.command or [])
    record: Dict[str, Any] = {
        "_schema": SCHEMA, "experiment": xid, "route": route, "run_id": run_id,
        "variant": args.variant or "", "status": "running" if command else "planned",
        "started_at": _now(), "command": command, "code": code_state(project),
        "environment": environment(), "seed": args.seed,
        "config": [str(Path(p)) for p in (args.config or [])],
        "checkpoint": {"from": args.resume_from} if args.resume_from else None,
        "logs": {"run": str(run_dir / "run.log")},
        "result_dir": str(run_dir), "notes": [],
    }
    _write_json(run_dir / "run.json", record)
    experiment = load_experiment(project, route, xid)
    if experiment is None:
        experiment = {"_schema": SCHEMA, "id": xid, "route": route, "title": "",
                      "created_at": _now(), "variants": [], "runs": []}
        _write_json(experiment_file(project, route, xid), experiment)
    experiment.setdefault("runs", []).append({"run_id": run_id, "variant": record["variant"],
                                              "status": record["status"]})
    _write_json(experiment_file(project, route, xid), experiment)

    if not command:
        print(f"{xid} {run_id}  planned  {run_dir}")
        return EXIT_OK

    started = time.time()
    log_path = run_dir / "run.log"
    try:
        with log_path.open("w", encoding="utf-8") as log:
            log.write(f"# {_now()} {socket.gethostname()} :: {' '.join(command)}\n")
            log.flush()
            proc = subprocess.run(command, cwd=args.cwd or str(project), stdout=log,
                                  stderr=subprocess.STDOUT)
        status, exit_code = ("completed" if proc.returncode == 0 else "failed"), proc.returncode
    except FileNotFoundError as exc:
        status, exit_code = "failed", None
        log_path.write_text(f"# launch failed: {exc}\n", encoding="utf-8")
        record["notes"].append(f"无法启动：{exc}")
    except KeyboardInterrupt:
        status, exit_code = "interrupted", None
    except OSError as exc:
        status, exit_code = "failed", None
        log_path.write_text(f"# launch failed: {exc}\n", encoding="utf-8")
        record["notes"].append(f"无法启动：{exc}")
    finished = time.time()
    record.update({"status": status, "exit_code": exit_code, "finished_at": _now(),
                   "duration_seconds": round(finished - started, 1),
                   "gpu_hours": gpu_hours(started, finished)})
    _write_json(run_dir / "run.json", record)
    for item in experiment.get("runs", []):
        if item.get("run_id") == run_id:
            item["status"] = status
    _write_json(experiment_file(project, route, xid), experiment)
    print(f"{xid} {run_id}  {status}  {run_dir}")
    return EXIT_OK if status == "completed" else EXIT_PROBLEM


def cmd_list(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    routes = [args.route] if args.route else sorted(
        {p.name for p in (control_root(project) / "routes").glob("*") if p.is_dir()} |
        {p.name for p in (Path(project) / "results").glob("*") if p.is_dir()})
    rows: List[Dict[str, Any]] = []
    for route in routes:
        for xid, directory in sorted(existing_experiments(project, route).items()):
            experiment = load_experiment(project, route, xid) or {}
            runs = []
            runs_dir = directory / "runs"
            if runs_dir.is_dir():
                for run_dir in sorted(runs_dir.iterdir()):
                    record = run_dir / "run.json"
                    if not record.is_file():
                        continue
                    try:
                        value = _read_json(record)
                    except ValueError:
                        continue
                    runs.append({"run_id": value.get("run_id", run_dir.name),
                                 "variant": value.get("variant", ""),
                                 "status": value.get("status", "unknown"),
                                 "command": " ".join(value.get("command") or []),
                                 "gpu_hours": value.get("gpu_hours")})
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
        print(f"{row['xid']}  {row['title'] or '(无标题)'}  {row['directory']}")
        for sub in row["sub_experiments"]:
            print(f"    子实验 {sub['sub']:<10s} 运行 {sub['runs']} 次  {'/'.join(sub['status'])}")
        for run in row["runs"]:
            print(f"    {run['run_id']}  {run['status']:11s} {run['variant']:8s} {run['command'][:60]}")
    return EXIT_OK


def cmd_mark(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    xid, route = args.xid, args.route or args.xid[0]
    run_dir = results_root(project, route) / xid / "runs" / args.run_id
    record_path = run_dir / "run.json"
    if not record_path.is_file():
        print(f"[env] 没有这次运行：{record_path}", file=sys.stderr)
        return EXIT_ENV
    record = _read_json(record_path)
    if args.status not in STATUSES:
        print(f"[env] 状态必须是 {', '.join(STATUSES)}", file=sys.stderr)
        return EXIT_ENV
    record["status"] = args.status
    if args.note:
        record.setdefault("notes", []).append(args.note)
    record["updated_at"] = _now()
    _write_json(record_path, record)
    print(f"{xid} {args.run_id} -> {args.status}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# 自检：无外部依赖，验证记录语义与防覆盖
# ---------------------------------------------------------------------------

def selftest() -> int:
    import tempfile
    checks: List[tuple] = []
    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "proj"
        project.mkdir()
        (project / "results" / "F").mkdir(parents=True)
        (project / "results" / "F" / "F003").mkdir()
        checks.append(("已存在的数字不重复发放", next_xid(project, "F") == "F004"))
        rc = cmd_new(argparse.Namespace(project=str(project), route="F", title="t",
                                        xid=None, variant=None, reuse=False, json=True))
        checks.append(("新建实验返回 0", rc == EXIT_OK))
        checks.append(("实验记录落在结果目录",
                       (project / "results" / "F" / "F004" / "experiment.json").is_file()))
        rc = cmd_new(argparse.Namespace(project=str(project), route="F", title="dup",
                                        xid="F003", variant=None, reuse=False, json=True))
        checks.append(("同名 XID 被拒绝而不是覆盖", rc == EXIT_PROBLEM))
        rc = cmd_run(argparse.Namespace(project=str(project), xid="F004", route=None,
                                        run_id="r1", variant="e01", seed=1, config=None,
                                        resume_from=None, cwd=None, json=True,
                                        command=[sys.executable, "-c", "print('ok')"]))
        run_dir = project / "results" / "F" / "F004" / "runs" / "r1"
        checks.append(("运行成功记为 completed", rc == EXIT_OK))
        checks.append(("运行记录带状态与退出码",
                       _read_json(run_dir / "run.json")["status"] == "completed"))
        checks.append(("日志写入 run.log", (run_dir / "run.log").is_file()))
        rc = cmd_run(argparse.Namespace(project=str(project), xid="F004", route=None,
                                        run_id="r2", variant="e01", seed=1, config=None,
                                        resume_from=None, cwd=None, json=True,
                                        command=[sys.executable, "-c", "raise SystemExit(7)"]))
        checks.append(("失败运行记为 failed 且保留目录",
                       rc == EXIT_PROBLEM and (run_dir.parent / "r2" / "run.json").is_file()))
        rc = cmd_run(argparse.Namespace(project=str(project), xid="F004", route=None,
                                        run_id="r2", variant="e01", seed=None, config=None,
                                        resume_from=None, cwd=None, json=True,
                                        command=[sys.executable, "-c", "print(1)"]))
        checks.append(("重复 run id 被拒绝，不覆盖旧记录", rc == EXIT_PROBLEM))
        rc = cmd_run(argparse.Namespace(project=str(project), xid="F004", route=None,
                                        run_id="r3", variant="e02", seed=None, config=None,
                                        resume_from="F002/runs/x/model.pt", cwd=None,
                                        json=True, command=[]))
        record = _read_json(project / "results" / "F" / "F004" / "runs" / "r3" / "run.json")
        checks.append(("预登记运行记 planned", record["status"] == "planned"))
        checks.append(("checkpoint 来源被记录",
                       record["checkpoint"] == {"from": "F002/runs/x/model.pt"}))
        checks.append(("缺命令也能记录，后面再填", rc == EXIT_OK))
        listing = cmd_list(argparse.Namespace(project=str(project), route="F", json=True))
        checks.append(("list 返回 0", listing == EXIT_OK))
    failures = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(("ok   " if ok else "FAIL ") + name)
    print(f"selftest: {len(failures)} failure(s)")
    return 0 if not failures else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="实验编号、结果目录、运行元数据与日志")
    sub = parser.add_subparsers(dest="command_name", required=True)

    new = sub.add_parser("new", help="分配 XID 并准备结果目录")
    new.add_argument("--project", default=".")
    new.add_argument("--route", required=True)
    new.add_argument("--title", default="")
    new.add_argument("--xid", default=None, help="显式指定 XID（已存在则拒绝）")
    new.add_argument("--variant", default=None)
    new.add_argument("--reuse", action="store_true", help="允许向已有目录追加变体")
    new.add_argument("--json", action="store_true")
    new.set_defaults(func=cmd_new)

    run = sub.add_parser("run", help="记录并启动一次运行")
    run.add_argument("xid")
    run.add_argument("--project", default=".")
    run.add_argument("--route", default=None)
    run.add_argument("--run-id", default=None)
    run.add_argument("--variant", default="")
    run.add_argument("--seed", type=int, default=None)
    run.add_argument("--config", action="append", default=[])
    run.add_argument("--resume-from", default=None)
    run.add_argument("--cwd", default=None)
    run.add_argument("--json", action="store_true")
    run.add_argument("command", nargs="*", default=[],
                     help="留空只登记；真实命令写在 `--` 之后")
    run.set_defaults(func=cmd_run)

    listing = sub.add_parser("list", help="列出实验与运行")
    listing.add_argument("--project", default=".")
    listing.add_argument("--route", default=None)
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=cmd_list)

    mark = sub.add_parser("mark", help="更新一次运行的状态")
    mark.add_argument("xid")
    mark.add_argument("run_id")
    mark.add_argument("--project", default=".")
    mark.add_argument("--route", default=None)
    mark.add_argument("--status", required=True, choices=STATUSES)
    mark.add_argument("--note", default=None)
    mark.set_defaults(func=cmd_mark)

    sub.add_parser("selftest", help="无外部依赖自检").set_defaults(func=lambda _a: selftest())
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # `--` 之前是记录参数，之后是被启动的真实命令。手工切分比 REMAINDER 稳：
    # REMAINDER 会把 `--variant` 之类的参数一起吞掉。
    command: List[str] = []
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    args = build_parser().parse_args(argv)
    args.command = command or getattr(args, "command", []) or []
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
