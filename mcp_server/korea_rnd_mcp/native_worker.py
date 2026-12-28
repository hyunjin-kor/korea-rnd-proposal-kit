"""Internal native worker: Hancom COM runs on this process's main STA thread."""
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from . import documents, pdf_output


def timeout_seconds() -> float:
    """Default 600 s: a long document's first PDF export can pass two minutes on a cold Hancom start."""
    raw = os.environ.get("KOREA_RND_HANCOM_TIMEOUT", "").strip()
    try:
        value = float(raw) if raw else 600.0
    except ValueError:
        value = 600.0
    return min(86_400.0, max(30.0, value))  # Windows cannot wait for "inf", which someone may write for no limit.


def _timed_out(seconds: float) -> str:
    return (f"Hancom operation timed out after {seconds:.0f} s and no output was published. The wait for another session on this PC counts, too: if one was at work, run the same call again. "
            "If not, Hancom may have asked something in a window that does not show: ask the user to open the document in Hancom by hand and look at it. KOREA_RND_HANCOM_TIMEOUT sets the limit.")


def _own_folders(output: Path | None, mark: str) -> list[Path]:
    """The working folders of this call beside the output. A worker that was stopped has not removed them itself. Those of another session are in use, and a project may be called korea-rnd-…, too."""
    return [folder for folder in output.parent.glob("korea-rnd-*") if re.fullmatch(rf"korea-rnd-(?:convert|picture)-{mark}\w+", folder.name)] if output is not None else []


def _first_print(folders: list[Path], output: Path, source: Path, before: str | None) -> list[int]:
    """Publish the PDF that was finished before the second print, for the columns of its sideways pages, began. Returns those pages."""
    for folder in folders:
        if (folder / "wide").is_dir():
            try:
                pages = list(pdf_output.wide_pages(folder / output.name))
                if documents._hash(source) == before:
                    documents._publish(folder / output.name, output)
                    return pages
            except (OSError, RuntimeError, ValueError):
                pass
    return []


def call_native(operation: str, **arguments) -> dict:
    """Keep COM out of the MCP SDK's worker threads and leave stdio responsive."""
    timeout, mark = timeout_seconds(), token_hex(2)
    source, output = Path(arguments["source"]), Path(arguments["output"]) if "output" in arguments else None
    before = documents._hash(source) if output is not None and source.is_file() else None
    try:
        # The worker reads an .hwp from a converted copy. The folder for it belongs to this process, so the copy goes even when the worker is killed.
        with tempfile.TemporaryDirectory(prefix="korea-rnd-worker-", ignore_cleanup_errors=True) as folder:
            result = subprocess.run(
                [sys.executable, "-P", "-m", "korea_rnd_mcp.native_worker"],
                input=json.dumps({"operation": operation, "folder": folder, "mark": mark, **arguments}, ensure_ascii=False),
                stdout=subprocess.PIPE, stderr=None, encoding="utf-8", timeout=timeout,
            )
        if not result.returncode:
            return json.loads(result.stdout)
        if told := result.stdout.strip():
            held = [folder.name for folder in _own_folders(output, mark)]
            raise RuntimeError(told + (f" The working folder {', '.join(held)} beside the output is still in use; delete it once Hancom has closed." if held else ""))
        stop, limit, failure = "before the worker process ended without a message", "", "Hancom worker failed; inspect the client's MCP log."
    except subprocess.TimeoutExpired:
        stop, limit = f"within {int(timeout)} s", " (KOREA_RND_HANCOM_TIMEOUT sets the limit)"
        failure = _timed_out(timeout) + " End any hidden Hwp.exe before the next call."
    folders, notes, warning = _own_folders(output, mark), {}, None
    if output is not None and output.is_file() and output.stat().st_size > 0:
        # The worker publishes before Hancom shuts down, so an output that is there is whole. What it found out about the sideways pages lies in its folder.
        warning = f"The output was published, but Hancom did not close {stop}."
        for folder in folders:
            try:
                notes.update(json.loads((folder / "notes.json").read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
    elif output is not None and (pages := _first_print(folders, output, source, before)):
        notes = {"wide_pages_note": documents._wide_pages_note(pages, f"was not finished {stop}{limit}", not limit)}
        warning = f"The output is the first print; the second one, for the columns at the right of its sideways pages, was not finished {stop}."
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)
    held = [folder.name for folder in folders if folder.exists()]
    if warning is None:
        raise RuntimeError(f"{failure} Removed staging folders: {[folder.name for folder in folders if folder.name not in held] or 'none'}." + (f" Still in use: {held}." if held else ""))
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": documents._hash(output), "source_preserved": True,
            "backend": "hancom", **notes, "rendered_verified": False,
            "warning": warning + " A hidden Hwp.exe may remain; end it before the next native call and reopen the output to verify it."
                       + (f" Then delete the working folder {', '.join(held)} beside the output." if held else "")}


def _end_in_time() -> None:
    """The server stops this process at the time limit, but not Hancom, and Windows would hand that one to the next call. A server that is no more stops nothing. So this process ends its Hancom itself, and shortly before."""
    time.sleep(timeout_seconds() - 10)
    documents.end_hancom()
    time.sleep(30)
    os._exit(1)  # Something else does not answer.


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        data = json.load(sys.stdin)
        source = Path(data["source"])
        if data["operation"] == "inspect":
            result = documents.inspect_document(source, data["folder"])
        elif data["operation"] == "convert":
            result = documents.convert_document(source, Path(data["output"]), data["format"], data["mark"])
        elif data["operation"] == "insert":
            result = documents.insert_pictures(source, Path(data["output"]), data["figures"], data["mark"])
        else:
            raise ValueError("Unknown internal document operation.")
        print(json.dumps(result, ensure_ascii=False))
    except Exception as error:
        print(_timed_out(timeout_seconds()) if documents._late.is_set() else f"{type(error).__name__}: {error}")
        sys.exit(1)


if __name__ == "__main__":
    threading.Thread(target=_end_in_time, daemon=True).start()
    main()
