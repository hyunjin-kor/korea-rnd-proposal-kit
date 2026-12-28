"""Explicit workspace boundaries and packaged writing knowledge."""
from hashlib import sha256
from pathlib import Path
import json
import posixpath
import re
import shutil
import threading
from unicodedata import category, normalize

from . import audits


def knowledge_root() -> Path:
    packaged = Path(__file__).parent / "knowledge"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[2]
    if (source / "SKILL.md").is_file():
        return source
    raise RuntimeError("Packaged writing guides are missing; reinstall the package.")


def catalog() -> list[str]:
    root = knowledge_root()
    files = [p for p in root.glob("*.md") if p.name in {
        "README.md", "START_HERE.md", "SKILL.md", "AGENTS.md", "CLAUDE.md"
    }]
    for folder in ("docs", "templates", "prompts", "examples"):
        files.extend((root / folder).glob("*.md"))
    return sorted(p.relative_to(root).as_posix() for p in files)


def guide(document: str) -> str:
    if document not in catalog():
        raise ValueError("Choose an exact document path from proposal_guide().")
    return (knowledge_root() / document).read_text(encoding="utf-8-sig")


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _same_name(name: str) -> str:
    """Windows ignores case, and files named on a Mac keep Hangul as separate letters."""
    return normalize("NFC", name).casefold()


class Workspace:
    TEXT_SUFFIXES = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".svg"}
    SOURCE_SUFFIXES = {".hwp", ".hwpx", ".pdf", ".md", ".txt", ".csv", ".xlsx", ".docx"}
    FORMAT_HELP = "Supported: HWP, HWPX, PDF, XLSX, DOCX, CSV, MD, TXT. Ask the user to save XLS as XLSX, DOC as DOCX, and slides or pictures as PDF."

    def __init__(self, root: Path):
        self.root = root.expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError("Workspace must be an existing folder. Create it before connecting MCP.")
        self._write_lock = threading.Lock()

    def path(self, value: str, *, output: bool = False) -> Path:
        outside = f"Path must be inside the configured workspace, {self.root}. Files elsewhere have to be copied into it first, for example into <project>/sources/."
        path = Path(value).expanduser()
        # Resolving \\server\share already makes Windows connect to that server, so a foreign share is refused before it is touched.
        if path.drive.startswith("\\\\") and path.drive.casefold() != self.root.drive.casefold():
            raise ValueError(outside)
        path = (self.root / path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError(outside)
        relative = path.relative_to(self.root)
        if any(p.startswith(".") for p in relative.parts):
            raise ValueError("Hidden files and settings are outside document tool scope.")
        if output and "sources" in {p.lower() for p in relative.parts}:
            raise ValueError("sources/ contains preserved originals; choose output/ or a work file.")
        # NTFS would save "2-2: 내용.md" into a hidden stream of an empty file called "2-2".
        if output and re.search(r'[<>:"|?*\x00-\x1f]', "".join(relative.parts)):
            raise ValueError('A file name cannot contain < > : " | ? * or a line break; use a hyphen instead.')
        if not path.exists() and (stored := self._stored(relative)) != path:
            return self.path(str(stored), output=output)
        return path

    def _stored(self, relative: Path) -> Path:
        """The same path in the spelling the disk has: names from a Mac look alike but keep Hangul as separate letters."""
        found = self.root
        for part in relative.parts:
            step = found / part
            if not step.exists() and found.is_dir():
                step = next((p for p in found.iterdir() if normalize("NFC", p.name) == normalize("NFC", part)), step)
            found = step
        return found

    def new_output(self, value: str) -> Path:
        path = self.path(value, output=True)
        if path.exists():
            raise ValueError("Output already exists; choose a new versioned filename.")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def write(self, value: str, content: str, expected_sha256: str = "", edits: list[dict] | None = None) -> dict:
        with self._write_lock:
            return self._write(value, content, expected_sha256, edits or [])

    def _edited(self, path: Path, edits: list[dict]) -> str:
        """The text of a work file with every old_text, which has to stand in it exactly once, replaced by its new_text."""
        if not path.exists():
            raise ValueError(f"No such file: {path.name}. Send the text of a new file as content.")
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"{path.name} is not UTF-8; send its whole text as content.") from None
        line_end, problems = "\r\n" if "\r\n" in text else "\n", []
        for number, edit in enumerate(edits):
            if not isinstance(edit, dict) or set(edit) != {"old_text", "new_text"} or not all(isinstance(words, str) for words in edit.values()) or not edit["old_text"]:
                problems.append(f"edits[{number}] needs old_text, the words now in the file, and new_text.")
                continue
            old, new = (edit[key].replace("\r\n", "\n").replace("\n", line_end) for key in ("old_text", "new_text"))
            if (count := text.count(old)) == 1:
                text = text.replace(old, new)
            else:
                problems.append(f"edits[{number}]: “{edit['old_text'][:60]}” " + ("is not in the file; copy the words from proposal_read_file." if not count else f"stands in the file {count} times; add the words before or after it."))
        if problems:
            raise ValueError("Nothing was changed. " + " ".join(problems))
        return text

    def _write(self, value: str, content: str, expected_sha256: str, edits: list[dict]) -> dict:
        path = self.path(value, output=True)
        if path.suffix.lower() not in self.TEXT_SUFFIXES:
            raise ValueError("Text writing supports Markdown, TXT, CSV, JSON, YAML and SVG only.")
        if bool(content) == bool(edits):
            raise ValueError("Give content, the whole text of the file, or edits=[{old_text, new_text}] to change single places; one of the two.")
        # An edit names the words it replaces, so it needs no hash to be sure of them.
        if path.exists() and (expected_sha256 or not edits) and digest(path) != expected_sha256:
            raise ValueError("Read the current file and supply its SHA256 before replacing it.")
        if edits:
            content = self._edited(path, edits)
        if len(content.encode("utf-8")) > 2_000_000:
            raise ValueError("Write one document section at a time (maximum 2 MB).")
        name = path.name.casefold()
        if name in {audits.STAMP_FILE.casefold(), audits.FINAL_FILE.casefold()}:
            raise ValueError(f"{path.name} is a result of proposal_audit_task_cards or proposal_audit_final; run the audit instead of writing it.")
        if name == "project_state.json":
            if not path.exists():
                raise ValueError("proposal_create_project makes PROJECT_STATE.json.")
            old, new = audits.load_json(path, "PROJECT_STATE"), json.loads(content)
            if not isinstance(new, dict) or any(new.get(key) != value for key, value in old.items() if key not in {"topic", "status"}):
                raise ValueError("In PROJECT_STATE.json only topic and status may change; use proposal_add_sources for new files.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
        return {"path": str(path), "sha256": digest(path), "bytes": path.stat().st_size}

    def create(self, name: str, topic: str, mode: str, sources: list[str]) -> dict:
        # Any folder name the user can make in Explorer, such as [신규] R&D 과제(1차); path() refuses the characters Windows does.
        if not 1 <= len(name) <= 80 or name.startswith((" ", ".", "~")) or name.endswith((" ", ".")) or any(c in "/\\" or category(c)[0] == "C" for c in name):
            raise ValueError('Project name: one folder name of 1–80 characters without / \\ < > : " | ? *, not starting with a space, . or ~ and not ending with a space or a dot.')
        if mode not in {"real", "fictional"}:
            raise ValueError("mode must be real or fictional; use fictional only when requested.")
        with self._write_lock:
            return self._create(name, topic, mode, sources)

    def _create(self, name: str, topic: str, mode: str, sources: list[str]) -> dict:
        destination = self.path(name, output=True)
        if destination.is_file() or (destination / "PROJECT_STATE.json").exists():
            raise ValueError("Project exists; read HANDOFF.md to resume instead.")
        # A folder the user prepared is taken over: its files stay as they are, and those in its sources/ are recorded.
        kept = destination / "sources"
        present = sorted(p for p in kept.rglob("*") if p.is_file() and not any(part.startswith((".", "~$")) for part in p.relative_to(kept).parts))
        copies = self._targets(kept, self._sources(sources))
        for folder in ("sources", "output", "figures"):
            (destination / folder).mkdir(parents=True, exist_ok=True)
        self._copy(copies)

        def seed(file: str, text: str) -> str:
            """Write a starting file unless there is one, and return the hash of the unwritten template."""
            data = text.encode("utf-8")
            if not (destination / file).exists():
                (destination / file).write_bytes(data)
            return sha256(data).hexdigest()

        seeds = {}
        for source in (knowledge_root() / "templates").glob("*.md"):
            if source.name == "HANDOFF.md":
                continue
            content = source.read_text(encoding="utf-8-sig")
            def resource_link(match):
                relative = posixpath.normpath("templates/" + match[1])
                return "](proposal://kit/" + relative + ")" if relative in catalog() else match[0]
            content = re.sub(r"\]\(([^()]+\.md)\)", resource_link, content)
            if mode == "fictional":
                content = "> 작성 모드: 가상 데이터 완성 예시. 실제 정보 확인 규칙과 구별하여 일관된 가상 원장으로 모든 적용 항목을 채운다. SKILL과 docs/FILLED_EXAMPLE.md를 우선 적용한다.\n\n" + content
            seeds[source.name] = seed(source.name, content)
        readable = [p for p in present if p.suffix.lower() in self.SOURCE_SUFFIXES] + [target for _, target in copies if target not in present]
        manifest = [{"file": p.relative_to(destination).as_posix(), "sha256": digest(p)} for p in readable]
        for file, data in ((audits.CARDS_FILE, audits.SEED_CARDS), (audits.BUDGET_FILE, audits.SEED_BUDGET)):
            seed(file, json.dumps(data, ensure_ascii=False, indent=1))
        state = {"topic": topic, "mode": mode, "status": "자료 분석 전", "sources": manifest, "gate": 1, "seed_sha256": seeds}
        seed("HANDOFF.md",
             f"# 작업 인계\n\n주제: {topic}\n\n작성 모드: {'가상 데이터 완성 예시' if mode == 'fictional' else '실제 과제 초안'}\n\n"
             f"{audits.HANDOFF_START} sources/의 역할·버전과 실제 읽은 범위를 먼저 확인한다.\n\n"
             "다음: SKILL.md → REFERENCE_ANALYSIS → REFERENCE_PROFILE → RESEARCH·DATA_REQUEST(실제 과제) → SECTION_PLAN → TASK_CARDS.json → PLAN 순서로 진행한다.\n"
             "자료를 받으면 proposal_add_sources로 sources/에 넣고 docs/WORKFLOW.md의 받은 자료 반영 순서를 따른다.\n"
             "본문은 proposal_audit_task_cards를 통과한 뒤에 양식에 넣고, 완료 보고는 proposal_audit_final 결과로 한다.\n"
             "이 폴더의 Markdown은 작업 기록이며 최종 계획서에 일괄 첨부하지 않는다.\n")
        # Written last: a folder without it is unfinished, and the same call can be repeated.
        (destination / "PROJECT_STATE.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        visible = {key: value for key, value in state.items() if key != "seed_sha256"}
        if unread := [p.relative_to(destination).as_posix() for p in present if p.suffix.lower() not in self.SOURCE_SUFFIXES]:
            visible["not_registered"] = {"files": unread, "reason": self.FORMAT_HELP}
        if mode == "real":
            visible["next_data"] = "Leave each missing fact as [확인필요: D01 …] and list it in DATA_REQUEST.md; add files the user sends with proposal_add_sources."
        return {"project": str(destination), **visible, "next": "Read SKILL.md, docs/REFERENCE_ANALYSIS.md and docs/TASK_CARDS.md with proposal_guide, inspect sources, fill REFERENCE_PROFILE.md, REQUIREMENTS.md, PROJECT_BRIEF.md and SECTION_PLAN.md (plus RESEARCH.md for a real project or FIELD_MAP.md for a fictional one), write TASK_CARDS.json, BUDGET.json and PLAN.md, review them with prompts/DEPTH_REVIEW_PROMPT.md into DEPTH_REVIEW.md, then run proposal_audit_task_cards before entering body text."}

    def _sources(self, sources: list[str]) -> list[Path]:
        inputs = [self.path(p) for p in sources]
        if missing := [p.relative_to(self.root).as_posix() for p in inputs if not p.is_file()]:
            raise ValueError(f"No such file in the workspace: {', '.join(missing)}. List the folder with proposal_read_file to check the name.")
        if unsupported := [p.name for p in inputs if p.suffix.lower() not in self.SOURCE_SUFFIXES]:
            raise ValueError(f"Not a supported source: {', '.join(unsupported)}. {self.FORMAT_HELP}")
        if len({_same_name(p.name) for p in inputs}) != len(inputs):
            raise ValueError("Source filenames must be distinct.")
        return inputs

    def _targets(self, kept: Path, inputs: list[Path]) -> list[tuple[Path, Path]]:
        """Where each file goes. An original already in sources/ is never replaced; the same bytes count as copied, so a failed call can be repeated."""
        present = {_same_name(p.name): p for p in kept.iterdir()} if kept.is_dir() else {}
        pairs = [(p, p if kept in p.parents else present.get(_same_name(p.name), kept / p.name)) for p in inputs]
        if clashes := [p.name for p, target in pairs if target != p and target.exists() and not (target.is_file() and digest(target) == digest(p))]:
            raise ValueError(f"Already in sources/: {', '.join(clashes)}. Rename the newer file, for example with a date, and keep both.")
        return pairs

    @staticmethod
    def _copy(pairs: list[tuple[Path, Path]]) -> None:
        """Copy every file or none."""
        made = []
        try:
            for source, target in pairs:
                if target.exists():
                    continue
                with source.open("rb") as reader, target.open("xb") as writer:
                    made.append(target)
                    shutil.copyfileobj(reader, writer)
        except BaseException:
            for target in made:
                target.unlink(missing_ok=True)
            raise

    def add_sources(self, name: str, sources: list[str]) -> dict:
        """Copy files the user sent after the project began into sources/ and record their hashes; a file already put there is only recorded."""
        project = self.path(name)
        state_path = project / "PROJECT_STATE.json"
        if not state_path.is_file():
            raise ValueError("Not a project folder; create it with proposal_create_project first.")
        if not sources:
            raise ValueError("Give at least one file.")
        inputs = self._sources(sources)
        with self._write_lock:
            copies = self._targets(project / "sources", inputs)
            state = audits.load_json(state_path, "PROJECT_STATE")
            recorded = {item["file"] for item in state.get("sources") or []}
            if again := [source.name for source, target in copies if target.relative_to(project).as_posix() in recorded]:
                raise ValueError(f"Already recorded in PROJECT_STATE.json: {', '.join(again)}.")
            self._copy(copies)
            added = [{"file": target.relative_to(project).as_posix(), "sha256": digest(target)} for _, target in copies]
            state["sources"] = list(state.get("sources") or []) + added
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"project": str(project), "added": added,
                "next": "Record each file under 받은 자료 기록 in DATA_REQUEST.md, check it against the other sources, enter the values in the ledgers first, then the manuscript and the document (docs/WORKFLOW.md, 받은 자료 반영)."}
