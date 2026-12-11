#!/usr/bin/env python3
"""records.py — 记录用的小工具：稳定摘要与「观测必须绑定来源」。

这些都服务同一条科研原则：一个观测要么指向真实的日志、指标或结果文件，要么就不是观测。
它不涉及执行许可、证据等级或事务完整性。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Optional

SOURCE_KEYS = {"kind", "location", "content", "digest"}
SOURCE_KINDS = ("log", "metric", "result")


def text(value: Any) -> bool:
    """非空字符串。"""
    return isinstance(value, str) and bool(value.strip())


def digest(value: Any) -> str:
    """字符串直接取 sha256；其它值先做稳定 JSON 序列化。"""
    payload = value if isinstance(value, str) else json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def bound_source(observation: Any) -> Optional[Dict[str, Any]]:
    """校验 `{kind, location, content, digest}` 形式的来源绑定。

    `digest` 必须等于 `digest(content)`，所以「改写观测内容却沿用旧摘要」会被发现。
    返回 `None` 表示绑定不成立。
    """
    if not isinstance(observation, dict):
        return None
    if set(observation) != SOURCE_KEYS:
        return None
    if not all(text(value) for value in observation.values()):
        return None
    if observation["kind"] not in SOURCE_KINDS:
        return None
    if observation["digest"] != digest(observation["content"]):
        return None
    return {"kind": observation["kind"], "content": observation["content"]}


def selftest() -> int:
    checks = [
        ("字符串摘要稳定", digest("a") == digest("a")),
        ("对象摘要与键序无关", digest({"a": 1, "b": 2}) == digest({"b": 2, "a": 1})),
        ("合法绑定通过", bound_source({"kind": "log", "location": "r.log",
                                       "content": "x", "digest": digest("x")}) is not None),
        ("内容与摘要不符被拒", bound_source({"kind": "log", "location": "r.log",
                                             "content": "x", "digest": digest("y")}) is None),
        ("多余键被拒", bound_source({"kind": "log", "location": "r", "content": "x",
                                     "digest": digest("x"), "extra": 1}) is None),
        ("未知来源类型被拒", bound_source({"kind": "vibes", "location": "r",
                                           "content": "x", "digest": digest("x")}) is None),
    ]
    for name, ok in checks:
        print(("ok   " if ok else "FAIL ") + name)
    failures = [name for name, ok in checks if not ok]
    print(f"selftest: {len(failures)} failure(s)")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(selftest())
