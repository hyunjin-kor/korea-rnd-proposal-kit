"""Print copies, the columns Hancom leaves out on sideways pages, selection of PDF pages, and read-only layout candidates."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import ExitStack, closing, contextmanager
import ctypes
from itertools import takewhile
import json
import math
from pathlib import Path
import re
from statistics import median
import tempfile
import threading
import zipfile

from .documents import _hash, _pair, _parse, _publish, _unpacked, print_json

_PDFIUM = threading.RLock()


@contextmanager
def open_pdf(source: Path):
    """PDFium is not thread-safe, not even across files, and the server runs tool calls on worker threads: one reader at a time."""
    import pypdfium2 as pdfium

    with _PDFIUM:
        try:
            document = pdfium.PdfDocument(source)
        except pdfium.PdfiumError as error:
            raise ValueError(f"{Path(source).name} cannot be opened: {error} When it has a password, ask the user for a copy without one; otherwise export it again.") from error
        with document:
            yield document


def _settings_copy(source: Path, target: Path, values: dict[str, int]) -> dict[str, int]:
    """Write an HWPX copy with other values of existing print settings and return the old ones. Every other byte stays."""
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate ZIP members are not supported.")
        settings, previous = _unpacked(archive, "settings.xml"), {}
        for name, value in values.items():
            items = [e for e in _parse(settings).iter() if e.tag.rsplit("}", 1)[-1] == "config-item" and e.get("name") == name]
            if len(items) != 1 or items[0].get("type") != "short":
                raise ValueError(f"Expected one existing short {name} setting.")
            pattern = rb'<(?P<tag>[\w.:-]*config-item)\b(?P<attrs>[^<>]*)>(?P<value>\s*\d+\s*)</(?P=tag)\s*>'
            matches = [m for m in re.finditer(pattern, settings)
                       if re.search(rb'\bname\s*=\s*[\x22\x27]' + name.encode("ascii") + rb'[\x22\x27]', m["attrs"])]
            if len(matches) != 1:
                raise ValueError(f"Unsupported {name} serialization; use Hancom's print dialog.")
            match = matches[0]
            previous[name] = int(match["value"])
            settings = settings[:match.start("value")] + str(value).encode("ascii") + settings[match.end("value"):]
        with zipfile.ZipFile(target, "w") as changed:
            changed.comment = archive.comment
            for info in archive.infolist():
                changed.writestr(info, settings if info.filename == "settings.xml" else archive.read(info))
    return previous


def prepare_print_copy(source: Path, output: Path, method: int, expected_sha256: str) -> dict:
    """Change the one existing PrintMethod value in a new HWPX file."""
    source, output, digest = _pair(source, output)
    if source.suffix.lower() != ".hwpx" or output.suffix.lower() != ".hwpx":
        raise ValueError("Print copies require .hwpx input and output.")
    if digest != expected_sha256:
        raise ValueError("Source SHA256 changed; inspect the current file first.")
    if type(method) is not int or method not in (0, 4):
        raise ValueError("Only automatic print (0) and two-up print (4) are supported.")
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        staged = Path(temporary) / "print-copy.hwpx"
        previous = _settings_copy(source, staged, {"PrintMethod": method})["PrintMethod"]
        if _hash(source) != digest:
            raise ValueError("Source changed while preparing the print copy.")
        _publish(staged, output)
    return {"source_sha256": digest, "output_sha256": _hash(output),
            "previous_print_method": previous, "print_method": method,
            "scope": "Only existing settings.xml PrintMethod changed; native rendering still required."}


def _numbers(value: object, count: int, name: str) -> list[float]:
    if not isinstance(value, list) or len(value) != count or any(
        isinstance(n, bool) or not isinstance(n, (float, int)) or not math.isfinite(n) for n in value
    ):
        raise ValueError(f"{name} must contain {count} finite numbers.")
    return [float(n) for n in value]


def _visible_text(page, box) -> str:
    with closing(page.get_textpage()) as textpage:
        return "".join(textpage.get_text_bounded(*box).split())


# Hancom's PDF output draws no table cell that starts more than about 20 cm from the left edge of the paper, however wide the paper is.
_WIDE_PAGE = 600.0  # points; upright A4 is 595 wide


def wide_pages(source: Path) -> dict[int, float]:
    """The width of every page wider than upright A4."""
    with open_pdf(source) as document:
        widths = {index + 1: document.get_page_size(index)[0] for index in range(len(document))}
    return {page: width for page, width in widths.items() if width > _WIDE_PAGE}


def smaller_print_copy(source: Path, target: Path, widest: float) -> tuple[int, float]:
    """Write a copy that prints one page on a sheet, small enough for the widest page to fit the width of upright A4. Returns the print method it had, and the new size over the old one."""
    zoom = int(100 * 590 / widest)  # 70 for sideways A4, 49 for sideways A3
    previous = _settings_copy(source, target, {"PrintMethod": 0, "ZoomX": zoom, "ZoomY": zoom})
    if previous["PrintMethod"] < 4 and not previous["ZoomX"] == previous["ZoomY"] > zoom:
        raise ValueError(f"the document already prints at {previous['ZoomX']} x {previous['ZoomY']} %")
    return previous["PrintMethod"], zoom / previous["ZoomX"]


# At a smaller zoom Hancom draws a page as if shrunk towards a point this far above and to the left of its corner: 5 mm.
_ZOOM_POINT = 14.17


def _page_image(page):
    bitmap = page.render(scale=2, grayscale=True)
    try:
        return bitmap.to_pil().convert("L")
    finally:
        bitmap.close()


def _more_dots(page, other) -> int:
    """How many dots of one page image have nothing near them on the other. Light grey lines count, the faint edge of a line drawn at another size does not."""
    from PIL import ImageChops, ImageFilter

    dark = lambda image, limit: image.point(lambda value: 255 if value < limit else 0)
    return sum(ImageChops.subtract(dark(page, 215), dark(other.filter(ImageFilter.MinFilter(5)), 245)).histogram()[1:])


def _letter_places(words) -> dict[int, list[tuple[float, float]]]:
    """Where every letter of a page stands."""
    import pypdfium2.raw as raw

    places = defaultdict(list)
    for number in range(words.count_chars()):
        letter = raw.FPDFText_GetUnicode(words, number)
        if letter > 32 or letter == 2:  # PDFium gives a hyphen at the end of a line as 2.
            left, low, right, high = words.get_charbox(number, loose=True)
            places[45 if letter == 2 else letter].append(((left + right) / 2, (low + high) / 2))
    return places


def _lacks_letters(places: dict, others: dict) -> bool:
    """Whether a letter has no like letter at its place in the other print. Between two prints of one document it was never more than 0.6 pt away."""
    return any(all(abs(x - h) > 2 or abs(y - v) > 2 for h, v in others.get(letter, ())) for letter, own in places.items() for x, y in own)


def restore_wide_pages(first: Path, smaller: Path, output: Path, scale: float) -> tuple[list[int], list[int]]:
    """Take the wide pages that lack something in the first print from the smaller print of the same document, set back to full size.

    Set back, a page of the smaller print must have every letter and every dot of the first one in place; it takes its place when it has more.
    So a page with another page number is left: Hancom does not break the pages the same every time.
    Returns the pages replaced and the wide pages that do not match."""
    import pypdfium2 as pdfium

    raw, restored, left = pdfium.raw, [], []
    with _PDFIUM, pdfium.PdfDocument(first) as document, pdfium.PdfDocument(smaller) as other:
        count = len(document)
        # Matched by their order, because Hancom may break the upright pages of one document differently from one print to the next.
        wide, twins = ([(index, size) for index in range(len(pdf)) if (size := pdf.get_page_size(index))[0] > _WIDE_PAGE] for pdf in (document, other))
        if [size for _, size in wide] != [size for _, size in twins]:
            return [], [index + 1 for index, _ in wide]
        for (index, (width, height)), (twin, _) in zip(wide, twins):
            with closing(document[index]) as page, closing(other[twin]) as small, closing(page.get_textpage()) as words, closing(small.get_textpage()) as small_words:
                letters, small_letters = ([raw.FPDFText_GetUnicode(text, n) for n in range(text.count_chars())] for text in (words, small_words))
                # Both print the same words in the same order up to the first cell that is missing; those tell how far the page has moved. A page of pictures has too few.
                same = sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], zip(letters, small_letters)))
                boxes = [(words.get_charbox(n, loose=True), small_words.get_charbox(n, loose=True)) for n in range(min(same, 400)) if letters[n] > 32]
                right, up = ((scale - 1) * _ZOOM_POINT, (1 - scale) * (height + _ZOOM_POINT)) if len(boxes) < 5 else (median(b[side] - scale * a[side] for a, b in boxes) for side in (0, 1))
                before, own = _page_image(page), _letter_places(words)
                turned = page.get_rotation() or small.get_rotation()
                matrix, clip = raw.FS_MATRIX(1 / scale, 0, 0, 1 / scale, -right / scale, -up / scale), raw.FS_RECTF(left=0, bottom=0, right=width, top=height)
                if not turned and not raw.FPDFPage_TransFormWithClip(small, ctypes.byref(matrix), ctypes.byref(clip)):
                    raise RuntimeError("PDFium page transform failed.")
            with closing(other[twin]) as small, closing(small.get_textpage()) as small_words:  # Read again, now at full size.
                after, others = _page_image(small), _letter_places(small_words)
            if turned or _lacks_letters(own, others) or _more_dots(before, after) > 100 + sum(before.histogram()[:215]) / 500:
                left.append(index + 1)
            elif _lacks_letters(others, own) or _more_dots(after, before) > 50:
                restored.append((index, twin))
        if restored:
            # In one go, so that the pages share their fonts, and then each into its place.
            document.import_pages(other, [twin for _, twin in restored])
            for position, (index, _) in reversed(list(enumerate(restored, count))):
                if not raw.FPDF_MovePages(document, (ctypes.c_int * 1)(position), 1, index):
                    raise RuntimeError("PDFium page move failed.")
                del document[index + 1]
            document.save(output)
    return [index + 1 for index, _ in restored], left


def printed_pages(source: Path) -> list[tuple[str, str, str | None]]:
    """The text of every page: all of it, what is on the paper, and on a sideways page what lies more than 20 cm from its left edge. Hancom may draw the end of a long table below the paper."""
    pages = []
    with open_pdf(source) as document:
        for index in range(len(document)):
            with closing(document[index]) as page, closing(page.get_textpage()) as textpage:
                left, bottom, right, top = page.get_bbox()
                # The places in the text of a page that is only shown sideways are those of the upright page.
                far = left if page.get_rotation() else left + 570
                pages.append((textpage.get_text_range(), textpage.get_text_bounded(left, bottom + 6, right, top),
                              textpage.get_text_bounded(far, bottom, right, top) if page.get_width() > _WIDE_PAGE else None))
    return pages


def printed_reach(source: Path, index: int) -> list[float]:
    """How far to the right one page is drawn on, for every half point from its top to its foot, in points. A dotted line counts like a full one."""
    with open_pdf(source) as document, closing(document[index]) as page:
        dark = _page_image(page).point(lambda value: 255 if value < 240 else 0)
    ends = [box[2] / 2 if (box := dark.crop((0, row, dark.width, row + 1)).getbbox()) else 0.0 for row in range(dark.height)]
    return [max(ends[max(0, row - 3):row + 4]) for row in range(len(ends))]


def printed_text(source: Path) -> str:
    """The text of the whole PDF, for checking which document it was exported from."""
    return "".join(whole for whole, _, _ in printed_pages(source))


def text_near_the_end(source: Path, index: int, height: float) -> str:
    """What one page holds in the lowest height points of the paper, where only the page number and the footer belong."""
    with open_pdf(source) as document, closing(document[index]) as page, closing(page.get_textpage()) as textpage:
        left, bottom, right, _ = page.get_bbox()
        return textpage.get_text_bounded(left, bottom + 6, right, bottom + height)


def inspect_pages(source: Path) -> dict:
    """Read coordinate boxes needed to specify explicit crop rectangles."""
    pages = []
    with open_pdf(source) as document:
        for index in range(len(document)):
            with closing(document[index]) as page:
                pages.append({"page": index+1, "size": list(page.get_size()),
                              "visible_box": list(page.get_bbox()), "rotation": page.get_rotation()})
    return {"sha256": _hash(source), "page_count": len(pages), "pages": pages}


_PAGE_NUMBER = re.compile(r"^[-–—\s]*\d{1,4}[-–—\s]*$")
# "1-2.", "3)", "2.1 연구목표", "2.1 AI 기반 예측" and "2.2 1차년도 목표" head a part. A line that goes on with a date, "12.0 kW", "2.4 GHz" or "1.5배로" does not.
_UNIT = r"(?:[MGTK](?:PaG?|Hz|Wh?|B|Bps|N|J|VA?|bps|eV)|V(?:A|AC|DC)|HRC|RPM|LPM|NLM|SCCM|TOPS|TOE|NTU|CFU|USD|EUR|KRW|Torr)(?![A-Za-z])"
_NUMBERED = (r"\d{1,2}(?:-\d{1,2})*[.)](?!\d)|[1-9]\d?(?:\.\d{1,2}){1,3}[.)]?\s*"
             r"(?=[“‘「<(]?(?:[가-힣]|(?!" + _UNIT + r")(?:[A-Z]\w*[A-Z]|[A-Z][a-z]{3,}))|(?<=\s)\d{1,2}(?:차|단계|축|D(?![A-Za-z])))"
             r"(?!(?:이하|이상|미만|초과|배|[백천]?[억만]?원|[억만천조]|년|개월|월|일|시간|분|초|점|회|건|개|대|명|톤|도)(?:[^가-힣]|(?:으?로|이|가|을|를|은|는|의|와|과|에|씩|까지|부터|만|도)(?![가-힣])|$))")
# A one-line bracketed title such as "<연구개발성과 성능 목표>" heads the table under it; "<그림 …>" captions sit under their figure and are left out.
_HEADING_LINE = re.compile(r"^(?:[□■◆◇▶▷●○◦◎]|o(?:\s|(?=[가-힣]))|" + _NUMBERED + r"|\(\d{1,2}\)|[가-하]\.|\[[^\]]+\]|<\s*표|<(?!\s*그림)[^<>]{2,60}>\s*$)")
# A contents line ends in its page number, or in the form's own "(페이지 표기)" until that is filled in.
_CLOSED_LINE = re.compile(r"(?:[.!?。:;]|[다함음임됨]|(?:…|\.{2,}|·{2,})\s*\d+|\(페이지\s*표기\))$")
# The last word of a sentence that began on the page before, such as "다." or "한다.".
_SENTENCE_REST = re.compile(r"\S{0,11}[^\W\d_][.。]")


def _text_rows(page) -> list[dict]:
    """Group characters into visual rows, top to bottom. A piece is [left, right, text, height, order of its first and of its last character]."""
    import pypdfium2.raw as raw

    _, height = page.get_size()
    boxes, order = [], 0
    with closing(page.get_textpage()) as textpage:
        for index in range(textpage.count_chars()):
            char = textpage.get_text_range(index, 1)
            # Order in the PDF's own text: spaces the document holds count, line breaks PDFium adds do not.
            order += not raw.FPDFText_IsGenerated(textpage, index)
            if not char.strip():
                continue
            left, low, right, high = textpage.get_charbox(index, loose=True)
            if right > left and high > low:
                boxes.append((left, low, right, high, char, order))
    boxes.sort(key=lambda box: -(box[1] + box[3]))
    groups: list[list[tuple]] = []
    for box in boxes:
        center, size = (box[1] + box[3]) / 2, box[3] - box[1]
        if groups:
            current = groups[-1]
            mean = sum((b[1] + b[3]) / 2 for b in current) / len(current)
            if abs(center - mean) <= 0.5 * max(size, max(b[3] - b[1] for b in current)):
                current.append(box)
                continue
        groups.append([box])
    rows = []
    for group in groups:
        group.sort()
        size = max(b[3] - b[1] for b in group)
        text, wide_gap = group[0][4], False
        pieces = [[group[0][0], group[0][2], group[0][4], group[0][3] - group[0][1], group[0][5], group[0][5]]]
        for before, after in zip(group, group[1:]):
            gap = after[0] - before[2]
            wide_gap = wide_gap or gap > 3 * size
            text += (" " if gap > 0.2 * size else "") + after[4]
            if gap > 0.35 * size:
                pieces.append([after[0], after[2], after[4], after[3] - after[1], after[5], after[5]])
            else:
                pieces[-1][1] = after[2]
                pieces[-1][2] += after[4]
                pieces[-1][3] = max(pieces[-1][3], after[3] - after[1])
                pieces[-1][5] = after[5]
        center = sum((b[1] + b[3]) / 2 for b in group) / len(group)
        rows.append({"text": text, "wide_gap": wide_gap, "from_top": 1 - center / height, "size": size,
                     "center": center, "pieces": pieces})
    return rows


_WHOLE_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})*(?:\.\d+)?%?")
_DATE = r"(?:19|20)\d{2}[.\-]\d{1,2}(?:[.\-]\d{1,2})?\.?"
_DATE_VALUE = re.compile(rf"(?:19|20)\d{{2}}|~?{_DATE}|{_DATE}~{_DATE}")
_GROUPED_VALUE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?%?")


def _cut_from(before: list, after: list) -> bool:
    """The second piece continues the first with nothing between them, not even a space: one word or number cut by the line end.
    Two cells of a column, or two words of a wrapped sentence, are never that close."""
    return after[4] == before[5] + 1


def _split_numbers(rows: list[dict]) -> list[str]:
    """Find one value wrapped across lines of the same narrow cell, such as 400,00 / 0 or 202 / 8.0 / 6."""
    found = []
    consumed: set[tuple[int, int]] = set()
    for row_index, row in enumerate(rows):
        for piece_index, piece in enumerate(row["pieces"]):
            if (row_index, piece_index) in consumed or not re.search(r"[\d,.]$", piece[2]) or not re.search(r"\d", piece[2]):
                continue
            chain, keys, at, best = [piece], [(row_index, piece_index)], row_index, None
            while len(chain) < 3:
                current = (chain[-1][0] + chain[-1][1]) / 2
                size, following = rows[at]["size"], None
                # Cells beside this one can sit between two wrapped lines, so look at every row within one line pitch.
                for later in range(at + 1, len(rows)):
                    if rows[at]["center"] - rows[later]["center"] > 1.6 * size:
                        break
                    following = next(((later, i, p) for i, p in enumerate(rows[later]["pieces"])
                                      if _cut_from(chain[-1], p) and p[0] - size <= current <= p[1] + size and re.match(r"[\d,.%~]", p[2])), None)
                    if following:
                        break
                if not following:
                    break
                at = following[0]
                chain.append(following[2])
                keys.append(following[:2])
                joined = "".join(p[2] for p in chain)
                alone = all(_WHOLE_NUMBER.fullmatch(p[2]) for p in chain)
                # Breaking after a separator, as in 2028. / 06 or 2027.01 / ~ / 2029.12, keeps each number whole.
                broken = (any(a[2][-1].isdigit() and b[2][0].isdigit() for a, b in zip(chain, chain[1:]))
                          or any(p[2] in {".", ","} for p in chain))
                if (_DATE_VALUE.fullmatch(joined) and broken) or (_GROUPED_VALUE.fullmatch(joined) and not alone):
                    best = (" / ".join(p[2] for p in chain), list(keys))
            if best:
                found.append(best[0])
                consumed.update(best[1])
    return found


_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.@+\-]*\Z")


def _split_tokens(rows: list[dict]) -> list[str]:
    """Find an identifier, phone number, address or Latin name wrapped mid-token in a narrow cell, such as DEMO-B-00 / 1."""
    found = []
    for row_index, row in enumerate(rows):
        size = row["size"]
        for piece in row["pieces"]:
            head = piece[2].split()[-1] if piece[2].split() else ""
            if len(head) < 3 or not _TOKEN.match(head):
                continue
            for later in range(row_index + 1, len(rows)):
                if row["center"] - rows[later]["center"] > 1.6 * size:
                    break
                tail = next((p for p in rows[later]["pieces"] if _cut_from(piece, p) and (abs(p[0] - piece[0]) <= 1.5 * size or abs((p[0] + p[1]) - (piece[0] + piece[1])) <= 3 * size)
                             and len(p[2]) <= 8 and _TOKEN.match(p[2])), None)
                if tail is None:
                    continue
                # Plain numbers and dates belong to _split_numbers; here the head must already look like an identifier.
                numeric = re.search(r"\d", head) and re.search(r"[A-Za-z-]", head) and re.fullmatch(r"\d{1,3}", tail[2]) and not head.endswith((".", "-"))
                # A lone letter or two left on the next line, or a domain cut before its dot, means the word itself was cut.
                cut_word = len(tail[2]) <= 2 and head[-1].isalpha() and tail[2][0].islower()
                address = "@" in head and "." not in head.split("@")[-1] and re.fullmatch(r"\.?[A-Za-z.]+", tail[2])
                if numeric or cut_word or address:
                    found.append(f"{head} / {tail[2]}")
                break
    return found


def _tiny_rows(rows: list[dict], limit: float = 6.0) -> list[str]:
    """Runs of real words set too small to read on paper; footnote marks and page numbers are too short to count."""
    return [piece[2][:60] for row in rows for piece in row["pieces"] if piece[3] < limit and len(re.sub(r"\s", "", piece[2])) >= 12]


def _heading_like(row: dict) -> bool:
    return not row["wide_gap"] and bool(_HEADING_LINE.match(row["text"])) and not _CLOSED_LINE.search(row["text"])


def _bottom(page, top: float, bottom: float) -> tuple[float, bool]:
    """Share of the body zone left empty under the lowest drawn mark, including tables and images, and whether a table is drawn up to the very end of the paper."""
    bitmap = page.render(scale=0.5, grayscale=True)
    try:
        image = bitmap.to_pil().convert("L")
    finally:
        bitmap.close()
    width, height = image.size
    zone = image.crop((0, int(height*top), width, int(height*(1-bottom))))
    box = zone.point(lambda value: 255 if value < 200 else 0).getbbox()
    # Its side lines are thin marks that run unbroken down to the last 4 points, where the line under a row may cross them; with a merged cell at the side it may be a single one.
    # Letters above a coloured band at the foot do not run on like that. A coloured page is one broad mark, a picture may have marks of any kind.
    end = image.crop((0, height - 12, width, height)).load()
    reached = any(min(end[x, 10], end[x, 11]) < 200 for x in range(width))
    dark = [reached and max(end[x, y] for y in range(10)) < 200 for x in range(width)]
    if any(dark):
        from pypdfium2 import raw

        left, low, _, _ = page.get_bbox()
        for picture in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
            start, foot, stop, _ = picture.get_bounds()
            span = slice(max(0, int((start - left) / 2)), max(0, math.ceil((stop - left) / 2)))
            if foot < low + 24 and sum(dark[span]) * 4 > len(dark[span]):  # Lines show on a light picture.
                dark[span] = [False] * len(dark[span])
    marks = "".join("#" if mark else " " for mark in dark).split()
    return 1.0 if box is None else round(1 - box[3] / zone.height, 3), any(len(mark) < 4 for mark in marks)


def read_pages(source: Path, top_margin: float = 0.04, bottom_margin: float = 0.08) -> list[dict]:
    """The printed number, the text rows and the blank share of every page."""
    pages = []
    with open_pdf(source) as document:
        for index in range(len(document)):
            with closing(document[index]) as page:
                rows, (width, height) = _text_rows(page), page.get_size()
                # As far from the edge on a sideways page as on an upright one. Rows of a split table can lie below the paper (from_top > 1); a lone number there is not the page number.
                footer = [r for r in rows if 1 - bottom_margin * max(1, width / height) < r["from_top"] <= 1 and _PAGE_NUMBER.match(r["text"])]
                body = [r for r in rows if top_margin <= r["from_top"] <= 1 - bottom_margin and not _PAGE_NUMBER.match(r["text"])]
                blank, to_the_end = _bottom(page, top_margin, bottom_margin)
                pages.append({"page": index + 1,
                              "printed_page": "".join(c for c in footer[-1]["text"] if c.isdigit()) if footer else None,
                              "bottom_blank_ratio": blank, "drawn_to_paper_end": to_the_end,
                              "body_rows": len(body), "first_line": body[0]["text"] if body else "", "rows": body})
    return pages


def sideways_pages(source: Path) -> tuple[int, int]:
    """How many pages of the PDF are wider than high, and how many there are."""
    with open_pdf(source) as document:
        sizes = [document.get_page_size(index) for index in range(len(document))]
    return sum(width > height for width, height in sizes), len(sizes)


def layout_candidates(pages: list[dict], sparse_threshold: float = 0.6) -> list[dict]:
    """Page-end headings, tables cut at the end of the paper, split numbers, tiny text and sparse pages among pages from read_pages."""
    candidates = []
    for position, item in enumerate(pages):
        body = item["rows"]
        for value in _split_numbers(body):
            candidates.append({"page": item["page"], "printed_page": item["printed_page"], "kind": "split_number", "value": value})
        for value in _split_tokens(body):
            candidates.append({"page": item["page"], "printed_page": item["printed_page"], "kind": "split_token", "value": value})
        for value in _tiny_rows(body):
            candidates.append({"page": item["page"], "printed_page": item["printed_page"], "kind": "tiny_text", "value": value})
        tail = body[-1] if body else None
        if item["drawn_to_paper_end"]:
            candidates.append({"page": item["page"], "printed_page": item["printed_page"], "kind": "table_cut_at_page_end", "last_line": tail["text"] if tail else ""})
        two_lines = (len(body) > 1 and _heading_like(body[-2]) and not tail["wide_gap"] and not _CLOSED_LINE.search(tail["text"])
                     and not _HEADING_LINE.match(tail["text"]) and not tail["text"].startswith(("*", "※", "-", "–", "—")))
        following = pages[position + 1]["first_line"] if position + 1 < len(pages) else ""
        if following and tail and (_heading_like(tail) or two_lines) and not _SENTENCE_REST.fullmatch(following):
            candidates.append({"page": item["page"], "printed_page": item["printed_page"], "kind": "page_end_heading",
                               "last_line": tail["text"], "next_first_line": following})
        if item["bottom_blank_ratio"] >= sparse_threshold:
            # A page with nothing, or one stray line, below the running header is not a layout choice.
            kind = "blank_page" if len([row for row in body if row["from_top"] > 0.06]) <= 1 and item["bottom_blank_ratio"] >= 0.85 else "sparse_page"
            candidates.append({"page": item["page"], "printed_page": item["printed_page"], "kind": kind,
                               "bottom_blank_ratio": item["bottom_blank_ratio"], "body_rows": item["body_rows"]})
    return candidates


def audit_layout(source: Path, sparse_threshold: float = 0.6, top_margin: float = 0.04, bottom_margin: float = 0.08) -> dict:
    """List page-end heading, split-number and sparse-page candidates for a person to confirm; never edits."""
    source = Path(source).resolve()
    if source.suffix.lower() != ".pdf":
        raise ValueError("Layout audit requires a .pdf input.")
    if not 0 < sparse_threshold <= 1 or not 0 <= top_margin < 0.5 or not 0 <= bottom_margin < 0.5:
        raise ValueError("Thresholds must be shares of the page: 0<sparse<=1, 0<=margins<0.5.")
    digest = _hash(source)
    pages = read_pages(source, top_margin, bottom_margin)
    return {"sha256": digest, "page_count": len(pages), "sparse_threshold": sparse_threshold,
            "candidates": layout_candidates(pages, sparse_threshold), "pages": [{key: value for key, value in page.items() if key != "rows"} for page in pages], "visual_review": "pending",
            "scope": "Candidates from text rows and page marks only. Confirm each on the page image; a blank page end can be correct and a clean report is not a layout pass."}


def compose(plan_path: Path, output: Path) -> dict:
    """Compose every output page from a reviewed, hash-bound explicit mapping."""
    import pypdfium2 as pdfium

    plan_path, output = Path(plan_path).resolve(), Path(output).resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    report_path = output.with_suffix(output.suffix + ".json")
    if output.suffix.lower() != ".pdf" or output.exists() or report_path.exists():
        raise ValueError("Use a new .pdf output path and an unused .pdf.json report path.")
    if not output.parent.is_dir():
        raise ValueError("Output directory does not exist.")
    pages = plan.get("pages")
    if not isinstance(pages, list) or not pages or plan.get("expected_pages") != len(pages):
        raise ValueError("expected_pages must match the nonempty complete pages list.")
    records, documents, source_records = [], {}, {}
    with ExitStack() as stack:
        for name, source in plan["sources"].items():
            path = (plan_path.parent / source["path"]).resolve()
            digest = _hash(path)
            if digest != source["sha256"]:
                raise ValueError(f"Source SHA256 mismatch: {name}")
            document = stack.enter_context(pdfium.PdfDocument(path))
            if len(document) != source["pages"]:
                raise ValueError(f"Source page count mismatch: {name}")
            documents[name] = document
            source_records[name] = {"path": str(path), "sha256": digest, "pages": len(document)}
        result = stack.enter_context(pdfium.PdfDocument.new())
        for index, item in enumerate(pages):
            if item.get("logical_page") != index + 1 or not item.get("identity") or not item.get("reason"):
                raise ValueError("Each page needs consecutive logical_page, identity, and selection reason.")
            source = documents[item["source"]]
            physical_page = item["page"]
            if type(physical_page) is not int or not 1 <= physical_page <= len(source):
                raise ValueError("Source page numbers are one-based and must exist.")
            source_page = source[physical_page - 1]
            box = list(source_page.get_bbox())
            crop = _numbers(item["crop"], 4, "crop") if "crop" in item else box
            left, bottom, right, top = crop
            if left < box[0] or bottom < box[1] or right > box[2] or top > box[3] or left >= right or bottom >= top:
                raise ValueError("crop must be a nonempty rectangle inside the visible source page.")
            anchors = item.get("expected_text", [])
            if not isinstance(anchors, list) or any(not isinstance(a, str) or not a.strip() for a in anchors):
                raise ValueError("expected_text must be a list of nonempty visible text anchors.")
            if any("".join(a.split()) not in _visible_text(source_page, crop) for a in anchors):
                raise ValueError(f"Visible source identity text missing at logical page {index + 1}.")
            result.import_pages(source, [physical_page - 1])
            target = result[index]
            if "crop" in item or "output_size" in item:
                if source_page.get_rotation() != 0 or pdfium.raw.FPDFPage_GetAnnotCount(source_page) != 0:
                    raise ValueError("Cropping/scaling supports unrotated static print pages without annotations.")
                width, height = _numbers(item.get("output_size", [right-left, top-bottom]), 2, "output_size")
                if width <= 0 or height <= 0:
                    raise ValueError("output_size values must be positive.")
                scale = min(width / (right-left), height / (top-bottom))
                dx, dy = (width-(right-left)*scale)/2, (height-(top-bottom)*scale)/2
                matrix = pdfium.raw.FS_MATRIX(scale, 0, 0, scale, dx-left*scale, dy-bottom*scale)
                clip = pdfium.raw.FS_RECTF(left=dx, bottom=dy, right=width-dx, top=height-dy)
                if not pdfium.raw.FPDFPage_TransFormWithClip(target, ctypes.byref(matrix), ctypes.byref(clip)):
                    raise RuntimeError("PDFium page transform failed.")
                target.set_mediabox(0, 0, width, height)
                target.set_cropbox(0, 0, width, height)
            records.append({**item, "output_size": list(target.get_size()), "source_crop": crop})
            target.close()
            source_page.close()
        with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
            staged = Path(temporary) / "composed.pdf"
            result.save(staged)
            with pdfium.PdfDocument(staged) as reopened:
                if len(reopened) != len(records):
                    raise RuntimeError("Reopened output page count differs.")
                for index, record in enumerate(records):
                    with closing(reopened[index]) as page:
                        if any(abs(a-b) > 0.01 for a, b in zip(page.get_size(), record["output_size"])):
                            raise RuntimeError("Reopened output page size differs.")
                        text = _visible_text(page, page.get_bbox())
                        if any("".join(a.split()) not in text for a in record.get("expected_text", [])):
                            raise RuntimeError("Reopened output identity text missing.")
            if any(_hash(Path(s["path"])) != s["sha256"] for s in source_records.values()):
                raise ValueError("A source changed during composition.")
            report = {"plan_sha256": _hash(plan_path), "sources": source_records, "pages": records,
                      "output_sha256": _hash(staged), "visual_review": "pending",
                      "scope": "Vector page selection/cropping only. Text anchors and page sizes checked; inspect every output page."}
            staged_report = Path(temporary) / "report.json"
            staged_report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            _publish(staged, output)
            _publish(staged_report, report_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare-print-copy")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("output", type=Path)
    prepare.add_argument("--method", type=int, choices=(0, 4), required=True)
    prepare.add_argument("--expected-sha256", required=True)
    inspect = commands.add_parser("inspect-pages")
    inspect.add_argument("source", type=Path)
    audit = commands.add_parser("audit-layout")
    audit.add_argument("source", type=Path)
    audit.add_argument("--sparse-threshold", type=float, default=0.6)
    audit.add_argument("--top-margin", type=float, default=0.04)
    audit.add_argument("--bottom-margin", type=float, default=0.08)
    combine = commands.add_parser("compose")
    combine.add_argument("plan", type=Path)
    combine.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare-print-copy":
            report = prepare_print_copy(args.source, args.output, args.method, args.expected_sha256)
        elif args.command == "inspect-pages":
            report = inspect_pages(args.source)
        elif args.command == "audit-layout":
            report = audit_layout(args.source, args.sparse_threshold, args.top_margin, args.bottom_margin)
        else:
            report = compose(args.plan, args.output)
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print_json(report)


if __name__ == "__main__":
    main()
