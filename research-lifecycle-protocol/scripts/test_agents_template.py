#!/usr/bin/env python3
"""test_agents_template.py — 项目 `AGENTS.project.md` 模板的离线回归测试。

覆盖任务书要求：

* 模板可直接复制为项目根 `AGENTS.md`，占位符可填；
* 用户硬约束完整保留，旧执行门禁词不作为现行要求出现；
* MRI 受管章节由 `mri_training.py sync-agents` 注入，幂等且不破坏项目自撰规则；
* `AGENTS.md` 再长也不触发布局违规（无体积硬门禁）。

全部使用合成项目与轻量命令，不访问网络，不占用 GPU。
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
TEMPLATE = SCRIPTS.parent / "templates" / "AGENTS.project.md"

BEGIN = "<!-- BEGIN RLP MRI TRAINING -->"
END = "<!-- END RLP MRI TRAINING -->"

#: 用户明确要求保留的硬约束（出现即视为保留）。
HARD_CONSTRAINTS = (
    "未经用户明确授权不自动多 seed",
    "禁止隐式 CSM 能量补偿",
    "禁止擅自裁剪缩放",
    "MRI 通用训练规范",
    "Val 选模指标",
    "论文工作不引入 RLP 之外的 Skill",
)

#: 旧 RSI/RLP 执行门禁词：模板不得把它们写成现行要求。
FORBIDDEN_GATE_TERMS = ("收据", "EIG", "AALG", "PEIG", "签发", "签批", "执行授权")


def run(script: str, *args: str, cwd: pathlib.Path) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(SCRIPTS))
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args],
                          cwd=str(cwd), capture_output=True, text=True, env=env)


def fill_placeholders(text: str) -> str:
    return re.sub(r"<[^>\n]+>", "项目取值", text)


class TemplateFileTests(unittest.TestCase):
    def test_template_has_the_required_stable_name(self) -> None:
        self.assertTrue(TEMPLATE.is_file())
        self.assertFalse((TEMPLATE.parent / "AGENTS.md").exists(),
                         "模板不得命名为 AGENTS.md，否则会被运行时当作指令自动加载")

    def test_hard_constraints_are_present(self) -> None:
        text = TEMPLATE.read_text(encoding="utf-8")
        for needle in HARD_CONSTRAINTS:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_no_legacy_execution_gates_as_current_requirements(self) -> None:
        text = TEMPLATE.read_text(encoding="utf-8")
        for needle in FORBIDDEN_GATE_TERMS:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)

    def test_no_fixed_size_rules_in_template(self) -> None:
        """模板不应承载任何字节/行数/章节数限制或体量豁免。"""
        text = TEMPLATE.read_text(encoding="utf-8")
        for needle in ("10 KB", "20 KB", "6.6 KB", "字节上限", "行数上限", "章节数"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, text)

    def test_copies_to_project_root_with_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "proj"
            root.mkdir()
            agents = root / "AGENTS.md"
            shutil.copy2(TEMPLATE, agents)
            text = fill_placeholders(agents.read_text(encoding="utf-8"))
            agents.write_text(text, encoding="utf-8")
            for needle in ("## 8. 项目配置", "未填写不视为已授权"):
                with self.subTest(needle=needle):
                    self.assertIn(needle, text)
            self.assertNotIn("<绝对路径>", text)
            self.assertNotIn("<填写>", text)


class ManagedSectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name) / "proj"
        self.root.mkdir()
        shutil.copy2(TEMPLATE, self.root / "AGENTS.md")
        # 项目自撰的自定义规则，注入受管段后必须保留。
        (self.root / "AGENTS.md").write_text(
            (self.root / "AGENTS.md").read_text(encoding="utf-8")
            + "\n# CUSTOM-RULE-MARKER\n本项目约定保留这条自定义规则。\n",
            encoding="utf-8")
        self.agents = self.root / "AGENTS.md"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def sync(self) -> subprocess.CompletedProcess:
        return run("mri_training.py", "sync-agents", str(self.root), cwd=self.root)

    def test_injects_managed_section_and_keeps_custom_rules(self) -> None:
        proc = self.sync()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        text = self.agents.read_text(encoding="utf-8")
        self.assertEqual(text.count(BEGIN), 1)
        self.assertEqual(text.count(END), 1)
        self.assertIn("# CUSTOM-RULE-MARKER", text)
        self.assertIn("本项目约定保留这条自定义规则。", text)
        self.assertIn("## 8. 项目配置", text)

    def test_sync_is_idempotent(self) -> None:
        self.assertEqual(self.sync().returncode, 0)
        after_first = self.agents.read_bytes()
        proc = self.sync()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.agents.read_bytes(), after_first)
        text = self.agents.read_text(encoding="utf-8")
        self.assertEqual(text.count(BEGIN), 1, "重复同步不得产生第二段受管块")

    def test_audit_passes_before_and_after_injection(self) -> None:
        for label, when in (("before", "before"), ("after", "after")):
            if when == "after":
                self.assertEqual(self.sync().returncode, 0)
            proc = run("layout_guard.py", "audit", "--root", str(self.root), cwd=self.root)
            with self.subTest(label=label):
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                codes = [line for line in proc.stdout.splitlines() if "AGENTS-1" in line]
                self.assertEqual(codes, [])

    def test_long_agents_md_is_not_a_layout_violation(self) -> None:
        self.assertEqual(self.sync().returncode, 0)
        with open(self.agents, "a", encoding="utf-8") as handle:
            handle.write("\n\n" + "项目补充约定。" * 4000)
        proc = run("layout_guard.py", "audit", "--root", str(self.root), "--json",
                   cwd=self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout[proc.stdout.index("{"):proc.stdout.rindex("}") + 1])
        self.assertNotIn("AGENTS-1", payload.get("by_code", {}))


if __name__ == "__main__":
    unittest.main()
