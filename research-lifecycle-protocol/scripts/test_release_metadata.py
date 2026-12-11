#!/usr/bin/env python3
"""test_release_metadata.py — one release version, declared consistently everywhere.

The released version must be visible in the same place for the tag, the skill metadata, both
READMEs, the changelog and the release notes. This test exists because a previous cycle shipped a
tag whose SKILL.md and component README disagreed, and because a later fix changed behaviour
without changing the version, so `v2.3.3` and `main` claimed the same number for different code.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = ROOT.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


def declared_version() -> str:
    text = (ROOT / 'SKILL.md').read_text(encoding='utf-8')
    match = re.search(r'metadata:\s*\n(?:.*\n)*?\s*version:\s*"([^"]+)"', text)
    if not match:                                    # tolerate key order changes
        match = re.search(r'version:\s*"([^"]+)"', text)
    return match.group(1) if match else ''


class TestReleaseMetadata(unittest.TestCase):

    def test_the_skill_declares_a_semantic_version(self):
        version = declared_version()
        self.assertRegex(version, SEMVER)

    def test_both_readmes_agree_with_the_skill(self):
        """The repository root README is checked only when this copy sits inside the repository.

        An installed skill (e.g. `~/.agents/skills/research-lifecycle-protocol`) has no repository
        root, and a release check must not fail there.

        v3.0 起组件 README 只描述能力，不再重复发行号；发行号的权威位置是 SKILL.md
        frontmatter、根 README、CHANGELOG 与 docs/releases/。因此「两边一致」在这里验的是
        **不冲突**：组件 README 不得写一个与 SKILL.md 不同的发行号（历史事故正是两者
        声明了不同版本），根 README 必须写出当前版本。
        """
        version = declared_version()
        self.assertRegex(version, SEMVER)
        component_readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        claimed = {match.lstrip('v') for match in
                   re.findall(r'\bv?\d+\.\d+\.\d+\b', component_readme)}
        self.assertEqual(claimed - {version}, set(),
                         f'component README claims a version other than {version}: '
                         f'{sorted(claimed - {version})}')
        root_readme = REPO / 'README.md'
        if root_readme.is_file():
            self.assertIn(f'当前为 **{version}**', root_readme.read_text(encoding='utf-8'))
        else:
            self.skipTest('installed copy: no repository root README to cross-check')

    def test_the_changelog_and_release_notes_cover_the_version(self):
        version = declared_version()
        changelog = ROOT / 'CHANGELOG.md'
        notes = ROOT / 'docs' / 'releases' / f'v{version}.md'
        self.assertTrue(changelog.is_file(), 'CHANGELOG.md is required for a release')
        self.assertTrue(notes.is_file(), f'docs/releases/v{version}.md is required')
        self.assertIn(version, changelog.read_text(encoding='utf-8'))
        heading = notes.read_text(encoding='utf-8').splitlines()[0]
        self.assertIn(version, heading)

    def test_no_document_claims_a_different_current_version(self):
        version = declared_version()
        for path in (REPO / 'README.md', ROOT / 'README.md', ROOT / 'SKILL.md'):
            if not path.is_file():
                continue
            text = path.read_text(encoding='utf-8')
            for match in re.finditer(r'当前(?:正式)?版本[^\n]{0,40}', text):
                self.assertIn(version, match.group(0), f'{path.name}: {match.group(0)}')

    def test_a_registry_version_is_not_silently_invented(self):
        """Schema and protocol ids keep their own versioning and must not track the release."""
        registry = json.loads((ROOT / 'preset-registry.json').read_text(encoding='utf-8'))
        self.assertEqual(registry['schema_version'], '0.1')
        # v3.0 删除了 evidence-outcome-contract.md；`...@1` 协议标识现在由
        # references/identity-and-compatibility.md 冻结并解释：它是数据契约，不随发行号走。
        identity = (ROOT / 'references' / 'identity-and-compatibility.md').read_text(
            encoding='utf-8')
        self.assertIn('research-idea-pipeline/research-state@1', identity)
        self.assertIn('冻结为不透明协议标识', identity)
        version = declared_version()
        for protocol_id in re.findall(r'research-idea-pipeline/[a-z-]+@\d+', identity):
            self.assertNotIn(version, protocol_id,
                             f'a protocol id must not embed the release version: {protocol_id}')

    def test_the_release_tag_points_exactly_at_the_verified_release_commit(self):
        """A released tag must point **at** the verified release commit, not merely at an ancestor.

        `--is-ancestor` would also accept a tag left on some earlier commit of the same branch,
        which is precisely the "tag behind main" drift this check exists to prevent. Before the
        tag is created the check is reported as skipped; it activates by itself once the tag
        exists, so no test ever creates a tag.

        The identity `tag == HEAD` is a property of the **release branch**. On a development
        branch or worktree HEAD advances by design, so the check keeps the release invariant
        (`tag == refs/heads/main`, and `main` is an ancestor of HEAD) and applies the exact
        `tag == HEAD` rule on `main` itself.
        """
        version = declared_version()
        tag = f'research-lifecycle-protocol/v{version}'
        if not subprocess.run(['git', 'tag', '-l', tag], cwd=str(REPO), capture_output=True,
                              text=True).stdout.strip():
            self.skipTest(f'{tag} does not exist yet (release not tagged)')
        tagged = subprocess.run(['git', 'rev-parse', f'{tag}^{{}}'], cwd=str(REPO),
                                capture_output=True, text=True).stdout.strip()
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=str(REPO),
                              capture_output=True, text=True).stdout.strip()
        main = subprocess.run(['git', 'rev-parse', 'refs/heads/main'], cwd=str(REPO),
                              capture_output=True, text=True).stdout.strip()
        branch = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=str(REPO),
                                capture_output=True, text=True).stdout.strip()
        if branch == 'main':
            self.assertEqual(tagged, head,
                             f'{tag} must point at the verified release commit {head[:8]}, '
                             f'not {tagged[:8]}')
        def main_version():
            shown = subprocess.run(['git', 'show', 'refs/heads/main:research-lifecycle-protocol/SKILL.md'],
                                   cwd=str(REPO), capture_output=True, text=True)
            found = re.search(r'version:\s*"([^"]+)"', shown.stdout or '')
            return found.group(1) if found else ''

        if main:
            if tagged != main:
                # A development branch may legitimately sit on an *older* release line while main
                # has moved on to a newer one. That is lag, not the "tag behind main" drift this
                # check exists to prevent; the drift case is a tag that is not an ancestor of main.
                newer = main_version()
                behind = subprocess.run(['git', 'merge-base', '--is-ancestor', tagged, main],
                                        cwd=str(REPO), capture_output=True, text=True)
                if newer and newer != version and behind.returncode == 0:
                    self.skipTest(f'development branch declares {version} while main releases '
                                  f'{newer}: this tag is an older release line, not drift')
                self.assertEqual(tagged, main,
                                 f'{tag} must be the main release commit (main={main[:8]}, '
                                 f'tag={tagged[:8]})')
        if branch != 'main':
            ancestor = subprocess.run(['git', 'merge-base', '--is-ancestor', tagged, head],
                                      cwd=str(REPO), capture_output=True, text=True)
            self.assertEqual(ancestor.returncode, 0,
                             f'development branch must be based on the released commit '
                             f'{tagged[:8]}')


if __name__ == '__main__':
    unittest.main()
