"""Shape tool results so a chat client hands them to its model whole.

Clients cut or move long results: Codex keeps 10,000 tokens and counts four bytes as one, and Claude Code moves text
past 50,000 characters into a file. Every result stays under RESULT_BYTES and says where to read on.
"""
from collections.abc import Callable, Iterable
from itertools import groupby
import json
import re
from unicodedata import normalize

RESULT_BYTES = 32_000
PICTURE_CHARACTERS = 900_000  # Claude Desktop refuses a result above 1 MB, pictures included.
PARAGRAPH_FORMAT = "[para_index, text, cell, notes]; cell 't2 r0 c1 p1' = table_index 2, row 0, col 1, second paragraph of that cell; note 'empty to 90' = the paragraphs up to 90 are more empty cells of that table, see table_index for their places; note 'equation 3: …' = equation_index 3 and its script; note '[v] 혁신제품형' = a ticked check box and its label, '[ ] …' = an empty one; note 'in memo', 'in footNote', 'in caption' … = not body text"
TABLE_FORMAT = "[table_index, rows, cols, cells, first text]"
_HWPUNIT_PER_MM = 7200 / 25.4


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def size(value: object) -> int:
    return len(dumps(value).encode("utf-8"))


def fitting(items: list, room: int, weight: Callable[[object], int] = size) -> int:
    """How many leading items fit in room bytes."""
    used = 2
    for count, item in enumerate(items):
        used += weight(item) + 1
        if used > room:
            return count
    return len(items)


def page(items: list, start: int, limit: int, room: int, weight: Callable[[object], int] = size) -> tuple[list, int | None]:
    """The items from start that fit and the start of the next call. One item always comes back, so reading moves on."""
    part = items[start:start + limit]
    part = part[:max(1, fitting(part, room, weight))]
    end = start + len(part)
    return part, end if end < len(items) else None


def plain(text: str) -> str:
    """Text as find compares it: without spaces, and with Hangul in one form."""
    return "".join(normalize("NFC", text).split())


def phrases(find: str) -> dict[str, str]:
    """The phrases of find, which | separates, as they were written and as they are compared."""
    wanted = {part.strip(): words for part in find.split("|") if (words := plain(part))}
    if find and not wanted:
        raise ValueError("find holds no words to look for.")
    return wanted


def around(text: str, wanted: Iterable[str], room: int = 120) -> list[str]:
    """The places where one of the phrases stands in a text, each with the words before and after it."""
    text = normalize("NFC", text)
    places = [index for index, letter in enumerate(text) if not letter.isspace()]
    letters, windows = "".join(text[index] for index in places), []
    for begin, end in sorted(match.span() for words in wanted for match in re.finditer(re.escape(words), letters)):
        first, last = max(0, places[begin] - room), places[end - 1] + 1 + room
        if windows and first <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], last)
        else:
            windows.append([first, last])
    return [" ".join(text[first:last].split()) for first, last in windows]


def _holds(wanted: Iterable[str], *texts: str) -> bool:
    texts = [plain(text) for text in texts]
    return any(words in text for words in wanted for text in texts)


def office_page(office: dict, start: int, limit: int, find: str) -> dict:
    """One page of a workbook's rows or a Word file's paragraphs and table rows, or only those that hold a phrase with their numbers."""
    items = office["items"]
    result = {**{key: value for key, value in office.items() if key != "items"}, "item_count": len(items), "start": start}
    if not find:
        shown, rest = page(items, start, limit, RESULT_BYTES - 200 - size(result))
        return {**result, "next_start": rest, "items": shown}
    wanted = phrases(find).values()
    found = [{"item": number, **item} for number, item in enumerate(items) if number >= start and _holds(wanted, item.get("paragraph", ""), *map(str, item.get("cells", ())))]
    result.update(find=find)
    shown, rest = page(found, 0, limit, RESULT_BYTES - 200 - size(result))
    return {**result, "next_start": None if rest is None else found[rest]["item"], "items": shown}


def shorten(report: dict, names: tuple[str, ...], how_to_see: str) -> dict:
    """Keep the named lists whole while they fit; cut the later ones first and say how many items are missing.

    The lists come last, so a client that shows only the beginning of a long result still shows every other value."""
    facts = {key: value for key, value in report.items() if key not in names}
    room = RESULT_BYTES - 300 - size(facts)
    lists, missing = {name: report[name] for name in names if name in report}, {}
    for name, items in lists.items():
        kept = (items or [])[:fitting(items or [], room)]
        if len(kept) < len(items or []):
            lists[name], missing[name] = kept, len(items) - len(kept)
        room -= size(kept)
    return {**facts, **({"not_shown": {**missing, "how_to_see": how_to_see}} if missing else {}), **lists}


# Style facts carry the names and units that proposal_format_paragraphs and the style of proposal_replace_paragraphs take.

def _child(record: dict, tag: str) -> dict:
    """Attributes of the first such element below record; of a compatibility switch, the branch Hancom lays the page out with. Its default branch holds margins at twice the value."""
    for child in sorted(record.get("children", []), key=lambda child: child["tag"] == "default"):
        if child["tag"] == tag:
            return child["attributes"] if child["attributes"] or not child.get("children") else {c["tag"]: c["attributes"].get("value") for c in child["children"]}
        if found := _child(child, tag):
            return found
    return {}


def _set(**facts) -> dict:
    return {key: value for key, value in facts.items() if value not in (None, False, "", 0, "NONE")}


def _number(value: str | None, scale: float) -> float | None:
    return round(int(value) / scale, 2) if value and value.lstrip("-").isdecimal() else None


def character_style(record: dict, fonts: dict[str, dict[str, str]]) -> dict:
    font, ratio, spacing = _child(record, "fontRef"), _child(record, "ratio").get("hangul", "100"), _child(record, "spacing").get("hangul", "0")
    hangul, latin = (fonts.get(language, {}).get(font.get(language, "")) for language in ("hangul", "latin"))
    color = record["attributes"].get("textColor", "#000000")
    return _set(font=hangul, latin_font=latin if latin != hangul else None, font_size_pt=_number(record["attributes"].get("height"), 100),
                bold=any(child["tag"] == "bold" for child in record.get("children", [])), italic=any(child["tag"] == "italic" for child in record.get("children", [])),
                text_color=None if color == "#000000" else color, width_percent=None if ratio == "100" else ratio, letter_spacing_percent=None if spacing == "0" else spacing,
                underline=_child(record, "underline").get("type"), strikeout=_child(record, "strikeout").get("shape"))


def paragraph_style(record: dict) -> dict:
    margin, line, breaks, heading = (_child(record, tag) for tag in ("margin", "lineSpacing", "breakSetting", "heading"))
    value = line.get("value")
    return _set(align=_child(record, "align").get("horizontal"), first_line_indent_mm=_number(margin.get("intent"), _HWPUNIT_PER_MM), left_margin_mm=_number(margin.get("left"), _HWPUNIT_PER_MM),
                right_margin_mm=_number(margin.get("right"), _HWPUNIT_PER_MM), space_before_pt=_number(margin.get("prev"), 100), space_after_pt=_number(margin.get("next"), 100),
                line_spacing=None if value is None else f"{value}%" if line.get("type") == "PERCENT" else f"{line.get('type')} {_number(value, 100)}pt",
                keep_with_next=breaks.get("keepWithNext") == "1", keep_lines=breaks.get("keepLines") == "1", page_break_before=breaks.get("pageBreakBefore") == "1",
                break_inside_words=breaks.get("breakNonLatinWord") == "KEEP_WORD",  # Hancom prints the two values the other way round.
                outline_level=heading.get("level") if heading.get("type") == "OUTLINE" else None)


def border_style(record: dict) -> dict:
    """Lines and fill of a cell in the words proposal_format_cells takes, e.g. {"left right top": "SOLID 0.12 mm", "bottom": "DOT 0.4 mm #FF0000"}."""
    lines: dict[str, list[str]] = {}
    for side in ("left", "right", "top", "bottom"):
        line = _child(record, side + "Border")
        kind, color = line.get("type", "NONE"), line.get("color", "#000000")
        lines.setdefault("NONE" if kind == "NONE" else " ".join(filter(None, [kind, line.get("width"), "" if color == "#000000" else color])), []).append(side)
    return {**{"all sides" if len(sides) == 4 else " ".join(sides): line for line, sides in lines.items()}, **_set(fill_color=None if (fill := _child(record, "winBrush").get("faceColor", "none")) == "none" else fill)}


class _Styles:
    """Look up what style numbers mean in this document."""

    def __init__(self, header: dict):
        self.fonts = {face["attributes"].get("lang", "").lower(): {font["attributes"].get("id"): font["attributes"].get("face") for font in face.get("children", [])} for face in header.get("fonts", [])}
        by_id = lambda name: {item["attributes"].get("id"): item for item in header.get(name, [])}
        self.characters, self.paragraphs, self.borders = by_id("char_properties"), by_id("paragraph_properties"), by_id("border_fills")
        self.names = {key: item["attributes"].get("name") for key, item in by_id("styles").items()}

    def character(self, key: str | None) -> dict:
        return character_style(self.characters[key], self.fonts) if key in self.characters else {}

    def paragraph(self, key: str | None) -> dict:
        return paragraph_style(self.paragraphs[key]) if key in self.paragraphs else {}

    def used_by(self, paragraphs: list[dict], cells: list[dict] = ()) -> dict:
        characters = {run["char_style"] for p in paragraphs for run in p["runs"]} if paragraphs and "runs" in paragraphs[0] else set()
        return {"para_styles": {key: self.paragraph(key) for key in sorted({p["para_style"] for p in paragraphs} - {None}, key=int)},
                "char_styles": {key: self.character(key) for key in sorted(characters - {None}, key=int)},
                **({"border_fills": {key: border_style(self.borders[key]) for key in sorted({cell.get("border_fill") for cell in cells} & set(self.borders), key=int)}} if cells else {})}


def _notes(paragraph: dict) -> list[str]:
    """What an editing tool would refuse or a reader should know: mixed character styles, tracked changes, a page break, embedded objects."""
    runs, notes = paragraph["runs"], []
    if any(run["attributes"] != runs[0]["attributes"] for run in runs):
        notes.append("mixed_styles")
    if paragraph["attributes"].get("pageBreak") == "1":
        notes.append("page_break")
    if paragraph.get("tracked_changes"):
        notes.append("tracked_changes")
    if paragraph.get("aside"):
        notes.append(f"in {paragraph['aside']}")
    for control in paragraph["controls"]:
        attributes = control.get("attributes", {})
        if "script" in control:
            notes.append(f"equation {control['equation_index']}: {control['script']}")
        elif control["tag"] in {"checkBtn", "radioBtn"}:
            notes.append(f"[{'v' if attributes.get('value') == 'CHECKED' else ' '}] {attributes.get('caption', '')}".rstrip())
        elif control["tag"] == "compose" and attributes.get("composeText", "").isprintable():
            notes.append(f"compose {attributes.get('composeText', '')}".rstrip())
        else:
            notes += [child["tag"] for child in control.get("children") or []] or [control["tag"]]
    return list(dict.fromkeys(notes))


def _place(cell: dict | None) -> str | None:
    return None if cell is None else f"t{cell['table_index']} r{cell['row']} c{cell['col']}" + (f" p{cell['cell_para_index']}" if cell["cell_para_index"] else "")


def _row(paragraph: dict) -> list:
    """A paragraph as a short row without empty trailing fields."""
    row = [paragraph["para_index"], paragraph["text"], _place(paragraph["cell"]), _notes(paragraph)]
    while not row[-1] and len(row) > 2:
        row.pop()
    return row


def _rows(paragraphs: list[dict]) -> list[list]:
    """Short rows; five or more empty cells in a row of one table become one."""
    rows = []
    for table, group in groupby(paragraphs, lambda p: p["cell"]["table_index"] if p["cell"] and not p["text"].strip() and not _notes(p) else None):
        part = [_row(p) for p in group]
        rows += part if table is None or len(part) < 5 else [part[0] + [[f"empty to {part[-1][0]}"]]]
    return rows


def _styled(paragraph: dict, styles: _Styles) -> dict:
    """A paragraph with the numbers of its styles; runs that share one style are joined."""
    runs: list[dict] = []
    for run in paragraph["runs"]:
        key = run["attributes"].get("charPrIDRef")
        if runs and runs[-1]["char_style"] == key:
            runs[-1]["text"] += run["text"]
        else:
            runs.append({"char_style": key, "text": run["text"]})
    if len(runs) == 1:
        del runs[0]["text"]
    return {"para_index": paragraph["para_index"], "text": paragraph["text"], **_set(cell=_place(paragraph["cell"]), notes=_notes(paragraph) or None, style_name=styles.names.get(paragraph["attributes"].get("styleIDRef"))),
            "para_style": paragraph["attributes"].get("paraPrIDRef"), "runs": runs}


def _cell(cell: dict, paragraphs: list[dict], styles: _Styles | None) -> dict:
    """One table cell; with styles it also carries its size, margins and alignment."""
    result = {"row": cell["row"], "col": cell["col"], **{key: int(value) for key, value in cell["span"].items() if value not in ("", "1")}}
    inside = [paragraphs[index] for index in cell["para_indices"]]
    if styles is None:
        # The cell is named here, so its paragraphs drop that field.
        return {**result, "paragraphs": [[p["para_index"], p["text"], *filter(None, [_notes(p)])] for p in inside]}
    area, flags = cell["geometry"].get("cellSz", {}), cell["attributes"]
    # Without hasMargin the cell takes the inMargin of its table, which selected_table shows once.
    margin = cell["geometry"].get("cellMargin", {}) if flags.get("hasMargin") == "1" else {}
    result.update(_set(width_mm=_number(area.get("width"), _HWPUNIT_PER_MM), height_mm=_number(area.get("height"), _HWPUNIT_PER_MM),
                       margin_mm={side: _number(value, _HWPUNIT_PER_MM) for side, value in margin.items()} or None, vert_align=cell["geometry"].get("subList", {}).get("vertAlign"),
                       border_fill=flags.get("borderFillIDRef"), header=flags.get("header") == "1", protect=flags.get("protect") == "1", name=flags.get("name")))
    return {**result, "paragraphs": [{key: value for key, value in _styled(p, styles).items() if key != "cell"} for p in inside]}


def _lines_not_solid(table: dict, styles: _Styles) -> list[dict]:
    """Where a table has dotted, dashed or double lines: a schedule marks its months this way, and border numbers do not show it."""
    places: dict[tuple, set[int]] = {}
    for cell in [*table["cells"], *table.get("zones", ())]:
        record = styles.borders.get(cell["attributes"].get("borderFillIDRef"))
        if record is None or cell["row"] is None:
            continue
        rows, cols = (int(cell["span"].get(key) or 1) for key in ("rowSpan", "colSpan"))
        for sides, line in border_style(record).items():
            if sides == "fill_color" or line.split()[0] in {"SOLID", "NONE"}:
                continue
            for side in ("left", "right", "top", "bottom") if sides == "all sides" else sides.split():
                if side in {"top", "bottom"}:
                    key, along = ("under_row", cell["row"] + rows - 1 if side == "bottom" else cell["row"] - 1, "cols"), range(cell["col"], cell["col"] + cols)
                else:
                    key, along = ("right_of_col", cell["col"] + cols - 1 if side == "right" else cell["col"] - 1, "rows"), range(cell["row"], cell["row"] + rows)
                places.setdefault((*key, line), set()).update(along)
    found = []
    for (name, at, across, line), numbers in sorted(places.items(), key=lambda item: (item[0][0] != "under_row", item[0][1:])):
        for _, run in groupby(enumerate(sorted(numbers)), lambda pair: pair[1] - pair[0]):
            stretch = [number for _, number in run]
            found.append({name: at, across: [stretch[0], stretch[-1]], "line": line})
    return found if len(found) <= 200 else [*found[:200], {"more": len(found) - 200}]


def _overview(document: dict, chosen: dict, styles: _Styles) -> dict:
    """What describes the whole document or section; it comes once, with the first page."""
    first: dict[int, str] = {}
    resets = []
    for paragraph in chosen["paragraphs"]:
        if paragraph["cell"] and paragraph["text"].strip():
            first.setdefault(paragraph["cell"]["table_index"], paragraph["text"].strip()[:20])
        for control in paragraph["controls"]:
            resets += [{"para_index": paragraph["para_index"], "text": paragraph["text"], "reset": child["attributes"]}
                       for child in control.get("children") or [] if child["tag"] == "newNum" and child["attributes"].get("numType") == "PAGE"]
    references = [{"first_para_index": entry["first_para_index"], "count": entry["count"], "example": entry["example"][:24], "char": styles.character(entry["charPrIDRef"]), "para": styles.paragraph(entry["paraPrIDRef"])}
                  for entry in chosen["plain_paragraph_styles"]]
    tracked = sum(bool(paragraph.get("tracked_changes")) for paragraph in chosen["paragraphs"])
    return {**{key: document[key] for key in ("print_method", "print_method_note") if document.get(key) is not None},
            **({"tracked_changes": f"{tracked} paragraphs hold tracked changes. Words marked as deleted still read as text here, and the editing tools refuse these paragraphs. Accept or reject the changes in Hancom first."} if tracked else {}),
            **({"page_resets": resets} if resets else {}),
            "section_info": {"section_properties": chosen["section_properties"], "plain_paragraph_styles": references, "table_format": TABLE_FORMAT,
                             "tables": [[table["table_index"], int(table["attributes"].get("rowCnt") or 0), int(table["attributes"].get("colCnt") or 0), len(table["cells"]), first.get(table["table_index"], "")]
                                        for table in chosen["tables"]]}}


def _cut(cell: dict, room: int, weight: Callable[[object], int], number: Callable[[object], int]) -> dict:
    """A cell that alone fills a result, up to the paragraph that still fits."""
    kept = max(1, fitting(cell["paragraphs"], room, weight))
    if kept >= len(cell["paragraphs"]):
        return cell
    return {**cell, "paragraphs": cell["paragraphs"][:kept], "more_paragraphs": f"{len(cell['paragraphs']) - kept} more in this cell; read them without table_index, start={number(cell['paragraphs'][kept])}"}


# A caption, "<그림 7> 시험 구성". It stands under its picture, in a paragraph of its own; "<그림 7>에 …" begins a sentence.
_CAPTION = re.compile(r"\s*[<\[(〈【]?\s*그림\s*\d[\d\-]*\s*[>\])〉】]?(?=[\s.:]|$)")


def _search(document: dict, find: str) -> tuple[list[list[dict]], dict]:
    """The paragraphs of every section that hold one of the phrases, and how many there are."""
    wanted = phrases(find)
    holds = lambda paragraph, words: _holds(words, paragraph["text"], *_notes(paragraph))
    found = [[paragraph for paragraph in part["paragraphs"] if holds(paragraph, wanted.values())] for part in document["sections"]]
    each = {shown: sum(holds(paragraph, [words]) for hits in found for paragraph in hits) for shown, words in wanted.items()} if len(wanted) > 1 else {}
    return found, {"find": find, "found_in_sections": {str(number): len(hits) for number, hits in enumerate(found) if hits}, **({"found_by_phrase": each} if each else {})}


def _whole_document(document: dict, start: int, limit: int, include_styles: bool, find: str) -> dict:
    """What find meets in every section, from the hit numbered start. The hits stay apart by section, because the editing tools take a paragraph number of one section."""
    found, facts = _search(document, find)
    result = {**{key: document[key] for key in ("source", "source_sha256", "format", "backend")}, "section_count": len(found), "start": start, **facts}
    if not include_styles:
        result["paragraph_format"] = PARAGRAPH_FORMAT
    skip, left = start, []
    for section, hits in zip(document["sections"], found):
        left.append({**section, "paragraphs": hits[skip:]})
        skip = max(0, skip - len(hits))
    parts, shown, room = [], 0, RESULT_BYTES - 300 - size(result)
    for number, section in enumerate(left):
        if section["paragraphs"]:
            answer = document_page({**document, "sections": left}, number, 0, limit - shown, include_styles, -1, find, room)
            part = {key: answer[key] for key in ("section", "para_styles", "char_styles", "picture_assets", "paragraphs") if key in answer}
            if parts and size(part) > room:
                break
            parts.append(part)
            shown, room = shown + len(part["paragraphs"]), room - size(part)
            if answer["next_start"] is not None or shown >= limit:
                break
    return {**result, "next_start": start + shown if shown < sum(len(section["paragraphs"]) for section in left) else None, "sections": parts}


def document_page(document: dict, section: int, start: int, limit: int, include_styles: bool, table_index: int, find: str, room: int = RESULT_BYTES) -> dict:
    """One page of an inspected HWP/HWPX: short paragraph rows, one table's cells, or the paragraphs that contain a phrase."""
    sections = document["sections"]
    if section < 0 and find and table_index < 0:
        return _whole_document(document, start, limit, include_styles, find)
    section = max(section, 0)
    if section >= len(sections):
        raise ValueError(f"section must be below {len(sections)}.")
    chosen, styles = sections[section], _Styles(document.get("header", {}))
    paragraphs, tables = chosen["paragraphs"], chosen["tables"]
    if table_index >= len(tables):
        raise ValueError(f"table_index must be below {len(tables)}.")
    if table_index >= 0 and find:
        raise ValueError("Use find or table_index, not both.")
    pictures: dict[int, list[dict]] = {}
    for asset in document.get("picture_assets") or []:
        if asset["section"] == section:
            pictures.setdefault(asset["para_index"], []).append({key: value for key, value in asset.items() if key != "section"})
    result = {**{key: document[key] for key in ("source", "source_sha256", "format", "backend")},
              "section_count": len(sections), "section": section, "paragraph_count": len(paragraphs), "table_count": len(tables), **({"picture_count": sum(map(len, pictures.values()))} if pictures else {}), "start": start}
    inside = lambda records: records
    if table_index >= 0:
        table = tables[table_index]
        zones = [{"rows": [zone["row"], zone["row"] + int(zone["span"]["rowSpan"]) - 1], "cols": [zone["col"], zone["col"] + int(zone["span"]["colSpan"]) - 1], "border_fill": zone["attributes"].get("borderFillIDRef")} for zone in table["zones"]]
        result["selected_table"] = {**{key: table[key] for key in ("table_index", "attributes", "geometry")}, **({"zones": zones, "zones_note": "Lines of a zone (셀 영역) print over those of its cells."} if zones else {})}
        if start == 0 and (lines := _lines_not_solid(table, styles)):
            result["lines_not_solid"] = lines
        items, shown_as = [_cell(cell, paragraphs, styles if include_styles else None) for cell in table["cells"]], "cells"
        inside = lambda cells: [paragraph for cell in cells for paragraph in cell["paragraphs"]]
    else:
        items, shown_as = paragraphs[start:], "paragraphs"
        if find:
            found, facts = _search(document, find)
            items = [p for p in found[section] if p["para_index"] >= start]
            result.update(facts)
            # Whoever looks for a caption wants the picture above it, which holds no text of its own.
            pictures = {p["para_index"]: pictures[p["para_index"] - 1] for p in items if _CAPTION.match(p["text"]) and p["para_index"] - 1 in pictures} | pictures
        elif start == 0:
            result.update(_overview(document, chosen, styles))
        if include_styles:
            items = [_styled(p, styles) for p in items]
        else:
            result["paragraph_format"] = PARAGRAPH_FORMAT
            items = _rows(items)
        start = 0
    room -= 300 + size(result)
    # A picture is listed with the paragraph that holds it, so a long list comes in the same pages as the text.
    number = lambda paragraph: paragraph["para_index"] if isinstance(paragraph, dict) else paragraph[0]
    listed = lambda records: [asset for paragraph in inside(records) for asset in pictures.get(number(paragraph), [])]
    weight = lambda record: size(record) + sum(size(asset) + 1 for asset in listed([record]))
    shown, rest = page(items, start, limit, room, weight)
    if table_index >= 0 and len(shown) == 1 and weight(shown[0]) > room:
        shown = [_cut(shown[0], room // 2 if include_styles else room, lambda paragraph: size(paragraph) + sum(size(asset) + 1 for asset in pictures.get(number(paragraph), [])), number)]
    if include_styles:
        while True:
            used = styles.used_by(inside(shown), [*shown, *zones] if table_index >= 0 else ())
            if len(shown) <= 1 or sum(map(weight, shown)) + size(used) <= room:
                break
            shown = shown[:len(shown) * 3 // 4]
        result.update(used)
        rest = start + len(shown) if start + len(shown) < len(items) else None
    if assets := listed(shown):
        result["picture_assets"] = list({id(asset): asset for asset in assets}.values())
    if rest is not None and shown_as == "paragraphs":
        rest = items[rest]["para_index"] if include_styles else items[rest][0]
    return {**result, "next_start": rest, shown_as: shown}
