"""Bundle only public kit documents; local proposals never enter the wheel."""
from pathlib import Path
import shutil

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithKnowledge(build_py):
    def run(self):
        # build/lib outlives an update, so a file that the new version dropped would be installed again.
        shutil.rmtree(Path(self.build_lib) / "korea_rnd_mcp", ignore_errors=True)
        super().run()
        root = Path(__file__).parent
        target = Path(self.build_lib) / "korea_rnd_mcp" / "knowledge"
        documents = [root / name for name in (
            "README.md", "START_HERE.md", "SKILL.md", "AGENTS.md", "CLAUDE.md"
        )]
        for folder in ("docs", "templates", "prompts", "examples"):
            documents.extend(sorted((root / folder).glob("*.md")))
        for source in documents:
            destination = target / source.relative_to(root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)


setup(cmdclass={"build_py": BuildWithKnowledge})
