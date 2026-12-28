"""The published files agree with each other: links open, and version and tool counts match."""

import asyncio
import os
from pathlib import Path
import re
import tempfile
import tomllib
import unittest

import korea_rnd_mcp
from korea_rnd_mcp.server import create_server


ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = sorted([*ROOT.glob("*.md"), *(p for folder in ("docs", "templates", "prompts", "examples", ".github") for p in (ROOT / folder).rglob("*.md"))])
_LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|(?:src|href)=\"([^\"]+)\"")
_FENCE = re.compile(r"^(```|~~~).*?^\1\s*$", re.MULTILINE | re.DOTALL)


def exact(path: Path) -> bool:
    """Compare spelling and case with the folder listing, because GitHub and Linux tell README.md from readme.md."""
    current = ROOT
    for part in path.relative_to(ROOT).parts:
        if not current.is_dir() or part not in {entry.name for entry in current.iterdir()}:
            return False
        current /= part
    return True


def anchors(document: Path) -> set[str]:
    """Heading anchors the way GitHub writes them; a repeated heading gets -1, -2."""
    found: dict[str, int] = {}
    result = set()
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", _FENCE.sub("", document.read_text(encoding="utf-8-sig")), re.MULTILINE):
        plain = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\- ]", "", plain.lower()).replace(" ", "-")
        count = found.get(slug, 0)
        found[slug] = count + 1
        result.add(f"{slug}-{count}" if count else slug)
    return result


class RepositoryTests(unittest.TestCase):
    def test_internal_links_and_anchors_open(self):
        broken = []
        images = (ROOT / "docs/images").is_dir()  # The source archive leaves the README pictures out.
        for document in DOCUMENTS:
            text = _FENCE.sub("", document.read_text(encoding="utf-8-sig"))
            for match in _LINK.finditer(text):
                target = match[1] or match[2]
                if re.match(r"[a-z][a-z0-9+.-]*:", target, re.IGNORECASE) or (not images and "docs/images/" in target):
                    continue
                name, _, anchor = target.partition("#")
                path = Path(os.path.normpath(document.parent / name)) if name else document  # resolve() would repair a wrong case on Windows
                if not path.is_relative_to(ROOT) or not exact(path):
                    broken.append(f"{document.relative_to(ROOT).as_posix()}: {target}")
                elif anchor and path.suffix == ".md" and anchor not in anchors(path):
                    broken.append(f"{document.relative_to(ROOT).as_posix()}: {target} (no such heading)")
        self.assertEqual(broken, [])

    def test_version_is_the_same_everywhere(self):
        version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        self.assertEqual(korea_rnd_mcp.__version__, version)
        self.assertIn(f"badge/version-{version}-", (ROOT / "README.md").read_text(encoding="utf-8"))
        if (ROOT / "CHANGELOG.md").is_file():
            self.assertEqual(re.search(r"^## (\d+\.\d+\.\d+)", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), re.MULTILINE)[1], version)

    def test_readme_counts_the_tools_the_server_registers(self):
        with tempfile.TemporaryDirectory() as directory:
            tools = asyncio.run(create_server(Path(directory).resolve()).list_tools())
        self.assertIn(f"badge/MCP_tools-{len(tools)}-", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
