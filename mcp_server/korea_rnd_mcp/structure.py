"""Grid-preserving structure and format edits: merged rows, cloned blocks, paragraph and cell properties, running headers."""
from copy import deepcopy
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

from .documents import HC, HH, HP, _StyleCloner, _drop_layout_cache, _drop_outer_caches, _hash, _local, _opens_with, _pair, _parse, _paragraph_text, _save_edits, _sections, _table_rows, _told, _unwritable, page_fit

_COLOR = re.compile(r"#[0-9A-Fa-f]{6}\Z")
_ALIGN = {"LEFT", "RIGHT", "CENTER", "JUSTIFY", "DISTRIBUTE", "DISTRIBUTE_SPACE"}
# Hancom prints DASH as square dots and DOT as dashes; the other names say what they draw.
_BORDER_TYPES = {"NONE", "SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE", "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM"}
_FIT_HEIGHT = 1000  # HWPUNIT, about 3.5 mm: below one line, so Hancom grows the row back to its content.
# Hancom reads only these strings (g_LineWithList in its published OWPML model) and draws any other width, "1 mm" included, as 0.1 mm.
_BORDER_WIDTHS = [f"{width} mm" for width in ("0.1", "0.12", "0.15", "0.2", "0.25", "0.3", "0.4", "0.5", "0.6", "0.7", "1.0", "1.5", "2.0", "3.0", "4.0", "5.0")]
_CHAR_KEYS = {"text_color", "bold", "italic", "font_size_pt"}
_PARA_KEYS = {"align", "keep_with_next", "keep_lines", "break_inside_words", "first_line_indent_mm", "left_margin_mm"}
_HWPUNIT_PER_MM = 7200 / 25.4
_NUMBERED = {HP + "p", HP + "tbl", HP + "fieldBegin"}


def _start(source: Path, output: Path, expected_sha256: str) -> tuple[Path, Path, str]:
    source, output, before = _pair(source, output)
    if before != expected_sha256:
        raise ValueError("Source changed; inspect it again before using its indices.")
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("This edit requires .hwpx source and output paths.")
    return source, output, before


def _result(source: Path, output: Path, before: str, **details) -> dict:
    return {"source": str(source), "output": str(output), "source_sha256": before, "output_sha256": _hash(output), "source_preserved": True,
            **details, "rendered_verified": False, "reinspect_required": True}


def _section_root(archive: zipfile.ZipFile, section: int) -> tuple[dict, ET.Element]:
    members = dict(_sections(archive))
    if type(section) is not int or section not in members:
        raise ValueError("section is outside the inspected document.")
    return members, _parse(archive.read(members[section]))


class _FreshIds:
    """Hand out identifiers above every one used in the document. Tables, pictures, equations and fields never share one in a file Hancom saved."""

    def __init__(self, archive: zipfile.ZipFile, members: dict, root: ET.Element, section: int):
        highest = 0
        for number, member in members.items():
            other = root if number == section else _parse(archive.read(member))
            for node in other.iter():
                if node.tag in _NUMBERED or "zOrder" in node.attrib:
                    highest = max(highest, *(int(value) for key in ("id", "instid") if (value := node.get(key) or "").isdecimal()), 0)
        self.next = highest + 1

    def apply(self, node: ET.Element) -> None:
        partners = {}
        for item in node.iter():
            if item.tag not in _NUMBERED and "zOrder" not in item.attrib:
                continue
            for key in ("id", "instid") if "instid" in item.attrib else ("id",):
                if self.next > 4294967295:
                    raise ValueError("No fresh identifiers are available.")
                if item.tag != HP + "p":
                    partners[item.get(key)] = str(self.next)
                item.set(key, str(self.next))
                self.next += 1
        # The end of a field and the ends of a connecting line name the element they belong to.
        for item in node.iter():
            for key in ("beginIDRef", "subjectIDRef"):
                if item.get(key) in partners:
                    item.set(key, partners[item.get(key)])


def _span(cell: ET.Element) -> tuple[int, int, int, int]:
    address, span = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan")
    return int(address.get("rowAddr")), int(address.get("colAddr")), int(span.get("rowSpan")), int(span.get("colSpan"))


def _set_row(cell: ET.Element, row: int | None = None, row_span: int | None = None) -> None:
    if row is not None:
        cell.find(HP + "cellAddr").set("rowAddr", str(row))
    if row_span is not None:
        cell.find(HP + "cellSpan").set("rowSpan", str(row_span))


def _zones(table: ET.Element) -> list[ET.Element]:
    holder = table.find(HP + "cellzoneList")
    return list(holder) if holder is not None else []


def _clone_rows(table: ET.Element, block: list[int], after: int, times: int, clear_text: bool, ids: _FreshIds) -> int:
    rows = table.findall(HP + "tr")
    if not block or block != list(range(block[0], block[-1] + 1)) or block[0] < 0 or block[-1] >= len(rows):
        raise ValueError("rows must be consecutive row numbers inside the table.")
    if type(after) is not int or not 0 <= after < len(rows) or type(times) is not int or not 1 <= times <= 100:
        raise ValueError("after must be a row number and times 1..100.")
    first, last, added = block[0], block[-1], len(block) * times
    # A merged cell either lies inside the block and is copied with it, or covers the whole block and stretches over the copies. Anything else would put rows under another group's label.
    stretched, copies = set(), []
    for cell in (cell for row in rows for cell in row):
        r, _, span, _ = _span(cell)
        end = r + span - 1
        if r <= last and first <= end and not (first <= r and end <= last):
            if not (r <= first and last <= end and r <= after <= end):
                raise ValueError(f"Rows {first}-{last} cut through the merged cell over rows {r}-{end}. Copy that whole group, or keep the copy of its rows inside it.")
            stretched.add(cell)
        elif r <= after < end:
            raise ValueError(f"after={after} is inside the merged cell over rows {r}-{end}. Insert after row {end}.")
    for repeat in range(times):
        for row_number in block:
            copy = deepcopy(rows[row_number])
            _drop_layout_cache(copy)
            for cell in list(copy):
                r, _, span, _ = _span(cell)
                if r + span - 1 > last:
                    copy.remove(cell)
                    continue
                _set_row(cell, row=after + 1 + repeat * len(block) + (r - first))
                if clear_text:
                    for text in cell.iter(HP + "t"):
                        text.text = None
                        for child in list(text):
                            text.remove(child)
            ids.apply(copy)
            copies.append(copy)
    for row in rows:
        for cell in row:
            r, _, span, _ = _span(cell)
            if cell in stretched:
                _set_row(cell, row_span=span + added)
            elif r > after:
                _set_row(cell, row=r + added)
    for zone in _zones(table):
        start, end = int(zone.get("startRowAddr")), int(zone.get("endRowAddr"))
        if start > after:
            zone.set("startRowAddr", str(start + added))
        if end > after or (end == after and start <= first and last <= end):
            zone.set("endRowAddr", str(end + added))
    position = list(table).index(rows[after]) + 1
    for offset, copy in enumerate(copies):
        table.insert(position + offset, copy)
    table.set("rowCnt", str(len(rows) + added))
    return added


def _delete_rows(table: ET.Element, doomed: set[int]) -> int:
    rows = table.findall(HP + "tr")
    if not doomed or any(type(r) is not int or not 0 <= r < len(rows) for r in doomed) or len(doomed) >= len(rows):
        raise ValueError("rows must name table rows and leave at least one.")
    survivors = [r for r in range(len(rows)) if r not in doomed]
    renumbered = {old: new for new, old in enumerate(survivors)}
    # Snapshot first: a merged cell moved into a later row must not be visited twice.
    for row, cell in [(row, cell) for row in rows for cell in list(row)]:
        r, column, span, _ = _span(cell)
        kept = [x for x in range(r, r + span) if x not in doomed]
        if not kept:
            continue
        if r in doomed:
            row.remove(cell)
            target = rows[kept[0]]
            later = next((i for i, other in enumerate(target) if _span(other)[1] > column), len(target))
            target.insert(later, cell)
        cell.find(HP + "cellAddr").set("rowAddr", str(renumbered[kept[0]]))
        cell.find(HP + "cellSpan").set("rowSpan", str(len(kept)))
    for zone in _zones(table):
        covered = [x for x in range(int(zone.get("startRowAddr")), int(zone.get("endRowAddr")) + 1) if x in renumbered]
        if covered:
            zone.set("startRowAddr", str(renumbered[covered[0]]))
            zone.set("endRowAddr", str(renumbered[covered[-1]]))
        else:
            table.find(HP + "cellzoneList").remove(zone)
    for number in doomed:
        table.remove(rows[number])
    table.set("rowCnt", str(len(survivors)))
    return len(doomed)


def _normalize_heights(table: ET.Element) -> None:
    """Merged cell heights follow the rows they now cover; other rows keep their explicit height."""
    rows = table.findall(HP + "tr")
    heights, cells = [0] * len(rows), []
    for row in rows:
        for cell in row:
            size = cell.find(HP + "cellSz")
            if size is None:
                return
            r, _, span, _ = _span(cell)
            height = int(size.get("height", "0"))
            cells.append((size, r, span, height))
            if span == 1:
                heights[r] = max(heights[r], height)
    for r in range(len(rows)):
        if not heights[r]:
            covering = [height / span for _, start, span, height in cells if start <= r < start + span]
            heights[r] = int(min(covering)) if covering else 1000
    for size, r, span, _ in cells:
        if span > 1:
            size.set("height", str(sum(heights[r:r + span])))
    frame = table.find(HP + "sz")
    if frame is not None:
        frame.set("height", str(sum(heights)))


def restructure_table(source: Path, output: Path, section: int, table_index: int, operations: list[dict], expected_sha256: str) -> dict:
    """Clone or delete rows that may sit inside vertical merges, in the order given; columns stay as they are."""
    source, output, before = _start(source, output, expected_sha256)
    if not isinstance(operations, list) or not operations:
        raise ValueError("Specify at least one row operation.")
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        tables = list(root.iter(HP + "tbl"))
        if type(table_index) is not int or not 0 <= table_index < len(tables):
            raise ValueError("table_index is outside the inspected section.")
        table = tables[table_index]
        _table_rows(table)
        rows_before = int(table.get("rowCnt"))
        ids = _FreshIds(archive, members, root, section)
        for number, operation in enumerate(operations):
            try:
                if not isinstance(operation, dict) or operation.get("op") not in {"clone", "delete"}:
                    raise ValueError("op must be clone or delete.")
                if operation["op"] == "clone":
                    if set(operation) - {"op", "rows", "after", "times", "clear_text"} or not {"rows", "after"} <= set(operation):
                        raise ValueError("clone takes rows, after, and optional times and clear_text.")
                    _clone_rows(table, operation["rows"], operation["after"], operation.get("times", 1), bool(operation.get("clear_text", False)), ids)
                else:
                    if set(operation) != {"op", "rows"}:
                        raise ValueError("delete takes rows only.")
                    _delete_rows(table, set(operation["rows"]))
                _table_rows(table)
            except (TypeError, ValueError) as error:
                raise ValueError(f"Operation {number}: {error}") from error
        _normalize_heights(table)
        _drop_outer_caches(root, table)
        _save_edits(source, output, before, archive, {section: root}, members)
    return _result(source, output, before, section=section, table_index=table_index, rows_before=rows_before, rows_after=int(table.get("rowCnt")), **page_fit(root, table))


def edit_equation(source: Path, output: Path, section: int, equation_index: int, old_script: str, new_script: str, expected_sha256: str) -> dict:
    """Replace the script of one equation object after matching its current text."""
    source, output, before = _start(source, output, expected_sha256)
    if not isinstance(new_script, str) or not new_script.strip() or not isinstance(old_script, str):
        raise ValueError("old_script and new_script must be strings, and new_script not empty.")
    if _unwritable(new_script):
        raise ValueError('new_script must be one line without control characters. In JSON a single backslash turns \\frac, \\beta, \\theta, \\nu and \\rho into control characters; Hancom scripts use no backslash: "{TP} over {N}", "theta", "rho".')
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        equations = list(root.iter(HP + "equation"))
        if type(equation_index) is not int or not 0 <= equation_index < len(equations):
            raise ValueError(f"equation_index must be below {len(equations)}.")
        script = equations[equation_index].find(HP + "script")
        if script is None or (script.text or "") != old_script:
            raise ValueError("The equation does not hold old_script.")
        script.text = new_script
        _drop_outer_caches(root, equations[equation_index])
        _save_edits(source, output, before, archive, {section: root}, members)
    return _result(source, output, before, section=section, equation_index=equation_index, equations_in_section=len(equations))


def _part_from_table(root: ET.Element, table: ET.Element) -> str:
    """Give what stands before a table in its paragraph a paragraph of its own: once the table no longer flows as a character, Hancom prints those words below it. Returns the words."""
    parents = {child: parent for parent in root.iter() for child in parent}
    own = parents[table]
    holder = parents[own]
    runs = holder.findall(HP + "run")
    if own not in runs:
        return ""
    before = [node for run in runs[:runs.index(own)] for node in run] + list(own)[:list(own).index(table)]
    words = "".join("".join(node.itertext()) for node in before if node.tag == HP + "t").strip()
    if not words and all(node.tag in {HP + "t", HP + "ctrl", HP + "secPr"} for node in before):
        return ""
    lead = ET.Element(holder.tag, holder.attrib)
    for run in runs[:runs.index(own)]:
        holder.remove(run)
        lead.append(run)
    if nodes := list(own)[:list(own).index(table)]:
        part = ET.SubElement(lead, own.tag, own.attrib)
        for node in nodes:
            own.remove(node)
            part.append(node)
    for name in ("pageBreak", "columnBreak"):
        if name in holder.attrib:
            holder.set(name, "0")
    parents[holder].insert(list(parents[holder]).index(holder), lead)
    return words or "an object"


def format_table(source: Path, output: Path, section: int, table_index: int, expected_sha256: str, page_break: str | None = None, repeat_header: bool | None = None, height_scale: float | None = None,
                 fit_rows: list[int] | None = None, as_character: bool | None = None) -> dict:
    """Let a table split across pages, repeat its header, scale its row heights, or fit chosen rows to their content; rows and columns stay.

    Hancom never splits a table that is treated as a character and prints nothing below the page end, so a split or a repeated header needs as_character=False there.
    With page_break TABLE it splits only between rows that no merged cell joins; a merged first column over all rows keeps the whole table together.

    fit_rows lowers the stored height of cells that start and end in those rows so Hancom sizes the row to its content again,
    for a row left tall after a picture, nested table or example was taken out of it."""
    source, output, before = _start(source, output, expected_sha256)
    if page_break is None and repeat_header is None and height_scale is None and not fit_rows and as_character is None:
        raise ValueError("Specify page_break, repeat_header, height_scale, fit_rows or as_character.")
    if as_character is not None and type(as_character) is not bool:
        raise ValueError("as_character must be true or false.")
    if fit_rows is not None and (not isinstance(fit_rows, list) or any(type(row) is not int or row < 0 for row in fit_rows)):
        raise ValueError("fit_rows must be a list of row numbers.")
    if page_break is not None and page_break not in {"CELL", "TABLE", "NONE"}:
        raise ValueError("page_break must be CELL, TABLE or NONE.")
    if repeat_header is not None and type(repeat_header) is not bool:
        raise ValueError("repeat_header must be true or false.")
    if height_scale is not None and (type(height_scale) not in {int, float} or not math.isfinite(height_scale) or not 0.5 <= height_scale <= 1.5):
        raise ValueError("height_scale must be between 0.5 and 1.5.")
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        tables = list(root.iter(HP + "tbl"))
        if type(table_index) is not int or not 0 <= table_index < len(tables):
            raise ValueError("table_index is outside the inspected section.")
        table, words = tables[table_index], ""
        position = table.find(HP + "pos")
        if as_character is not None:
            if position is None:
                raise ValueError("The table has no position record to change.")
            words = _part_from_table(root, table) if not as_character and position.get("treatAsChar") == "1" else ""
            position.set("treatAsChar", "1" if as_character else "0")
        if (page_break in {"CELL", "TABLE"} or repeat_header) and position is not None and position.get("treatAsChar") == "1":
            raise ValueError("This table is treated as a character (글자처럼 취급). Hancom keeps such a table on one page and prints nothing below the page end, so page_break and repeat_header would change nothing. Pass as_character=false in the same call.")
        if page_break is not None:
            table.set("pageBreak", page_break)
        if repeat_header is not None:
            table.set("repeatHeader", "1" if repeat_header else "0")
            cells = table.findall(HP + "tr/" + HP + "tc")
            if repeat_header and not any(cell.get("header") == "1" for cell in cells):
                # Hancom repeats only rows that hold a title cell (제목 셀); most forms set repeatHeader without one.
                rows = max((_span(cell)[2] for cell in cells if _span(cell)[0] == 0), default=1)
                for cell in cells:
                    if _span(cell)[0] < rows:
                        cell.set("header", "1")
        if height_scale is not None:
            for cell in table.findall(HP + "tr/" + HP + "tc"):
                size = cell.find(HP + "cellSz")
                if size is not None:
                    size.set("height", str(max(1, round(int(size.get("height", "0")) * height_scale))))
            frame = table.find(HP + "sz")
            if frame is not None:
                frame.set("height", str(max(1, round(int(frame.get("height", "0")) * height_scale))))
        fitted = 0
        if fit_rows:
            wanted, seen = set(fit_rows), set()
            for cell in table.findall(HP + "tr/" + HP + "tc"):
                address, span, size = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan"), cell.find(HP + "cellSz")
                if address is None or size is None:
                    continue
                row = int(address.get("rowAddr", "-1"))
                if row not in wanted or (span is not None and span.get("rowSpan", "1") != "1"):
                    continue
                seen.add(row)
                height = int(size.get("height", "0"))
                if height > _FIT_HEIGHT:
                    size.set("height", str(_FIT_HEIGHT))
                    fitted += 1
                    for paragraph in cell.iter(HP + "p"):
                        for cache in paragraph.findall(HP + "linesegarray"):
                            paragraph.remove(cache)
            missing = sorted(wanted - seen)
            if missing:
                raise ValueError(f"fit_rows names rows with no single-row cell: {missing}")
        _drop_outer_caches(root, table)
        _save_edits(source, output, before, archive, {section: root}, members)
    return _result(source, output, before, section=section, table_index=table_index, page_break=table.get("pageBreak"), repeat_header=table.get("repeatHeader"),
                   height=table.find(HP + "sz").get("height") if table.find(HP + "sz") is not None else None, cells_fitted=fitted, **page_fit(root, table),
                   **({"words_before_table": words, "note": "What stood before the table in its paragraph now has a paragraph of its own above it, so it still prints there. para_index values after it move by one."} if words else {}))


def clone_paragraphs(source: Path, output: Path, section: int, from_para_index: int, to_para_index: int, after_para_index: int, first_text: str, times: int, expected_sha256: str) -> dict:
    """Copy a run of section-level paragraphs and the tables they hold, as the form's own repeated blocks."""
    source, output, before = _start(source, output, expected_sha256)
    if type(times) is not int or not 1 <= times <= 50 or not isinstance(first_text, str):
        raise ValueError("times must be 1..50 and first_text a string.")
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        paragraphs, children = list(root.iter(HP + "p")), list(root)
        for index in (from_para_index, to_para_index, after_para_index):
            if type(index) is not int or not 0 <= index < len(paragraphs) or paragraphs[index] not in children:
                raise ValueError("Indices must name section-level paragraphs; cells keep their own paragraphs.")
        start, end = children.index(paragraphs[from_para_index]), children.index(paragraphs[to_para_index])
        if start > end:
            raise ValueError("from_para_index must not follow to_para_index.")
        opening = _paragraph_text(paragraphs[from_para_index])[0]
        if not _opens_with(opening, first_text):
            raise ValueError(f'The first paragraph does not start with first_text; it begins "{opening.strip()[:80]}".' if opening.strip()
                             else "The first paragraph holds no text of its own; leave first_text empty.")
        block = children[start:end + 1]
        if any(node.tag == HP + "secPr" for item in block for node in item.iter()):
            raise ValueError("A block holding section properties cannot be copied.")
        ids = _FreshIds(archive, members, root, section)
        position = children.index(paragraphs[after_para_index]) + 1
        count = 0
        for _ in range(times):
            for item in block:
                copy = deepcopy(item)
                _drop_layout_cache(copy)
                ids.apply(copy)
                root.insert(position + count, copy)
                count += 1
        _save_edits(source, output, before, archive, {section: root}, members)
    return _result(source, output, before, section=section, blocks_copied=times, paragraphs_inserted=count)


def clone_table(source: Path, output: Path, section: int, table_index: int, first_text: str, times: int, expected_sha256: str, into_cell: dict | None = None) -> dict:
    """Duplicate a form table beside itself or, for nested forms, inside another table's cell."""
    source, output, before = _start(source, output, expected_sha256)
    if type(times) is not int or not 1 <= times <= 50 or not isinstance(first_text, str) or not first_text.strip():
        raise ValueError("times must be 1..50 and first_text must quote the table's first words.")
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        tables = list(root.iter(HP + "tbl"))
        if type(table_index) is not int or not 0 <= table_index < len(tables):
            raise ValueError("table_index is outside the inspected section.")
        table = tables[table_index]
        first = next((text for text in (_paragraph_text(p)[0].strip() for p in table.iter(HP + "p")) if text), "")
        if not _opens_with(first, first_text):
            raise ValueError(f'The table does not start with first_text; the first text in it is "{first[:80]}".')
        parents = {child: parent for parent in root.iter() for child in parent}
        run, ids = parents[table], _FreshIds(archive, members, root, section)
        host = parents[run]
        placed = []
        if into_cell is not None:
            if not isinstance(into_cell, dict) or set(into_cell) != {"table_index", "row", "col"}:
                raise ValueError("into_cell needs table_index, row and col.")
            outer_index = into_cell["table_index"]
            if type(outer_index) is not int or not 0 <= outer_index < len(tables):
                raise ValueError("into_cell.table_index is outside the inspected section.")
            cell = next((c for c in tables[outer_index].findall(HP + "tr/" + HP + "tc") if _span(c)[:2] == (into_cell["row"], into_cell["col"])), None)
            if cell is None:
                raise ValueError("into_cell does not name a cell's starting position.")
            target = cell.find(HP + "subList/" + HP + "p/" + HP + "run")
            if target is None:
                raise ValueError("The target cell has no styled run to hold a table.")
            for _ in range(times):
                copy = deepcopy(table)
                _drop_layout_cache(copy)
                ids.apply(copy)
                target.insert(0, copy)
                placed.append(copy)
            _drop_layout_cache(cell)
        else:
            alone = (parents.get(host) is root and len(host.findall(HP + "run")) == 1
                     and not any(child is not table and (child.tag != HP + "t" or (child.text or "").strip() or len(child)) for child in run))
            for repeat in range(times):
                if alone:
                    copy = deepcopy(host)
                    _drop_layout_cache(copy)
                    ids.apply(copy)
                    root.insert(list(root).index(host) + 1 + repeat, copy)
                else:
                    copy = deepcopy(table)
                    _drop_layout_cache(copy)
                    ids.apply(copy)
                    run.insert(list(run).index(table) + 1 + repeat, copy)
                placed.append(copy)
            if not alone:
                _drop_layout_cache(host)
        _save_edits(source, output, before, archive, {section: root}, members)
    return _result(source, output, before, section=section, table_index=table_index, tables_added=len(placed))


class _Properties:
    """Derive new header properties from the ones in use; shared properties stay untouched."""

    def __init__(self, archive: zipfile.ZipFile):
        if "Contents/header.xml" not in archive.namelist():
            raise ValueError("This edit needs Contents/header.xml in the HWPX.")
        self.cloner = _StyleCloner(_parse(archive.read("Contents/header.xml")))
        self.header = self.cloner.header
        self.cache: dict[tuple, str] = {}

    def color_of(self, char_id: str) -> str:
        node = next((n for n in self.cloner.chars if n.get("id") == char_id), None)
        return (node.get("textColor", "") if node is not None else "").upper()

    def char(self, identifier: str, spec: dict) -> str:
        key = ("char", identifier, tuple(sorted(spec.items())))
        if key not in self.cache:
            clone = self.cloner._clone(self.cloner.chars, identifier, "character")
            if "text_color" in spec:
                clone.set("textColor", spec["text_color"])
            if "font_size_pt" in spec:
                clone.set("height", str(round(spec["font_size_pt"] * 100)))
            if "bold" in spec:
                _StyleCloner._set_bold(clone, spec["bold"])
            if "italic" in spec:
                existing = [node for node in clone if _local(node.tag) == "italic"]
                if spec["italic"] and not existing:
                    later = {"bold", "underline", "strikeout", "outline", "shadow", "emboss", "engrave", "supscript", "subscript"}
                    clone.insert(next((i for i, node in enumerate(clone) if _local(node.tag) in later), len(clone)), ET.Element(HH + "italic"))
                elif not spec["italic"]:
                    for node in existing:
                        clone.remove(node)
            self.cache[key] = clone.get("id")
        return self.cache[key]

    def para(self, identifier: str, spec: dict) -> str:
        key = ("para", identifier, tuple(sorted(spec.items())))
        if key not in self.cache:
            clone = self.cloner._clone(self.cloner.paras, identifier, "paragraph")
            if "align" in spec:
                node = next((n for n in clone if _local(n.tag) == "align"), None)
                if node is None:
                    raise ValueError("Paragraph property has no align to adjust.")
                node.set("horizontal", spec["align"])
            # Hancom takes breakNonLatinWord the other way round: BREAK_WORD keeps Korean words whole and KEEP_WORD breaks after any letter.
            for attribute, name, off, on in (("keepWithNext", "keep_with_next", "0", "1"), ("keepLines", "keep_lines", "0", "1"), ("breakNonLatinWord", "break_inside_words", "BREAK_WORD", "KEEP_WORD")):
                if name in spec:
                    settings = next((n for n in clone if _local(n.tag) == "breakSetting"), None)
                    if settings is None:
                        raise ValueError("Paragraph property has no breakSetting to adjust.")
                    settings.set(attribute, on if spec[name] else off)
            for margin, name in (("intent", "first_line_indent_mm"), ("left", "left_margin_mm")):
                if name in spec:
                    _StyleCloner._set_margin(clone, margin, round(spec[name] * _HWPUNIT_PER_MM))
            self.cache[key] = clone.get("id")
        return self.cache[key]


def _char_spec(spec: object) -> dict:
    if not isinstance(spec, dict) or not spec or set(spec) - _CHAR_KEYS:
        raise ValueError(f"char accepts only {sorted(_CHAR_KEYS)}.")
    if "text_color" in spec and (not isinstance(spec["text_color"], str) or not _COLOR.match(spec["text_color"])):
        raise ValueError("char.text_color must look like #RRGGBB.")
    if "font_size_pt" in spec and (type(spec["font_size_pt"]) not in {int, float} or not math.isfinite(spec["font_size_pt"]) or not 4 <= spec["font_size_pt"] <= 72):
        raise ValueError("char.font_size_pt must be between 4 and 72.")
    if any(key in spec and type(spec[key]) is not bool for key in ("bold", "italic")):
        raise ValueError("char.bold and char.italic must be true or false.")
    return dict(spec)


def _para_spec(spec: object) -> dict:
    if not isinstance(spec, dict) or not spec or set(spec) - _PARA_KEYS:
        raise ValueError(f"para accepts only {sorted(_PARA_KEYS)}.")
    if "align" in spec and spec["align"] not in _ALIGN:
        raise ValueError(f"para.align must be one of {sorted(_ALIGN)}.")
    if any(key in spec and type(spec[key]) is not bool for key in ("keep_with_next", "keep_lines", "break_inside_words")):
        raise ValueError("para.keep_with_next, para.keep_lines and para.break_inside_words must be true or false.")
    if any(key in spec and (type(spec[key]) not in {int, float} or not math.isfinite(spec[key]) or not -100 <= spec[key] <= 100) for key in ("first_line_indent_mm", "left_margin_mm")):
        raise ValueError("para margins must be millimetres within ±100.")
    return dict(spec)


def format_paragraphs(source: Path, output: Path, section: int, targets: list[dict], expected_sha256: str) -> dict:
    """Change character or paragraph properties of inspected paragraphs through new header entries."""
    source, output, before = _start(source, output, expected_sha256)
    if not isinstance(targets, list) or not targets:
        raise ValueError("Specify at least one target paragraph.")
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        paragraphs = list(root.iter(HP + "p"))
        properties = _Properties(archive)
        runs_changed, breaks_changed, problems = 0, 0, []
        for number, target in enumerate(targets):
            try:
                if not isinstance(target, dict) or not {"para_index", "text_prefix"} <= set(target) or set(target) - {"para_index", "text_prefix", "char", "para", "page_break", "only_colors"}:
                    raise ValueError("Each target needs para_index and text_prefix, with char, para, page_break or only_colors.")
                if not {"char", "para", "page_break"} & set(target):
                    raise ValueError("Each target needs char, para or page_break.")
                index, prefix = target["para_index"], target["text_prefix"]
                if type(index) is not int or not 0 <= index < len(paragraphs) or not isinstance(prefix, str):
                    raise ValueError("para_index must name an inspected paragraph and text_prefix must be a string.")
                paragraph = paragraphs[index]
                text = _paragraph_text(paragraph)[0]
                if not _opens_with(text, prefix):
                    raise ValueError(f'Paragraph {index} does not start with text_prefix; it begins "{text.strip()[:80]}".' if text.strip() else f"Paragraph {index} holds no text; leave text_prefix empty.")
                if "char" in target:
                    spec = _char_spec(target["char"])
                    colors = target.get("only_colors", [])
                    if not isinstance(colors, list) or any(not isinstance(color, str) or not _COLOR.match(color) for color in colors):
                        raise ValueError("only_colors must be a list such as [\"#FF0000\"].")
                    limit = {color.upper() for color in colors}
                    for run in paragraph.findall(HP + "run"):
                        current = run.get("charPrIDRef")
                        if current is None or (limit and properties.color_of(current) not in limit):
                            continue
                        run.set("charPrIDRef", properties.char(current, spec))
                        runs_changed += 1
                elif "only_colors" in target:
                    raise ValueError("only_colors applies with char.")
                if "para" in target:
                    if paragraph.get("paraPrIDRef") is None:
                        raise ValueError("Paragraph has no paragraph property reference.")
                    paragraph.set("paraPrIDRef", properties.para(paragraph.get("paraPrIDRef"), _para_spec(target["para"])))
                if "page_break" in target:
                    if type(target["page_break"]) is not bool:
                        raise ValueError("page_break must be true or false.")
                    breaks_changed += (paragraph.get("pageBreak", "0") == "1") != target["page_break"]
                    paragraph.set("pageBreak", "1" if target["page_break"] else "0")
                for cache in paragraph.findall(HP + "linesegarray"):
                    paragraph.remove(cache)
            except ValueError as error:
                problems.append(f"Target {number}: {error}")
        if problems:
            raise ValueError(_told(problems, "targets"))
        _save_edits(source, output, before, archive, {section: root}, members, {"Contents/header.xml": properties.header})
    return _result(source, output, before, section=section, targets=len(targets), runs_changed=runs_changed, page_breaks_changed=breaks_changed, properties_added=properties.cloner.added)


_OPPOSITE = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}


def _line(span: tuple[int, int, int, int], side: str) -> set[tuple[int, int]]:
    """The stretch of grid line one side of a cell lies on."""
    row, col, rows, cols = span
    if side in {"top", "bottom"}:
        return {(row + (rows if side == "bottom" else 0), at) for at in range(col, col + cols)}
    return {(col + (cols if side == "right" else 0), at) for at in range(row, row + rows)}


def _bordered_sides(cells: list[ET.Element], chosen: list[ET.Element], sides: list[str]) -> dict[ET.Element, set[str]]:
    """The sides to change: those asked for, and the side a neighbour shares with them.

    Two cells that touch each store a line, and Hancom prints both, so a line changed in one of them shows the old one through. A neighbour whose side runs on past the chosen cells keeps it."""
    changes = {cell: set(sides) for cell in chosen}
    lines = {side: set().union(*(_line(_span(cell), side) for cell in chosen)) for side in sides}
    for cell in cells:
        for side in sides:
            if _line(_span(cell), _OPPOSITE[side]) <= lines[side]:
                changes.setdefault(cell, set()).add(_OPPOSITE[side])
    return changes


def _dissolve_zones(table: ET.Element, cells: list[ET.Element], fills: ET.Element, changed: dict[str, set[tuple[int, int]]], cleared: list[ET.Element]) -> tuple[int, dict[ET.Element, dict[str, dict]], dict[ET.Element, ET.Element]]:
    """Write what a cell zone (셀 영역) draws into its cells and take the zone away, where it would hide a change.

    Hancom draws the lines of a zone over those of the cells, and its fill in cells without one. changed holds the grid lines to be changed, cleared the cells that lose their fill."""
    holder = table.find(HP + "cellzoneList")
    lines: dict[ET.Element, dict[str, dict]] = {}
    brushes: dict[ET.Element, ET.Element] = {}
    dissolved = 0
    width = lambda line: float((line.get("width") or "0").split()[0]) if line.get("type", "NONE") != "NONE" else 0.0
    record = lambda identifier: next((node for node in fills if node.get("id") == identifier), None)
    for zone in holder.findall(HP + "cellzone") if holder is not None else []:
        first_row, first_col, last_row, last_col = (int(zone.get(name)) for name in ("startRowAddr", "startColAddr", "endRowAddr", "endColAddr"))
        area, drawn = (first_row, first_col, last_row - first_row + 1, last_col - first_col + 1), record(zone.get("borderFillIDRef"))
        if drawn is None:
            continue
        inside = [cell for cell in cells if first_row <= _span(cell)[0] <= last_row and first_col <= _span(cell)[1] <= last_col]
        sides = {side: node.attrib for side in _OPPOSITE for node in drawn if _local(node.tag) == side + "Border" and node.get("type", "NONE") != "NONE"}
        brush = next((node for node in drawn if _local(node.tag) == "fillBrush"), None)
        if not any(_line(area, side) & (changed.get(side, set()) | changed.get(_OPPOSITE[side], set())) for side in sides) and not (brush is not None and set(inside) & set(cleared)):
            continue
        for cell in cells:
            own = record(cell.get("borderFillIDRef"))
            for side, line in sides.items():
                for place in (side, _OPPOSITE[side]):
                    if not _line(_span(cell), place) <= _line(area, side):
                        continue
                    present = lines.get(cell, {}).get(place) or next((node.attrib for node in own if _local(node.tag) == place + "Border"), {}) if own is not None else {}
                    if width(line) >= width(present):
                        lines.setdefault(cell, {})[place] = {name: line[name] for name in ("type", "width", "color") if name in line}
            if brush is not None and cell in inside and own is not None and not any(_local(node.tag) == "fillBrush" for node in own):
                brushes[cell] = brush
        holder.remove(zone)
        dissolved += 1
    if holder is not None and not len(holder):
        table.remove(holder)
    return dissolved, lines, brushes


def format_cells(source: Path, output: Path, section: int, table_index: int, cells: list[dict], expected_sha256: str, border: dict | None = None, fill_color: str | None = None,
                 align: str | None = None, vert_align: str | None = None, drop_blank_lines: bool = False) -> dict:
    """Change borders, fill or text alignment of chosen cells; of the other cells only a side that touches a changed border changes with it.

    cells: {row, col} for one cell start, {row} or {col} for every cell starting in that row or column, {all: true} for every cell.
    align sets the horizontal alignment of the cell's own paragraphs (new paragraph properties); vert_align sets TOP, CENTER or BOTTOM.
    drop_blank_lines removes empty paragraphs (no text, no objects) from the cell, keeping at least one, so a value is not pushed off centre."""
    source, output, before = _start(source, output, expected_sha256)
    if type(drop_blank_lines) is not bool:
        raise ValueError("drop_blank_lines must be true or false.")
    if border is None and fill_color is None and align is None and vert_align is None and not drop_blank_lines:
        raise ValueError("Specify border, fill_color, align, vert_align or drop_blank_lines.")
    if fill_color is not None and fill_color != "none" and (not isinstance(fill_color, str) or not _COLOR.match(fill_color)):
        raise ValueError("fill_color must look like #RRGGBB or be none.")
    if align is not None and align not in _ALIGN:
        raise ValueError(f"align must be one of {sorted(_ALIGN)}.")
    if vert_align is not None and vert_align not in {"TOP", "CENTER", "BOTTOM"}:
        raise ValueError("vert_align must be TOP, CENTER or BOTTOM.")
    if border is not None:
        if not isinstance(border, dict) or set(border) - {"sides", "type", "width", "color"} or "type" not in border:
            raise ValueError("border takes type, with optional sides, width and color.")
        if border["type"] not in _BORDER_TYPES:
            raise ValueError(f"border.type must be one of {sorted(_BORDER_TYPES)}.")
        if set(border.get("sides", ["left", "right", "top", "bottom"])) - {"left", "right", "top", "bottom"}:
            raise ValueError("border.sides takes left, right, top and bottom.")
        if "width" in border and border["width"] not in _BORDER_WIDTHS:
            raise ValueError(f"border.width must be one of Hancom's line widths: {', '.join(_BORDER_WIDTHS)}.")
        if "color" in border and not _COLOR.match(str(border["color"])):
            raise ValueError("border.color must look like #RRGGBB.")
    if not isinstance(cells, list) or not cells:
        raise ValueError("Specify at least one cell.")
    selectors = []
    for item in cells:
        if isinstance(item, dict) and item == {"all": True}:
            selectors.append((None, None))
        elif (isinstance(item, dict) and item and not set(item) - {"row", "col"} and all(type(value) is int for value in item.values())):
            selectors.append((item.get("row"), item.get("col")))
        else:
            raise ValueError("Each cell is {row, col}, {row}, {col} or {all: true}.")
    with zipfile.ZipFile(source) as archive:
        members, root = _section_root(archive, section)
        tables = list(root.iter(HP + "tbl"))
        if type(table_index) is not int or not 0 <= table_index < len(tables):
            raise ValueError("table_index is outside the inspected section.")
        properties = _Properties(archive)
        header = properties.header
        fills = next((node for node in header.iter() if _local(node.tag) == "borderFills"), None)
        if fills is None and (border is not None or fill_color is not None):
            raise ValueError("header.xml lacks border fill entries.")
        matched = [False] * len(selectors)
        chosen, all_cells = [], tables[table_index].findall(HP + "tr/" + HP + "tc")
        for cell in all_cells:
            row, col = _span(cell)[:2]
            hits = [i for i, (r, c) in enumerate(selectors) if (r is None or r == row) and (c is None or c == col)]
            for i in hits:
                matched[i] = True
            if hits:
                chosen.append(cell)
        missing = [cells[i] for i, hit in enumerate(matched) if not hit]
        if missing:
            raise ValueError(f"These selectors match no cell start: {missing}")
        cache, paragraphs_changed, lines_dropped, picked = {}, 0, 0, set(chosen)
        asked = border.get("sides", ["left", "right", "top", "bottom"]) if border is not None else []
        bordered = _bordered_sides(all_cells, chosen, asked) if asked else {}
        zones, zone_lines, zone_brushes = 0, {}, {}
        if fills is not None and (asked or fill_color == "none"):
            zones, zone_lines, zone_brushes = _dissolve_zones(tables[table_index], all_cells, fills, {side: set().union(*(_line(_span(cell), side) for cell in chosen)) for side in asked}, chosen if fill_color == "none" else [])
        wanted = {name: str(border[name]) for name in ("type", "width", "color") if name in border} if border is not None else {}
        for cell in all_cells:
            lines = {side: {**zone_lines.get(cell, {}).get(side, {}), **(wanted if side in bordered.get(cell, ()) else {})} for side in {*zone_lines.get(cell, {}), *bordered.get(cell, ())}}
            filled, brush_of_zone = fill_color is not None and cell in picked, zone_brushes.get(cell)
            if lines or filled or brush_of_zone is not None:
                identifier = cell.get("borderFillIDRef")
                key = (identifier, tuple(sorted((side, *sorted(line.items())) for side, line in lines.items())), filled, None if brush_of_zone is None else id(brush_of_zone))
                if key not in cache:
                    base = next((node for node in fills if node.get("id") == identifier), None)
                    if base is None:
                        raise ValueError(f"Border fill {identifier!r} is missing from header.xml.")
                    clone = deepcopy(base)
                    clone.set("id", str(max(int(node.get("id")) for node in fills if (node.get("id") or "").isdecimal()) + 1))
                    for side, line in lines.items():
                        node = next((n for n in clone if _local(n.tag) == side + "Border"), None)
                        if node is None:
                            raise ValueError(f"Border fill has no {side} border to adjust.")
                        node.attrib.update(line)
                    if brush_of_zone is not None:
                        clone.append(deepcopy(brush_of_zone))
                    if filled:
                        brush = next((n for n in clone if _local(n.tag) == "fillBrush"), None)
                        if brush is None:
                            brush = ET.SubElement(clone, HC + "fillBrush")
                        win = next((n for n in brush if _local(n.tag) == "winBrush"), None)
                        if win is None:
                            win = ET.SubElement(brush, HC + "winBrush", {"hatchColor": "#FF000000", "alpha": "0"})
                        win.set("faceColor", fill_color)
                    fills.append(clone)
                    fills.set("itemCnt", str(len(fills)))
                    cache[key] = clone.get("id")
                cell.set("borderFillIDRef", cache[key])
            sublist = cell.find(HP + "subList")
            if sublist is None or cell not in picked:
                continue
            if vert_align is not None:
                sublist.set("vertAlign", vert_align)
            if drop_blank_lines:
                own = sublist.findall(HP + "p")
                blank = [paragraph for paragraph in own if not _paragraph_text(paragraph)[0].strip()
                         and not any(_local(node.tag) not in {"run", "t", "linesegarray", "lineseg"} for node in paragraph.iter() if node is not paragraph)]
                if len(blank) == len(own):
                    blank = blank[1:]
                for paragraph in blank:
                    sublist.remove(paragraph)
                if blank:
                    _drop_layout_cache(cell)
                lines_dropped += len(blank)
            if align is not None:
                # Only the cell's own paragraphs; a table nested in the cell keeps its alignment.
                for paragraph in sublist.findall(HP + "p"):
                    if paragraph.get("paraPrIDRef") is None:
                        continue
                    paragraph.set("paraPrIDRef", properties.para(paragraph.get("paraPrIDRef"), {"align": align}))
                    for layout in paragraph.findall(HP + "linesegarray"):
                        paragraph.remove(layout)
                    paragraphs_changed += 1
        if lines_dropped:
            _drop_outer_caches(root, tables[table_index])
        _save_edits(source, output, before, archive, {section: root}, members, {"Contents/header.xml": header})
    return _result(source, output, before, section=section, table_index=table_index, cells_changed=len(chosen), neighbours_changed=len(set(bordered) - picked), border_fills_added=len(cache), **({"zones_dissolved": zones} if zones else {}),
                   paragraphs_aligned=paragraphs_changed, blank_lines_dropped=lines_dropped, properties_added=properties.cloner.added)


def set_header(source: Path, output: Path, text: str, expected_sha256: str, sections: list[int] | None = None, font_size_pt: float = 9, align: str = "CENTER", text_color: str | None = None, show_on_hidden_pages: bool = True, replace: bool = False) -> dict:
    """Put one running header line on every page of the chosen sections."""
    source, output, before = _start(source, output, expected_sha256)
    if not isinstance(text, str) or not text.strip() or _unwritable(text):
        raise ValueError("Header text must be one plain line.")
    char_spec = _char_spec({"font_size_pt": font_size_pt, **({"text_color": text_color} if text_color else {})})
    para_spec = _para_spec({"align": align})
    with zipfile.ZipFile(source) as archive:
        members = dict(_sections(archive))
        chosen = sorted(members) if sections is None else sections
        if not isinstance(chosen, list) or not chosen or any(section not in members for section in chosen):
            raise ValueError("sections must name inspected sections.")
        properties = _Properties(archive)
        char_id = properties.char(properties.cloner.chars[0].get("id"), char_spec)
        para_id = properties.para(properties.cloner.paras[0].get("id"), para_spec)
        roots, unhidden, moved = {}, 0, set()
        for section in chosen:
            root = roots[section] = _parse(archive.read(members[section]))
            places = {paragraph: index for index, paragraph in enumerate(root.iter(HP + "p"))}
            parents = {child: parent for parent in root.iter() for child in parent}
            properties_node = next(root.iter(HP + "secPr"), None)
            if properties_node is None:
                raise ValueError(f"Section {section} has no section properties to attach a header to.")
            existing = [node for node in root.iter(HP + "header")]
            if existing and not replace:
                raise ValueError(f"Section {section} already has a header; pass replace=true to change it.")
            for node in existing:
                control = parents[node]
                parents[control].remove(control)
            run = parents[properties_node]
            page = properties_node.find(HP + "pagePr")
            margin = page.find(HP + "margin") if page is not None else None
            width = 48190
            if page is not None and margin is not None:
                width = int(page.get("width")) - int(margin.get("left")) - int(margin.get("right")) - int(margin.get("gutter", "0"))
            control = ET.Element(HP + "ctrl")
            header = ET.SubElement(control, HP + "header", {"id": str(900000 + section), "applyPageType": "BOTH"})
            sublist = ET.SubElement(header, HP + "subList", {"id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK", "vertAlign": "CENTER", "linkListIDRef": "0", "linkListNextIDRef": "0",
                                                             "textWidth": str(width), "textHeight": "1000", "hasTextRef": "0", "hasNumRef": "0"})
            paragraph = ET.SubElement(sublist, HP + "p", {"id": "0", "paraPrIDRef": para_id, "styleIDRef": "0", "pageBreak": "0", "columnBreak": "0", "merged": "0"})
            ET.SubElement(ET.SubElement(paragraph, HP + "run", {"charPrIDRef": char_id}), HP + "t").text = text
            position = 0
            for offset, child in enumerate(run):
                if child.tag in {HP + "secPr", HP + "ctrl"}:
                    position = offset + 1
                else:
                    break
            run.insert(position, control)
            if show_on_hidden_pages:
                for hiding in root.iter(HP + "pageHiding"):
                    if hiding.get("hideHeader") == "1":
                        hiding.set("hideHeader", "0")
                        unhidden += 1
                for visibility in root.iter(HP + "visibility"):
                    if visibility.get("hideFirstHeader") == "1":
                        visibility.set("hideFirstHeader", "0")
                        unhidden += 1
            for cache in parents[run].findall(HP + "linesegarray"):
                parents[run].remove(cache)
            moved |= {index - places[paragraph] for index, paragraph in enumerate(root.iter(HP + "p")) if paragraph in places} - {0}
        _save_edits(source, output, before, archive, roots, members, {"Contents/header.xml": properties.header})
    note = ("The new header took the place of the old one; para_index values stay as they were." if not moved else
            "The header adds one paragraph at the start of each section; para_index values after it move by one." if moved == {1} else "Paragraph numbers changed; read the sections again before using para_index.")
    return _result(source, output, before, sections=chosen, header_text=text, hidden_page_rules_cleared=unhidden, note=note)
