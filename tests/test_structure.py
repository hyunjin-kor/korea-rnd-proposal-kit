"""Row, block, property and header edits on copies of a HWPX, including vertical merges."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from korea_rnd_mcp import documents, results, structure

NAMESPACES = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
HEAD_NS = 'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
HEADER = f'''<hh:head {HEAD_NS}><hh:refList>
<hh:borderFills itemCnt="1"><hh:borderFill id="5"><hh:leftBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:topBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:bottomBorder type="SOLID" width="0.12 mm" color="#000000"/></hh:borderFill></hh:borderFills>
<hh:charProperties itemCnt="2"><hh:charPr id="1" height="1200" textColor="#000000"><hh:fontRef hangul="0"/><hh:bold/></hh:charPr><hh:charPr id="2" height="800" textColor="#FF0000"><hh:fontRef hangul="0"/><hh:italic/></hh:charPr></hh:charProperties>
<hh:paraProperties itemCnt="1"><hh:paraPr id="3"><hh:align horizontal="JUSTIFY" vertical="BASELINE"/><hh:breakSetting keepWithNext="0" keepLines="0"/><hp:switch><hp:default><hh:margin><hc:intent value="0" unit="HWPUNIT"/><hc:left value="0" unit="HWPUNIT"/></hh:margin></hp:default></hp:switch></hh:paraPr></hh:paraProperties>
</hh:refList></hh:head>'''


def p(text, char="1", extra=""):
    return f'<hp:p id="1" paraPrIDRef="3"{extra}><hp:run charPrIDRef="{char}"><hp:t>{text}</hp:t></hp:run></hp:p>'


def cell(r, c, text="", row_span=1, height=100):
    return (f'<hp:tc borderFillIDRef="5"><hp:subList>{p(text)}</hp:subList><hp:cellAddr rowAddr="{r}" colAddr="{c}"/>'
            f'<hp:cellSpan rowSpan="{row_span}" colSpan="1"/><hp:cellSz width="100" height="{height * row_span}"/></hp:tc>')


def table(rows, count, columns=3, zones=""):
    body = "".join("<hp:tr>" + "".join(row) + "</hp:tr>" for row in rows)
    return f'<hp:tbl id="7" rowCnt="{count}" colCnt="{columns}"><hp:sz width="300" height="{count * 100}"/>{zones}{body}</hp:tbl>'


# Column 0 is one merged cell over rows 1..3, as an organization column in an administrative table.
GRID = [
    [cell(0, 0, "기관"), cell(0, 1, "품목"), cell(0, 2, "금액")],
    [cell(1, 0, "주관", row_span=3), cell(1, 1, "가"), cell(1, 2, "1")],
    [cell(2, 1, "나"), cell(2, 2, "2")],
    [cell(3, 1, "다"), cell(3, 2, "3")],
    [cell(4, 0, "합계"), cell(4, 1, ""), cell(4, 2, "6")],
]


def hosted(content):
    return f'<hp:p id="2" paraPrIDRef="3"><hp:run charPrIDRef="1">{content}<hp:t/></hp:run></hp:p>'


SECTION = '<hp:secPr id=""><hp:pagePr width="59528" height="84188"><hp:margin left="5669" right="5669" gutter="0"/></hp:pagePr></hp:secPr>'


class Fixture(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.output = self.root / "out.hwpx"

    def source(self, *parts, first_run=""):
        path = self.root / "in.hwpx"
        lead = f'<hp:p id="1" paraPrIDRef="3"><hp:run charPrIDRef="1">{first_run}<hp:t>머리</hp:t></hp:run></hp:p>' if first_run else ""
        body = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NAMESPACES}>{lead}{"".join(parts)}</hs:sec>'
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("Contents/section0.xml", body.encode("utf-8"))
            archive.writestr("Contents/header.xml", HEADER.encode("utf-8"))
        return path, sha256(path.read_bytes()).hexdigest()

    def section(self):
        return ET.fromstring(zipfile.ZipFile(self.output).read("Contents/section0.xml"))

    def head(self):
        return ET.fromstring(zipfile.ZipFile(self.output).read("Contents/header.xml"))

    def grid(self, node=None):
        node = node if node is not None else next(self.section().iter(HP + "tbl"))
        rows = []
        for row in node.findall(HP + "tr"):
            rows.append([("".join(t.text or "" for t in c.iter(HP + "t")), int(c.find(HP + "cellAddr").get("rowAddr")), int(c.find(HP + "cellSpan").get("rowSpan"))) for c in row])
        return rows


class RestructureTests(Fixture):
    def test_clone_inside_a_vertical_merge_grows_the_merge(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        result = structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [3], "after": 3, "times": 2}], digest)
        self.assertEqual((result["rows_before"], result["rows_after"]), (5, 7))
        grid = self.grid()
        self.assertEqual(grid[1][0], ("주관", 1, 5))
        self.assertEqual([row[0][0] for row in grid[3:6]], ["다", "다", "다"])
        self.assertEqual(grid[6][0][:2], ("합계", 6))
        table_node = next(self.section().iter(HP + "tbl"))
        self.assertEqual(table_node.get("rowCnt"), "7")
        self.assertEqual(table_node.find(HP + "sz").get("height"), "700")
        merged = table_node.findall(HP + "tr")[1][0]
        self.assertEqual(merged.find(HP + "cellSz").get("height"), "500")
        documents._table_rows(table_node)

    def test_clone_block_holding_its_own_merge_copies_the_merge(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [1, 2, 3], "after": 3, "clear_text": True}], digest)
        grid = self.grid()
        self.assertEqual(len(grid), 8)
        self.assertEqual(grid[4][0], ("", 4, 3))
        self.assertEqual(grid[1][0], ("주관", 1, 3))
        documents._table_rows(next(self.section().iter(HP + "tbl")))

    def test_delete_first_row_of_a_merge_moves_the_merged_cell(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        structure.restructure_table(source, self.output, 0, 0, [{"op": "delete", "rows": [1]}], digest)
        grid = self.grid()
        self.assertEqual(len(grid), 4)
        self.assertEqual(grid[1][0], ("주관", 1, 2))
        self.assertEqual(grid[1][1][0], "나")
        documents._table_rows(next(self.section().iter(HP + "tbl")))

    def test_operations_apply_in_order_and_cell_zones_follow(self):
        zones = '<hp:cellzoneList><hp:cellzone startRowAddr="4" startColAddr="0" endRowAddr="4" endColAddr="2" borderFillIDRef="5"/><hp:cellzone startRowAddr="1" startColAddr="0" endRowAddr="1" endColAddr="1" borderFillIDRef="5"/></hp:cellzoneList>'
        source, digest = self.source(hosted(table(GRID, 5, zones=zones)))
        structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [2], "after": 2}, {"op": "delete", "rows": [1]}], digest)
        listed = next(self.section().iter(HP + "cellzoneList"))
        self.assertEqual(len(listed), 1)
        self.assertEqual((listed[0].get("startRowAddr"), listed[0].get("endRowAddr")), ("4", "4"))

    def test_a_copy_may_go_anywhere_outside_other_merges(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        cases = [([4], 0, ["기관", "합계", "주관", "합계"]), ([0], 4, ["기관", "주관", "합계", "기관"]), ([1, 2, 3], 4, ["기관", "주관", "합계", "주관"]),
                 ([1, 2, 3], 0, ["기관", "주관", "주관", "합계"]), ([3], 1, ["기관", "주관", "합계"]), ([0, 1, 2, 3], 4, ["기관", "주관", "합계", "기관", "주관"])]
        for number, (rows, after, labels) in enumerate(cases):
            with self.subTest(rows=rows, after=after):
                self.output = self.root / f"copy{number}.hwpx"
                structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": rows, "after": after}], digest)
                node = next(self.section().iter(HP + "tbl"))
                self.assertEqual([text for row in self.grid() for text, _, _ in row if text in {"기관", "주관", "합계"}], labels)
                self.assertEqual(node.find(HP + "sz").get("height"), str(100 * (5 + len(rows))))
                documents._table_rows(node)

    def test_copies_never_land_under_another_groups_label(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        with self.assertRaisesRegex(ValueError, "cut through the merged cell over rows 1-3"):
            structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [2], "after": 4}], digest)
        with self.assertRaisesRegex(ValueError, "Insert after row 3"):
            structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [4], "after": 1}], digest)
        # Rows 1-3 end where the second group ends, so the grid would close with row 1 copied under the second label.
        pair = [[cell(0, 0, "갑", row_span=2), cell(0, 1, "a")], [cell(1, 1, "b")], [cell(2, 0, "을", row_span=2), cell(2, 1, "c")], [cell(3, 1, "d")]]
        source, digest = self.source(hosted(table(pair, 4, columns=2)))
        with self.assertRaisesRegex(ValueError, "cut through the merged cell over rows 0-1"):
            structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [1, 2, 3], "after": 3}], digest)
        self.assertFalse(self.output.exists())

    def test_a_copy_of_the_last_zone_row_stays_in_the_zone(self):
        zones = '<hp:cellzoneList><hp:cellzone startRowAddr="0" startColAddr="0" endRowAddr="4" endColAddr="2" borderFillIDRef="5"/><hp:cellzone startRowAddr="4" startColAddr="0" endRowAddr="4" endColAddr="0" borderFillIDRef="5"/></hp:cellzoneList>'
        source, digest = self.source(hosted(table(GRID, 5, zones=zones)))
        structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [4], "after": 4}], digest)
        self.assertEqual([(zone.get("startRowAddr"), zone.get("endRowAddr")) for zone in self.section().iter(HP + "cellzone")], [("0", "5"), ("4", "5")])

    def test_a_merge_partly_outside_the_block_is_refused(self):
        grid = [
            [cell(0, 0, "머리"), cell(0, 1, "값")],
            [cell(1, 0, "위", row_span=2), cell(1, 1, "a")],
            [cell(2, 1, "b")],
            [cell(3, 0, "아래"), cell(3, 1, "c")],
        ]
        source, digest = self.source(hosted(table(grid, 4, columns=2)))
        with self.assertRaisesRegex(ValueError, "Operation 0"):
            structure.restructure_table(source, self.output, 0, 0, [{"op": "clone", "rows": [2, 3], "after": 3}], digest)
        self.assertFalse(self.output.exists())

    def test_wrong_digest_and_empty_operations_are_refused(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        with self.assertRaisesRegex(ValueError, "Source changed"):
            structure.restructure_table(source, self.output, 0, 0, [{"op": "delete", "rows": [1]}], "0" * 64)
        with self.assertRaisesRegex(ValueError, "at least one"):
            structure.restructure_table(source, self.output, 0, 0, [], digest)


class CloneTests(Fixture):
    def test_paragraph_block_is_copied_with_fresh_ids(self):
        source, digest = self.source(p("② 개발 내용"), hosted(table(GRID, 5)), p("끝"))
        paragraphs = list(ET.fromstring(zipfile.ZipFile(source).read("Contents/section0.xml")).iter(HP + "p"))
        last_block = paragraphs.index(next(x for x in paragraphs if "".join(t.text or "" for t in x.iter(HP + "t")) == "끝"))
        result = structure.clone_paragraphs(source, self.output, 0, 0, 1, last_block, "② 개발", 1, digest)
        self.assertEqual(result["paragraphs_inserted"], 2)
        root = self.section()
        tops = root.findall(HP + "p")
        self.assertEqual(len(tops), 5)
        tables = list(root.iter(HP + "tbl"))
        self.assertEqual(len(tables), 2)
        self.assertNotEqual(tables[0].get("id"), tables[1].get("id"))
        self.assertEqual(len({x.get("id") for x in tops[3:]}), 2)

    def test_block_with_section_properties_is_refused(self):
        source, digest = self.source(p("다음"), first_run=SECTION)
        with self.assertRaisesRegex(ValueError, "section properties"):
            structure.clone_paragraphs(source, self.output, 0, 0, 0, 1, "머리", 1, digest)

    def test_cell_paragraphs_are_not_block_targets(self):
        source, digest = self.source(hosted(table(GRID, 5)), p("끝"))
        with self.assertRaisesRegex(ValueError, "section-level"):
            structure.clone_paragraphs(source, self.output, 0, 1, 1, 0, "기관", 1, digest)

    def test_table_alone_copies_its_paragraph(self):
        source, digest = self.source(hosted(table(GRID, 5)), p("끝"))
        structure.clone_table(source, self.output, 0, 0, "기관", 2, digest)
        root = self.section()
        self.assertEqual(len(root.findall(HP + "p")), 4)
        self.assertEqual(len(list(root.iter(HP + "tbl"))), 3)

    def test_table_beside_text_is_copied_within_the_run(self):
        source, digest = self.source(f'<hp:p id="2" paraPrIDRef="3"><hp:run charPrIDRef="1"><hp:t>앞말</hp:t>{table(GRID, 5)}<hp:t>뒷말</hp:t></hp:run></hp:p>')
        structure.clone_table(source, self.output, 0, 0, "기관", 1, digest)
        root = self.section()
        self.assertEqual(len(root.findall(HP + "p")), 1)
        self.assertEqual(len(root.find(HP + "p").find(HP + "run").findall(HP + "tbl")), 2)

    def test_table_can_be_nested_into_another_cell(self):
        source, digest = self.source(hosted(table(GRID, 5)), hosted(table([[cell(0, 0, "내부"), cell(0, 1, "표")]], 1, columns=2)))
        structure.clone_table(source, self.output, 0, 1, "내부", 1, digest, {"table_index": 0, "row": 0, "col": 2})
        outer = next(self.section().iter(HP + "tbl"))
        self.assertEqual(len(list(outer.findall(HP + "tr")[0][2].iter(HP + "tbl"))), 1)

    def test_a_block_is_matched_by_its_text_unless_it_has_none(self):
        source, digest = self.source(p("별첨 1"), p("내용"), p(""))
        for text in ("", " ", "다른 글"):
            with self.assertRaisesRegex(ValueError, "first_text"):
                structure.clone_paragraphs(source, self.output, 0, 0, 1, 2, text, 1, digest)
        self.assertFalse(self.output.exists())
        structure.clone_paragraphs(source, self.output, 0, 2, 2, 2, "", 1, digest)
        self.assertEqual(len(self.section().findall(HP + "p")), 4)

    def test_first_text_guard(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        with self.assertRaisesRegex(ValueError, "first_text"):
            structure.clone_table(source, self.output, 0, 0, "다른 표", 1, digest)

    def test_copies_give_fields_pictures_and_equations_their_own_numbers(self):
        field = '<hp:ctrl><hp:fieldBegin id="40" type="FORMULA"/></hp:ctrl><hp:t>12</hp:t><hp:ctrl><hp:fieldEnd beginIDRef="40"/></hp:ctrl>'
        objects = '<hp:pic id="41" zOrder="1" instid="42"/><hp:equation id="43" zOrder="2"><hp:script>a</hp:script></hp:equation>'
        grid = '<hp:tbl id="7" rowCnt="1" colCnt="1"><hp:tr>' + cell(0, 0, "합계").replace("<hp:t>합계</hp:t>", "<hp:t>합계</hp:t>" + field) + "</hp:tr></hp:tbl>"
        source, digest = self.source(p("구획"), hosted(grid), hosted(objects), p("끝"))
        structure.clone_paragraphs(source, self.output, 0, 0, 3, 3, "구획", 2, digest)
        section = self.section()
        numbers = [node.get(key) for node in section.iter() for key in ("id", "instid") if node.get(key) and node.tag != HP + "p"]
        self.assertEqual((len(numbers), len(set(numbers))), (15, 15))
        self.assertEqual([node.get("beginIDRef") for node in section.iter(HP + "fieldEnd")], [node.get("id") for node in section.iter(HP + "fieldBegin")])


class FormatTests(Fixture):
    def test_blank_lines_saved_by_hancom_are_dropped_and_objects_stay(self):
        cache = '<hp:linesegarray><hp:lineseg textpos="0" vertpos="0"/></hp:linesegarray>'
        blank, saved = p(""), p("").replace("</hp:p>", cache + "</hp:p>")
        picture = '<hp:p id="9" paraPrIDRef="3"><hp:run charPrIDRef="1"><hp:pic id="8"/><hp:t/></hp:run>' + cache + "</hp:p>"
        value = p("25").replace("</hp:p>", cache + "</hp:p>")

        def filled(r, *lines):
            return cell(r, 0).replace(p(""), "".join(lines))
        host = hosted(table([[filled(0, saved, value, blank)], [filled(1, picture, saved)], [filled(2, saved, saved)]], 3, columns=1)).removesuffix("</hp:p>") + cache + "</hp:p>"
        source, digest = self.source(host)
        result = structure.format_cells(source, self.output, 0, 0, [{"all": True}], digest, drop_blank_lines=True)
        self.assertEqual(result["blank_lines_dropped"], 4)
        kept = [row[0].find(HP + "subList").findall(HP + "p") for row in next(self.section().iter(HP + "tbl")).findall(HP + "tr")]
        self.assertEqual([len(paragraphs) for paragraphs in kept], [1, 1, 1])
        self.assertEqual("".join(kept[0][0].itertext()), "25")
        self.assertIsNotNone(kept[1][0].find(HP + "run/" + HP + "pic"))
        # The lines moved, so Hancom lays the cells and the paragraph around the table out again.
        self.assertIsNone(self.section().find(".//" + HP + "linesegarray"))

    def test_form_coloured_input_becomes_black_without_touching_shared_style(self):
        source, digest = self.source(p("입력값", char="2"), p("예시", char="2"))
        result = structure.format_paragraphs(source, self.output, 0, [{"para_index": 0, "text_prefix": "입력", "char": {"text_color": "#000000", "italic": False}}], digest)
        self.assertEqual(result["runs_changed"], 1)
        root, head = self.section(), self.head()
        runs = [x.get("charPrIDRef") for x in root.iter(HP + "run")]
        self.assertEqual(runs[1], "2")
        chars = {x.get("id"): x for x in head.iter(HH + "charPr")}
        self.assertEqual(chars["2"].get("textColor"), "#FF0000")
        self.assertEqual(chars[runs[0]].get("textColor"), "#000000")
        self.assertIsNone(chars[runs[0]].find(HH + "italic"))
        self.assertEqual(next(x for x in head.iter(HH + "charProperties")).get("itemCnt"), "3")

    def test_only_colors_limits_the_change(self):
        mixed = '<hp:p id="1" paraPrIDRef="3"><hp:run charPrIDRef="1"><hp:t>고정</hp:t></hp:run><hp:run charPrIDRef="2"><hp:t>입력</hp:t></hp:run></hp:p>'
        source, digest = self.source(mixed)
        result = structure.format_paragraphs(source, self.output, 0, [{"para_index": 0, "text_prefix": "고정", "char": {"text_color": "#000000"}, "only_colors": ["#ff0000"]}], digest)
        self.assertEqual(result["runs_changed"], 1)
        self.assertEqual([x.get("charPrIDRef") for x in self.section().iter(HP + "run")][0], "1")

    def test_font_size_bold_and_italic(self):
        source, digest = self.source(p("표지"))
        structure.format_paragraphs(source, self.output, 0, [{"para_index": 0, "text_prefix": "표지", "char": {"font_size_pt": 9, "bold": False, "italic": True}}], digest)
        char = next(x for x in self.head().iter(HH + "charPr") if x.get("id") == next(self.section().iter(HP + "run")).get("charPrIDRef"))
        self.assertEqual(char.get("height"), "900")
        self.assertIsNone(char.find(HH + "bold"))
        self.assertIsNotNone(char.find(HH + "italic"))

    def test_words_in_a_cell_can_be_kept_whole(self):
        # Printed with Hancom 13.0.0.564: BREAK_WORD moves 사무소 to the next line as a whole, KEEP_WORD prints 특허 사 / 무소.
        for index, (wanted, stored) in enumerate(((False, "BREAK_WORD"), (True, "KEEP_WORD"))):
            source, digest = self.source(p("서리율"), p("본문"))
            output = self.output.with_name(f"words{index}.hwpx")
            structure.format_paragraphs(source, output, 0, [{"para_index": 0, "text_prefix": "서리율", "para": {"break_inside_words": wanted}}], digest)
            with zipfile.ZipFile(output) as archive:
                first = next(ET.fromstring(archive.read("Contents/section0.xml")).iter(HP + "p")).get("paraPrIDRef")
                props = {x.get("id"): x for x in ET.fromstring(archive.read("Contents/header.xml")).iter(HH + "paraPr")}
            self.assertEqual(props[first].find(HH + "breakSetting").get("breakNonLatinWord"), stored)
            self.assertIsNone(props["3"].find(HH + "breakSetting").get("breakNonLatinWord"))
        with self.assertRaisesRegex(ValueError, "break_inside_words must be true or false"):
            structure.format_paragraphs(source, self.output, 0, [{"para_index": 0, "text_prefix": "서리율", "para": {"break_inside_words": "no"}}], digest)

    def test_paragraph_properties_and_page_break(self):
        source, digest = self.source(p("제목", extra=' pageBreak="1"'), p("본문"))
        result = structure.format_paragraphs(source, self.output, 0, [{"para_index": 0, "text_prefix": "제목", "para": {"align": "LEFT", "keep_with_next": True}, "page_break": False}], digest)
        self.assertEqual(result["page_breaks_changed"], 1)
        paragraphs = list(self.section().iter(HP + "p"))
        self.assertEqual(paragraphs[0].get("pageBreak"), "0")
        props = {x.get("id"): x for x in self.head().iter(HH + "paraPr")}
        clone = props[paragraphs[0].get("paraPrIDRef")]
        self.assertEqual(clone.find(HH + "align").get("horizontal"), "LEFT")
        self.assertEqual(clone.find(HH + "breakSetting").get("keepWithNext"), "1")
        self.assertEqual(props["3"].find(HH + "align").get("horizontal"), "JUSTIFY")
        self.assertNotIn("breakNonLatinWord", clone.find(HH + "breakSetting").attrib)
        self.assertEqual(paragraphs[1].get("paraPrIDRef"), "3")

    def test_format_guards(self):
        source, digest = self.source(p("본문"))
        cases = [({"para_index": 0, "text_prefix": "다른", "char": {"bold": True}}, "text_prefix"),
                 ({"para_index": 9, "text_prefix": "본문", "char": {"bold": True}}, "para_index"),
                 ({"para_index": 0, "text_prefix": "본문"}, "char, para or page_break"),
                 ({"para_index": 0, "text_prefix": "본문", "char": {"text_color": "red"}}, "RRGGBB"),
                 ({"para_index": 0, "text_prefix": "본문", "para": {"align": "MIDDLE"}}, "align"),
                 *(({"para_index": 0, "text_prefix": "본문", "char": {"bold": True}, "only_colors": colors}, "only_colors") for colors in ("#FF0000", ["red"], None))]
        for target, message in cases:
            with self.assertRaisesRegex(ValueError, message):
                structure.format_paragraphs(source, self.output, 0, [target], digest)
        self.assertFalse(self.output.exists())

    def test_quoted_first_words_may_keep_or_lose_the_spaces_in_front(self):
        """The inspection shows a paragraph with its spaces, so a caller quotes them as often as not."""
        source, digest = self.source(p("   [국외] 특허"), hosted(table([[cell(0, 0, " ㅇ 항목")]], 1, 1)))
        for quoted in ("   [국외]", "[국외]", " [국외] 특허"):
            with self.subTest(quoted):
                self.output.unlink(missing_ok=True)
                structure.format_paragraphs(source, self.output, 0, [{"para_index": 0, "text_prefix": quoted, "char": {"bold": True}}], digest)
        for quoted in (" ㅇ 항목", "ㅇ"):
            for call in (lambda: structure.clone_table(source, self.output, 0, 0, quoted, 1, digest), lambda: structure.clone_paragraphs(source, self.output, 0, 0, 0, 0, quoted.replace("ㅇ 항목", "[국외]").replace("ㅇ", "[국외]"), 1, digest)):
                self.output.unlink(missing_ok=True)
                call()

    def test_every_paragraph_that_does_not_match_is_told_with_its_first_words(self):
        source, digest = self.source(*(p(f" ㅇ 항목 {number}") for number in range(14)), p(""))
        targets = [{"para_index": 0, "text_prefix": "ㅇ 항목 0", "char": {"bold": True}}, *({"para_index": number, "text_prefix": "다른 글", "char": {"bold": True}} for number in range(1, 14)),
                   {"para_index": 14, "text_prefix": "값", "char": {"bold": True}}]
        with self.assertRaises(ValueError) as refused:
            structure.format_paragraphs(source, self.output, 0, targets, digest)
        lines = str(refused.exception).split("\n")
        self.assertEqual(lines[:2], ["Nothing was written.", 'Target 1: Paragraph 1 does not start with text_prefix; it begins "ㅇ 항목 1".'])
        self.assertEqual((len(lines), lines[-1]), (12, "4 more targets do not match either."))
        with self.assertRaisesRegex(ValueError, "Paragraph 14 holds no text; leave text_prefix empty"):
            structure.format_paragraphs(source, self.output, 0, targets[-1:], digest)
        with self.assertRaisesRegex(ValueError, 'first text in it is "기관"'):
            structure.clone_table(*self.source(hosted(table(GRID, 5)))[:1], self.output, 0, 0, "표", 1, sha256((self.root / "in.hwpx").read_bytes()).hexdigest())
        self.assertFalse(self.output.exists())

    def test_cell_border_and_fill_leave_other_cells_alone(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        result = structure.format_cells(source, self.output, 0, 0, [{"row": 1, "col": 1}, {"row": 2, "col": 1}], digest, {"type": "DOT", "sides": ["top", "bottom"]}, "#CCCCCC")
        self.assertEqual((result["cells_changed"], result["neighbours_changed"]), (2, 2))
        rows = next(self.section().iter(HP + "tbl")).findall(HP + "tr")
        new_id = rows[1][1].get("borderFillIDRef")
        self.assertEqual(rows[2][0].get("borderFillIDRef"), new_id)
        self.assertNotEqual(new_id, "5")
        self.assertEqual(rows[1][2].get("borderFillIDRef"), "5")
        fill = next(x for x in self.head().iter(HH + "borderFill") if x.get("id") == new_id)
        self.assertEqual(fill.find(HH + "topBorder").get("type"), "DOT")
        self.assertEqual(fill.find(HH + "leftBorder").get("type"), "SOLID")
        self.assertEqual(next(x for x in self.head().iter(HH + "borderFills")).get("itemCnt"), str(1 + result["border_fills_added"]))

    def lines(self):
        """Type of the four lines of every cell, by row and column."""
        fills = {fill.get("id"): fill for fill in self.head().iter(HH + "borderFill")}
        spot = lambda tc: (int(tc.find(HP + "cellAddr").get("rowAddr")), int(tc.find(HP + "cellAddr").get("colAddr")))
        return {spot(tc): {side: fills[tc.get("borderFillIDRef")].find(HH + side + "Border").get("type") for side in ("left", "right", "top", "bottom")} for tc in self.section().iter(HP + "tc")}

    def test_a_line_changes_in_both_cells_that_share_it(self):
        # Printed by Hancom 13: with only one of the two changed, the old line still shows.
        source, digest = self.source(hosted(table(GRID, 5)))
        result = structure.format_cells(source, self.output, 0, 0, [{"row": 2, "col": 1}], digest, {"type": "NONE", "sides": ["bottom", "right"]}, "#CCCCCC")
        lines = self.lines()
        self.assertEqual((lines[2, 1]["bottom"], lines[3, 1]["top"], lines[2, 1]["right"], lines[2, 2]["left"]), ("NONE",) * 4)
        self.assertEqual((lines[3, 1]["bottom"], lines[3, 1]["left"], lines[2, 2]["top"], lines[2, 1]["left"]), ("SOLID",) * 4)
        self.assertEqual((result["cells_changed"], result["neighbours_changed"]), (1, 2))
        # The fill belongs to the chosen cell alone.
        self.assertEqual(sum(1 for fill in self.head().iter(HH + "borderFill") if fill.find("{http://www.hancom.co.kr/hwpml/2011/core}fillBrush") is not None), 1)

    def test_a_merged_neighbour_keeps_a_side_that_runs_on(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        structure.format_cells(source, self.output, 0, 0, [{"row": 2, "col": 1}], digest, {"type": "NONE", "sides": ["left"]})
        # The merged cell covers rows 1-3; its right side is one line and belongs to all three rows.
        self.assertEqual((self.lines()[2, 1]["left"], self.lines()[1, 0]["right"]), ("NONE", "SOLID"))
        self.output.unlink()
        structure.format_cells(source, self.output, 0, 0, [{"row": row, "col": 1} for row in (1, 2, 3)], digest, {"type": "NONE", "sides": ["left"]})
        self.assertEqual(self.lines()[1, 0]["right"], "NONE")

    def zoned(self, *zones):
        """GRID with cell zones: 6 draws a 0.4 mm line above and below, 7 fills yellow and draws no line."""
        side = lambda name, kind, width: f'<hh:{name}Border type="{kind}" width="{width}" color="#000000"/>'
        plate = f'<hh:borderFill id="6">{side("left", "NONE", "0.4 mm")}{side("right", "NONE", "0.4 mm")}{side("top", "SOLID", "0.4 mm")}{side("bottom", "SOLID", "0.4 mm")}</hh:borderFill>'
        yellow = f'<hh:borderFill id="7">{"".join(side(name, "NONE", "0.12 mm") for name in ("left", "right", "top", "bottom"))}<hc:fillBrush><hc:winBrush faceColor="#FFFF00" hatchColor="#999999" alpha="0"/></hc:fillBrush></hh:borderFill>'
        listed = "".join(f'<hp:cellzone startRowAddr="{a}" startColAddr="{b}" endRowAddr="{c}" endColAddr="{d}" borderFillIDRef="{fill}"/>' for a, b, c, d, fill in zones)
        with patch.dict(globals(), {"HEADER": HEADER.replace("</hh:borderFills>", plate + yellow + "</hh:borderFills>")}):
            return self.source(hosted(table(GRID, 5, zones=f"<hp:cellzoneList>{listed}</hp:cellzoneList>")))

    def widths(self, side):
        fills = {fill.get("id"): fill.find(HH + side + "Border") for fill in self.head().iter(HH + "borderFill")}
        spot = lambda tc: (int(tc.find(HP + "cellAddr").get("rowAddr")), int(tc.find(HP + "cellAddr").get("colAddr")))
        return {spot(tc): (fills[tc.get("borderFillIDRef")].get("type"), fills[tc.get("borderFillIDRef")].get("width")) for tc in self.section().iter(HP + "tc")}

    def test_a_zone_that_draws_over_the_changed_line_is_written_into_its_cells(self):
        # Printed by Hancom 13: the line of a zone shows whatever the cells under it say.
        source, digest = self.zoned((0, 0, 4, 2, 6))
        result = structure.format_cells(source, self.output, 0, 0, [{"row": 0, "col": 1}], digest, {"type": "NONE", "sides": ["top"]})
        self.assertEqual(result["zones_dissolved"], 1)
        self.assertEqual(list(self.section().iter(HP + "cellzoneList")), [])
        top, bottom = self.widths("top"), self.widths("bottom")
        self.assertEqual([top[0, col] for col in range(3)], [("SOLID", "0.4 mm"), ("NONE", "0.4 mm"), ("SOLID", "0.4 mm")])
        self.assertEqual([bottom[4, col] for col in range(3)], [("SOLID", "0.4 mm")] * 3)
        self.assertEqual((top[1, 1], bottom[0, 1], self.widths("left")[0, 0]), (("SOLID", "0.12 mm"),) * 3)
        self.output.unlink()
        structure.format_cells(source, self.output, 0, 0, [{"all": True}], digest, {"type": "NONE"})
        self.assertEqual({kind for side in self.lines().values() for kind in side.values()}, {"NONE"})

    def test_a_zone_away_from_the_change_stays(self):
        source, digest = self.zoned((0, 0, 0, 2, 6), (3, 1, 4, 2, 6))
        result = structure.format_cells(source, self.output, 0, 0, [{"row": 1, "col": 1}], digest, {"type": "DOT", "sides": ["right"]}, "#CCCCCC")
        self.assertNotIn("zones_dissolved", result)
        self.assertEqual(len(list(self.section().iter(HP + "cellzone"))), 2)
        # The lower side of row 2 is where the second zone draws its upper line: both cells take the change, the rest of that zone its line.
        self.output.unlink()
        self.assertEqual(structure.format_cells(source, self.output, 0, 0, [{"row": 2, "col": 1}], digest, {"type": "NONE", "sides": ["bottom"]})["zones_dissolved"], 1)
        lines = self.lines()
        self.assertEqual((lines[2, 1]["bottom"], lines[3, 1]["top"], self.widths("top")[3, 2], self.widths("bottom")[2, 2]), ("NONE", "NONE", ("SOLID", "0.4 mm"), ("SOLID", "0.4 mm")))
        self.assertEqual([zone.get("startRowAddr") for zone in self.section().iter(HP + "cellzone")], ["0"])

    def test_a_cell_can_lose_the_fill_of_its_zone(self):
        source, digest = self.zoned((1, 1, 2, 2, 7))
        structure.format_cells(source, self.output, 0, 0, [{"row": 1, "col": 1}], digest, fill_color="none")
        faces = {fill.get("id"): [brush.get("faceColor") for brush in fill.iter("{http://www.hancom.co.kr/hwpml/2011/core}winBrush")] for fill in self.head().iter(HH + "borderFill")}
        rows = next(self.section().iter(HP + "tbl")).findall(HP + "tr")
        self.assertEqual([faces[tc.get("borderFillIDRef")] for tc in (rows[1][1], rows[1][2], rows[2][0], rows[2][1], rows[3][0])], [["none"], ["#FFFF00"], ["#FFFF00"], ["#FFFF00"], []])
        # A colour of its own shows over the zone, so the zone may stay.
        self.output.unlink()
        self.assertNotIn("zones_dissolved", structure.format_cells(source, self.output, 0, 0, [{"row": 1, "col": 1}], digest, fill_color="#CCCCCC"))

    def test_a_zone_is_listed_with_the_table(self):
        source, digest = self.zoned((0, 0, 4, 2, 6))
        shown = results.document_page(documents.inspect_document(source), 0, 0, 50, True, 0, "")
        self.assertEqual(shown["selected_table"]["zones"], [{"rows": [0, 4], "cols": [0, 2], "border_fill": "6"}])
        self.assertIn("0.4 mm", json.dumps(shown["border_fills"]["6"]))

    def test_neighbouring_rows_chosen_together_agree_on_their_line(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        result = structure.format_cells(source, self.output, 0, 0, [{"row": 2}, {"row": 3}], digest, {"type": "DOT", "sides": ["bottom"]})
        lines = self.lines()
        self.assertEqual((lines[2, 1]["bottom"], lines[3, 1]["top"], lines[3, 1]["bottom"], lines[4, 1]["top"], lines[2, 1]["top"]), ("DOT", "DOT", "DOT", "DOT", "SOLID"))
        self.assertEqual(result["neighbours_changed"], 2)

    def test_cell_guards(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        with self.assertRaisesRegex(ValueError, "border, fill_color"):
            structure.format_cells(source, self.output, 0, 0, [{"row": 1, "col": 1}], digest)
        with self.assertRaisesRegex(ValueError, "match no cell start"):
            structure.format_cells(source, self.output, 0, 0, [{"row": 2, "col": 0}], digest, fill_color="#FFFFFF")
        with self.assertRaisesRegex(ValueError, "align must be"):
            structure.format_cells(source, self.output, 0, 0, [{"all": True}], digest, align="MIDDLE")
        with self.assertRaisesRegex(ValueError, "vert_align"):
            structure.format_cells(source, self.output, 0, 0, [{"all": True}], digest, vert_align="MIDDLE")
        with self.assertRaisesRegex(ValueError, "Each cell"):
            structure.format_cells(source, self.output, 0, 0, [{"all": False}], digest, align="CENTER")
        with self.assertRaisesRegex(ValueError, "1.0 mm"):  # Hancom draws a width outside its list as 0.1 mm.
            structure.format_cells(source, self.output, 0, 0, [{"all": True}], digest, border={"type": "SOLID", "width": "1 mm"})
        self.assertFalse(self.output.exists())

    def test_cell_alignment_by_column_or_whole_table(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        result = structure.format_cells(source, self.output, 0, 0, [{"col": 2}], digest, align="CENTER", vert_align="CENTER")
        self.assertEqual((result["cells_changed"], result["paragraphs_aligned"], result["border_fills_added"]), (5, 5, 0))
        rows = next(self.section().iter(HP + "tbl")).findall(HP + "tr")
        props = {x.get("id"): x for x in self.head().iter(HH + "paraPr")}
        value = rows[1][2].find(HP + "subList")
        self.assertEqual(value.get("vertAlign"), "CENTER")
        self.assertEqual(props[value.find(HP + "p").get("paraPrIDRef")].find(HH + "align").get("horizontal"), "CENTER")
        # Other columns and the shared property keep the form's alignment.
        self.assertEqual(rows[1][1].find(HP + "subList/" + HP + "p").get("paraPrIDRef"), "3")
        self.assertIsNone(rows[1][1].find(HP + "subList").get("vertAlign"))
        self.assertEqual(props["3"].find(HH + "align").get("horizontal"), "JUSTIFY")
        whole = self.output.with_name("whole.hwpx")
        result = structure.format_cells(source, whole, 0, 0, [{"all": True}], digest, vert_align="TOP")
        self.assertEqual((result["cells_changed"], result["paragraphs_aligned"]), (13, 0))


class TableFormatTests(Fixture):
    def test_table_can_split_and_shrink_without_changing_its_grid(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        result = structure.format_table(source, self.output, 0, 0, digest, page_break="CELL", repeat_header=True, height_scale=0.5)
        self.assertEqual((result["page_break"], result["repeat_header"], result["height"]), ("CELL", "1", "250"))
        node = next(self.section().iter(HP + "tbl"))
        self.assertEqual(node.findall(HP + "tr")[1][0].find(HP + "cellSz").get("height"), "150")
        documents._table_rows(node)

    def test_a_row_left_tall_is_fitted_and_merged_cells_stay(self):
        rows = [[cell(0, 0, "1차년도", height=30000), cell(0, 1, "짧은 글", height=30000), cell(0, 2, "주관", row_span=2, height=30000)],
                [cell(1, 0, "2차년도"), cell(1, 1, "글")]]
        source, digest = self.source(hosted(table(rows, 2)))
        result = structure.format_table(source, self.output, 0, 0, digest, fit_rows=[0])
        self.assertEqual(result["cells_fitted"], 2)
        first, second = next(self.section().iter(HP + "tbl")).findall(HP + "tr")
        self.assertEqual([c.find(HP + "cellSz").get("height") for c in first], ["1000", "1000", "60000"])
        self.assertEqual(second[0].find(HP + "cellSz").get("height"), "100")
        with self.assertRaisesRegex(ValueError, "no single-row cell"):
            structure.format_table(source, self.output.with_name("again.hwpx"), 0, 0, digest, fit_rows=[7])

    def test_table_format_guards(self):
        source, digest = self.source(hosted(table(GRID, 5)))
        with self.assertRaisesRegex(ValueError, "Specify"):
            structure.format_table(source, self.output, 0, 0, digest)
        with self.assertRaisesRegex(ValueError, "page_break"):
            structure.format_table(source, self.output, 0, 0, digest, page_break="ROW")
        with self.assertRaisesRegex(ValueError, "height_scale"):
            structure.format_table(source, self.output, 0, 0, digest, height_scale=0.1)


    def test_a_table_treated_as_a_character_is_released_before_it_is_split(self):
        position = '<hp:pos treatAsChar="1" vertRelTo="PARA"/>'
        source, digest = self.source(hosted(table(GRID, 5, zones=position)))
        for request in ({"page_break": "CELL"}, {"repeat_header": True}):
            with self.assertRaisesRegex(ValueError, "as_character=false"):
                structure.format_table(source, self.output, 0, 0, digest, **request)
        structure.format_table(source, self.output, 0, 0, digest, page_break="TABLE", as_character=False)
        table_node = next(self.section().iter(HP + "tbl"))
        self.assertEqual((table_node.get("pageBreak"), table_node.find(HP + "pos").get("treatAsChar")), ("TABLE", "0"))

    def test_a_table_too_high_for_the_page_it_is_kept_on_is_told_after_the_edit(self):
        tall = lambda count: [[cell(0, 0, "기관", row_span=count, height=4000), cell(0, 1, "품목", height=4000)], *([cell(r, 1, f"항목 {r}", height=4000)] for r in range(1, count))]
        release = {"page_break": "TABLE", "as_character": False}
        character, digest = self.source(hosted(table(tall(20), 20, 2, zones='<hp:pos treatAsChar="1"/>')), first_run=SECTION)
        result = structure.restructure_table(character, self.output, 0, 0, [{"op": "clone", "rows": [19], "after": 19, "times": 1}], digest)
        self.assertNotIn("page_note", result)
        self.output.unlink()
        result = structure.restructure_table(character, self.output, 0, 0, [{"op": "clone", "rows": [19], "after": 19, "times": 3}], digest)
        self.assertRegex(result["page_note"], r"treated as a character .*at least 325 mm and the page body has 297 mm.*page_break CELL and repeat_header true")
        longer, digest, split = self.output, sha256(self.output.read_bytes()).hexdigest(), self.root / "split.hwpx"
        result = structure.format_table(longer, split, 0, 0, digest, **release)
        self.assertRegex(result["page_note"], "Rows 0–22 are joined by a merged cell")
        result = structure.format_table(longer, self.root / "cells.hwpx", 0, 0, digest, **{**release, "page_break": "CELL"})
        self.assertNotIn("page_note", result)

    def test_words_before_a_released_table_stay_above_it(self):
        # Printed by Hancom 13: a table that no longer flows as a character prints above the words of its own paragraph.
        position = '<hp:pos treatAsChar="1" vertRelTo="PARA"/>'
        held = lambda before: f'<hp:p id="2" paraPrIDRef="3" pageBreak="1"><hp:run charPrIDRef="2">{before}{table(GRID, 5, zones=position)}<hp:t>뒤</hp:t></hp:run><hp:linesegarray/></hp:p>'
        source, digest = self.source(p("앞 문단"), held("<hp:t>(단위 : 천원)</hp:t>"), p("다음 문단"))
        result = structure.format_table(source, self.output, 0, 0, digest, page_break="TABLE", as_character=False)
        self.assertEqual(result["words_before_table"], "(단위 : 천원)")
        self.assertIn("move by one", result["note"])
        own = self.section().findall(HP + "p")
        self.assertEqual([documents._paragraph_text(paragraph)[0] for paragraph in own], ["앞 문단", "(단위 : 천원)", "뒤", "다음 문단"])
        self.assertEqual([paragraph.get("pageBreak") for paragraph in own], [None, "1", "0", None])
        self.assertEqual((own[1].find(HP + "run").get("charPrIDRef"), len(list(own[2].iter(HP + "tbl")))), ("2", 1))
        # Nothing to move: a table alone in its paragraph, one released before, one that stays a character.
        for before, request in (("", {"as_character": False}), ("<hp:t> </hp:t>", {"as_character": False}), ("<hp:t>(단위 : 천원)</hp:t>", {"as_character": True})):
            with self.subTest(before=before, request=request):
                self.output.unlink()
                source, digest = self.source(held(before))
                self.assertNotIn("words_before_table", structure.format_table(source, self.output, 0, 0, digest, **request))
                self.assertEqual(len(self.section().findall(HP + "p")), 1)

    def test_a_repeated_header_gets_title_cells_when_the_form_has_none(self):
        head = [[cell(0, 0, "기관", row_span=2), cell(0, 1, "예산")], [cell(1, 1, "현금")], [cell(2, 0, "주관"), cell(2, 1, "3")]]
        titles = lambda: [[c.get("header", "0") for c in row] for row in next(self.section().iter(HP + "tbl")).findall(HP + "tr")]
        source, digest = self.source(hosted(table(head, 3, columns=2)))
        structure.format_table(source, self.output, 0, 0, digest, repeat_header=True)
        self.assertEqual(titles(), [["1", "1"], ["1"], ["0", "0"]])
        # A form that names its own title row keeps it.
        self.output.unlink()
        named = [[c.replace("<hp:tc ", '<hp:tc header="1" ') if number == 0 and "예산" in c else c for c in row] for number, row in enumerate(head)]
        source, digest = self.source(hosted(table(named, 3, columns=2)))
        structure.format_table(source, self.output, 0, 0, digest, repeat_header=True)
        self.assertEqual(titles(), [["0", "1"], ["0"], ["0", "0"]])


class DeleteExtensionTests(Fixture):
    def test_text_only_keeps_the_page_controls(self):
        control = '<hp:ctrl><hp:newNum num="1" numType="PAGE"/></hp:ctrl>'
        source, digest = self.source(f'<hp:p id="3" paraPrIDRef="3"><hp:run charPrIDRef="1">{control}<hp:t>※ 본문내용은 돋움체 12pt</hp:t></hp:run></hp:p>', p("본문"))
        documents.delete_blocks(source, self.output, 0, [{"para_index": 0, "old_text": "※ 본문내용은 돋움체 12pt", "text_only": True, "reason": "주석으로 된 파란글씨는 삭제 후 제출"}], digest)
        root = self.section()
        first = root.find(HP + "p")
        self.assertIsNotNone(next(first.iter(HP + "newNum"), None))
        self.assertEqual("".join(t.text or "" for t in first.iter(HP + "t")), "")
        self.assertEqual(len(root.findall(HP + "p")), 2)

    def test_nested_table_needs_confirmation(self):
        inner = table([[cell(0, 0, "내부"), cell(0, 1, "표")]], 1, columns=2)
        outer = table([[cell(0, 0, "바깥"), cell(0, 1, "칸"), cell(0, 2, "셋")]], 1).replace("<hp:t>칸</hp:t></hp:run>", f"<hp:t>칸</hp:t>{inner}</hp:run>")
        source, digest = self.source(hosted(outer))
        with self.assertRaisesRegex(ValueError, "Nested tables"):
            documents.delete_blocks(source, self.output, 0, [{"table_index": 1, "first_text": "내부", "reason": "미사용"}], digest)
        documents.delete_blocks(source, self.output, 0, [{"table_index": 1, "first_text": "내부", "nested": True, "reason": "미사용"}], digest)
        self.assertEqual(len(list(self.section().iter(HP + "tbl"))), 1)


class EquationAndPictureTests(Fixture):
    def test_equation_script_is_replaced_after_matching(self):
        equation = '<hp:p id="4" paraPrIDRef="3"><hp:run charPrIDRef="1"><hp:equation id="9"><hp:script>Accuracy = TP over N</hp:script></hp:equation></hp:run></hp:p>'
        source, digest = self.source(equation)
        with self.assertRaisesRegex(ValueError, "old_script"):
            structure.edit_equation(source, self.output, 0, 0, "다른 식", "RMSE", digest)
        result = structure.edit_equation(source, self.output, 0, 0, "Accuracy = TP over N", "RMSE = sqrt(sum e^2 over n)", digest)
        self.assertEqual(result["equations_in_section"], 1)
        self.assertEqual(next(self.section().iter(HP + "script")).text, "RMSE = sqrt(sum e^2 over n)")

    def test_backslashes_that_json_turned_into_control_characters_are_refused(self):
        source, digest = self.source('<hp:p id="1" paraPrIDRef="3"><hp:run charPrIDRef="1"><hp:equation id="4"><hp:script>A over B</hp:script></hp:equation></hp:run></hp:p>')
        for script in ("\theta over B", "\frac{A}{B}", "\beta", "a\x00", "a\ud83d"):
            with self.assertRaisesRegex(ValueError, "backslash"):
                structure.edit_equation(source, self.output, 0, 0, "A over B", script, digest)
        self.assertFalse(self.output.exists())
        structure.edit_equation(source, self.output, 0, 0, "A over B", "x < y & z > 1", digest)
        self.assertEqual(next(self.section().iter(HP + "script")).text, "x < y & z > 1")

    def test_paragraph_with_an_example_picture_needs_confirmation(self):
        picture = '<hp:p id="4" paraPrIDRef="3"><hp:run charPrIDRef="1"><hp:pic id="9"/><hp:t>예시</hp:t></hp:run></hp:p>'
        source, digest = self.source(picture, p("본문"))
        with self.assertRaisesRegex(ValueError, "pictures"):
            documents.delete_blocks(source, self.output, 0, [{"para_index": 0, "old_text": "예시", "reason": "타 과제 예시"}], digest)
        documents.delete_blocks(source, self.output, 0, [{"para_index": 0, "old_text": "예시", "pictures": True, "reason": "타 과제 예시"}], digest)
        self.assertEqual(len(self.section().findall(HP + "p")), 1)


class HeaderTests(Fixture):
    def test_header_is_added_and_hidden_pages_show_it(self):
        hiding = '<hp:ctrl><hp:pageHiding hideHeader="1" hideFooter="1"/></hp:ctrl>'
        source, digest = self.source(p("본문"), first_run=SECTION + hiding)
        result = structure.set_header(source, self.output, "가상 데이터로 작성한 완성 예시 · 실제 제출용 아님", digest)
        self.assertEqual(result["hidden_page_rules_cleared"], 1)
        root = self.section()
        header = next(root.iter(HP + "header"))
        self.assertIn("가상 데이터", "".join(header.itertext()))
        self.assertEqual(header.find(HP + "subList").get("textWidth"), str(59528 - 5669 * 2))
        self.assertEqual(next(root.iter(HP + "pageHiding")).get("hideFooter"), "1")
        run = root.find(HP + "p").find(HP + "run")
        self.assertEqual([x.tag.rsplit("}")[-1] for x in run][:3], ["secPr", "ctrl", "ctrl"])
        props = {x.get("id"): x for x in self.head().iter(HH + "paraPr")}
        self.assertEqual(props[header.find(HP + "subList").find(HP + "p").get("paraPrIDRef")].find(HH + "align").get("horizontal"), "CENTER")

    def test_a_header_hidden_on_the_first_page_is_shown_there_too(self):
        section = SECTION.replace("</hp:secPr>", '<hp:visibility hideFirstHeader="1" hideFirstFooter="1"/></hp:secPr>')
        source, digest = self.source(p("본문"), first_run=section)
        self.assertEqual(structure.set_header(source, self.output, "가상", digest)["hidden_page_rules_cleared"], 1)
        self.assertEqual(next(self.section().iter(HP + "visibility")).attrib, {"hideFirstHeader": "0", "hideFirstFooter": "1"})
        kept = structure.set_header(source, self.root / "kept.hwpx", "가상", digest, show_on_hidden_pages=False)
        self.assertEqual(kept["hidden_page_rules_cleared"], 0)
        for text in ("가\ud83d", "가\x0b", "가\t나"):
            with self.assertRaisesRegex(ValueError, "plain line"):
                structure.set_header(source, self.root / "bad.hwpx", text, digest)

    def test_existing_header_needs_replace(self):
        source, digest = self.source(p("본문"), first_run=SECTION)
        self.assertIn("move by one", structure.set_header(source, self.output, "하나", digest)["note"])
        second = self.root / "out2.hwpx"
        digest2 = sha256(self.output.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "already has a header"):
            structure.set_header(self.output, second, "둘", digest2)
        self.assertIn("stay as they were", structure.set_header(self.output, second, "둘", digest2, replace=True)["note"])
        root = ET.fromstring(zipfile.ZipFile(second).read("Contents/section0.xml"))
        self.assertEqual(["".join(x.itertext()) for x in root.iter(HP + "header")], ["둘"])

    def test_section_without_properties_is_refused(self):
        source, digest = self.source(p("본문"))
        with self.assertRaisesRegex(ValueError, "section properties"):
            structure.set_header(source, self.output, "표시", digest)


class BatchTests(Fixture):
    def test_batch_uses_source_indices_and_one_file(self):
        source, digest = self.source(p("첫째"), p("둘째"), p("셋째"), p("참조", char="2"))
        result = documents.replace_paragraph_batch(source, self.output, 0, [
            {"para_index": 0, "paragraphs": [{"text": "가", "reference_para_index": -1}, {"text": "나", "reference_para_index": 3}]},
            {"para_index": 2, "paragraphs": [{"text": "다", "reference_para_index": -1}]},
        ])
        self.assertEqual((result["paragraphs_created"], result["targets_replaced"]), (3, 2))
        texts = ["".join(t.text or "" for t in x.iter(HP + "t")) for x in self.section().iter(HP + "p")]
        self.assertEqual(texts, ["가", "나", "둘째", "다", "참조"])
        runs = [x.get("charPrIDRef") for x in self.section().iter(HP + "run")]
        self.assertEqual(runs[1], "2")

    def test_batch_refuses_repeated_targets(self):
        source, digest = self.source(p("첫째"))
        with self.assertRaisesRegex(ValueError, "once per call"):
            documents.replace_paragraph_batch(source, self.output, 0, [{"para_index": 0, "paragraphs": [{"text": "가", "reference_para_index": -1}]}] * 2)


if __name__ == "__main__":
    unittest.main()
