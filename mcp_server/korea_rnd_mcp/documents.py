"""Local HWPX inspection/edits and optional, isolated Hancom automation.

Paragraph indices are section-local XML preorder indices returned by inspection.
Text edits change one literal occurrence, retaining runs, cells and controls.
They do not create paragraphs, change styles or reflow the rendered page.
"""

from __future__ import annotations

import codecs
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from copy import deepcopy
import ctypes
from dataclasses import dataclass
from difflib import SequenceMatcher
from hashlib import file_digest, sha256
from importlib.util import find_spec
from io import BytesIO
from itertools import chain, combinations, pairwise
from pathlib import Path
import json
import math
import os
import posixpath
import re
import shutil
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile


HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
HC = "{http://www.hancom.co.kr/hwpml/2011/core}"
_SECTION = re.compile(r"Contents/section(\d+)\.xml\Z")
_HWPUNIT_PER_MM = 7200 / 25.4
_STYLE_KEYS = {"bold", "first_line_indent_mm", "left_margin_mm", "keep_with_next", "keep_lines"}
_PRINT_NOTES = {4: "PrintMethod 4 is two-up printing: the cover table and other wide tables can lose their right-hand columns in the PDF. Make review and submission PDFs from a print copy with method 0."}
_MUTEX = "korea-rnd-mcp-hancom"
_late = threading.Event()  # The time limit of this call has run out.
_at_work = []  # A handle of the Hancom this call works with and the time since which this call can have started it.
_XML_LOCK = threading.Lock()
_MAX_XML_BYTES = 64 * 1024 * 1024


def _security_modules() -> tuple[str, ...]:
    """Registry value names to try: the one the user set, or the usual name and the one in Hancom's own example."""
    named = os.environ.get("KOREA_RND_HANCOM_MODULE", "").strip()
    return (named,) if named else ("FilePathCheckerModule", "FilePathCheckerModuleExample")


def _registered_modules() -> list[str]:
    """Names this Windows user registered for Hancom's file-path module, read without starting Hancom."""
    if sys.platform != "win32":
        return []
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\HNC\HwpAutomation\Modules") as key:
            values = [winreg.EnumValue(key, index) for index in range(winreg.QueryInfoKey(key)[1])]
    except OSError:
        return []
    return [name for name, dll, _ in values if name and os.path.isfile(os.path.expandvars(str(dll)))]


def _native_stage(stage: str) -> None:
    if os.environ.get("KOREA_RND_HANCOM_TRACE") == "1":
        print(f"[korea-rnd-hancom pid={os.getpid()} thread={threading.get_ident()}] {stage}", file=sys.stderr, flush=True)


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        digest = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def _unique_index(text: str, marker: str) -> int:
    index = text.find(marker)
    return index if index >= 0 and text.find(marker, index + 1) < 0 else -1


def _local(tag: object) -> str:
    return str(tag).split("}")[-1]


def _unwritable(text: str) -> bool:
    """Tabs and line breaks need their own HWPX elements; the rest is illegal in XML, though ElementTree writes it without complaint."""
    return any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF or ord(c) in {0xFFFE, 0xFFFF} for c in text)


def _print_method(archive: zipfile.ZipFile) -> int | None:
    """Read the one PrintMethod value Hancom stores in settings.xml; None when absent."""
    if "settings.xml" not in archive.namelist():
        return None
    items = [node for node in _parse(_unpacked(archive, "settings.xml")).iter()
             if _local(node.tag) == "config-item" and node.get("name") == "PrintMethod"]
    if len(items) != 1 or not (items[0].text or "").strip().isdecimal():
        return None
    return int(items[0].text.strip())


codecs.register_error("json-escape", lambda error: (json.dumps(error.object[error.start:error.end])[1:-1], error.end))


def print_json(data) -> None:
    """Print JSON. A pipe on Korean Windows is cp949, which lacks µ, ⋅ and –; those become JSON escapes instead of an error."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="json-escape")
    print(json.dumps(data, ensure_ascii=False, indent=2))


def capabilities() -> dict:
    """Detect dependencies without creating a Hancom COM instance."""
    windows = sys.platform == "win32"
    pywin32 = windows and find_spec("win32com") is not None
    registered = False
    if windows:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"HWPFrame.HwpObject\CLSID"):
                registered = True
        except OSError:
            pass
    tried, known = _security_modules(), _registered_modules()
    ready = [name for name in tried if name.casefold() in {item.casefold() for item in known}]
    result = {
        "hwpx_inspect": True,
        "hwpx_text_edit": True,
        "hwpx_paragraph_replace": True,
        "hwpx_page_reset_move": True,
        "hwpx_simple_table_rows": True,
        "hwpx_png_replacement": True,
        "xlsx_docx_read": True,
        "windows": windows,
        "pywin32": pywin32,
        "hancom_registered": registered,
        "native_hancom": bool(pywin32 and registered and ready),
        "native_security_module": ready[0] if ready else " or ".join(tried),
        "native_security_module_registered": bool(ready),
        "native_probe_performed": False,
    }
    if not registered:
        result["native_next_step"] = (("Hancom is not installed on this PC." if windows else "Hancom automation runs on Windows only.") + " HWPX files can be read, edited and audited without it. HWP files, PDF pages and new pictures need it: "
                                      "ask the user to have the finished HWPX made into a PDF on a PC with Hancom and to put it into the project folder. When the form has sideways pages, use proposal_convert_document of this kit there: "
                                      "a PDF saved by hand can lack the columns at the right of wide tables.")
    elif not pywin32:
        result["native_next_step"] = "Hancom is installed but pywin32 is not. Install again with -WithHancom (docs/MCP.md, 1. Windows에 설치), then restart the server."
    elif not ready:
        found = f" Registered under this user: {', '.join(known)}. Set KOREA_RND_HANCOM_MODULE to that name if it is this module." if known else ""
        result["native_next_step"] = f"Hancom is installed, but its file-path security module is not registered for this Windows user as {' or '.join(tried)}.{found} Follow docs/MCP.md (준비할 것), then restart the server."
    return result


_SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_RELATION = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_COMPATIBILITY = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
# What may stand around paragraphs, rows and cells without being text itself: content controls, accepted changes, the current form of a drawing.
_WORD_WRAPPERS = {_WORD + tag for tag in ("sdt", "sdtContent", "customXml", "smartTag", "ins", "moveTo")} | {_COMPATIBILITY + "AlternateContent", _COMPATIBILITY + "Choice"}
_WORD_SKIPPED = {_WORD + tag for tag in ("pPr", "rPr", "sdtPr", "sdtEndPr", "del", "moveFrom", "instrText")} | {_COMPATIBILITY + "Fallback"}
_WORD_MARKS = {_WORD + "tab": "\t", _WORD + "ptab": "\t", _WORD + "br": "\n", _WORD + "cr": "\n", _WORD + "noBreakHyphen": "-"}
# Boxes and check marks that Word's symbol dialog takes from Wingdings.
_WORD_SYMBOLS = {"F06F": "☐", "F0A8": "☐", "F071": "☐", "F0FE": "☑", "F052": "☑", "F0FC": "✓", "F0FD": "☒", "F078": "☒"}
OFFICE_LIMIT = 20_000_000


def _column(reference: str) -> int:
    number = 0
    for letter in re.match(r"[A-Z]*", reference)[0]:
        number = number * 26 + ord(letter) - 64
    return number


def _unpacked(archive: zipfile.ZipFile, name: str) -> bytes:
    """Read a member only after checking its real size: a few kilobytes of ZIP can unpack to gigabytes."""
    size = archive.getinfo(name).file_size
    if size > _MAX_XML_BYTES:
        raise ValueError(f"{name} unpacks to {size // 1048576} MB; this tool reads up to {_MAX_XML_BYTES // 1048576} MB. Ask for the needed rows, sheets or pages only.")
    return archive.read(name)


def _word_parts(node: ET.Element, *names: str) -> Iterator[ET.Element]:
    """The named elements directly inside a body, table, row or cell, also those a content control holds."""
    for child in node:
        if child.tag in {_WORD + name for name in names}:
            yield child
        elif child.tag in _WORD_WRAPPERS:
            yield from _word_parts(child, *names)


def _word_text(node: ET.Element) -> str:
    """The words of a paragraph as they are read: tabs and line breaks stay, a text box stands on lines of its own."""
    parts = []
    for child in node:
        if child.tag == _WORD + "t":
            parts.append(child.text or "")
        elif child.tag in _WORD_MARKS:
            parts.append(_WORD_MARKS[child.tag])
        elif child.tag == _WORD + "sym":
            code = child.get(_WORD + "char", "").upper()
            parts.append(_WORD_SYMBOLS.get(code, f"[symbol {code}]"))
        elif child.tag in {_WORD + "p", _WORD + "tbl"}:
            parts.append(f"\n{_word_text(child) if child.tag == _WORD + 'p' else _word_table_text(child)}\n")
        elif child.tag not in _WORD_SKIPPED:
            parts.append(_word_text(child))
    return "".join(parts)


def _word_rows(table: ET.Element) -> Iterator[list[str]]:
    """The rows of a table; a merged cell keeps its place with empty cells, so columns stay in line."""
    for row in _word_parts(table, "tr"):
        settings = row.find(_WORD + "trPr")
        before = settings.find(_WORD + "gridBefore") if settings is not None else None
        cells = [""] * (int(before.get(_WORD + "val", "0")) if before is not None else 0)
        for cell in _word_parts(row, "tc"):
            blocks = [_word_text(block).strip("\n") if block.tag == _WORD + "p" else _word_table_text(block) for block in _word_parts(cell, "p", "tbl")]
            span = cell.find(f"{_WORD}tcPr/{_WORD}gridSpan")
            cells += ["\n".join(filter(None, blocks))] + [""] * (int(span.get(_WORD + "val", "1")) - 1 if span is not None else 0)
        yield cells


def _word_table_text(table: ET.Element) -> str:
    return "\n".join(" | ".join(row) for row in _word_rows(table))


def read_office(path: Path) -> dict:
    """Text of supplied data: an Excel workbook as sheet rows of stored values, a Word file as paragraphs and table rows."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in {".xlsx", ".docx"}:
        raise ValueError("Only .xlsx and .docx are read here.")
    if path.stat().st_size > OFFICE_LIMIT:
        raise ValueError("The file exceeds 20 MB; ask for the needed sheets or pages only.")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as error:
        raise ValueError("Not a readable .xlsx/.docx file: it may have a password, be locked by a document security program, or be an old .xls/.doc. Ask the user for a copy saved as .xlsx/.docx without a password.") from error
    with archive:
        names = set(archive.namelist())
        if suffix == ".docx":
            body = _shallow(ET.fromstring(_unpacked(archive, "word/document.xml"))).find(_WORD + "body")
            if body is None:
                raise ValueError(f"{path.name} is not in the usual Word format (Strict Open XML perhaps). Open it in Word and save it as a normal .docx first.")
            items, tables = [], 0
            for node in _word_parts(body, "p", "tbl"):
                if node.tag == _WORD + "tbl":
                    items += [{"table": tables, "row": number, "cells": cells} for number, cells in enumerate(_word_rows(node))]
                    tables += 1
                elif words := _word_text(node).strip("\n"):
                    items += [{"paragraph": words}] if words.strip() else []
            return {"kind": "docx", "items": items, "note": "Body text only: headers, footers, footnotes and comments are not read. Text inside pictures is not text."}
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = ["".join(t.text or "" for part in item if part.tag != _SHEET + "rPh" for t in part.iter(_SHEET + "t")) for item in ET.fromstring(_unpacked(archive, "xl/sharedStrings.xml")).iter(_SHEET + "si")]
        targets = {node.get("Id"): node.get("Target") for node in ET.fromstring(_unpacked(archive, "xl/_rels/workbook.xml.rels"))}
        items = []
        sheets = list(ET.fromstring(_unpacked(archive, "xl/workbook.xml")).iter(_SHEET + "sheet"))
        if not sheets:
            raise ValueError(f"{path.name} is not in the usual Excel format (Strict Open XML perhaps). Open it in Excel and save it as a normal .xlsx first.")
        for sheet in sheets:
            target = targets.get(sheet.get(_RELATION + "id"), "")
            member = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            if member not in names:
                continue
            for row in ET.fromstring(_unpacked(archive, member)).iter(_SHEET + "row"):
                values = {}
                for cell in row.iter(_SHEET + "c"):
                    kind, value = cell.get("t"), cell.find(_SHEET + "v")
                    if kind == "s" and value is not None:
                        content = shared[int(value.text)]
                    elif kind == "inlineStr":
                        content = "".join(t.text or "" for t in cell.iter(_SHEET + "t"))
                    else:
                        content = value.text if value is not None and value.text is not None else ""
                    if content != "":
                        column = _column(cell.get("r", "")) or len(values) + 1
                        if column > 16384:
                            raise ValueError(f"Cell {cell.get('r')} lies beyond Excel's last column; the workbook is damaged.")
                        values[column] = content
                if values:
                    items.append({"sheet": sheet.get("name"), "row": int(row.get("r") or 0), "cells": [values.get(i, "") for i in range(1, max(values) + 1)]})
        return {"kind": "xlsx", "items": items, "note": "Stored values only: dates show as serial numbers, percentages as fractions, and a formula without a saved result is blank."}


def _pair(source: Path, output: Path) -> tuple[Path, Path, str]:
    source, output = Path(source).resolve(), Path(output).resolve()
    if not source.is_file():
        raise ValueError(f"Source file does not exist: {source}")
    if source == output:
        raise ValueError("Source and output must be different paths.")
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    if not output.parent.is_dir():
        raise ValueError(f"Output directory does not exist: {output.parent}")
    return source, output, _hash(source)


def _publish(staged: Path, output: Path) -> None:
    """Exclusive creation also prevents a race from overwriting another file."""
    if not staged.is_file() or staged.stat().st_size == 0:
        raise RuntimeError("Document operation did not produce a nonempty file.")
    created = False
    try:
        with staged.open("rb") as src, output.open("xb") as dst:
            created = True
            shutil.copyfileobj(src, dst)
    except BaseException:
        if created:
            output.unlink(missing_ok=True)
        raise


def _shallow(root: ET.Element) -> ET.Element:
    """Reading takes time with the square of the nesting, and a 30 KB file can nest 100,000 tables. The official form is 22 levels deep."""
    level, depth = [root], 0
    while level:
        level, depth = [child for element in level for child in element], depth + 1
        if depth > 500:
            raise ValueError("This file nests its parts more than 500 levels deep; it is damaged or was made to stall the reader.")
    return root


def _parse(data: bytes) -> ET.Element:
    if len(data) > _MAX_XML_BYTES:
        raise ValueError("HWPX XML member exceeds the 64 MiB inspection limit.")
    if re.search(br"<!\s*(DOCTYPE|ENTITY)\b", data, re.IGNORECASE):
        raise ValueError("XML document type/entity declarations are not supported.")
    return _shallow(ET.fromstring(data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))))


def _sections(archive: zipfile.ZipFile) -> list[tuple[int, str]]:
    names = archive.namelist()
    if len(names) != len(set(names)):
        raise ValueError("HWPX contains duplicate ZIP member names.")
    result = sorted((int(match[1]), name) for name in names if (match := _SECTION.fullmatch(name)))
    if not result:
        raise ValueError("No Contents/sectionN.xml members were found in the HWPX.")
    sizes = [info.file_size for info in archive.infolist() if not info.filename.startswith("BinData/")]
    if max(sizes) > _MAX_XML_BYTES:
        raise ValueError("HWPX XML member exceeds the 64 MiB inspection limit.")
    if sum(sizes) > 4 * _MAX_XML_BYTES:
        raise ValueError("HWPX XML members together exceed the 256 MiB inspection limit.")
    return result


def _member_hash(archive: zipfile.ZipFile, name: str) -> str:
    with archive.open(name) as stream:
        return file_digest(stream, "sha256").hexdigest()


def _picture_assets(archive: zipfile.ZipFile) -> list[dict]:
    """Identify embedded image bindings without guessing filenames from IDs."""
    manifest = "Contents/content.hpf"
    if manifest not in archive.namelist():
        return []
    sections = _sections(archive)
    items = {}
    for item in _parse(archive.read(manifest)).iter("{http://www.idpf.org/2007/opf/}item"):
        identifier = item.get("id")
        if identifier in items:
            raise ValueError("Duplicate manifest item ID.")
        items[identifier] = item.attrib
    roots, references = {}, {}
    for info in archive.infolist():
        if not info.filename.lower().endswith(".xml"):
            continue
        if info.file_size > _MAX_XML_BYTES:
            raise ValueError("HWPX XML member exceeds the 64 MiB inspection limit.")
        root = _parse(archive.read(info))
        roots[info.filename] = root
        for node in root.iter():
            item = items.get(node.get("binaryItemIDRef"), {})
            if asset := item.get("href"):
                references[asset] = references.get(asset, 0) + 1
    result = []
    for section, member in sections:
        # Paragraphs come in document order, so the innermost one around a picture is written last.
        places = {picture: index for index, paragraph in enumerate(roots[member].iter(HP + "p")) for picture in paragraph.iter(HP + "pic")}
        for picture in roots[member].iter(HP + "pic"):
            image = picture.find("{http://www.hancom.co.kr/hwpml/2011/core}img")
            if image is None:
                continue
            binding = image.get("binaryItemIDRef")
            item = items.get(binding, {})
            asset = item.get("href", "")
            valid = re.fullmatch(r"BinData/[^/\\]+", asset) and asset in archive.namelist()
            size = picture.find(HP + "sz")
            result.append({"section": section, "para_index": places.get(picture), "picture_id": picture.get("id"), "binary_id": binding,
                           "member": asset, "media_type": item.get("media-type"),
                           "embedded": item.get("isEmbeded") == "1" and bool(valid),
                           "reference_count": references.get(asset, 0),
                           "sha256": _member_hash(archive, asset) if valid else None,
                           "frame": dict(size.attrib) if size is not None else {}})
    return result


def _png_size(data: bytes) -> tuple[int, int]:
    from PIL import Image
    # Only the PNG reader may see these bytes: Pillow would try dozens of rarer formats, where most of its security holes are found.
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        size = image.size
        image.verify()
    return size


def _reframe_picture(picture: ET.Element, ratio: float) -> dict:
    """Give an inserted picture a new height for a new image ratio (height / width); its printed width stays."""
    frame, current, original = picture.find(HP + "sz"), picture.find(HP + "curSz"), picture.find(HP + "orgSz")
    if frame is None or original is None or not int(frame.get("width", "0")) or not int(original.get("width", "0")):
        raise ValueError("The picture has no frame or original size to reframe.")
    width = int(frame.get("width"))
    height = round(width * ratio)
    original_height = round(int(original.get("width")) * ratio)
    frame.set("height", str(height))
    if current is not None and int(current.get("height", "0") or 0):
        current.set("height", str(height))
    original.set("height", str(original_height))
    core = "{http://www.hancom.co.kr/hwpml/2011/core}"
    rectangle = picture.find(HP + "imgRect")
    if rectangle is not None:
        for corner in ("pt2", "pt3"):
            node = rectangle.find(core + corner)
            if node is not None:
                node.set("y", str(original_height))
    clip, dimension = picture.find(HP + "imgClip"), picture.find(HP + "imgDim")
    if clip is not None and int(clip.get("right", "0") or 0):
        clip.set("bottom", str(round(int(clip.get("right")) * ratio)))
    if dimension is not None and int(dimension.get("dimwidth", "0") or 0):
        dimension.set("dimheight", str(round(int(dimension.get("dimwidth")) * ratio)))
    rotation = picture.find(HP + "rotationInfo")
    if rotation is not None:
        rotation.set("centerY", str(height // 2))
    scale = picture.find(".//" + core + "scaMatrix")
    if scale is not None and original_height:
        scale.set("e5", f"{height / original_height:.6f}")
    return {"width_mm": round(width * 25.4 / 7200, 1), "height_mm": round(height * 25.4 / 7200, 1)}


def replace_picture_assets(source: Path, output: Path, replacements: list[dict], expected_sha256: str) -> dict:
    """Replace unique embedded PNGs. The XML stays byte for byte unless an item asks to reframe:
    then a new composition with another height-to-width ratio keeps the printed width and gets a matching frame height."""
    source, output, before = _pair(source, output)
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx" or before != expected_sha256:
        raise ValueError("Source changed or is not HWPX; inspect it again.")
    if not replacements:
        raise ValueError("At least one replacement is required.")
    changed, records, reframes = {}, [], {}
    with zipfile.ZipFile(source) as archive:
        assets = _picture_assets(archive)
        for replacement in replacements:
            member = replacement["member"]
            matches = [asset for asset in assets if asset["member"] == member]
            if len(matches) != 1 or not matches[0]["embedded"] or matches[0]["media_type"] != "image/png" or matches[0]["reference_count"] != 1:
                raise ValueError("Target must be a uniquely used embedded PNG manifest asset.")
            if member in changed or matches[0]["sha256"] != replacement["expected_asset_sha256"]:
                raise ValueError("Duplicate target or stale asset hash; inspect it again.")
            old_size = _png_size(archive.read(member))
            new_data = Path(replacement["path"]).read_bytes()
            try:
                new_size = _png_size(new_data)
            except OSError as error:
                raise ValueError(f"Not a readable PNG file: {replacement['path']}") from error
            reframe = replacement.get("reframe", False)
            if type(reframe) is not bool or set(replacement) - {"member", "path", "expected_asset_sha256", "reframe"}:
                raise ValueError("Each replacement takes member, path, expected_asset_sha256 and an optional reframe true/false.")
            # Small renderer rounding is allowed; never silently stretch a new composition.
            if not reframe and abs(new_size[0] * old_size[1] - old_size[0] * new_size[1]) * 200 > old_size[0] * new_size[1]:
                raise ValueError("PNG aspect ratio differs by more than 0.5%; pass reframe true to give the picture a matching frame height, or redesign it.")
            if reframe:
                reframes[member] = new_size[1] / new_size[0]
            changed[member] = new_data
            records.append({**matches[0], "old_pixels": old_size, "new_pixels": new_size,
                            "new_sha256": sha256(new_data).hexdigest()})
        frames = {}
        if reframes:
            manifest = {item.get("id"): item.get("href") for item in _parse(archive.read("Contents/content.hpf")).iter("{http://www.idpf.org/2007/opf/}item")}
            for _, member in _sections(archive):
                root = _parse(archive.read(member))
                parents = {child: parent for parent in root.iter() for child in parent}
                touched = False
                for picture in root.iter(HP + "pic"):
                    image = picture.find("{http://www.hancom.co.kr/hwpml/2011/core}img")
                    asset = manifest.get(image.get("binaryItemIDRef")) if image is not None else None
                    if asset in reframes:
                        frames[asset] = _reframe_picture(picture, reframes[asset])
                        node = picture
                        while node in parents:
                            node = parents[node]
                            if node.tag == HP + "p":
                                for layout in node.findall(HP + "linesegarray"):
                                    node.remove(layout)
                        touched = True
                if touched:
                    with _XML_LOCK:
                        for _, namespace in ET.iterparse(BytesIO(archive.read(member)), events=("start-ns",)):
                            prefix, uri = namespace
                            if not re.fullmatch(r"ns\d+", prefix):
                                ET.register_namespace(prefix, uri)
                        changed[member] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            missing = sorted(set(reframes) - set(frames))
            if missing:
                raise ValueError(f"No picture uses {missing}.")
            for record in records:
                if record["member"] in frames:
                    record["frame"] = frames[record["member"]]
        with tempfile.TemporaryDirectory() as directory:
            staged = Path(directory) / "pictures.hwpx"
            with zipfile.ZipFile(staged, "w") as result:
                result.comment = archive.comment
                for info in archive.infolist():
                    result.writestr(info, changed.get(info.filename, archive.read(info.filename)))
            if _hash(source) != before:
                raise ValueError("Source changed during replacement.")
            _publish(staged, output)
    return {"source": str(source), "source_sha256": before, "source_preserved": True,
            "output": str(output), "output_sha256": _hash(output), "replacements": records,
            "xml_and_frames_preserved": not frames, "reframed": sorted(frames),
            "visual_review": "Not performed; reopen in Hancom and inspect PDF pages."}


def resize_pictures(source: Path, output: Path, resizes: list[dict], expected_sha256: str) -> dict:
    """Change the printed width of inserted pictures, keeping their aspect ratio and image data.

    Each resize = {member, width_mm} names one embedded picture asset (picture_assets of the inspection) and its new width.
    The frame, current size and scale matrix change together; the paragraph holding the picture drops its cached line layout.
    A width wider than the table cell or page body that holds the picture is refused."""
    source, output, before = _pair(source, output)
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx" or before != expected_sha256:
        raise ValueError("Source changed or is not HWPX; inspect it again.")
    if not isinstance(resizes, list) or not resizes:
        raise ValueError("At least one resize is required.")
    for item in resizes:
        if not isinstance(item, dict) or set(item) != {"member", "width_mm"}:
            raise ValueError("Each resize needs member and width_mm only.")
        if type(item["width_mm"]) not in {int, float} or not math.isfinite(item["width_mm"]) or not 5 <= item["width_mm"] <= 500:
            raise ValueError("width_mm must be between 5 and 500.")
    with zipfile.ZipFile(source) as archive:
        assets = {asset["member"]: asset for asset in _picture_assets(archive)}
        manifest = {}
        if "Contents/content.hpf" in archive.namelist():
            manifest = {item.get("id"): item.get("href") for item in _parse(archive.read("Contents/content.hpf")).iter("{http://www.idpf.org/2007/opf/}item")}
        wanted = {}
        for item in resizes:
            asset = assets.get(item["member"])
            if asset is None or asset["reference_count"] != 1 or item["member"] in wanted:
                raise ValueError(f"{item['member']} must be a picture asset used by exactly one picture, named once.")
            wanted[item["member"]] = item["width_mm"]
        changed_roots, records = {}, []
        for _, member in _sections(archive):
            root = _parse(archive.read(member))
            parents = {child: parent for parent in root.iter() for child in parent}
            body = body_width(root)
            for picture in root.iter(HP + "pic"):
                image = picture.find("{http://www.hancom.co.kr/hwpml/2011/core}img")
                asset = manifest.get(image.get("binaryItemIDRef")) if image is not None else None
                if asset not in wanted:
                    continue
                frame, current, original = picture.find(HP + "sz"), picture.find(HP + "curSz"), picture.find(HP + "orgSz")
                if frame is None or original is None or not int(original.get("width", "0")) or not int(frame.get("width", "0")):
                    raise ValueError(f"{asset} has no frame or original size to scale.")
                width = round(wanted[asset] * 7200 / 25.4)
                height = round(width * int(frame.get("height", "0")) / int(frame.get("width")))
                node, room, where = picture, body, "page body"
                while node in parents:
                    node = parents[node]
                    if node.tag == HP + "tc":
                        room, where = cell_room(node, parents), "table cell"
                        break
                if room and width > room + 150:
                    raise ValueError(f"{asset}: {wanted[asset]:g} mm is wider than the {where} that holds it ({room * 25.4 / 7200:.1f} mm).")
                frame.set("width", str(width))
                frame.set("height", str(height))
                if current is not None:
                    current.set("width", str(width))
                    current.set("height", str(height))
                scale = picture.find(".//{http://www.hancom.co.kr/hwpml/2011/core}scaMatrix")
                if scale is not None:
                    scale.set("e1", f"{width / int(original.get('width')):.6f}")
                    scale.set("e5", f"{height / int(original.get('height')):.6f}")
                node = picture
                while node in parents:
                    node = parents[node]
                    if node.tag == HP + "p":
                        for layout in node.findall(HP + "linesegarray"):
                            node.remove(layout)
                records.append({"member": asset, "width_mm": round(width * 25.4 / 7200, 1), "height_mm": round(height * 25.4 / 7200, 1),
                                "room_mm": round(room * 25.4 / 7200, 1) if room else None})
                changed_roots[member] = root
        missing = sorted(set(wanted) - {record["member"] for record in records})
        if missing:
            raise ValueError(f"No picture uses {missing}.")
        # The kit's save keeps the hp:/hc: prefixes Hancom expects.
        _save_edits(source, output, before, archive, {}, {}, changed_roots)
    return {"source": str(source), "source_sha256": before, "source_preserved": True, "output": str(output), "output_sha256": _hash(output),
            "resized": records, "visual_review": "Not performed; reopen in Hancom and inspect the PDF page."}


@dataclass
class _Text:
    node: ET.Element
    attribute: str
    value: str
    start: int


def _page_control(node: ET.Element) -> bool:
    """Hiding or restarting the page number holds for the page, wherever in its line the control stands."""
    return node.tag == HP + "ctrl" and len(node) > 0 and all(child.tag == HP + "pageHiding" or child.tag == HP + "newNum" and child.get("numType") == "PAGE" for child in node)


def _paragraph_text(paragraph: ET.Element) -> tuple[str, list[_Text], set[int]]:
    """Flatten only this paragraph's text; nested table paragraphs stay separate."""
    parts: list[str] = []
    segments: list[_Text] = []
    barriers: set[int] = set()
    position = 0

    def add(node: ET.Element, attribute: str) -> None:
        nonlocal position
        value = getattr(node, attribute) or ""
        segments.append(_Text(node, attribute, value, position))
        parts.append(value)
        position += len(value)

    def text_node(node: ET.Element) -> None:
        nonlocal position
        add(node, "text")
        for child in node:
            barriers.add(position)
            if child.tag == HP + "tab":
                parts.append("\t")
                position += 1
            elif child.tag == HP + "lineBreak":
                parts.append("\n")
                position += 1
            barriers.add(position)
            add(child, "tail")

    def walk(node: ET.Element) -> None:
        if node.tag == HP + "t":
            text_node(node)
        elif node is paragraph or node.tag == HP + "run":
            for child in node:
                walk(child)
        elif node.tag != HP + "linesegarray" and not _page_control(node):
            # Pictures, tables, notes and fields are never silently removed.
            barriers.add(position)

    walk(paragraph)
    return "".join(parts), segments, barriers


def _record(node: ET.Element) -> dict:
    result = {"tag": str(node.tag).split("}")[-1], "attributes": dict(node.attrib)}
    if node.text and node.text.strip():
        result["text"] = node.text
    if len(node):
        result["children"] = [_record(child) for child in node if isinstance(child.tag, str)]
    return result


# Elements that hold paragraphs of their own, away from the running text. A memo is a field of the type MEMO.
_ASIDE = {HP + tag: tag for tag in ("header", "footer", "footNote", "endNote", "hiddenComment", "drawText", "caption")}
_TRACKED = {HP + name for name in ("insertBegin", "insertEnd", "deleteBegin", "deleteEnd")}


def _has_tracked_changes(paragraph: ET.Element) -> bool:
    """Words marked as deleted stay in the XML, so they still read as the paragraph's text."""
    return any(node.tag in _TRACKED for text in paragraph.findall(HP + "run/" + HP + "t") for node in text)


def _own_controls(paragraph: ET.Element, equations: dict) -> list[dict]:
    controls = []
    for run_index, run in enumerate(paragraph.findall(HP + "run")):
        for node in run:
            if node.tag == HP + "t" or not isinstance(node.tag, str):
                continue
            control = {"run_index": run_index, "tag": node.tag.split("}")[-1], "attributes": dict(node.attrib)}
            if node.tag == HP + "ctrl":
                control["children"] = [{"tag": child.tag.split("}")[-1], "attributes": dict(child.attrib)} for child in node if isinstance(child.tag, str)]
            if node.tag == HP + "equation":
                control.update(equation_index=equations[node], script=node.findtext(HP + "script", ""))
            controls.append(control)
    return controls


def _inspect_hwpx(path: Path) -> dict:
    result = {"source": str(path), "source_sha256": _hash(path), "format": "hwpx", "backend": "xml", "sections": []}
    with zipfile.ZipFile(path) as archive:
        result["picture_assets"] = _picture_assets(archive)
        result["print_method"] = _print_method(archive)
        if result["print_method"] in _PRINT_NOTES:
            result["print_method_note"] = _PRINT_NOTES[result["print_method"]]
        header = None
        if "Contents/header.xml" in archive.namelist():
            info = archive.getinfo("Contents/header.xml")
            if info.file_size > _MAX_XML_BYTES:
                raise ValueError("HWPX header exceeds the 64 MiB inspection limit.")
            header = _parse(archive.read(info))
        for section, member in _sections(archive):
            root = _parse(archive.read(member))
            parents = {child: parent for parent in root.iter() for child in parent}
            paragraphs = list(root.iter(HP + "p"))
            para_indices = {p: index for index, p in enumerate(paragraphs)}
            tables = list(root.iter(HP + "tbl"))
            equations = {node: index for index, node in enumerate(root.iter(HP + "equation"))}

            def nearest(node: ET.Element, tag: str) -> ET.Element | None:
                while node in parents:
                    node = parents[node]
                    if node.tag == HP + tag:
                        return node
                return None

            def aside(node: ET.Element) -> str | None:
                while node in parents:
                    node = parents[node]
                    if node.tag in _ASIDE:
                        return _ASIDE[node.tag]
                    if node.tag == HP + "fieldBegin":
                        return node.get("type", "field").lower()
                return None

            locations = {}
            table_records = []
            for table_index, table in enumerate(tables):
                cells = []
                for cell in table.iter(HP + "tc"):
                    if nearest(cell, "tbl") is not table:
                        continue
                    address = cell.find(HP + "cellAddr")
                    span = cell.find(HP + "cellSpan")
                    location = {"table_index": table_index, "row": int(address.get("rowAddr")) if address is not None else None, "col": int(address.get("colAddr")) if address is not None else None}
                    cell_paras = [p for p in cell.iter(HP + "p") if nearest(p, "tc") is cell]
                    for cell_para_index, p in enumerate(cell_paras):
                        locations[p] = {**location, "cell_para_index": cell_para_index}
                    geometry = {child.tag.split("}")[-1]: dict(child.attrib) for child in cell
                                if child.tag in {HP + name for name in ("cellSz", "cellMargin", "subList")}}
                    cells.append({**location, "span": dict(span.attrib) if span is not None else {}, "attributes": dict(cell.attrib), "geometry": geometry, "para_indices": [para_indices[p] for p in cell_paras]})
                geometry = {child.tag.split("}")[-1]: dict(child.attrib) for child in table
                            if child.tag in {HP + name for name in ("sz", "pos", "outMargin", "inMargin")}}
                zones = [{"row": int(zone.get("startRowAddr")), "col": int(zone.get("startColAddr")), "attributes": dict(zone.attrib),
                          "span": {"rowSpan": str(int(zone.get("endRowAddr")) - int(zone.get("startRowAddr")) + 1), "colSpan": str(int(zone.get("endColAddr")) - int(zone.get("startColAddr")) + 1)}}
                         for zone in table.findall(f"{HP}cellzoneList/{HP}cellzone")]
                table_records.append({"table_index": table_index, "attributes": dict(table.attrib), "geometry": geometry, "cells": cells, "zones": zones})
            records = []
            inventory: dict[tuple, dict] = {}
            for index, paragraph in enumerate(paragraphs):
                controls = _own_controls(paragraph, equations)
                runs = paragraph.findall(HP + "run")
                text = _paragraph_text(paragraph)[0]
                records.append({"para_index": index, "text": text, "attributes": dict(paragraph.attrib), "cell": locations.get(paragraph), "runs": [{"run_index": i, "attributes": dict(run.attrib), "text": _paragraph_text(run)[0]} for i, run in enumerate(runs)], "controls": controls, "tracked_changes": _has_tracked_changes(paragraph), "aside": aside(paragraph)})
                # Plain body paragraphs outside tables: the candidates for a replace_paragraphs reference.
                if text.strip() and not controls and not records[-1]["aside"] and paragraph not in locations and runs and runs[0].findall(HP + "t"):
                    key = (paragraph.get("paraPrIDRef"), runs[0].get("charPrIDRef"))
                    entry = inventory.setdefault(key, {"paraPrIDRef": key[0], "charPrIDRef": key[1], "count": 0, "first_para_index": index, "example": text.strip()[:40]})
                    entry["count"] += 1
            styles = sorted(inventory.values(), key=lambda e: (-e["count"], e["first_para_index"]))[:40]
            result["sections"].append({"section": section, "member": member,
                                      "section_properties": [_record(node) for node in root.iter(HP + "secPr")],
                                      "plain_paragraph_styles": styles,
                                      "paragraphs": records, "tables": table_records})
        if header is not None:
            result["header"] = {name: [_record(node) for node in header.iter() if str(node.tag).split("}")[-1] == tag] for name, tag in (("fonts", "fontface"), ("char_properties", "charPr"), ("paragraph_properties", "paraPr"), ("styles", "style"), ("border_fills", "borderFill"))}
    return result


def inspect_document(path: Path, folder: Path | None = None) -> dict:
    """Read a document. An .hwp is read from a converted copy in folder, or else in the temporary folder of the system."""
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"Source file does not exist: {path}")
    if path.suffix.lower() == ".hwpx":
        return _inspect_hwpx(path)
    if path.suffix.lower() != ".hwp":
        raise ValueError("Inspection supports HWPX and HWP documents.")
    with tempfile.TemporaryDirectory(prefix="korea-rnd-inspect-", dir=folder) as directory:
        converted = Path(directory) / "inspection.hwpx"
        before = convert_document(path, converted, "hwpx")["source_sha256"]
        result = _inspect_hwpx(converted)
    result.update(source=str(path), source_sha256=before, format="hwp", backend="hancom_to_hwpx")
    return result


_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+")
_REVIEW_NOTE = re.compile(r"(?:\d+-\d+|별첨\s*\d+|표\s*\d+)[^.\n]{0,40}일치(?:한다|함)|(?<![가-힣])(?:검수|검토|대조|수정|작업)\s*(?:완료|메모)\s*[.)]?\s*$|TODO|FIXME")


def _squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _long_sentences(text: str, min_chars: int) -> list[str]:
    """Sentences of at least min_chars, counted with single spaces between words."""
    flat = [re.sub(r"\s+", " ", part).strip() for part in _SENTENCE_END.split(text)]
    return [part for part in flat if len(part) >= min_chars]


def _section_tables(root: ET.Element) -> list[dict]:
    """Every table with its own cells; nested tables stay separate and keep inspection's table_index."""
    indices = {p: index for index, p in enumerate(root.iter(HP + "p"))}
    tables = []
    for table_index, table in enumerate(root.iter(HP + "tbl")):
        cells, shape = [], []
        for row_position, row in enumerate(table.findall(HP + "tr")):
            for col_position, cell in enumerate(row.findall(HP + "tc")):
                address, span = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan")
                row_at = int(address.get("rowAddr", row_position)) if address is not None else row_position
                col_at = int(address.get("colAddr", col_position)) if address is not None else col_position
                shape.append((row_at, col_at, span.get("rowSpan", "1") if span is not None else "1",
                              span.get("colSpan", "1") if span is not None else "1"))
                holder = cell.find(HP + "subList")
                for paragraph in (holder if holder is not None else cell).findall(HP + "p"):
                    text = _paragraph_text(paragraph)[0]
                    if text.strip():
                        cells.append({"row": row_at, "col": col_at, "para_index": indices[paragraph], "text": text})
        tables.append({"table_index": table_index, "id": table.get("id"), "shape": tuple(sorted(shape)), "cells": cells})
    return tables


def _fixed_sentences(template: Path, min_chars: int) -> set[str]:
    fixed = set()
    with zipfile.ZipFile(template) as archive:
        for _, member in _sections(archive):
            for paragraph in _parse(archive.read(member)).iter(HP + "p"):
                text = _paragraph_text(paragraph)[0]
                fixed.add(_squeeze(text))
                fixed.update(_squeeze(sentence) for sentence in _long_sentences(text, min_chars))
    return fixed


def _audit_form_group(section: int, group: list[dict], fixed: set[str], min_chars: int, similarity: float, max_items: int) -> dict | None:
    occurrences: dict[str, list[dict]] = {}
    texts: dict[str, str] = {}
    sentence_count = 0
    by_address: dict[tuple, list[dict]] = {}
    for table in group:
        seen = set()
        own_cells: dict[tuple, dict] = {}
        for cell in table["cells"]:
            for sentence in _long_sentences(cell["text"], min_chars):
                key = _squeeze(sentence)
                if key in fixed or key in seen:
                    continue
                seen.add(key)
                texts.setdefault(key, sentence)
                occurrences.setdefault(key, []).append({"table_index": table["table_index"], "row": cell["row"], "col": cell["col"], "para_index": cell["para_index"]})
            entry = own_cells.setdefault((cell["row"], cell["col"]), {"table_index": table["table_index"], "para_index": cell["para_index"], "parts": []})
            entry["parts"].append(cell["text"])
        sentence_count += len(seen)
        for address, entry in own_cells.items():
            joined = re.sub(r"\s+", " ", " ".join(entry["parts"])).strip()
            key = _squeeze(joined)
            if len(joined) >= min_chars and key not in fixed:
                by_address.setdefault(address, []).append({**entry, "key": key, "text": joined})
    if not sentence_count:
        return None
    reused = {key: places for key, places in occurrences.items() if len(places) > 1}
    repeated = [{"text": texts[key], "tables": len(places), "has_number": bool(re.search(r"\d", key)), "in_all_tables": len(places) == len(group), "places": places[:3]}
                for key, places in reused.items()]
    repeated.sort(key=lambda item: (not item["has_number"], item["in_all_tables"], -item["tables"], item["places"][0]["para_index"]))
    copied, near, long_cells = set(), [], 0
    for address, items in sorted(by_address.items()):
        long_cells += len(items)
        best, pairs, involved = None, 0, set()
        for left, right in combinations(items, 2):
            if left["key"] == right["key"]:
                copied.update({(address, left["table_index"]), (address, right["table_index"])})
                continue
            matcher = SequenceMatcher(None, left["key"], right["key"], autojunk=False)
            if matcher.real_quick_ratio() < similarity or matcher.quick_ratio() < similarity:
                continue
            ratio = matcher.ratio()
            if ratio >= similarity:
                pairs += 1
                involved.update({left["para_index"], right["para_index"]})
                copied.update({(address, left["table_index"]), (address, right["table_index"])})
                if best is None or ratio > best[0]:
                    best = (ratio, left, right)
        if best:
            near.append({"row": address[0], "col": address[1], "pairs": pairs, "ratio": round(best[0], 3), "para_indexes": sorted(involved),
                         "examples": [{"table_index": item["table_index"], "para_index": item["para_index"], "text": item["text"]} for item in best[1:]]})
    near.sort(key=lambda item: (-item["pairs"], -item["ratio"]))
    used = sum(len(places) for places in reused.values())
    return {"section": section, "tables": [{"table_index": table["table_index"], "id": table["id"]} for table in group],
            "sentence_count": sentence_count, "repeated_sentences": used, "repeat_ratio": round(used / sentence_count, 3),
            "long_cells": long_cells, "copied_cells": len(copied), "copied_cell_ratio": round(len(copied) / long_cells, 3) if long_cells else 0.0,
            "repeated_total": len(repeated), "repeated": repeated[:max_items],
            "near_duplicates_total": len(near), "near_duplicates": near[:max_items]}


def audit_repetition(source: Path, template: Path | None = None, min_chars: int = 25, similarity: float = 0.8, max_items: int = 15) -> dict:
    """List copied wording across tables filled from one form, and leftover review notes; never edits."""
    source = Path(source).resolve()
    if source.suffix.lower() != ".hwpx" or not source.is_file():
        raise ValueError("Repetition audit requires an existing .hwpx input.")
    if not 5 <= min_chars <= 500 or not 0.5 <= similarity <= 1 or not 1 <= max_items <= 500:
        raise ValueError("Use 5<=min_chars<=500, 0.5<=similarity<=1 and 1<=max_items<=500.")
    fixed, template_hash = set(), None
    if template is not None:
        template = Path(template).resolve()
        if template.suffix.lower() != ".hwpx" or not template.is_file():
            raise ValueError("The template must be an existing .hwpx made from the blank form.")
        template_hash = _hash(template)
        fixed = _fixed_sentences(template, min_chars)
    groups, notes, checked = [], [], 0
    with zipfile.ZipFile(source) as archive:
        for section, member in _sections(archive):
            root = _parse(archive.read(member))
            shapes: dict[tuple, list[dict]] = {}
            for table in _section_tables(root):
                if len(table["shape"]) >= 4:
                    shapes.setdefault(table["shape"], []).append(table)
            for group in shapes.values():
                if len(group) > 1 and (report := _audit_form_group(section, group, fixed, min_chars, similarity, max_items)):
                    checked += 1
                    if report["repeated_total"] or report["near_duplicates_total"]:
                        groups.append(report)
            for index, paragraph in enumerate(root.iter(HP + "p")):
                for sentence in _SENTENCE_END.split(_paragraph_text(paragraph)[0]):
                    if (match := _REVIEW_NOTE.search(sentence)) and _squeeze(sentence) not in fixed:
                        notes.append({"section": section, "para_index": index, "match": match[0], "text": re.sub(r"\s+", " ", sentence).strip()[:160]})
    groups.sort(key=lambda item: (-item["repeated_sentences"], item["section"]))
    return {"source": str(source), "sha256": _hash(source), "template_sha256": template_hash, "fixed_text_excluded": template is not None,
            "min_chars": min_chars, "similarity": similarity, "groups_checked": checked, "groups": groups, "review_notes_total": len(notes),
            "review_notes": notes[:max_items], "content_review": "pending",
            "scope": "Candidates from same-shaped tables and note patterns only. Without a template, form-fixed sentences count as repeats. "
                     "A low ratio does not prove the content is right: compare each repeated sentence that has a number, and each near duplicate, with the body text."}


def _replace(paragraph: ET.Element, old: str, new: str) -> None:
    if _has_tracked_changes(paragraph):
        raise ValueError("The paragraph holds tracked changes, and words marked as deleted still read as its text. Accept or reject them in Hancom first.")
    text, segments, barriers = _paragraph_text(paragraph)
    if not isinstance(old, str) or not isinstance(new, str):
        raise ValueError("old_text and new_text must be strings.")
    if _unwritable(re.sub(r"[\t\n]", "", new)) or re.findall(r"[\t\n]", new) != re.findall(r"[\t\n]", old):
        raise ValueError("new_text must be plain text. It keeps the tabs and line breaks of old_text in their order; this tool neither adds nor removes them.")
    if not old:
        if text or barriers:
            raise ValueError("An empty old_text can only fill an empty paragraph without controls. This paragraph has text or holds a table, picture or control; to fill a table cell, inspect the table and target the cell's own paragraph.")
        if segments:
            segments[0].node.text = new
        else:
            run = paragraph.find(HP + "run")
            if run is None:
                raise ValueError("Empty paragraph has no styled run; no style will be invented.")
            ET.SubElement(run, HP + "t").text = new
        return
    start = _unique_index(text, old)
    if start < 0 and old in text:
        raise ValueError("old_text occurs more than once in this paragraph; add the words beside the one you mean.")
    if start < 0:
        raise ValueError(f'old_text is not in this paragraph, which reads "{text[:200]}".')
    # Tabs and line breaks stay where they are; the words between them are replaced piece by piece.
    pieces, position = [], start
    for piece, words in zip(re.split(r"[\t\n]", old), re.split(r"[\t\n]", new), strict=True):
        pieces.append((position, position + len(piece), words))
        position += len(piece) + 1
    if any(first < barrier < last for first, last, _ in pieces for barrier in barriers):
        inside = [start, *sorted(barrier for barrier in barriers if start < barrier < start + len(old)), start + len(old)]
        parts = [part for a, b in pairwise(inside) if (part := text[a:b].strip("\t\r\n"))]
        raise ValueError(f"old_text crosses a note, field, picture or other control. Replace the parts between them one by one: {json.dumps(parts, ensure_ascii=False)}")
    # From the last piece to the first, so that the positions of the earlier ones stay true.
    for first, last, words in reversed(pieces):
        affected = [s for s in segments if s.start < last and s.start + len(s.value) > first]
        if first == last:
            # Nothing stood here. Behind a tab the words begin the text that starts there; before one they end the text in front of it.
            touching = [s for s in segments if s.start <= first <= s.start + len(s.value)]
            affected = [s for s in touching if s.start == first and first > start][:1] or touching[:1]
        if not affected:
            raise ValueError("No editable text span was found.")
        for segment in affected:
            left, right = max(0, first - segment.start), min(len(segment.value), last - segment.start)
            segment.value = segment.value[:left] + (words if segment is affected[0] else "") + segment.value[right:]
            setattr(segment.node, segment.attribute, segment.value)


def _save_edits(source: Path, output: Path, before: str, archive: zipfile.ZipFile, roots: dict, members: dict, extra: dict | None = None) -> None:
    changed = {}
    targets = {members[section]: root for section, root in roots.items()}
    targets.update(extra or {})
    for member, root in targets.items():
        with _XML_LOCK:
            for _, namespace in ET.iterparse(BytesIO(archive.read(member)), events=("start-ns",)):
                prefix, uri = namespace
                if not re.fullmatch(r"ns\d+", prefix):
                    ET.register_namespace(prefix, uri)
            changed[member] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        try:
            _parse(changed[member])
        except ET.ParseError as error:
            raise ValueError(f"The edit would leave {member} unreadable ({error}); nothing was written.") from error
    with tempfile.TemporaryDirectory(prefix="korea-rnd-edit-", dir=output.parent) as directory:
        staged = Path(directory) / output.name
        with zipfile.ZipFile(staged, "w") as destination:
            destination.comment = archive.comment
            for info in archive.infolist():
                destination.writestr(info, changed.get(info.filename, archive.read(info.filename)))
        if _hash(source) != before:
            raise RuntimeError("Source changed during editing; output was not published.")
        _publish(staged, output)


def edit_hwpx(source: Path, output: Path, edits: list[dict]) -> dict:
    source, output, before = _pair(source, output)
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("Portable editing requires .hwpx source and output paths.")
    if not edits:
        raise ValueError("At least one explicit paragraph edit is required.")
    with zipfile.ZipFile(source) as archive:
        members = dict(_sections(archive))
        roots, problems = {}, []
        for position, edit in enumerate(edits):
            if set(edit) != {"section", "para_index", "old_text", "new_text"}:
                raise ValueError(f"Edit {position}: each edit needs section, para_index, old_text and new_text only.")
            section, index = edit["section"], edit["para_index"]
            if type(section) is not int or section not in members or type(index) is not int or index < 0:
                raise ValueError(f"Edit {position}: section and para_index must identify an inspected paragraph.")
            if section not in roots:
                roots[section] = _parse(archive.read(members[section]))
            paragraphs = list(roots[section].iter(HP + "p"))
            if index >= len(paragraphs):
                raise ValueError(f"Edit {position}: para_index is outside the inspected section.")
            try:
                _replace(paragraphs[index], edit["old_text"], edit["new_text"])
            except ValueError as error:
                # The whole batch is refused, so a caller must learn every entry to fix at once.
                problems.append(f"Edit {position} (section {section}, para_index {index}): {error}")
                continue
            for cache in paragraphs[index].findall(HP + "linesegarray"):
                paragraphs[index].remove(cache)
        if problems:
            raise ValueError(_told(problems, "edits"))
        _save_edits(source, output, before, archive, roots, members)
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True, "edits_applied": len(edits), "rendered_verified": False}


def _told(problems: list[str], kind: str) -> str:
    """The whole call is refused, so a caller must learn every entry to correct at once."""
    more = f"\n{len(problems) - 10} more {kind} do not match either." if len(problems) > 10 else ""
    return "Nothing was written.\n" + "\n".join(problems[:10]) + more


def _opens_with(text: str, quoted: object) -> bool:
    """Whether text begins with the words a caller quotes from it. Spaces in front do not count, and an empty quote fits only an empty text."""
    return isinstance(quoted, str) and (text.lstrip().startswith(quoted.lstrip()) if quoted.strip() else not text.strip())


def _style_request(style: object) -> dict:
    if not isinstance(style, dict) or not style or set(style) - _STYLE_KEYS:
        raise ValueError(f"style accepts only {sorted(_STYLE_KEYS)}.")
    for key, value in style.items():
        if key in {"bold", "keep_with_next", "keep_lines"}:
            if type(value) is not bool:
                raise ValueError(f"style.{key} must be true or false.")
        elif type(value) not in {int, float} or not math.isfinite(value) or not -100 <= value <= 100:
            raise ValueError(f"style.{key} must be a finite number of millimetres within ±100.")
    return dict(style)


class _StyleCloner:
    """Derive header properties from an inspected reference without editing shared ones."""

    def __init__(self, header: ET.Element):
        self.header = header
        lists = {_local(node.tag): node for node in header.iter() if _local(node.tag) in {"charProperties", "paraProperties"}}
        if set(lists) != {"charProperties", "paraProperties"}:
            raise ValueError("header.xml lacks character or paragraph property lists; style overrides are unavailable.")
        self.chars, self.paras = lists["charProperties"], lists["paraProperties"]
        self.cache: dict[tuple, str] = {}
        self.added = 0

    def derive(self, para_id: str, char_id: str, style: dict) -> tuple[str, str]:
        new_para, new_char = para_id, char_id
        if "bold" in style:
            new_char = self.cache.get(("char", char_id, style["bold"]))
            if new_char is None:
                clone = self._clone(self.chars, char_id, "character")
                self._set_bold(clone, style["bold"])
                new_char = self.cache[("char", char_id, style["bold"])] = clone.get("id")
        paragraph_style = tuple(sorted((k, v) for k, v in style.items() if k != "bold"))
        if paragraph_style and (new_para := self.cache.get(("para", para_id, paragraph_style))) is None:
            clone = self._clone(self.paras, para_id, "paragraph")
            for name, source in (("intent", "first_line_indent_mm"), ("left", "left_margin_mm")):
                if source in style:
                    self._set_margin(clone, name, round(style[source] * _HWPUNIT_PER_MM))
            for attribute, source in (("keepWithNext", "keep_with_next"), ("keepLines", "keep_lines")):
                if source in style:
                    settings = [node for node in clone if _local(node.tag) == "breakSetting"]
                    if not settings:
                        raise ValueError("Reference paragraph property has no breakSetting to adjust.")
                    settings[0].set(attribute, "1" if style[source] else "0")
            new_para = self.cache[("para", para_id, paragraph_style)] = clone.get("id")
        return new_para or para_id, new_char

    def _clone(self, container: ET.Element, identifier: str, kind: str) -> ET.Element:
        source = next((node for node in container if node.get("id") == identifier), None)
        if source is None:
            raise ValueError(f"Reference {kind} property {identifier!r} is missing from header.xml.")
        clone = deepcopy(source)
        clone.set("id", str(max((int(node.get("id")) for node in container if (node.get("id") or "").isdecimal()), default=-1) + 1))
        container.append(clone)
        container.set("itemCnt", str(len(container)))
        self.added += 1
        return clone

    @staticmethod
    def _set_bold(char_pr: ET.Element, enabled: bool) -> None:
        existing = [node for node in char_pr if _local(node.tag) == "bold"]
        if enabled and not existing:
            later = {"underline", "strikeout", "outline", "shadow", "emboss", "engrave", "supscript", "subscript"}
            position = next((i for i, node in enumerate(char_pr) if _local(node.tag) in later), len(char_pr))
            char_pr.insert(position, ET.Element(HH + "bold"))
        elif not enabled:
            for node in existing:
                char_pr.remove(node)

    @staticmethod
    def _set_margin(para_pr: ET.Element, name: str, hwpunit: int) -> None:
        """Hancom lays the page out with the HwpUnitChar branch, or a margin outside any switch, as it stands; the default branch for older readers holds twice the value."""
        parents = {child: parent for parent in para_pr.iter() for child in parent}
        margins = [node for node in para_pr.iter() if _local(node.tag) == "margin"]
        if not margins:
            raise ValueError("Reference paragraph property has no margin to adjust.")
        order = ["intent", "left", "right", "prev", "next"]
        for margin in margins:
            node, factor = margin, 1
            while node in parents:
                node = parents[node]
                if _local(node.tag) == "default":
                    factor = 2
                    break
            target = next((child for child in margin if _local(child.tag) == name), None)
            if target is None:
                position = sum(1 for child in margin if _local(child.tag) in order[:order.index(name)])
                target = ET.Element(HC + name)
                margin.insert(position, target)
            target.set("value", str(hwpunit * factor))
            target.set("unit", "HWPUNIT")


def _plain_paragraph(paragraph: ET.Element) -> list[ET.Element]:
    runs = paragraph.findall(HP + "run")
    if not runs or any(child.tag not in {HP + "run", HP + "linesegarray"} for child in paragraph):
        raise ValueError("Paragraph must contain only plain text runs and optional line layout cache.")
    for run in runs:
        if any(child.tag != HP + "t" or len(child) for child in run):
            raise ValueError("Paragraph has structural controls, tabs, fields, tables or pictures.")
    return runs


def replace_paragraphs(source: Path, output: Path, section: int, para_index: int, paragraphs: list[dict]) -> dict:
    """Replace one plain paragraph using explicit styles from inspected references.

    Reference indices belong to the original section; -1 selects the target.
    A reference needs uniform run attributes because plain text supplies no
    mapping to multiple character styles. No controls or cached layout are copied.
    """
    return replace_paragraph_batch(source, output, section, [{"para_index": para_index, "paragraphs": paragraphs}])


def replace_paragraph_batch(source: Path, output: Path, section: int, replacements: list[dict]) -> dict:
    """Replace several plain paragraphs of one section in a single saved file; indices all refer to the source."""
    source, output, before = _pair(source, output)
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("Paragraph replacement requires .hwpx source and output paths.")
    if not isinstance(replacements, list) or not replacements or any(not isinstance(item, dict) or set(item) != {"para_index", "paragraphs"} for item in replacements):
        raise ValueError("Each replacement needs para_index and paragraphs.")
    if any(not item["paragraphs"] for item in replacements):
        raise ValueError("At least one replacement paragraph is required.")
    with zipfile.ZipFile(source) as archive:
        members = dict(_sections(archive))
        if type(section) is not int or section not in members or any(type(item["para_index"]) is not int or item["para_index"] < 0 for item in replacements):
            raise ValueError("section and para_index must identify an inspected paragraph.")
        if len({item["para_index"] for item in replacements}) != len(replacements):
            raise ValueError("Each para_index can be replaced once per call.")
        root = _parse(archive.read(members[section]))
        original = list(root.iter(HP + "p"))
        if any(item["para_index"] >= len(original) for item in replacements):
            raise ValueError("para_index is outside the inspected section.")
        used_ids = set()
        for number, member in members.items():
            other = root if number == section else _parse(archive.read(member))
            used_ids.update(p.get("id") for p in other.iter(HP + "p"))
        identifier = max((int(value) for value in used_ids if value and value.isdecimal()), default=0) + 1
        parents = {child: parent for parent in root.iter() for child in parent}
        cloner, created = None, 0
        for item in replacements:
            target = original[item["para_index"]]
            _plain_paragraph(target)
            built = []
            for block in item["paragraphs"]:
                if not isinstance(block, dict) or not {"text", "reference_para_index"} <= set(block) or set(block) - {"text", "reference_para_index", "style"}:
                    raise ValueError("Each paragraph needs text and reference_para_index, with an optional style.")
                text, reference = block["text"], block["reference_para_index"]
                style = _style_request(block["style"]) if "style" in block else None
                if not isinstance(text, str) or _unwritable(text):
                    raise ValueError("Paragraph text must be plain text without tabs, line breaks or XML control characters.")
                if type(reference) is not int or reference < -1 or reference >= len(original):
                    raise ValueError("reference_para_index must be -1 or an inspected paragraph in this section.")
                template = target if reference == -1 else original[reference]
                runs = _plain_paragraph(template)
                if any(run.attrib != runs[0].attrib for run in runs):
                    raise ValueError("Style reference has mixed character styles; choose a paragraph with uniform run attributes.")
                if identifier > 4294967295:
                    raise ValueError("No fresh paragraph identifier is available.")
                new = ET.Element(HP + "p", dict(template.attrib))
                new.set("id", str(identifier))
                identifier += 1
                for flag in ("pageBreak", "columnBreak"):
                    if not built and flag in target.attrib:
                        new.set(flag, target.attrib[flag])
                    elif flag in new.attrib:
                        new.set(flag, "0")
                run = ET.SubElement(new, HP + "run", {key: value for key, value in runs[0].attrib.items() if key != "id"})
                if style:
                    if cloner is None:
                        if "Contents/header.xml" not in archive.namelist():
                            raise ValueError("style overrides need Contents/header.xml in the HWPX.")
                        cloner = _StyleCloner(_parse(archive.read("Contents/header.xml")))
                    para_ref, char_ref = cloner.derive(template.get("paraPrIDRef"), runs[0].get("charPrIDRef"), style)
                    new.set("paraPrIDRef", para_ref)
                    run.set("charPrIDRef", char_ref)
                ET.SubElement(run, HP + "t").text = text
                built.append(new)
            parent = parents.get(target)
            if parent is None:
                raise ValueError("Selected paragraph has no replaceable parent.")
            position = list(parent).index(target)
            parent.remove(target)
            for offset, paragraph in enumerate(built):
                parent.insert(position + offset, paragraph)
            built[-1].tail = target.tail
            created += len(built)
        _save_edits(source, output, before, archive, {section: root}, members, {"Contents/header.xml": cloner.header} if cloner else None)
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True, "paragraphs_created": created, "targets_replaced": len(replacements),
            "style_properties_added": cloner.added if cloner else 0, "rendered_verified": False, "reinspect_required": True}


def _drop_layout_cache(node: ET.Element) -> None:
    for paragraph in node.iter(HP + "p"):
        for cache in paragraph.findall(HP + "linesegarray"):
            paragraph.remove(cache)


def _drop_outer_caches(root: ET.Element, node: ET.Element) -> None:
    """The paragraphs around node were laid out with its old height."""
    parents = {child: parent for parent in root.iter() for child in parent}
    while node in parents:
        node = parents[node]
        if node.tag == HP + "p":
            for cache in node.findall(HP + "linesegarray"):
                node.remove(cache)


def _deletable_paragraph(paragraph: ET.Element, with_pictures: bool = False) -> None:
    """Text, tabs and line breaks may go; tables, fields and section controls may not. Pictures go only when asked."""
    if any(child.tag not in {HP + "run", HP + "linesegarray"} for child in paragraph):
        raise ValueError("Paragraph holds structural content and cannot be deleted.")
    for run in paragraph.findall(HP + "run"):
        for child in run:
            if with_pictures and child.tag == HP + "pic":
                continue
            if child.tag != HP + "t" or any(_local(item.tag) not in {"tab", "lineBreak", "nbSpace", "fwSpace", "hyphen"} for item in child):
                raise ValueError("Paragraph has structural controls, fields, tables or pictures and cannot be deleted.")


def delete_blocks(source: Path, output: Path, section: int, blocks: list[dict], expected_sha256: str) -> dict:
    """Remove paragraphs or whole tables after matching their inspected text. A table cell keeps at least one paragraph."""
    source, output, before = _pair(source, output)
    if before != expected_sha256:
        raise ValueError("Source changed; inspect it again before using paragraph or table indices.")
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("Block deletion requires .hwpx source and output paths.")
    if type(section) is not int or not isinstance(blocks, list) or not blocks:
        raise ValueError("Specify a section and at least one block to delete.")
    with zipfile.ZipFile(source) as archive:
        members = dict(_sections(archive))
        if section not in members:
            raise ValueError("section is outside the inspected document.")
        root = _parse(archive.read(members[section]))
        paragraphs, tables = list(root.iter(HP + "p")), list(root.iter(HP + "tbl"))
        parents = {child: parent for parent in root.iter() for child in parent}
        chosen_paragraphs, chosen_tables, cleared_paragraphs, deleted, seen = [], [], [], [], set()
        for position, block in enumerate(blocks):
            try:
                if not isinstance(block, dict) or not isinstance(block.get("reason"), str) or not block["reason"].strip():
                    raise ValueError("Each block needs a reason quoting the form wording that allows the deletion.")
                keys = set(block) - {"reason"}
                if keys == {"para_index", "old_text", "text_only"}:
                    # A paragraph holding section or page-number controls keeps them; only its words go.
                    index, expected = block["para_index"], block["old_text"]
                    if block["text_only"] is not True or type(index) is not int or not 0 <= index < len(paragraphs) or ("p", index) in seen:
                        raise ValueError("text_only must be true and para_index must identify one inspected paragraph, once.")
                    paragraph = paragraphs[index]
                    if _has_tracked_changes(paragraph):
                        raise ValueError(f"Paragraph {index} holds tracked changes. Accept or reject them in Hancom first.")
                    text = _paragraph_text(paragraph)[0]
                    if not expected or text != expected:
                        raise ValueError(f'Paragraph {index} no longer matches old_text; it reads "{text[:200]}".')
                    seen.add(("p", index))
                    cleared_paragraphs.append(paragraph)
                    deleted.append({"kind": "text", "index": index, "text": text[:80], "reason": block["reason"]})
                elif keys in ({"para_index", "old_text"}, {"para_index", "old_text", "pictures"}):
                    # pictures=true removes a form's example picture together with its paragraph.
                    index, expected = block["para_index"], block["old_text"]
                    if type(index) is not int or not 0 <= index < len(paragraphs) or ("p", index) in seen:
                        raise ValueError("para_index must identify one inspected paragraph, once.")
                    paragraph = paragraphs[index]
                    holder = parents.get(paragraph)
                    if holder is not root and (holder is None or parents.get(holder) is None or parents[holder].tag != HP + "tc"):
                        raise ValueError("Only paragraphs of the text itself or of a table cell can be deleted.")
                    _deletable_paragraph(paragraph, block.get("pictures") is True)
                    text = _paragraph_text(paragraph)[0]
                    if text != expected:
                        raise ValueError(f'Paragraph {index} no longer matches old_text; it reads "{text[:200]}".')
                    if holder is not root and all(other is paragraph or other in chosen_paragraphs for other in holder.findall(HP + "p")):
                        raise ValueError("A table cell must keep one paragraph; empty this one with text_only.")
                    seen.add(("p", index))
                    chosen_paragraphs.append(paragraph)
                    deleted.append({"kind": "paragraph", "index": index, "text": text[:80], "reason": block["reason"]})
                elif keys in ({"table_index", "first_text"}, {"table_index", "first_text", "nested"}):
                    index, expected = block["table_index"], block["first_text"]
                    if type(index) is not int or not 0 <= index < len(tables) or ("t", index) in seen:
                        raise ValueError("table_index must identify one inspected table, once.")
                    table = tables[index]
                    node, inside_table = table, False
                    while node in parents:
                        node = parents[node]
                        inside_table = inside_table or node.tag == HP + "tbl"
                    if inside_table and block.get("nested") is not True:
                        raise ValueError("Nested tables are kept unless nested is true; delete the outer table or confirm with nested.")
                    run = parents.get(table)
                    host = parents.get(run)
                    if run is None or run.tag != HP + "run" or host is None or (not inside_table and parents.get(host) is not root):
                        raise ValueError("Only inline tables held by a section-level paragraph can be deleted.")
                    first = next((text for text in (_paragraph_text(p)[0].strip() for p in table.iter(HP + "p")) if text), "")
                    if not _opens_with(first, expected):
                        raise ValueError(f'Table {index} does not start with first_text; the first text in it is "{first[:80]}".' if first else f"Table {index} holds no text; leave first_text empty.")
                    seen.add(("t", index))
                    chosen_tables.append((table, run, host))
                    deleted.append({"kind": "table", "index": index, "text": first[:80], "reason": block["reason"]})
                else:
                    raise ValueError("Each block needs para_index and old_text, or table_index and first_text, plus reason.")
            except ValueError as error:
                raise ValueError(f"Block {position}: {error}") from error
        breaks = 0
        for paragraph in cleared_paragraphs:
            for run in paragraph.findall(HP + "run"):
                for child in list(run):
                    if child.tag == HP + "t":
                        run.remove(child)
            for cache in paragraph.findall(HP + "linesegarray"):
                paragraph.remove(cache)
        for table, run, host in chosen_tables:
            run.remove(table)
            for cache in host.findall(HP + "linesegarray"):
                host.remove(cache)
            leftovers = [child for item in host.findall(HP + "run") for child in item if child.tag != HP + "t" or (child.text or "").strip() or len(child)]
            if not leftovers and not _paragraph_text(host)[0].strip() and parents.get(host) is root:
                breaks += host.get("pageBreak", "0") == "1"
                root.remove(host)
        for paragraph in chosen_paragraphs:
            breaks += paragraph.get("pageBreak", "0") == "1"
            holder = parents[paragraph]
            holder.remove(paragraph)
            if holder is not root:
                _drop_layout_cache(holder)
                _drop_outer_caches(root, holder)
        if root.find(HP + "p") is None:
            raise ValueError("A section must keep at least one paragraph.")
        images = [image.get("binaryItemIDRef") for node in [*chosen_paragraphs, *(table for table, _, _ in chosen_tables)] for image in node.iter(HC + "img")]
        left = sorted({asset["member"] for asset in _picture_assets(archive) if images.count(asset["binary_id"]) >= asset["reference_count"]}) if images else []
        _save_edits(source, output, before, archive, {section: root}, members)
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True, "deleted": deleted,
            "pictures_left_in_file": left, "paragraphs_deleted": len(chosen_paragraphs), "tables_deleted": len(chosen_tables), "texts_cleared": len(cleared_paragraphs), "page_breaks_removed": breaks, "rendered_verified": False, "reinspect_required": True}


def _table_rows(table: ET.Element) -> tuple[list[ET.Element], int]:
    """Validate the existing grid, without repairing or expanding merged cells."""
    try:
        count, columns = int(table.get("rowCnt", "0")), int(table.get("colCnt", "0"))
        rows = table.findall(HP + "tr")
        if count != len(rows) or count <= 0 or columns <= 0 or count * columns > 1_000_000:
            raise ValueError("Invalid or oversized table grid.")
        occupied = set()
        for row_index, row in enumerate(rows):
            if any(cell.tag != HP + "tc" for cell in row):
                raise ValueError("Table rows must contain only cells.")
            for cell in row:
                address, span = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan")
                if address is None or span is None:
                    raise ValueError("Table cell address/span is missing.")
                r, c = int(address.get("rowAddr", "-1")), int(address.get("colAddr", "-1"))
                rs, cs = int(span.get("rowSpan", "0")), int(span.get("colSpan", "0"))
                if r != row_index or c < 0 or rs <= 0 or cs <= 0 or r + rs > count or c + cs > columns:
                    raise ValueError("Table cell address/span is outside its grid.")
                positions = {(y, x) for y in range(r, r + rs) for x in range(c, c + cs)}
                if positions & occupied:
                    raise ValueError("Table cells overlap.")
                occupied.update(positions)
        if len(occupied) != count * columns:
            raise ValueError("Table grid contains uncovered positions.")
        return rows, columns
    except (TypeError, ValueError) as error:
        raise ValueError(f"Cannot edit table grid: {error}") from error


def _data_row(row: ET.Element, columns: int) -> int:
    """Accept only unnamed, unmerged, equal-height plain-text data cells."""
    cells, heights = list(row), set()
    if len(cells) != columns:
        raise ValueError("Data row must have one unmerged cell per column.")
    for column, cell in enumerate(cells):
        span, address, size, sublist = (cell.find(HP + name) for name in ("cellSpan", "cellAddr", "cellSz", "subList"))
        if span.get("rowSpan") != "1" or span.get("colSpan") != "1" or int(address.get("colAddr")) != column:
            raise ValueError("Data rows with merged or unordered cells are unsupported.")
        if cell.get("header", "0") != "0" or cell.get("protect", "0") != "0" or cell.get("name", ""):
            raise ValueError("Header, protected or named cells cannot be used as data rows.")
        if size is None or sublist is None or int(size.get("width", "0")) <= 0 or int(size.get("height", "0")) <= 0:
            raise ValueError("Data cells need explicit positive width and height.")
        if any(child.tag not in {HP + "subList", HP + "cellAddr", HP + "cellSpan", HP + "cellSz", HP + "cellMargin"} for child in cell):
            raise ValueError("Data cell has unsupported structural content.")
        if len(sublist) != 1 or sublist[0].tag != HP + "p":
            raise ValueError("Reference/deleted cells must each contain one plain paragraph.")
        if any(sublist.get(key, "0") not in {"", "0"} for key in ("id", "linkListIDRef", "linkListNextIDRef", "hasTextRef", "hasNumRef")):
            raise ValueError("Data cells with linked or identified sublists are unsupported.")
        paragraph = sublist[0]
        runs = _plain_paragraph(paragraph)
        if any(run.attrib != runs[0].attrib for run in runs):
            raise ValueError("Data cell paragraph has mixed character styles.")
        if any(paragraph.get(key, "0") != "0" for key in ("pageBreak", "columnBreak")):
            raise ValueError("Data cell paragraph has an explicit page or column break.")
        if any(node is not paragraph and node.get("id", "") for node in cell.iter()):
            raise ValueError("Data cell has an unsupported object identifier.")
        heights.add(int(size.get("height")))
    if len(heights) != 1:
        raise ValueError("Data cells must have equal explicit row heights.")
    return heights.pop()


def edit_table_rows(source: Path, output: Path, section: int, table_index: int, start_row: int,
                    delete_count: int, rows: list[list[str]], reference_row: int, expected_sha256: str) -> dict:
    """Splice plain data rows; preserve columns, merged headers and other rows."""
    source, output, before = _pair(source, output)
    if before != expected_sha256:
        raise ValueError("Source changed; inspect it again before using table indices.")
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("Table row editing requires .hwpx source and output paths.")
    if any(type(value) is not int or value < 0 for value in (section, table_index, start_row, delete_count)):
        raise ValueError("section, table_index, start_row and delete_count must be nonnegative integers.")
    if not isinstance(rows, list) or not (rows or delete_count) or type(reference_row) is not int:
        raise ValueError("Specify rows to insert and/or a positive delete_count, with an explicit reference_row.")
    with zipfile.ZipFile(source) as archive:
        members = dict(_sections(archive))
        if section not in members:
            raise ValueError("section is outside the inspected document.")
        root = _parse(archive.read(members[section]))
        tables = list(root.iter(HP + "tbl"))
        if table_index >= len(tables):
            raise ValueError("table_index is outside the inspected section.")
        table = tables[table_index]
        parents = {child: parent for parent in root.iter() for child in parent}
        node, host = table, None
        while node in parents:
            node = parents[node]
            if node.tag == HP + "tbl":
                raise ValueError("Nested tables cannot be edited by the simple row tool.")
            if host is None and node.tag == HP + "p":
                host = node
        if len(list(table.iter(HP + "tbl"))) != 1:
            raise ValueError("Tables containing nested tables are unsupported.")
        if table.find(HP + "cellzoneList") is not None:
            raise ValueError("Tables with row-addressed cell zones are unsupported.")
        original, columns = _table_rows(table)
        end = start_row + delete_count
        if start_row > len(original) or end > len(original) or len(original) - delete_count + len(rows) <= 0:
            raise ValueError("Requested row range is outside the table or removes every row.")
        for cell in table.findall(HP + "tr/" + HP + "tc"):
            r = int(cell.find(HP + "cellAddr").get("rowAddr"))
            rs = int(cell.find(HP + "cellSpan").get("rowSpan"))
            if r < start_row < r + rs or r < end < r + rs:
                raise ValueError("A merged cell crosses the requested row boundary.")
        removed_height = sum(_data_row(row, columns) for row in original[start_row:end])
        template = None
        if rows:
            if not 0 <= reference_row < len(original):
                raise ValueError("reference_row must identify an inspected data row.")
            template = original[reference_row]
            height = _data_row(template, columns)
        elif reference_row != -1:
            raise ValueError("Deletion without inserted rows requires reference_row=-1.")
        for values in rows:
            if not isinstance(values, list) or len(values) != columns or any(not isinstance(text, str) or _unwritable(text) for text in values):
                raise ValueError("Each inserted row needs one plain string per column, without tabs or line breaks.")
        size = table.find(HP + "sz")
        position = table.find(HP + "pos")
        if size is None or size.get("heightRelTo") != "ABSOLUTE" or size.get("protect", "0") != "0" or int(size.get("height", "0")) <= 0 or table.get("cellSpacing", "0") != "0" or table.get("lock", "0") != "0" or position is None or position.get("treatAsChar") != "1":
            raise ValueError("Simple row editing requires an unlocked inline table with absolute height and zero cell spacing; edit the rows of a table that is not 글자처럼 취급 with proposal_restructure_table.")
        new_height = int(size.get("height")) - removed_height + (height * len(rows) if rows else 0)
        if not 0 < new_height <= 4294967295:
            raise ValueError("Resulting table height is outside the supported range.")
        used_ids = set()
        for number, member in members.items():
            other = root if number == section else _parse(archive.read(member))
            used_ids.update(p.get("id") for p in other.iter(HP + "p"))
        identifier = max((int(value) for value in used_ids if value and value.isdecimal()), default=0) + 1
        if identifier + len(rows) * columns - 1 > 4294967295:
            raise ValueError("No fresh paragraph identifiers are available.")
        replacements = []
        for values in rows:
            row = deepcopy(template)
            for cell, text in zip(row, values):
                sublist = cell.find(HP + "subList")
                paragraph = sublist.find(HP + "p")
                for cache in ("textWidth", "textHeight"):
                    if cache in sublist.attrib:
                        sublist.set(cache, "0")
                run_attributes = dict(paragraph.find(HP + "run").attrib)
                for child in list(paragraph):
                    paragraph.remove(child)
                paragraph.set("id", str(identifier))
                identifier += 1
                ET.SubElement(ET.SubElement(paragraph, HP + "run", run_attributes), HP + "t").text = text
            replacements.append(row)
        insertion = list(table).index(original[start_row]) if start_row < len(original) else list(table).index(original[-1]) + 1
        for row in original[start_row:end]:
            table.remove(row)
        for offset, row in enumerate(replacements):
            table.insert(insertion + offset, row)
        for index, row in enumerate(table.findall(HP + "tr")):
            for cell in row:
                cell.find(HP + "cellAddr").set("rowAddr", str(index))
        table.set("rowCnt", str(len(original) - delete_count + len(rows)))
        size.set("height", str(new_height))
        if host is not None:
            for cache in host.findall(HP + "linesegarray"):
                host.remove(cache)
        _table_rows(table)
        _save_edits(source, output, before, archive, {section: root}, members)
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output),
            "source_preserved": True, "rows_inserted": len(rows), "rows_deleted": delete_count,
            "section": section, "table_index": table_index, **page_fit(root, table), "rendered_verified": False, "reinspect_required": True}


def _page_resets(paragraph: ET.Element) -> list[tuple[ET.Element, ET.Element, ET.Element]]:
    return [(run, control, reset) for run in paragraph.findall(HP + "run") for control in run.findall(HP + "ctrl") for reset in control.findall(HP + "newNum") if reset.get("numType") == "PAGE"]


def move_page_reset(source: Path, output: Path, section: int, from_para_index: int, to_para_index: int) -> dict:
    """Move one explicitly selected paragraph's own PAGE reset within its section."""
    source, output, before = _pair(source, output)
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("Page-reset movement requires .hwpx source and output paths.")
    if type(section) is not int or any(type(index) is not int or index < 0 for index in (from_para_index, to_para_index)):
        raise ValueError("section and paragraph indices must identify inspected paragraphs.")
    if from_para_index == to_para_index:
        raise ValueError("Source and target paragraphs must be different.")
    with zipfile.ZipFile(source) as archive:
        members = dict(_sections(archive))
        if section not in members:
            raise ValueError("section was not found in the source document.")
        root = _parse(archive.read(members[section]))
        paragraphs = list(root.iter(HP + "p"))
        if max(from_para_index, to_para_index) >= len(paragraphs):
            raise ValueError("Paragraph index is outside the inspected section.")
        origin, target = paragraphs[from_para_index], paragraphs[to_para_index]
        resets = _page_resets(origin)
        if len(resets) != 1:
            raise ValueError("Source paragraph must own exactly one direct run/ctrl/newNum PAGE reset; nested controls are not selected.")
        if _page_resets(target):
            raise ValueError("Target paragraph already owns a PAGE reset.")
        target_run = next((run for run in target.findall(HP + "run") if run.find(HP + "t") is not None), None)
        if target_run is None:
            raise ValueError("Target paragraph must own a text run; nested table text is not selected.")
        source_run, control, reset = resets[0]
        if len(control) == 1:
            source_run.remove(control)
            moved = control
        else:
            if control.attrib:
                raise ValueError("Cannot split a shared control wrapper with attributes; reset ownership is ambiguous.")
            control.remove(reset)
            moved = ET.Element(HP + "ctrl")
            moved.append(reset)
        target_run.insert(list(target_run).index(target_run.find(HP + "t")), moved)
        for paragraph in (origin, target):
            for cache in paragraph.findall(HP + "linesegarray"):
                paragraph.remove(cache)
        _save_edits(source, output, before, archive, {section: root}, members)
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True, "section": section, "from_para_index": from_para_index, "to_para_index": to_para_index, "page_resets_moved": 1, "rendered_verified": False}


def _program_behind(window) -> int | None:
    """An open handle of the program that owns a Hancom window, to see it end or to end it."""
    try:
        number = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(int(window.WindowHandle)), ctypes.byref(number))
        opener = ctypes.windll.kernel32.OpenProcess
        opener.restype = ctypes.c_void_p
        return opener(0x00101001, False, number) if number.value else None  # SYNCHRONIZE, PROCESS_QUERY_LIMITED_INFORMATION and PROCESS_TERMINATE
    except Exception as error:
        _native_stage(f"program.unknown error={type(error).__name__}: {error}")
        return None


def _end_own(program: int, since: float) -> None:
    """End a Hancom that was started after since. An older one belongs to someone else."""
    kernel, program = ctypes.windll.kernel32, ctypes.c_void_p(program)
    times = (ctypes.c_ulonglong * 4)()  # Of its creation, its exit, the kernel and the user, in units of 100 ns; the first counts from 1601.
    if kernel.GetProcessTimes(program, *(ctypes.byref(times, place) for place in range(0, 32, 8))) and times[0] / 1e7 - 11_644_473_600 > since:
        kernel.TerminateProcess(program, 1)
        kernel.WaitForSingleObject(program, 5000)  # Until then its files are in use.


def end_hancom() -> None:
    """End the Hancom of a call whose time has run out, from another thread. The call, which waits for an answer from it, then fails, clears up and lets the next one have its turn."""
    _late.set()
    for program, since in list(_at_work):
        _end_own(program, since)


def _wait_for_end(program: int | None, seconds: float = 10, since: float | None = None) -> None:
    """Let the next call find no Hancom that is still closing. After a crash one can take the Quit and stay all the same, out of sight and with all its memory: one that was started after since is ended then."""
    if program is None:
        return
    kernel, handle = ctypes.windll.kernel32, ctypes.c_void_p(program)
    ended = kernel.WaitForSingleObject(handle, round(seconds * 1000)) == 0
    if not ended and since is not None:
        _end_own(program, since)
    kernel.CloseHandle(handle)
    _native_stage(f"program.ended result={ended}")


@contextmanager
def _one_at_a_time():
    """Wait for the calls of the other servers on this PC. Windows hands a Hancom that is running for automation to the next one who asks, whose document would take the place of the first one."""
    from . import native_worker

    mutex = None
    try:
        import win32event
        mutex = win32event.CreateMutex(None, False, _MUTEX)
    except Exception as error:  # One that belongs to a program with other rights cannot be opened, but that program has a Hancom of its own, too.
        _native_stage(f"mutex.unknown error={type(error).__name__}: {error}")
    seconds = native_worker.timeout_seconds() / 2
    if mutex is not None and win32event.WaitForSingleObject(mutex, round(seconds * 1000)) == win32event.WAIT_TIMEOUT:
        raise RuntimeError(f"Another session on this PC is using Hancom and was not done within {seconds:.0f} s. Run the same call again when it has finished.")
    try:
        yield
    finally:
        if mutex is not None:
            win32event.ReleaseMutex(mutex)


def _has_gone(application, error: BaseException) -> bool:
    """Whether Hancom closed or crashed. pywin32 then raises com_error, which has an hresult, or AttributeError when the name of the call was still to be looked up."""
    # RPC_S_CALL_FAILED, RPC_S_SERVER_UNAVAILABLE, RPC_E_DISCONNECTED and RPC_E_SERVERFAULT.
    if getattr(error, "hresult", None) in {-2147023170, -2147023174, -2147417848, -2147417851}:
        return True
    if application is None or not (isinstance(error, AttributeError) or hasattr(error, "hresult")):
        return False
    try:
        application.XHwpWindows  # A program that is there answers.
    except Exception:
        return True
    return False


@contextmanager
def _hancom():
    if sys.platform != "win32":
        raise RuntimeError("Native HWP conversion and picture insertion require Windows, Hancom Hangul and pywin32.")
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:
        raise RuntimeError("Install the optional windows dependency (pywin32) to use Hancom automation.") from exc
    _native_stage("lock.wait")
    with _one_at_a_time():
        _native_stage("com.initialize.start")
        pythoncom.CoInitialize()
        _native_stage("com.initialize.done")
        application = program = None
        failed, began = False, time.time() - 1  # The clock that dates a program is not that fine.
        try:
            modules = _security_modules()
            # For about half a second after a Quit, Windows can still hand out the program that is closing, and one of the first calls fails. Nothing is open yet, so ask again.
            for pause in (0.5, 1.0, 2.0, None):
                application = program = None
                try:
                    if _late.is_set():
                        raise RuntimeError("no time is left to start Hancom")
                    _native_stage("dispatch.start")
                    application = win32com.client.DispatchEx("HWPFrame.HwpObject")
                    _native_stage("dispatch.done")
                    _native_stage("visibility.start")
                    window = application.XHwpWindows.Item(0)
                    window.Visible = False
                    _native_stage("visibility.done")
                    program = _program_behind(window)
                    _at_work[:] = [(program, began)] if program else []
                    _native_stage("security.register.start")
                    registered = any(application.RegisterModule("FilePathCheckDLL", module) for module in modules)
                    _native_stage(f"security.register.done result={bool(registered)}")
                    if not registered:
                        raise RuntimeError(f"Hancom's file-path security module is not registered as {' or '.join(modules)}. Follow https://developer.hancom.com/hwpautomation to register it; if its registry value has another name, set KOREA_RND_HANCOM_MODULE to that name. This server does not change the registry.")
                    _native_stage("messages.start")
                    application.SetMessageBoxMode(0x00020000)
                    _native_stage("messages.done")
                    break
                except Exception as error:
                    # REGDB_E_CLASSNOTREG and CO_E_CLASSSTRING: Windows knows no such program.
                    if getattr(error, "hresult", None) in {-2147221164, -2147221005}:
                        raise RuntimeError("Hancom Hangul is not installed on this PC, so this file cannot be opened or saved here. Ask the user to save it as HWPX in Hangul on another PC and to put that file into the project folder. "
                                           "For a PDF, use proposal_convert_document of this kit on a PC with Hancom: a PDF saved by hand can lack the columns at the right of wide tables.") from error
                    # pywin32 raises com_error, which has an hresult, or AttributeError when the program goes while a name is looked up.
                    if pause is None or not (isinstance(error, AttributeError) or hasattr(error, "hresult")):
                        raise
                    _native_stage(f"dispatch.again error={type(error).__name__}: {error}")
                    _wait_for_end(program, pause)
                    time.sleep(pause)
            yield application
        except BaseException as error:
            failed = True
            if _has_gone(application, error):
                raise RuntimeError(f"Hancom closed or crashed in the middle of this call, and nothing was saved: {error}. Run the same call again; if it happens again with this document, ask the user to open the document in Hancom by hand and look at it.") from error
            raise
        finally:
            cleanup_error = None
            steps = [("cleanup.clear", lambda: application.Clear(1)),
                     ("cleanup.quit", lambda: application.Quit()), ("cleanup.wait", lambda: _wait_for_end(program, since=began))] if application is not None else []
            steps.append(("com.uninitialize", lambda: pythoncom.CoUninitialize()))
            for stage, action in steps:
                try:
                    _native_stage(stage + ".start")
                    action()
                    _native_stage(stage + ".done")
                except BaseException as error:
                    _native_stage(f"{stage}.failed error={type(error).__name__}: {error}")
                    if cleanup_error is None:
                        cleanup_error = error
            _at_work.clear()
            if not failed and cleanup_error is not None:
                raise cleanup_error


def _open(application, source: Path) -> None:
    if source.suffix.lower() not in {".hwp", ".hwpx"}:
        raise ValueError("Native source must be an HWP or HWPX document.")
    _native_stage("open.start")
    opened = application.Open(str(source), source.suffix[1:].upper(), "forceopen:true")
    _native_stage(f"open.done result={bool(opened)}")
    if not opened:
        raise RuntimeError("Hancom could not open the source document.")


def _publish_while_open(application, source: Path, before: str, staged: Path, output: Path) -> None:
    """Publish before Hancom shuts down, so a slow or failing Quit cannot lose a finished file."""
    if _hash(source) != before:
        raise RuntimeError("Source changed during the native operation; output was not published.")
    try:
        _publish(staged, output)
    except PermissionError:
        if application is None:
            raise
        _native_stage("close.start")
        application.Clear(1)
        _native_stage("close.done")
        _publish(staged, output)


def _native_session(body) -> str | None:
    """Run body(application); report a cleanup failure as a warning once the output exists."""
    published = False
    try:
        with _hancom() as application:
            body(application)
            published = True
    except Exception as error:
        if not published:
            raise
        return f"Output was published, but Hancom cleanup failed afterwards: {error}. End any leftover hidden Hwp.exe before the next native call."
    return None


def _warning(warning: str | None, folder: str) -> dict:
    """What a result says about closing. A Hancom that did not close keeps its files open, and then the working folder beside the output stays."""
    if Path(folder).exists():
        warning = " ".join(filter(None, (warning, f"The working folder {Path(folder).name} beside the output is still in use; delete it once Hancom has closed.")))
    return {"warning": warning} if warning else {}


def _staging_room(output: Path) -> None:
    """Hancom saves into a folder beside the output first, which makes the path 31 characters longer."""
    if sys.platform == "win32" and len(str(output)) + 31 > 259:
        raise ValueError(f"The output path is {len(str(output))} characters long and Hancom needs one of at most 228. Use shorter folder or file names.")


def _save_as(application, output: Path, format: str) -> None:
    _native_stage(f"save.{format}.start")
    saved = application.SaveAs(str(output), format.upper(), "")
    _native_stage(f"save.{format}.done result={bool(saved)}")
    if not saved:
        raise RuntimeError("Hancom could not save the requested output format.")


def _wide_pages_note(pages: list[int], reason: str, again: bool = False) -> str:
    one = len(pages) == 1
    return (f"Page{'' if one else 's'} {', '.join(map(str, pages[:12]))}{' …' if len(pages) > 12 else ''} of this PDF {'is' if one else 'are'} sideways. Hancom leaves out the table cells that start more than about 20 cm from the left edge of such a page, "
            f"and the second print that has them {reason}. {'Convert the document once more into a new file first; if that does not help, compare' if again else 'Compare'} "
            f"the tables on {'this page' if one else 'these pages'} with the document; docs/PDF_OUTPUT_REPAIR.md tells how to take a page from another print.")


def _smaller_copy(application, source: Path, first: Path, needed: float, waited: float) -> tuple[dict, tuple[list[int], float] | None]:
    """On a sideways page Hancom's PDF output leaves out the table cells at the right. Make a copy that prints at a smaller zoom, where it draws them.

    needed is the time from the begin of the call to the end of the second print, and waited the part of it before the source was opened. Returns what is to be said when there is none, and the sideways pages and the scale of the copy when there is to be one."""
    from . import native_worker, pdf_output

    try:
        pages = pdf_output.wide_pages(first)
    except Exception as error:
        _native_stage(f"wide.unread error={type(error).__name__}: {error}")
        return {}, None
    if not pages:
        return {}, None
    limit = native_worker.timeout_seconds()
    if needed >= limit:  # A finished PDF must not be lost to the time limit for the second one.
        return {"wide_pages_note": _wide_pages_note(list(pages), "could not be made (no time was left for it within KOREA_RND_HANCOM_TIMEOUT)", needed - waited < limit)}, None
    try:
        folder = first.parent / "wide"
        folder.mkdir()
        same = source
        if source.suffix.lower() == ".hwp":
            same = folder / "same.hwpx"
            _save_as(application, same, "hwpx")
        method, scale = pdf_output.smaller_print_copy(same, folder / "small.hwpx", max(pages.values()))
    except Exception as error:
        return _not_printed_again(list(pages), application, error), None
    if method >= 4:  # Several pages on a sheet, which is why the sheets are wide.
        return {"print_method_note": _PRINT_NOTES[method]} if method in _PRINT_NOTES else {}, None
    return {}, (list(pages), scale)


def _not_printed_again(pages: list[int], application, error: Exception) -> dict:
    from . import native_worker

    if _late.is_set():
        return {"wide_pages_note": _wide_pages_note(pages, f"was not finished within {native_worker.timeout_seconds():.0f} s (KOREA_RND_HANCOM_TIMEOUT sets the limit)")}
    again = hasattr(error, "hresult") or _has_gone(application, error)  # pywin32's com_error has an hresult.
    return {"wide_pages_note": _wide_pages_note(pages, f"could not be made{', because Hancom closed or crashed' if again else ''} ({error})", again)}


def _whole_wide_pages(application, first: Path, pages: list[int], scale: float) -> tuple[Path, dict]:
    """Print the smaller copy and take the sideways pages from there."""
    from . import pdf_output

    small, whole = first.parent / "wide/small.pdf", first.parent / "wide/whole.pdf"
    try:
        _open(application, small.with_suffix(".hwpx"))
        _save_as(application, small, "pdf")
        restored, left = pdf_output.restore_wide_pages(first, small, whole, scale)
    except Exception as error:
        return first, _not_printed_again(pages, application, error)
    notes = {}
    if restored:
        notes = {"restored_pages": restored, "restored_note": "Hancom leaves out the table cells that start more than about 20 cm from the left edge of a sideways page. "
                 "These pages come from a second print at a smaller zoom, set back to full size, so every column is there. Look at them with proposal_render_pdf."}
    if left:
        notes["wide_pages_note"] = _wide_pages_note(left, "does not match the first one, for Hancom does not print the same every time", True)
    return whole if restored else first, notes


def convert_document(source: Path, output: Path, format: str, mark: str = "") -> dict:
    """mark goes into the name of the working folder, for a caller who may have to remove that."""
    source, output, before = _pair(source, output)
    _staging_room(output)
    format = format.lower()
    if format not in {"hwp", "hwpx", "pdf"} or output.suffix.lower() != "." + format:
        raise ValueError("format and output extension must agree: hwp, hwpx or pdf.")
    started = time.monotonic()
    # One turn for both prints, so that the second one does not wait for another session.
    with _one_at_a_time(), tempfile.TemporaryDirectory(prefix="korea-rnd-convert-" + mark, dir=output.parent, ignore_cleanup_errors=True) as directory:
        before = _pair(source, output)[2]  # Someone may have saved either file while this call waited for its turn.
        staged, notes, second = Path(directory) / output.name, {}, None

        def finish(application, finished, found):
            notes.clear()  # They may be about a print that could not be published.
            notes.update(found)
            # For the caller, who may have to stop this process because Hancom does not close.
            staged.with_name("notes.json").write_text(json.dumps(found), encoding="utf-8")
            _publish_while_open(application, source, before, finished, output)

        def body(application):
            nonlocal second
            opened = time.monotonic()
            _open(application, source)
            _save_as(application, staged, format)
            printed = time.monotonic()  # The second print takes as long as the first.
            found, second = _smaller_copy(application, source, staged, printed - started + 1.5 * (printed - opened), opened - started) if format == "pdf" else ({}, None)
            if second is None:
                finish(application, staged, found)

        warning = _native_session(body)
        if second is not None:
            # In a new Hancom, for a second print in one program ended it with some long documents more often than not.
            try:
                warning = _native_session(lambda application: finish(application, *_whole_wide_pages(application, staged, *second))) or warning
            except Exception as error:
                finish(None, staged, _not_printed_again(second[0], None, error.__cause__ or error))
    result = {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True, "format": format, "backend": "hancom", **notes, "rendered_verified": False}
    if source.suffix.lower() == ".hwpx":
        # The output is saved by now, even from a file that only Hancom can read, such as one locked by a document security program: no error here may hide that.
        with suppress(Exception), zipfile.ZipFile(source) as archive:
            method = result["source_print_method"] = _print_method(archive)
            if method in _PRINT_NOTES:
                result["print_method_note"] = _PRINT_NOTES[method]
    return {**result, **_warning(warning, directory)}


def body_width(section: ET.Element) -> int | None:
    """Width between the page margins of a section in HWPUNIT. A sideways section (landscape="NARROWLY") keeps the upright paper size in the file, so its text runs along the height."""
    page = section.find(".//" + HP + "pagePr")
    margin = page.find(HP + "margin") if page is not None else None
    if page is None or margin is None:
        return None
    side = "height" if page.get("landscape") == "NARROWLY" else "width"
    return int(page.get(side, "0")) - int(margin.get("left", "0")) - int(margin.get("right", "0")) - int(margin.get("gutter", "0"))


def cell_margins(cell: ET.Element, table: ET.Element | None) -> dict[str, int]:
    """The margins Hancom lays a cell out with. Its own count only with hasMargin="1"; every other cell takes the table's, whatever is stored in it (often 4294967295, which stands for "not set")."""
    source = cell.find(HP + "cellMargin") if cell.get("hasMargin") == "1" or table is None else table.find(HP + "inMargin")
    values = source.attrib if source is not None else {}
    return {side: value if (value := int(values.get(side, "141"))) < 100_000 else 141 for side in ("left", "right", "top", "bottom")}


def cell_room(cell: ET.Element, parents: dict) -> int | None:
    """Width left for the content of a table cell, in HWPUNIT."""
    size, table = cell.find(HP + "cellSz"), parents.get(parents.get(cell))
    margins = cell_margins(cell, table)
    return None if size is None else int(size.get("width", "0")) - margins["left"] - margins["right"]


def page_heights(section: ET.Element) -> tuple[int, int] | None:
    """Height of the page body, and from its top edge down to the end of the paper, in HWPUNIT."""
    page = section.find(".//" + HP + "pagePr")
    margin = page.find(HP + "margin") if page is not None else None
    if margin is None:
        return None
    side = "width" if page.get("landscape") == "NARROWLY" else "height"
    paper = int(page.get(side, "0")) - int(margin.get("top", "0")) - int(margin.get("header", "0"))
    return paper - int(margin.get("bottom", "0")) - int(margin.get("footer", "0")), paper


def unsplit_rows(table: ET.Element) -> list[range]:
    """Runs of rows that Hancom keeps on one page. Rows of a run that go past the end of the paper are not printed.

    A table treated as a character, or with pageBreak NONE, is one run. With TABLE a page ends only between rows that no merged cell joins. With CELL every row may go on overleaf."""
    rows = len(table.findall(HP + "tr"))
    position = table.find(HP + "pos")
    if position is not None and position.get("treatAsChar") == "1" or table.get("pageBreak") == "NONE":
        return [range(rows)]
    if table.get("pageBreak") != "TABLE":
        return []
    joined = set()
    for cell in table.findall(HP + "tr/" + HP + "tc"):
        address, span = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan")
        if address is not None and span is not None:
            first = int(address.get("rowAddr", "0"))
            joined.update(range(first, first + int(span.get("rowSpan", "1")) - 1))
    runs, start = [], 0
    for row in range(rows):
        if row not in joined:
            runs.append(range(start, row + 1))
            start = row + 1
    return runs


def row_heights(table: ET.Element) -> dict[int, int]:
    """The least each row takes: Hancom makes a row higher than its stored height when the text or the tables in it need it, never lower."""
    heights = dict.fromkeys(range(len(table.findall(HP + "tr"))), 0)
    for cell in table.findall(HP + "tr/" + HP + "tc"):
        address, span, size = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan"), cell.find(HP + "cellSz")
        if address is not None and size is not None and (span is None or span.get("rowSpan", "1") == "1"):
            row, inside = int(address.get("rowAddr", "0")), 0
            for paragraph in cell.findall(HP + "subList/" + HP + "p"):
                inside += max((sum(row_heights(inner).values()) for inner in paragraph.findall(HP + "run/" + HP + "tbl")
                               if (position := inner.find(HP + "pos")) is not None and position.get("treatAsChar") == "1"), default=0)
            heights[row] = max(heights.get(row, 0), int(size.get("height", "0")), inside)
    return heights


def kept_together(table: ET.Element, rows: range) -> str:
    """Why Hancom keeps these rows on one page, in words for the caller."""
    position = table.find(HP + "pos")
    if position is not None and position.get("treatAsChar") == "1":
        return "This table is treated as a character (글자처럼 취급), so Hancom keeps it on one page"
    if table.get("pageBreak") == "NONE":
        return "This table has page_break NONE, so Hancom keeps it on one page"
    if len(rows) == 1:
        return f"This table has page_break TABLE, so Hancom keeps row {rows[0]} on one page"
    return f"Rows {rows[0]}–{rows[-1]} are joined by a merged cell, so Hancom keeps them on one page even with page_break TABLE"


GO_ON_OVERLEAF = "use proposal_format_table with as_character false, page_break CELL and repeat_header true so that it goes on overleaf (TABLE does not split rows that a merged cell joins)"


def page_fit(section: ET.Element, table: ET.Element) -> dict:
    """A page_note for the result of an edit after which rows kept on one page are higher than the page body; else nothing."""
    room, tall = page_heights(section), row_heights(table)
    for rows in unsplit_rows(table) if room else []:
        height = sum(map(tall.__getitem__, rows))
        if height > room[0] * 1.01:
            return {"page_note": f"{kept_together(table, rows)}, but it takes at least {height * 25.4 / 7200:.0f} mm and the page body has {room[0] * 25.4 / 7200:.0f} mm. Rows past the end of the paper are not printed. "
                                 f"When its rows are final, {GO_ON_OVERLEAF}."}
    return {}


def _table_left(table: ET.Element, width: int, align: str | None, line: tuple[int, int], paper: tuple[int, int]) -> int:
    """The left edge of a table of this width, measured in Hancom's prints. line and paper are the begin and the length of the lines of its paragraph and of the whole paper, or of the cell the paragraph is in.

    Treated as a character the table stands as its paragraph is aligned, and at the left when it is wider than the line. Otherwise its own position counts."""
    place, offset, begin, free = table.find(HP + "pos"), 0, line[0], max(0, line[1] - width)
    if place is not None and place.get("treatAsChar") == "0":
        begin, room = paper if place.get("horzRelTo") == "PAPER" else line
        align, offset, free = place.get("horzAlign"), int(place.get("horzOffset", "0")), room - width
        offset -= 2**32 if offset >= 2**31 else 0  # Hancom writes a negative one as an unsigned number.
    return begin + {"CENTER": free // 2 + offset, "RIGHT": free - offset}.get(align, offset)


def far_right_cells(section: ET.Element, aligns: dict[str, str]) -> dict[ET.Element, dict[ET.Element, tuple[float, float]]]:
    """For every table of a sideways page its cells that start where Hancom's PDF output draws none, more than about 20 cm from the left edge of the paper, with their left and right edges in points. aligns holds the alignment of every paragraph property."""
    page = section.find(".//" + HP + "pagePr")
    margin = page.find(HP + "margin") if page is not None else None
    paper = int(page.get("height" if page.get("landscape") == "NARROWLY" else "width", "0")) if margin is not None else 0
    if paper < 61_000:
        return {}
    # Headers and notes have lines as long as the page body, wherever they are anchored.
    notes = [note for kind in ("header", "footer", "footNote", "endNote") for note in section.iter(HP + kind)]
    line = int(margin.get("left", "0")) + int(margin.get("gutter", "0")), body_width(section)
    found, waiting = {}, [(paragraph, line, (0, paper)) for paragraph in chain(section.findall(HP + "p"), *(note.findall(HP + "subList/" + HP + "p") for note in notes))]
    for paragraph, line, frame in waiting:  # The paragraphs of the cells are added on the way.
        for table in paragraph.findall(HP + "run/" + HP + "tbl"):
            spans = []
            for cell in table.findall(HP + "tr/" + HP + "tc"):
                address, span, size = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan"), cell.find(HP + "cellSz")
                if address is not None and span is not None and size is not None:
                    first = int(address.get("colAddr", "0"))
                    spans.append((cell, first, first + int(span.get("colSpan", "1")), int(size.get("width", "0"))))
            edges = {0: 0}
            while new := {end: edges[first] + width for _, first, end, width in spans if first in edges and end not in edges}:
                edges.update(new)
            left = _table_left(table, max(edges.values()), aligns.get(paragraph.get("paraPrIDRef")), line, frame)
            for cell, first, _, width in spans:
                if first in edges:
                    edge, inside = left + edges[first], cell_margins(cell, table)
                    waiting += [(inner, (edge + inside["left"], width - inside["left"] - inside["right"]), (edge, width)) for inner in cell.findall(HP + "subList/" + HP + "p")]
                    if edge * 25.4 / 7200 > 205:
                        found.setdefault(table, {})[cell] = (edge / 100, (edge + width) / 100)
    return found


def _picture_room_mm(source: Path, markers: list[str]) -> dict[str, tuple[float, str]]:
    """Width available to each marker in an HWPX: the inner width of the table cell holding it, else the page body width."""
    room: dict[str, tuple[float, str]] = {}
    with zipfile.ZipFile(source) as archive:
        for _, member in _sections(archive):
            root = _parse(archive.read(member))
            parents = {child: parent for parent in root.iter() for child in parent}
            body = body_width(root)
            for paragraph in root.iter(HP + "p"):
                text = _paragraph_text(paragraph)[0]
                for marker in markers:
                    if marker in room or marker not in text:
                        continue
                    node, cell = paragraph, None
                    while node in parents:
                        node = parents[node]
                        if node.tag == HP + "tc":
                            cell = node
                            break
                    if cell is not None:
                        if (inner := cell_room(cell, parents)) is not None:
                            room[marker] = (inner * 25.4 / 7200, "table cell")
                    elif body:
                        room[marker] = (body * 25.4 / 7200, "page body")
    return room


def insert_pictures(source: Path, output: Path, pictures: list[dict], mark: str = "") -> dict:
    """mark as in convert_document."""
    source, output, before = _pair(source, output)
    if output.suffix.lower() not in {".hwp", ".hwpx"}:
        raise ValueError("Picture output must be .hwp or .hwpx.")
    if not pictures:
        raise ValueError("At least one picture is required.")
    markers = []
    for picture in pictures:
        if set(picture) != {"marker", "path", "width_mm", "height_mm"}:
            raise ValueError("Each picture needs marker, path, width_mm and height_mm only.")
        marker = picture["marker"]
        if not isinstance(marker, str) or not marker or any(c in marker for c in "\r\n\t"):
            raise ValueError("Picture marker must be nonempty literal text without line breaks or tabs.")
        if not Path(picture["path"]).is_file():
            raise ValueError(f"Picture file does not exist: {picture['path']}")
        for dimension in ("width_mm", "height_mm"):
            value = picture[dimension]
            if type(value) not in {int, float} or not math.isfinite(value) or not 0 < value <= 1000:
                raise ValueError("Picture width_mm and height_mm must be finite values in (0, 1000].")
        markers.append(marker)
    if len(markers) != len(set(markers)) or any(a in b for a in markers for b in markers if a != b):
        raise ValueError("Picture markers must be distinct and must not contain one another.")
    if source.suffix.lower() == ".hwpx":
        room = _picture_room_mm(source, markers)
        for picture in pictures:
            limit = room.get(picture["marker"])
            if limit and picture["width_mm"] > limit[0] + 0.5:
                raise ValueError(f"Picture {picture['marker']}: width_mm {picture['width_mm']:g} is wider than the {limit[1]} it sits in ({limit[0]:.1f} mm); "
                                 f"use {int(limit[0])} mm or less and scale height_mm by the same ratio.")
    _staging_room(output)
    with _one_at_a_time(), tempfile.TemporaryDirectory(prefix="korea-rnd-picture-" + mark, dir=output.parent, ignore_cleanup_errors=True) as directory:
        before = _pair(source, output)[2]  # As in convert_document.
        staged = Path(directory) / output.name

        def body(application):
            _open(application, source)
            _native_stage("get_text.start")
            text = application.GetTextFile("TEXT", "")
            _native_stage("get_text.done")
            if any(_unique_index(text, marker) < 0 for marker in markers):
                raise ValueError("Each picture marker must occur exactly once in the document.")
            for picture in pictures:
                application.HAction.Run("MoveDocBegin")
                parameters = application.HParameterSet.HFindReplace
                application.HAction.GetDefault("RepeatFind", parameters.HSet)
                parameters.FindString = picture["marker"]
                parameters.IgnoreMessage = 1
                parameters.Direction = 0
                parameters.FindRegExp = 0
                parameters.MatchCase = 1
                if not application.HAction.Execute("RepeatFind", parameters.HSet):
                    raise RuntimeError(f"Hancom could not select picture marker: {picture['marker']}")
                application.HAction.Run("Delete")
                control = application.InsertPicture(str(Path(picture["path"]).resolve()), True, 1, False, False, 0, picture["width_mm"], picture["height_mm"])
                if not control:
                    raise RuntimeError(f"Hancom could not insert picture: {picture['marker']}")
                properties = control.Properties
                properties.SetItem("TreatAsChar", True)
                properties.SetItem("Width", application.MiliToHwpUnit(picture["width_mm"]))
                properties.SetItem("Height", application.MiliToHwpUnit(picture["height_mm"]))
                control.Properties = properties
            _native_stage("save.pictures.start")
            saved = application.SaveAs(str(staged), output.suffix[1:].upper(), "")
            _native_stage(f"save.pictures.done result={bool(saved)}")
            if not saved:
                raise RuntimeError("Hancom could not save the document with embedded pictures.")
            _publish_while_open(application, source, before, staged, output)

        warning = _native_session(body)
    result = {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True, "pictures_inserted": len(pictures), "embedded": True, "inline": True, "rendered_verified": False}
    return {**result, **_warning(warning, directory)}
