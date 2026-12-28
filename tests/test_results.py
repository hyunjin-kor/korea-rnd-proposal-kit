"""Results stay whole in chat clients: bounded size, a place to read on, style facts in editing units."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from korea_rnd_mcp import documents, results, structure
from korea_rnd_mcp.server import INSTRUCTIONS, create_server
from korea_rnd_mcp.workspace import catalog, guide

# Codex keeps 10,000 tokens of a tool result and counts four bytes as one; some versions encode the text as JSON once more.
CLIENT_BYTES = 40_000

HEADER = '''<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"><hh:refList>
<hh:fontfaces><hh:fontface lang="HANGUL"><hh:font id="0" face="굴림"/><hh:font id="1" face="돋움"/></hh:fontface><hh:fontface lang="LATIN"><hh:font id="0" face="Arial"/><hh:font id="1" face="돋움"/></hh:fontface></hh:fontfaces>
<hh:charProperties>
<hh:charPr id="4" height="1000" textColor="#000000"><hh:fontRef hangul="1" latin="1"/><hh:ratio hangul="100"/><hh:spacing hangul="0"/></hh:charPr>
<hh:charPr id="5" height="1150" textColor="#FF0000"><hh:fontRef hangul="0" latin="0"/><hh:ratio hangul="95"/><hh:spacing hangul="-5"/><hh:bold/><hh:underline type="BOTTOM"/></hh:charPr>
<hh:charPr id="6" height="800" textColor="#000000"><hh:fontRef hangul="0" latin="0"/></hh:charPr></hh:charProperties>
<hh:paraProperties>
<hh:paraPr id="2"><hh:align horizontal="JUSTIFY"/><hh:breakSetting breakNonLatinWord="KEEP_WORD" keepWithNext="1"/><hp:switch>
<hp:case><hh:margin><hc:intent value="-1417" unit="HWPUNIT"/><hc:left value="1417" unit="HWPUNIT"/></hh:margin><hh:lineSpacing type="PERCENT" value="160"/></hp:case>
<hp:default><hh:margin><hc:intent value="-2835" unit="HWPUNIT"/><hc:left value="2835" unit="HWPUNIT"/></hh:margin><hh:lineSpacing type="PERCENT" value="160"/></hp:default></hp:switch></hh:paraPr>
<hh:paraPr id="3"><hh:align horizontal="CENTER"/></hh:paraPr></hh:paraProperties>
<hh:styles><hh:style id="0" name="바탕글"/></hh:styles></hh:refList></hh:head>'''


def paragraph(text, char="4", para="2", more="", attributes=""):
    return f'<hp:p paraPrIDRef="{para}" styleIDRef="0" {attributes}><hp:run charPrIDRef="{char}"><hp:t>{text}</hp:t></hp:run>{more}</hp:p>'


def cell(row, col, content, span=1):
    return (f'<hp:tc borderFillIDRef="9" header="0"><hp:subList vertAlign="CENTER">{content}</hp:subList><hp:cellAddr rowAddr="{row}" colAddr="{col}"/>'
            f'<hp:cellSpan rowSpan="1" colSpan="{span}"/><hp:cellSz width="8504" height="2835"/><hp:cellMargin left="283" right="283" top="0" bottom="0"/></hp:tc>')


class ResultTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def save(self, *sections, name="form.hwpx"):
        with zipfile.ZipFile(self.root / name, "w") as archive:
            archive.writestr("Contents/header.xml", HEADER.encode("utf-8"))
            for number, body in enumerate(sections):
                archive.writestr(f"Contents/section{number}.xml", f'<hs:sec xmlns:hs="urn:s" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">{body}</hs:sec>'.encode("utf-8"))
        return self.root / name

    def page(self, path, section=0, start=0, limit=1000, include_styles=False, table_index=-1, find=""):
        answer = results.document_page(documents.inspect_document(path), section, start, limit, include_styles, table_index, find)
        text = results.dumps(answer)
        self.assertLessEqual(len(text.encode("utf-8")), results.RESULT_BYTES)
        self.assertLessEqual(len(json.dumps(text, ensure_ascii=False).encode("utf-8")), CLIENT_BYTES)
        return answer

    def form(self):
        """Paragraphs 0-6: a title, a table paragraph, three cell paragraphs, a mixed paragraph and one after a page break."""
        table = ('<hp:tbl id="1" rowCnt="1" colCnt="3"><hp:sz width="25512" height="2835"/><hp:tr>'
                 + cell(0, 0, paragraph("항목", para="3"), span=2) + cell(0, 2, paragraph("값", para="3") + paragraph("단위: mm", char="6", para="3")) + '</hp:tr></hp:tbl>')
        return self.save(paragraph("2-2. 연구개발 내용", char="5") + f'<hp:p paraPrIDRef="2" styleIDRef="0"><hp:run charPrIDRef="4">{table}</hp:run></hp:p>'
                         + paragraph("가공 ", more='<hp:run charPrIDRef="5"><hp:t>조건</hp:t></hp:run>') + paragraph("다음 쪽", attributes='pageBreak="1"'),
                         paragraph("연구 개발 일정"))

    def test_rows_name_the_cell_and_what_an_edit_would_meet(self):
        answer = self.page(self.form())
        self.assertEqual(answer["paragraphs"], [[0, "2-2. 연구개발 내용"], [1, "", None, ["tbl"]], [2, "항목", "t0 r0 c0"], [3, "값", "t0 r0 c2"], [4, "단위: mm", "t0 r0 c2 p1"],
                                                [5, "가공 조건", None, ["mixed_styles"]], [6, "다음 쪽", None, ["page_break"]]])
        self.assertEqual((answer["section_count"], answer["paragraph_count"], answer["table_count"], answer["next_start"]), (2, 7, 1, None))
        self.assertEqual(answer["section_info"]["tables"], [[0, 1, 3, 2, "항목"]])
        self.assertNotIn("section_info", self.page(self.form(), start=2))

    def test_equations_and_tracked_changes_are_named_on_their_paragraph(self):
        equation = '<hp:run charPrIDRef="4"><hp:equation id="3"><hp:script>{TP} over {TP+FN}</hp:script></hp:equation></hp:run>'
        path = self.save(paragraph("재현율", more=equation) + paragraph('<hp:deleteBegin Id="1"/>옛말<hp:deleteEnd Id="1"/>새말'))
        answer = self.page(path)
        self.assertEqual(answer["paragraphs"], [[0, "재현율", None, ["equation 0: {TP} over {TP+FN}"]], [1, "옛말새말", None, ["tracked_changes"]]])
        self.assertTrue(answer["tracked_changes"].startswith("1 paragraphs"))

    def test_long_runs_of_empty_cells_become_one_row(self):
        def grid(columns, filled=()):
            return ('<hp:p><hp:run><hp:tbl id="1" rowCnt="1" colCnt="%d"><hp:tr>' % columns + "".join(cell(0, col, paragraph("값" if col in filled else "")) for col in range(columns))
                    + '</hp:tr></hp:tbl></hp:run></hp:p>')
        path = self.save(grid(8, {0}) + grid(4) + paragraph("끝"))
        rows = self.page(path)["paragraphs"]
        self.assertEqual(rows, [[0, "", None, ["tbl"]], [1, "값", "t0 r0 c0"], [2, "", "t0 r0 c1", ["empty to 8"]], [9, "", None, ["tbl"]],
                                *[[10 + col, "", f"t1 r0 c{col}"] for col in range(4)], [14, "끝"]])
        self.assertEqual(self.page(path, limit=3)["next_start"], 9)
        self.assertEqual(self.page(path, start=5)["paragraphs"][0], [5, "", "t0 r0 c4"])
        self.assertEqual(len(self.page(path, table_index=0)["cells"]), 8)

    def test_reading_on_returns_every_paragraph_once_in_bounded_answers(self):
        path = self.save("".join(paragraph(f"{number}번째 문단. 가공 조건과 측정 방법을 적은 문장이 이어진다.") for number in range(1500)))
        for styles in (False, True):
            seen, start, calls = [], 0, 0
            while start is not None:
                answer = self.page(path, start=start, include_styles=styles)
                seen += [row["para_index"] if styles else row[0] for row in answer["paragraphs"]]
                start, calls = answer["next_start"], calls + 1
            self.assertEqual(seen, list(range(1500)))
            self.assertGreater(calls, 2)
        self.assertEqual(self.page(path, start=10, limit=3)["next_start"], 13)
        self.assertEqual(self.page(path, start=1500)["paragraphs"], [])

    def test_find_ignores_spacing_and_reports_other_sections(self):
        answer = self.page(self.form(), find="연구 개발")
        self.assertEqual((answer["paragraphs"], answer["found_in_sections"], answer["next_start"]), ([[0, "2-2. 연구개발 내용"]], {"0": 1, "1": 1}, None))
        self.assertEqual(self.page(self.form(), find="mm", start=5)["paragraphs"], [])
        many = self.save("".join(paragraph("대상 문단" if number % 2 else "다른 문단") for number in range(20)), name="many.hwpx")
        first = self.page(many, find="대상", limit=4)
        self.assertEqual(([row[0] for row in first["paragraphs"]], first["next_start"]), ([1, 3, 5, 7], 9))
        self.assertEqual(self.page(many, find="대상", limit=4, start=9)["paragraphs"][0][0], 9)
        with self.assertRaisesRegex(ValueError, "not both"):
            self.page(self.form(), find="값", table_index=0)

    def test_find_takes_several_phrases_and_searches_every_section(self):
        answer = self.page(self.form(), section=-1, find="연구 개발| mm |없는 말")
        self.assertEqual((answer["found_in_sections"], answer["found_by_phrase"], answer["next_start"]), ({"0": 2, "1": 1}, {"연구 개발": 2, "mm": 1, "없는 말": 0}, None))
        self.assertEqual([(part["section"], [row[1] for row in part["paragraphs"]]) for part in answer["sections"]], [(0, ["2-2. 연구개발 내용", "단위: mm"]), (1, ["연구 개발 일정"])])
        self.assertEqual(self.page(self.form(), section=1, find="연구개발|mm")["paragraphs"], [[0, "연구 개발 일정"]])
        for empty in (" ", "|", " | "):
            with self.subTest(find=empty), self.assertRaisesRegex(ValueError, "no words"):
                self.page(self.form(), section=-1, find=empty)

    def test_a_search_of_the_whole_document_reads_on_across_sections(self):
        lines = lambda count, words="진하율 참여연구원 " * 6: "".join(paragraph(f"{words}{number}") + paragraph("다른 문단") for number in range(count))
        path = self.save(lines(90), paragraph("없음"), lines(200), lines(3), name="long.hwpx")
        for include_styles, limit in ((False, 1000), (True, 1000), (False, 7), (False, 90)):
            with self.subTest(include_styles=include_styles, limit=limit):
                seen, start, calls = [], 0, 0
                while start is not None:
                    answer = self.page(path, section=-1, start=start, limit=limit, include_styles=include_styles, find="진하율|하서율")
                    seen += [(part["section"], row["para_index"] if include_styles else row[0]) for part in answer["sections"] for row in part["paragraphs"]]
                    self.assertGreater(len(answer["sections"]), 0)
                    start, calls = answer["next_start"], calls + 1
                self.assertEqual(seen, [(section, number * 2) for section, count in ((0, 90), (2, 200), (3, 3)) for number in range(count)])
                self.assertGreater(calls, 1)
        self.assertEqual(self.page(path, section=-1, start=293, find="진하율")["sections"], [])

    def test_styles_use_the_names_and_units_of_the_editing_tools(self):
        answer = self.page(self.form(), include_styles=True)
        self.assertEqual(answer["paragraphs"][5], {"para_index": 5, "text": "가공 조건", "notes": ["mixed_styles"], "style_name": "바탕글", "para_style": "2",
                                                   "runs": [{"char_style": "4", "text": "가공 "}, {"char_style": "5", "text": "조건"}]})
        self.assertEqual(answer["char_styles"]["4"], {"font": "돋움", "font_size_pt": 10.0})
        self.assertEqual(answer["char_styles"]["5"], {"font": "굴림", "latin_font": "Arial", "font_size_pt": 11.5, "bold": True, "text_color": "#FF0000", "width_percent": "95", "letter_spacing_percent": "-5", "underline": "BOTTOM"})
        # Hancom lays the page out with the case branch; the default branch holds twice the value.
        self.assertEqual(answer["para_styles"]["2"], {"align": "JUSTIFY", "first_line_indent_mm": -5.0, "left_margin_mm": 5.0, "line_spacing": "160%", "keep_with_next": True, "break_inside_words": True})
        self.assertEqual(self.page(self.form(), start=6, include_styles=True)["char_styles"].keys(), {"4"})
        title, = [entry for entry in answer["section_info"]["plain_paragraph_styles"] if entry["first_para_index"] == 0]
        self.assertEqual((title["example"], title["char"]["font_size_pt"], title["para"]["left_margin_mm"]), ("2-2. 연구개발 내용", 11.5, 5.0))

    def test_table_cells_carry_spans_and_sizes_in_millimetres(self):
        answer = self.page(self.form(), table_index=0)
        self.assertEqual(answer["cells"], [{"row": 0, "col": 0, "colSpan": 2, "paragraphs": [[2, "항목"]]}, {"row": 0, "col": 2, "paragraphs": [[3, "값"], [4, "단위: mm"]]}])
        self.assertEqual(answer["selected_table"]["geometry"]["sz"]["width"], "25512")
        styled = self.page(self.form(), table_index=0, include_styles=True)["cells"][0]
        self.assertEqual({key: styled[key] for key in ("width_mm", "height_mm", "vert_align", "border_fill")}, {"width_mm": 30.0, "height_mm": 10.0, "vert_align": "CENTER", "border_fill": "9"})
        # Hancom uses the margins stored in a cell only when hasMargin says so.
        self.assertNotIn("margin_mm", styled)
        own = results._cell({"row": 0, "col": 0, "span": {}, "para_indices": [], "attributes": {"hasMargin": "1"}, "geometry": {"cellMargin": {"left": "283", "right": "283"}}}, [], results._Styles({}))
        self.assertEqual(own["margin_mm"], {"left": 1.0, "right": 1.0})
        with self.assertRaisesRegex(ValueError, "table_index"):
            self.page(self.form(), table_index=1)

    def test_a_check_box_tells_whether_it_is_ticked(self):
        """A call marks its type of project this way; without the box every type reads the same."""
        box = lambda name, state, kind="checkBtn": f'<hp:run charPrIDRef="4"><hp:{kind} caption="{name}" value="{state}"/></hp:run>'
        joined = '<hp:run charPrIDRef="4"><hp:compose composeText="가1"/></hp:run>'
        path = self.save(f'<hp:p paraPrIDRef="2">{box("혁신제품형", "CHECKED")}{box("원천기술형", "UNCHECKED")}</hp:p>' + paragraph("구분 ", more=box("일반", "CHECKED", "radioBtn")) + paragraph("합친 글자 ", more=joined),
                         f'<hp:p paraPrIDRef="2">{box("보안과제", "UNCHECKED")}</hp:p>')
        notes = [row[3] for row in self.page(path)["paragraphs"]]
        self.assertEqual([[note for note in row if note not in {"checkBtn", "radioBtn", "compose"}] for row in notes], [["[v] 혁신제품형", "[ ] 원천기술형"], ["[v] 일반"], ["compose 가1"]])
        ticked = self.page(path, find="[v]")
        self.assertEqual(([row[0] for row in ticked["paragraphs"]], ticked["found_in_sections"]), ([0, 1], {"0": 2}))
        self.assertEqual(self.page(path, section=1, find="[ ] 보안과제")["paragraphs"][0][0], 0)

    def test_a_long_picture_list_comes_with_the_paragraphs_that_hold_them(self):
        picture = lambda number: f'<hp:run charPrIDRef="4"><hp:pic id="{number}"><hp:sz width="20000" height="10000"/><hc:img xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" binaryItemIDRef="image{number}"/></hp:pic></hp:run>'
        body = "".join(paragraph(f"&lt;그림 {number}&gt; ", more=picture(number)) + paragraph("설명 문장") for number in range(150))
        path = self.save(body, paragraph("다른 절"))
        with zipfile.ZipFile(path, "a") as archive:
            items = "".join(f'<opf:item id="image{number}" href="BinData/image{number}.png" media-type="image/png" isEmbeded="1"/>' for number in range(150))
            archive.writestr("Contents/content.hpf", f'<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest>{items}</opf:manifest></opf:package>')
            for number in range(150):
                archive.writestr(f"BinData/image{number}.png", b"picture %d" % number)
        for include_styles in (False, True):
            start, listed, pages = 0, [], 0
            while start is not None:
                answer = self.page(path, start=start, include_styles=include_styles)
                shown = {row["para_index"] if include_styles else row[0] for row in answer["paragraphs"]}
                self.assertLessEqual({asset["para_index"] for asset in answer.get("picture_assets", [])}, shown)
                listed += [(asset["para_index"], asset["member"]) for asset in answer.get("picture_assets", [])]
                start, pages = answer["next_start"], pages + 1
            self.assertGreater(pages, 1)
            self.assertEqual(listed, [(number * 2, f"BinData/image{number}.png") for number in range(150)])
        self.assertEqual((self.page(path)["picture_count"], "picture_count" in self.page(path, section=1)), (150, False))
        self.assertEqual(self.page(path, find="pic", limit=3)["picture_assets"][2]["member"], "BinData/image2.png")

    def test_a_caption_brings_the_picture_above_it(self):
        picture = lambda number: paragraph("", more=f'<hp:run charPrIDRef="4"><hp:pic id="{number}"><hp:sz width="20000" height="10000"/><hc:img xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" binaryItemIDRef="image{number}"/></hp:pic></hp:run>')
        path = self.save(picture(1) + paragraph("&lt;그림 1&gt; 추진체계") + paragraph("&lt;그림 1&gt;에 기관을 적었다.") + picture(2) + paragraph("&lt;그림 2&gt; 시험 구성"), paragraph("&lt;그림 3&gt; 그림 없음"))
        with zipfile.ZipFile(path, "a") as archive:
            items = "".join(f'<opf:item id="image{number}" href="BinData/image{number}.png" media-type="image/png" isEmbeded="1"/>' for number in (1, 2))
            archive.writestr("Contents/content.hpf", f'<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest>{items}</opf:manifest></opf:package>')
            for number in (1, 2):
                archive.writestr(f"BinData/image{number}.png", b"picture %d" % number)
        members = lambda part: [(asset["para_index"], asset["member"]) for asset in part.get("picture_assets", [])]
        for find, listed in (("<그림 2", [[(3, "BinData/image2.png")]]), ("<그림", [[(0, "BinData/image1.png"), (3, "BinData/image2.png")], []]), ("pic|<그림 1> 추진", [[(0, "BinData/image1.png"), (3, "BinData/image2.png")]]), ("기관", [[]])):
            with self.subTest(find=find):
                self.assertEqual([members(part) for part in self.page(path, section=-1, find=find)["sections"]], listed)
        self.assertEqual(members(self.page(path, section=0, find="<그림 2")), [(3, "BinData/image2.png")])

    def test_one_huge_cell_is_shortened_and_says_where_to_read_on(self):
        lines = "".join(paragraph("시험 조건을 적은 긴 문장이다. " * 6) for _ in range(400))
        table = f'<hp:tbl id="1" rowCnt="1" colCnt="2"><hp:sz width="25512" height="2835"/><hp:tr>{cell(0, 0, lines)}{cell(0, 1, paragraph("값"))}</hp:tr></hp:tbl>'
        path = self.save(f'<hp:p paraPrIDRef="2" styleIDRef="0"><hp:run charPrIDRef="4">{table}</hp:run></hp:p>')
        for include_styles in (False, True):
            first = self.page(path, table_index=0, include_styles=include_styles)
            kept = len(first["cells"][0]["paragraphs"])
            self.assertIn(f"{400 - kept} more in this cell", first["cells"][0]["more_paragraphs"])
            self.assertIn(f"start={kept + 1}", first["cells"][0]["more_paragraphs"])
            self.assertEqual(self.page(path, start=kept + 1)["paragraphs"][0][0], kept + 1)
            self.assertEqual((first["next_start"], self.page(path, table_index=0, start=1, include_styles=include_styles)["cells"][0]["col"]), (1, 1))

    def test_the_lines_of_a_table_are_named_by_kind_and_place(self):
        def fill(number, **sides):
            lines = [{"tag": side + "Border", "attributes": dict(zip(("type", "width", "color"), (*sides.get(side, ("SOLID", "0.12 mm")), "#000000")))} for side in ("left", "right", "top", "bottom")]
            return {"tag": "borderFill", "attributes": {"id": str(number)}, "children": lines}
        fills = [fill(1), fill(2, bottom=("DASH", "0.4 mm")), fill(3, top=("DASH", "0.4 mm")), fill(4, left=("NONE", "0.1 mm"), right=("DOT", "0.2 mm", ))]
        fills[0]["children"].append({"tag": "fillBrush", "attributes": {}, "children": [{"tag": "winBrush", "attributes": {"faceColor": "#D6D6D6"}}]})
        styles = results._Styles({"border_fills": fills})
        self.assertEqual(results.border_style(fills[0]), {"all sides": "SOLID 0.12 mm", "fill_color": "#D6D6D6"})
        self.assertEqual(results.border_style(fills[3]), {"left": "NONE", "right": "DOT 0.2 mm", "top bottom": "SOLID 0.12 mm"})
        grid = [["1", "2", "2", "2", "1", "2"], ["1", "3", "3", "3", "1", "1"], ["4", "1", "1", "1", "1", "1"]]
        cells = [{"row": r, "col": c, "span": {"rowSpan": "1", "colSpan": "1"}, "attributes": {"borderFillIDRef": number}} for r, row in enumerate(grid) for c, number in enumerate(row)]
        # Both cells of a shared edge carry the line; it is one place. A gap in the columns starts another bar.
        self.assertEqual(results._lines_not_solid({"cells": cells}, styles), [{"under_row": 0, "cols": [1, 3], "line": "DASH 0.4 mm"}, {"under_row": 0, "cols": [5, 5], "line": "DASH 0.4 mm"},
                                                                             {"right_of_col": 0, "rows": [2, 2], "line": "DOT 0.2 mm"}])
        apart = [{**cells[0], "row": 2 * k, "attributes": {"borderFillIDRef": "2"}} for k in range(230)]
        self.assertEqual(results._lines_not_solid({"cells": apart}, styles)[-1], {"more": 30})

    def test_long_reports_keep_the_first_lists_and_count_the_rest(self):
        report = {"passed": False, "blocking": [{"rule": "a", "message": "가" * 100}] * 30, "checks": [{"rule": "b", "message": "나" * 100}] * 200, "tasks": [{"id": 1}]}
        short = results.shorten(report, ("blocking", "checks", "tasks"), "Read the file.")
        self.assertLessEqual(results.size(short), results.RESULT_BYTES)
        self.assertEqual(len(short["blocking"]), 30)
        self.assertEqual(len(short["checks"]) + short["not_shown"]["checks"], 200)
        self.assertEqual((short["not_shown"]["how_to_see"], len(report["checks"])), ("Read the file.", 200))
        self.assertIs(results.shorten({"checks": []}, ("checks",), "").get("not_shown"), None)
        # A client that shows only the beginning of a long result must still show the counts and the note.
        self.assertEqual(list(results.shorten({**report, "pages": 120}, ("blocking", "checks", "tasks"), "Read the file.")),
                         ["passed", "pages", "not_shown", "blocking", "checks", "tasks"])

    def test_an_oversized_item_still_moves_reading_on(self):
        self.assertEqual(results.page(["x" * 50, "y"], 0, 10, 20), (["x" * 50], 1))
        self.assertEqual(results.page(["x"], 5, 10, 20), ([], None))


class ServerResultTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.server = create_server(self.root)

    def call(self, name, **arguments):
        answer = asyncio.run(self.server.call_tool(name, arguments))
        blocks = getattr(answer, "content", answer)
        self.assertEqual(len(blocks), 1)
        text = blocks[0].text
        self.assertNotIn("\n", text)
        self.assertLessEqual(len(json.dumps(text, ensure_ascii=False).encode("utf-8")), CLIENT_BYTES)
        return json.loads(text)

    def test_every_guide_and_tool_description_fits_a_client(self):
        for document in catalog():
            with self.subTest(document):
                parts, line = [], 1
                while line:
                    answer = self.call("proposal_guide", document=document, start_line=line)
                    parts.append(answer["content"])
                    line = answer["next_line"]
                self.assertEqual("\n".join(parts), guide(document))
        self.call("proposal_guide")
        for tool in asyncio.run(self.server.list_tools()):
            # Claude Code before 2.1.296 cut descriptions at 2,048 characters.
            self.assertLessEqual(len(tool.description), 2048, tool.name)
            self.assertIsNone(tool.output_schema, tool.name)  # structured output would send every result twice
        self.assertLessEqual(len(INSTRUCTIONS), 2048)

    def test_schemas_name_the_keys_the_tools_accept(self):
        schemas = {tool.name: tool.input_schema["properties"] for tool in asyncio.run(self.server.list_tools())}

        def objects(schema):
            if isinstance(schema, dict):
                yield from [schema] if schema.get("type") == "object" else []
                for value in schema.values():
                    yield from objects(value)
            elif isinstance(schema, list):
                for value in schema:
                    yield from objects(value)
        for name, properties in schemas.items():
            with self.subTest(name):
                self.assertTrue(all(found["properties"] for found in objects(properties)))
                self.assertLess(len(json.dumps(properties, ensure_ascii=False)), 4000)  # Codex shortens schemas over 5,000 bytes.
        self.assertEqual(schemas["proposal_replace_paragraphs"]["paragraphs"]["items"]["properties"]["style"]["properties"].keys(), documents._STYLE_KEYS)
        target = schemas["proposal_format_paragraphs"]["targets"]["items"]["properties"]
        self.assertEqual((target["char"]["properties"].keys(), target["para"]["properties"].keys()), (structure._CHAR_KEYS, structure._PARA_KEYS))

    def test_long_text_files_continue_at_next_line(self):
        lines = [f"{number},가상 시험편,측정값 {number / 7:.3f}" for number in range(1200)]
        (self.root / "data.csv").write_text("\n".join(lines), encoding="utf-8")
        seen, line = [], 1
        while line is not None:
            answer = self.call("proposal_read_file", path="data.csv", start_line=line)
            seen, line = seen + answer["lines"], answer["next_line"]
        self.assertEqual(seen, lines)

    def test_reading_on_in_an_hwp_file_converts_it_once(self):
        (self.root / "form.hwp").write_bytes(b"hwp")
        paragraphs = [{"para_index": number, "text": "문단", "cell": None, "attributes": {}, "runs": [], "controls": []} for number in range(5)]
        inspected = {"source": "form.hwp", "source_sha256": "0", "format": "hwp", "backend": "hancom_to_hwpx", "header": {},
                     "sections": [{"paragraphs": paragraphs, "tables": [], "section_properties": [], "plain_paragraph_styles": []}]}
        with patch("korea_rnd_mcp.server.call_native", return_value=inspected) as native:
            first = self.call("proposal_inspect_document", path="form.hwp", limit=2)
            self.assertEqual(self.call("proposal_inspect_document", path="form.hwp", start=first["next_start"])["paragraphs"], [[2, "문단"], [3, "문단"], [4, "문단"]])
            self.assertEqual(native.call_count, 1)
            (self.root / "form.hwp").write_bytes(b"changed")
            self.call("proposal_inspect_document", path="form.hwp")
            self.assertEqual(native.call_count, 2)


if __name__ == "__main__":
    unittest.main()
