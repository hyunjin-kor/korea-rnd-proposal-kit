"""Every tool is called through the server on a small document, with values unlike the defaults and unlike each other,
so that a wrapper that drops, swaps or renames an argument is noticed. What the functions behind the tools do has tests of its own."""

import asyncio
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image, ImageChops

from korea_rnd_mcp import audits, results
from korea_rnd_mcp.server import create_server
from korea_rnd_mcp.workspace import Workspace, digest, guide
from tests.test_audits import PLAN, paragraph, write_hwpx, write_work_files
from tests.test_native_paths import FakeHancom, worker_in_process
from tests.test_pdf_output import text, write_text_pdf
from tests.test_picture_replacement import png
from tests.test_structure import GRID, HEADER, HH, HP, NAMESPACES, SECTION, cell, hosted, p, table

FRAME = b"0 0 0 RG 50 80 495 650 re S "  # Fills an A4 page, so that the layout audit does not call it blank.


def calls(tool):
    """Name the tool a test calls. self.call runs the tool named here, so the names below and the calls made cannot drift apart."""
    def mark(test):
        test.tool = tool
        return test
    return mark


def rows(*lines):
    """A plain table, one list of cell texts for each row, of the kind the row tool takes."""
    body = table([[cell(r, c, value) for c, value in enumerate(line)] for r, line in enumerate(lines)], len(lines), len(lines[0]), zones='<hp:pos treatAsChar="1"/>')
    return hosted(body.replace("<hp:sz ", '<hp:sz heightRelTo="ABSOLUTE" '))


def words(node):
    return "".join(item.text or "" for item in node.iter(HP + "t"))


def grid(node):
    return [[words(item) for item in row] for row in node.findall(HP + "tr")]


class ToolTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.server = create_server(self.root)

    def contents(self, **arguments):
        return asyncio.run(self.server.call_tool(getattr(self, self._testMethodName).tool, arguments)).content

    def call(self, **arguments):
        if arguments.get("expected_sha256"):
            # The same request for a file that is no longer the one the model read: every tool must refuse it and write nothing.
            before = self.files()
            with self.assertRaisesRegex(ToolError, "changed|Read the current file"):
                self.contents(**{**arguments, "expected_sha256": "0" * 64})
            self.assertEqual(self.files(), before)
        return json.loads(self.contents(**arguments)[0].text)

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def write(self, name, *sections, members=()):
        """Write a HWPX, one list of paragraphs for each section, and return its hash."""
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(self.root / name, "w") as archive:
            archive.writestr("Contents/header.xml", HEADER.encode("utf-8"))
            for number, parts in enumerate(sections):
                archive.writestr(f"Contents/section{number}.xml", f'<hs:sec {NAMESPACES}>{"".join(parts)}</hs:sec>'.encode("utf-8"))
            for member, data in members:
                archive.writestr(member, data)
        return digest(self.root / name)

    def read(self, name, member="Contents/section1.xml"):
        with zipfile.ZipFile(self.root / name) as archive:
            return ET.fromstring(archive.read(member))

    def edit(self, *parts, members=(), **arguments):
        """Run the tool on the second section of a form. Returns its answer and that section of the new file."""
        before = self.write("양식.hwpx", [p("첫 절")], parts, members=members)
        answer = self.call(source="양식.hwpx", output="결과/새 양식.hwpx", expected_sha256=before, **arguments)
        self.assertEqual(digest(self.root / "양식.hwpx"), before)
        return answer, self.read("결과/새 양식.hwpx")

    def style(self, kind, identifier):
        return next(node for node in self.read("결과/새 양식.hwpx", "Contents/header.xml").iter(HH + kind) if node.get("id") == identifier)

    def form_tests(self):
        """What the input gate wrote down about each form test: the document, the number of paragraphs, the reason."""
        entries = map(json.loads, (self.root / "과제" / audits.GATE_LOG).read_text(encoding="utf-8").splitlines())
        return [(entry["document"], entry["paragraphs"], entry["reason"]) for entry in entries]

    def example(self):
        """A fictional project that holds the public example's cards, manuscript and budget."""
        Workspace(self.root).create("과제", "순환수 펌프", "fictional", [])
        write_work_files(self.root / "과제")
        return self.root / "과제"

    def test_no_tool_of_the_server_is_without_a_call(self):
        called = {test.tool for test in vars(ToolTests).values() if hasattr(test, "tool")}
        self.assertEqual(called, {tool.name for tool in asyncio.run(self.server.list_tools())})

    @calls("proposal_capabilities")
    def test_the_connected_folder_is_named_and_hancom_is_not_probed(self):
        answer = self.call()
        self.assertEqual((answer["workspace"], answer["documents"]["native_probe_performed"]), (str(self.root), False))

    @calls("proposal_guide")
    def test_a_guide_is_read_from_the_asked_line(self):
        self.assertEqual(self.call(document="docs/MCP_TOOLS.md", start_line=4)["content"].split("\n")[:5], guide("docs/MCP_TOOLS.md").split("\n")[3:8])

    @calls("proposal_create_project")
    def test_a_project_is_made_with_its_topic_mode_and_files(self):
        (self.root / "공고.md").write_text("가상 공고", encoding="utf-8")
        answer = self.call(name="과제 1", topic="순환수 펌프", mode="fictional", source_paths=["공고.md"])
        self.assertEqual((answer["topic"], answer["mode"], [item["file"] for item in answer["sources"]]), ("순환수 펌프", "fictional", ["sources/공고.md"]))
        self.assertTrue((self.root / "과제 1/TASK_CARDS.json").is_file())

    @calls("proposal_add_sources")
    def test_a_file_received_later_is_recorded_in_its_project(self):
        Workspace(self.root).create("과제", "순환수 펌프", "real", [])
        (self.root / "견적.csv").write_text("품목,금액", encoding="utf-8")
        self.assertEqual([item["file"] for item in self.call(project="과제", source_paths=["견적.csv"])["added"]], ["sources/견적.csv"])
        self.assertEqual((self.root / "과제/sources/견적.csv").read_text(encoding="utf-8"), "품목,금액")

    @calls("proposal_read_file")
    def test_a_text_file_is_read_from_a_line_for_so_many_lines(self):
        (self.root / "메모.md").write_text("하나\n둘\n셋\n넷\n다섯", encoding="utf-8")
        answer = self.call(path="메모.md", start_line=2, limit=3)
        self.assertEqual((answer["lines"], answer["next_line"], answer["total_lines"]), (["둘", "셋", "넷"], 5, 5))
        (self.root / "목록.txt").write_text("기관명\n가상대학교", encoding="utf-16")
        answer = self.call(path="목록.txt")
        self.assertEqual((answer["encoding"], answer["lines"]), ("utf-16", ["기관명", "가상대학교"]))

    @calls("proposal_read_file")
    def test_the_workspace_is_listed_under_every_name_the_server_gives_it(self):
        (self.root / "메모.md").write_text("하나", encoding="utf-8")
        for path in (".", "", "./", str(self.root), str(self.root) + "/"):
            with self.subTest(path=path):
                self.assertEqual(self.call(path=path)["entries"], [{"name": "메모.md", "kind": "file"}])
        with self.assertRaisesRegex(ToolError, "inside the configured workspace"):
            self.contents(path="..")

    @calls("proposal_write_file")
    def test_a_text_file_is_replaced_when_its_current_hash_is_given(self):
        memo = self.root / "메모.md"
        memo.write_text("처음", encoding="utf-8")
        answer = self.call(path="메모.md", content="고친 내용", expected_sha256=digest(memo))
        self.assertEqual((memo.read_text(encoding="utf-8"), answer["sha256"]), ("고친 내용", digest(memo)))

    @calls("proposal_write_file")
    def test_single_places_of_a_text_file_are_changed(self):
        memo = self.root / "카드.json"
        memo.write_bytes('\ufeff{\r\n "owner": "진하율",\r\n "rate": 60\r\n}\r\n'.encode("utf-8"))
        answer = self.call(path="카드.json", edits=[{"old_text": '"진하율",\n "rate": 60', "new_text": '"구본석",\n "rate": 40'}, {"old_text": "}", "new_text": "}"}])
        self.assertEqual((memo.read_bytes().decode("utf-8"), answer["sha256"]), ('\ufeff{\r\n "owner": "구본석",\r\n "rate": 40\r\n}\r\n', digest(memo)))
        before = memo.read_bytes()
        for changes, message in ((dict(edits=[{"old_text": "구본석", "new_text": "연다온"}, {"old_text": "진하율", "new_text": ""}, {"old_text": '"', "new_text": ""}]), r"Nothing was changed\. edits\[1\]: “진하율” is not in the file.*edits\[2\]: “\"” stands in the file 6 times"),
                                 (dict(edits=[{"old_text": "", "new_text": "x"}]), r"edits\[0\] needs old_text"), (dict(edits=[{"old_text": "구본석"}]), r"edits\[0\] needs old_text"),
                                 (dict(edits=[{"old_text": "구본석", "new_text": "x"}], content="전체"), "one of the two"), ({}, "one of the two"), (dict(content="전체"), "SHA256"),
                                 (dict(edits=[{"old_text": "구본석", "new_text": "x"}], expected_sha256="0" * 64), "SHA256")):
            with self.subTest(changes=changes), self.assertRaisesRegex(ToolError, message):
                self.contents(path="카드.json", **changes)
        self.assertEqual(memo.read_bytes(), before)
        with self.assertRaisesRegex(ToolError, "No such file: 없음.md"):
            self.contents(path="없음.md", edits=[{"old_text": "가", "new_text": "나"}])
        (self.root / "표.csv").write_bytes("이름,금액".encode("cp949"))
        with self.assertRaisesRegex(ToolError, "not UTF-8"):
            self.contents(path="표.csv", edits=[{"old_text": "이름", "new_text": "성명"}])

    @calls("proposal_inspect_document")
    def test_a_document_is_read_by_place_by_table_and_by_words(self):
        self.write("양식.hwpx", [p("첫 절")], [p("가"), p("나", char="2"), p("다"), hosted(table(GRID, 5)), rows(["시험", "장비"])])
        page = self.call(path="양식.hwpx", section=1, start=1, limit=1)
        self.assertEqual((page["paragraphs"], page["next_start"]), ([[1, "나"]], 2))
        styled = self.call(path="양식.hwpx", section=1, start=1, limit=1, include_styles=True)
        self.assertEqual(([item["text"] for item in styled["paragraphs"]], styled["char_styles"]["2"]["text_color"]), (["나"], "#FF0000"))
        self.assertEqual(self.call(path="양식.hwpx", section=1, table_index=1)["selected_table"]["table_index"], 1)
        self.assertEqual([row[1] for row in self.call(path="양식.hwpx", section=1, find="합 계")["paragraphs"]], ["합계"])
        self.assertEqual(self.call(path="양식.hwpx")["paragraphs"], [[0, "첫 절"]])
        self.assertEqual([(part["section"], [row[1] for row in part["paragraphs"]]) for part in self.call(path="양식.hwpx", find="첫절|합 계")["sections"]], [(0, ["첫 절"]), (1, ["합계"])])
        (self.root / "옛 양식.hwp").write_text("앞 문단\n뒤 문단", encoding="utf-8")
        with worker_in_process(FakeHancom()):
            answer = self.call(path="옛 양식.hwp", start=1)
        self.assertEqual((answer["paragraphs"], answer["format"], answer["source"]), ([[1, "뒤 문단"]], "hwp", str(self.root / "옛 양식.hwp")))

    @calls("proposal_inspect_document")
    def test_a_pdf_and_a_word_file_are_read_from_a_place_for_so_many_parts(self):
        write_text_pdf(self.root / "공고.pdf", [text(60, 700, name) for name in ("First", "Second", "Third", "Fourth")])
        answer = self.call(path="공고.pdf", start=1, limit=2)
        self.assertEqual(([(page["page"], page["text"]) for page in answer["pages"]], answer["next_start"]), ([(2, "Second"), (3, "Third")], 3))
        with zipfile.ZipFile(self.root / "회의록.docx", "w") as archive:
            lines = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in ("하나", "둘", "셋", "넷"))
            archive.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{lines}</w:body></w:document>')
        answer = self.call(path="회의록.docx", start=1, limit=2)
        self.assertEqual((answer["items"], answer["next_start"]), ([{"paragraph": "둘"}, {"paragraph": "셋"}], 3))
        for name in ("공고.pdf", "회의록.docx"):
            for more in ({"section": 1}, {"table_index": 0}, {"include_styles": True}):
                with self.subTest(name=name, more=more), self.assertRaisesRegex(ToolError, "work only for HWP and HWPX"):
                    self.contents(path=name, **more)

    @calls("proposal_inspect_document")
    def test_a_pdf_and_a_word_file_are_searched_for_words(self):
        pages = [text(60, 700, words) for words in ("Budget cap of 9 %", "Schedule", "Form", "The bud get table")]
        write_text_pdf(self.root / "공고.pdf", [*pages, b""])
        answer = self.call(path="공고.pdf", find="Bud get")
        self.assertEqual((answer["pages"], answer["next_start"], answer["pages_without_text"]), ([{"page": 1, "found": ["Budget cap of 9 %"]}], None, 1))
        answer = self.call(path="공고.pdf", find="Schedule|cap of|table")
        self.assertEqual([(page["page"], page["found"]) for page in answer["pages"]], [(1, ["Budget cap of 9 %"]), (2, ["Schedule"]), (4, ["The bud get table"])])
        answer = self.call(path="공고.pdf", find="e", limit=2)
        self.assertEqual(([page["page"] for page in answer["pages"]], answer["next_start"]), ([1, 2], 3))
        answer = self.call(path="공고.pdf", find="e", limit=2, start=answer["next_start"])
        self.assertEqual(([page["page"] for page in answer["pages"]], answer["next_start"]), ([4], None))
        with zipfile.ZipFile(self.root / "회의록.docx", "w") as archive:
            cells = "".join(f"<w:tc><w:p><w:r><w:t>{words}</w:t></w:r></w:p></w:tc>" for words in ("간접비 비율", "9%"))
            lines = [f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in ("간접 비는 전체 기간으로 잰다", "일정", "간접비 한도")]
            archive.writestr("word/document.xml", f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{lines[0]}{lines[1]}<w:tbl><w:tr>{cells}</w:tr></w:tbl>{lines[2]}</w:body></w:document>')
        answer = self.call(path="회의록.docx", find="간접비", limit=2)
        self.assertEqual((answer["items"], answer["next_start"], answer["item_count"]),
                         ([{"item": 0, "paragraph": "간접 비는 전체 기간으로 잰다"}, {"item": 2, "table": 0, "row": 0, "cells": ["간접비 비율", "9%"]}], 3, 4))
        self.assertEqual(self.call(path="회의록.docx", find="간접비", start=3)["items"], [{"item": 3, "paragraph": "간접비 한도"}])
        self.assertEqual([item["item"] for item in self.call(path="회의록.docx", find="일정|9%")["items"]], [1, 2])

    @calls("proposal_edit_hwpx")
    def test_words_are_changed_in_a_new_file(self):
        self.write("양식.hwpx", [p("첫 절")], [p("가"), p("기간: 입력")])
        answer = self.call(source="양식.hwpx", output="새 양식.hwpx", edits=[{"section": 1, "para_index": 1, "old_text": "입력", "new_text": "9개월"}])
        self.assertEqual(words(self.read("새 양식.hwpx")), "가기간: 9개월")
        self.assertEqual(answer["source_sha256"], digest(self.root / "양식.hwpx"))

    @calls("proposal_edit_hwpx")
    def test_a_line_is_changed_around_a_control_of_its_page_but_not_around_a_note(self):
        """The dates of an official form hold the control that hides the page number."""
        line = lambda control: f'<hp:p paraPrIDRef="1"><hp:run charPrIDRef="1"><hp:t>2027년  2월 </hp:t><hp:ctrl>{control}</hp:ctrl><hp:t> 26일 제출</hp:t></hp:run></hp:p>'
        edit = lambda index: [{"section": 0, "para_index": index, "old_text": "2월  26일", "new_text": "3월 5일"}]
        controls = ['<hp:pageHiding hidePageNum="1"/>', '<hp:newNum numType="PAGE" num="1"/>', '<hp:newNum numType="FIGURE" num="1"/>', '<hp:footNote/>', '<hp:fieldBegin type="MEMO"/>', '<hp:pageHiding/><hp:bookmark/>']
        self.write("양식.hwpx", [line(control) for control in controls])
        for index in (0, 1):
            self.call(source="양식.hwpx", output=f"날짜 {index}.hwpx", edits=edit(index))
            changed = self.read(f"날짜 {index}.hwpx", "Contents/section0.xml").findall(HP + "p")[index]
            self.assertEqual((words(changed), [item.tag for item in changed.iter() if item.tag in {HP + "pageHiding", HP + "newNum"}]), ("2027년  3월 5일 제출", [HP + ("pageHiding", "newNum")[index]]))
        for index in range(2, len(controls)):
            with self.subTest(control=controls[index]), self.assertRaisesRegex(ToolError, r'crosses.*\["2월 ", " 26일"\]'):
                self.contents(source="양식.hwpx", output="거절.hwpx", edits=edit(index))

    @calls("proposal_replace_paragraphs")
    def test_body_text_goes_in_as_a_logged_form_test_before_the_audit_passes(self):
        Workspace(self.root).create("과제", "순환수 펌프", "real", [])
        before = self.write("과제/output/양식.hwpx", [p("첫 절")], [p("가"), p("나", char="2"), p("작성란")])
        answer = self.call(source="과제/output/양식.hwpx", output="과제/output/시험.hwpx", section=1, para_index=2, expected_sha256=before, pilot_reason="줄 간격 시험",
                           paragraphs=[{"text": "첫 문단", "reference_para_index": -1}, {"text": "둘째 문단", "reference_para_index": 1}])
        new = self.read("과제/output/시험.hwpx")
        self.assertEqual([(words(item), item.find(HP + "run").get("charPrIDRef")) for item in new.iter(HP + "p")], [("가", "1"), ("나", "2"), ("첫 문단", "1"), ("둘째 문단", "2")])
        self.assertEqual((answer["input_gate"]["gate"], self.form_tests()), ("pilot", [("양식.hwpx", 2, "줄 간격 시험")]))

    @calls("proposal_replace_paragraphs_batch")
    def test_several_places_are_filled_at_once_as_a_form_test_and_freely_after_the_audit(self):
        project = self.example()
        before = self.write("과제/output/양식.hwpx", [p("첫 절")], [p("목표"), p("작성란 1"), p("내용"), p("작성란 2")])
        request = {"source": "과제/output/양식.hwpx", "section": 1, "expected_sha256": before,
                   "replacements": [{"para_index": 3, "paragraphs": [{"text": "내용 1", "reference_para_index": -1}, {"text": "내용 2", "reference_para_index": -1}]},
                                    {"para_index": 1, "paragraphs": [{"text": "목표 1", "reference_para_index": 0}]}]}
        self.call(output="과제/output/시험.hwpx", pilot_reason="칸 너비 시험", **request)
        self.assertEqual(self.form_tests(), [("양식.hwpx", 3, "칸 너비 시험")])
        self.assertTrue(audits.audit_project_cards(project)["passed"])
        self.assertEqual(self.call(output="과제/output/본문.hwpx", **request)["input_gate"], {"gate": "open"})
        self.assertEqual([words(item) for item in self.read("과제/output/본문.hwpx").iter(HP + "p")], ["목표", "목표 1", "내용", "내용 1", "내용 2"])

    @calls("proposal_edit_table_rows")
    def test_table_rows_are_exchanged_at_the_named_row(self):
        _, new = self.edit(hosted(table(GRID, 5)), hosted(table(GRID, 5)), rows(["품목", "수량"], ["펌프", "1"], ["밸브", "2"], ["배관", "3"], ["계", "6"]),
                           section=1, table_index=2, start_row=3, delete_count=1, rows=[["유량계", "4"], ["전력계", "5"]], reference_row=4)
        self.assertEqual(grid(list(new.iter(HP + "tbl"))[2]), [["품목", "수량"], ["펌프", "1"], ["밸브", "2"], ["유량계", "4"], ["전력계", "5"], ["계", "6"]])

    @calls("proposal_restructure_table")
    def test_a_row_inside_a_merged_cell_is_removed(self):
        answer, new = self.edit(hosted(table(GRID, 5)), section=1, table_index=0, operations=[{"op": "delete", "rows": [2]}])
        self.assertEqual((answer["rows_before"], answer["rows_after"]), (5, 4))
        self.assertEqual(grid(new.find(f".//{HP}tbl"))[1:3], [["주관", "가", "1"], ["다", "3"]])

    @calls("proposal_edit_equation")
    def test_the_named_equation_gets_its_new_script(self):
        def equation(script):
            return hosted(f"<hp:equation><hp:script>{script}</hp:script></hp:equation>")

        _, new = self.edit(equation("a over b"), equation("c"), equation("{TP} over {N}"), section=1, equation_index=2, old_script="{TP} over {N}", new_script="{TP} over {TP+FN}")
        self.assertEqual([node.text for node in new.iter(HP + "script")], ["a over b", "c", "{TP} over {TP+FN}"])

    @calls("proposal_format_table")
    def test_page_breaks_header_heights_and_position_of_a_table_change(self):
        inline = '<hp:pos treatAsChar="1"/>'
        _, new = self.edit(hosted(table([[cell(r, c, "값", height=2000) for c in range(3)] for r in range(3)], 3, zones=inline)),
                           section=1, table_index=0, page_break="TABLE", repeat_header=True, height_scale=1.5, fit_rows=[2], as_character=False)
        changed = new.find(f".//{HP}tbl")
        self.assertEqual((changed.get("pageBreak"), changed.get("repeatHeader"), changed.find(HP + "pos").get("treatAsChar")), ("TABLE", "1", "0"))
        self.assertEqual([row[0].find(HP + "cellSz").get("height") for row in changed.findall(HP + "tr")], ["3000", "3000", "1000"])

    @calls("proposal_clone_paragraphs")
    def test_a_repeated_block_is_copied_behind_the_named_paragraph(self):
        _, new = self.edit(*map(p, ("표지", "개요", "건별 작성", "내용", "합계", "끝")), section=1, from_para_index=2, to_para_index=3, after_para_index=4, first_text="건별", times=2)
        self.assertEqual([words(item) for item in new.iter(HP + "p")], ["표지", "개요", "건별 작성", "내용", "합계", "건별 작성", "내용", "건별 작성", "내용", "끝"])

    @calls("proposal_clone_table")
    def test_a_table_is_copied_into_a_cell_of_another(self):
        answer, new = self.edit(hosted(table(GRID, 5)), rows(["비고"]), rows(["시험 장비", "수량"]), section=1, table_index=2, first_text="시험 장비", times=2,
                                into_cell={"table_index": 0, "row": 4, "col": 1})
        outer = new.find(f".//{HP}tbl")
        self.assertEqual([len(list(item.iter(HP + "tbl"))) for item in outer.findall(HP + "tr")[4]], [0, 2, 0])
        self.assertEqual(answer["tables_added"], 2)

    @calls("proposal_format_paragraphs")
    def test_a_paragraph_gets_its_colour_and_alignment(self):
        _, new = self.edit(p("가"), p("연구 기간"), section=1, targets=[{"para_index": 1, "text_prefix": "연구", "char": {"text_color": "#123456"}, "para": {"align": "RIGHT"}}])
        first, second = new.iter(HP + "p")
        self.assertEqual((first.get("paraPrIDRef"), first.find(HP + "run").get("charPrIDRef")), ("3", "1"))
        self.assertEqual(self.style("charPr", second.find(HP + "run").get("charPrIDRef")).get("textColor"), "#123456")
        self.assertEqual(self.style("paraPr", second.get("paraPrIDRef")).find(HH + "align").get("horizontal"), "RIGHT")

    @calls("proposal_format_cells")
    def test_a_cell_gets_its_border_fill_and_alignment_and_loses_its_blank_line(self):
        padded = cell(1, 1, "25").replace("</hp:subList>", p("") + "</hp:subList>")
        answer, new = self.edit(hosted(table([[cell(0, c, "구분") for c in range(3)], [cell(1, 0, "값"), padded, cell(1, 2, "끝")]], 2)), section=1, table_index=0, cells=[{"row": 1, "col": 1}],
                                border={"type": "DOT", "sides": ["left"]}, fill_color="#FFEE00", align="CENTER", vert_align="TOP", drop_blank_lines=True)
        changed = new.findall(f".//{HP}tr")[1][1]
        fill = self.style("borderFill", changed.get("borderFillIDRef"))
        self.assertEqual([fill.find(HH + side + "Border").get("type") for side in ("left", "right")], ["DOT", "SOLID"])
        self.assertEqual([node.get("faceColor") for node in fill.iter() if node.tag.endswith("winBrush")], ["#FFEE00"])
        self.assertEqual(changed.find(HP + "subList").get("vertAlign"), "TOP")
        only, = changed.iter(HP + "p")
        self.assertEqual(self.style("paraPr", only.get("paraPrIDRef")).find(HH + "align").get("horizontal"), "CENTER")
        self.assertEqual((answer["cells_changed"], answer["blank_lines_dropped"]), (1, 1))

    @calls("proposal_set_header")
    def test_the_running_header_of_one_section_is_replaced(self):
        old = f'<hp:ctrl><hp:header id="9"><hp:subList>{p("옛 머리말")}</hp:subList></hp:header></hp:ctrl><hp:ctrl><hp:pageHiding hideHeader="1"/></hp:ctrl>'
        lead = '<hp:p id="1" paraPrIDRef="3"><hp:run charPrIDRef="1">{}<hp:t>본문</hp:t></hp:run></hp:p>'
        before = self.write("양식.hwpx", [lead.format(SECTION)], [lead.format(SECTION + old)])
        self.call(source="양식.hwpx", output="결과/새 양식.hwpx", text="가상 완성 예시", expected_sha256=before, sections=[1], font_size_pt=14, align="RIGHT", text_color="#0000FF",
                  show_on_hidden_pages=False, replace=True)
        self.assertEqual(len(list(self.read("결과/새 양식.hwpx", "Contents/section0.xml").iter(HP + "header"))), 0)
        new = self.read("결과/새 양식.hwpx")
        header, = new.iter(HP + "header")
        self.assertEqual((words(header), next(new.iter(HP + "pageHiding")).get("hideHeader")), ("가상 완성 예시", "1"))
        letters = self.style("charPr", next(header.iter(HP + "run")).get("charPrIDRef"))
        self.assertEqual((letters.get("height"), letters.get("textColor")), ("1400", "#0000FF"))
        self.assertEqual(self.style("paraPr", next(header.iter(HP + "p")).get("paraPrIDRef")).find(HH + "align").get("horizontal"), "RIGHT")

    @calls("proposal_audit_task_cards")
    def test_the_cards_of_a_project_open_its_input_gate(self):
        project = self.example()
        answer = self.call(project="과제")
        self.assertEqual((answer["passed"], (project / audits.STAMP_FILE).is_file()), (True, True))
        self.assertEqual(list(answer)[-3:], ["blocking", "checks", "tasks"])

    @calls("proposal_audit_final")
    def test_the_final_audit_reads_the_named_files_headings_and_waivers(self):
        project = self.example()
        body = [paragraph(line) for line in PLAN.splitlines() if line.strip()]
        # In the schedule these lines are plain; the audit refuses them in the research content, as results stated before the research.
        schedule = map(paragraph, ("4. 추진 일정", "1월: 공고 → 위탁기관 선정", "2월: 비교 → 시험 장비 선정", "3월: 심의 → 참여 기업 선정", "계측 보정비 8,000"))
        write_hwpx(project / "output/최종.hwpx", paragraph("3. 연구 내용"), *body, *schedule)
        write_hwpx(project / "sources/양식.hwpx", paragraph("3. 연구 내용"), label=False)
        write_text_pdf(project / "output/검수.pdf", [FRAME + text(60, 700, "Printed by another program.")])
        answer = self.call(project="과제", document="과제/output/최종.hwpx", pdf="과제/output/검수.pdf", template="과제/sources/양식.hwpx", start_heading="3. 연구 내용", end_heading="4. 추진 일정",
                           waivers=[{"rule": "pdf_of_another_version", "target": "pdf", "reason": "글자만 있는 시험용 PDF"}])
        self.assertEqual((answer["passed"], answer["document"], answer["pdf"], answer["template"], len(answer["tasks"])), (True, "최종.hwpx", "검수.pdf", "양식.hwpx", 2), answer["blocking"])
        self.assertEqual([item["reason"] for item in answer["waived"]], ["글자만 있는 시험용 PDF"])
        self.assertEqual(list(answer)[-4:], ["blocking", "waived", "checks", "tasks"])

    @calls("proposal_delete_blocks")
    def test_guidance_is_removed_and_counted(self):
        answer, new = self.edit(p("목표"), p("작성요령: 삭제 후 제출"), p("내용"), section=1, blocks=[{"para_index": 1, "old_text": "작성요령: 삭제 후 제출", "reason": "양식이 삭제를 지시함"}])
        self.assertEqual([words(item) for item in new.iter(HP + "p")], ["목표", "내용"])
        self.assertEqual(answer["paragraphs_deleted"], 1)

    @calls("proposal_move_page_reset")
    def test_the_first_numbered_page_moves_to_the_named_paragraph(self):
        first = p("요약").replace("<hp:t>", '<hp:ctrl><hp:newNum numType="PAGE" num="1"/></hp:ctrl><hp:t>')
        _, new = self.edit(p("표지"), p("제출문"), first, p("차례"), p("본문"), section=1, from_para_index=2, to_para_index=4)
        self.assertEqual([words(item) for item in new.iter(HP + "p") if item.find(f".//{HP}newNum") is not None], ["본문"])

    @calls("proposal_convert_document")
    def test_hancom_saves_a_copy_in_the_asked_format(self):
        (self.root / "계획서.hwp").write_text("가상 과제 개요", encoding="utf-8")
        with worker_in_process(FakeHancom()):
            answer = self.call(source="계획서.hwp", output="결과/검수.pdf", format="PDF")
        self.assertEqual((answer["format"], (self.root / "결과/검수.pdf").read_text(encoding="utf-8")), ("pdf", "가상 과제 개요"))

    @calls("proposal_prepare_print_copy")
    def test_a_two_up_form_gets_a_single_page_copy(self):
        settings = '<settings><config-item name="PrintMethod" type="short">4</config-item></settings>'
        answer, _ = self.edit(p("본문"), members=[("settings.xml", settings)], method=0)
        self.assertEqual((answer["previous_print_method"], self.read("결과/새 양식.hwpx", "settings.xml")[0].text), (4, "0"))

    @calls("proposal_audit_layout")
    def test_a_page_is_sparse_by_the_asked_share(self):
        # About a third of the page stays empty below the lower line, which the default share of 0.6 lets pass.
        write_text_pdf(self.root / "검수.pdf", [text(60, 700, "Upper line of the page.") + text(60, 320, "Lower line of the page.")])
        answer = self.call(path="검수.pdf", sparse_threshold=0.25, include_pages=True)
        self.assertEqual([item["kind"] for item in answer["candidates"]], ["sparse_page"])
        self.assertEqual([page["first_line"] for page in answer["pages"]], ["Upper line of the page."])

    @calls("proposal_audit_repetition")
    def test_copied_wording_is_counted_without_the_forms_own_sentences(self):
        fixed = "* 구매 비용이 큰 항목은 건별로 작성"
        filled = [["안내", fixed], ["필요성", "시험에 쓸 시료를 함께 마련함"], ["용도", "모든 조건의 기록을 같이 남김"], ["방법", "{number}번 장비로 압력을 잼"]]
        self.write("계획서.hwpx", *[[rows(*[[label, value.format(number=number)] for label, value in filled]) for number in (1, 2)]])
        self.write("양식.hwpx", [rows(["안내", fixed], ["필요성", ""])])
        answer = self.call(path="계획서.hwpx", template="양식.hwpx", min_chars=10, similarity=0.95, max_items=1)
        self.assertEqual((answer["min_chars"], answer["similarity"], answer["fixed_text_excluded"]), (10, 0.95, True))
        self.assertEqual((answer["groups"][0]["repeated_total"], len(answer["groups"][0]["repeated"])), (2, 1))

    @calls("proposal_insert_figures")
    def test_a_figure_of_the_workspace_replaces_its_marker(self):
        (self.root / "계획서.hwp").write_text("앞 [[그림 1]] 뒤", encoding="utf-8")
        (self.root / "figures").mkdir()
        (self.root / "figures/F01.png").write_bytes(png((40, 20), "navy"))
        with worker_in_process(FakeHancom()):
            answer = self.call(source="계획서.hwp", output="결과/그림.hwp", figures=[{"marker": "[[그림 1]]", "path": "figures/F01.png", "width_mm": 100, "height_mm": 50}])
        self.assertEqual(answer["pictures_inserted"], 1)
        self.assertEqual((self.root / "결과/그림.hwp").read_text(encoding="utf-8"), "앞 <F01.png 28346x14173 inline> 뒤")

    def picture(self):
        """A paragraph with a picture 160 mm wide and 80 mm high, and the members that hold its file."""
        frame = '<hp:orgSz width="45354" height="22677"/><hp:sz width="45354" height="22677"/>'
        return hosted(f'<hp:pic id="20"><hc:img xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" binaryItemIDRef="image1"/>{frame}</hp:pic>'), [
            ("Contents/content.hpf", '<m xmlns:o="http://www.idpf.org/2007/opf/"><o:item id="image1" href="BinData/image1.png" media-type="image/png" isEmbeded="1"/></m>'),
            ("BinData/image1.png", png((40, 20), "white"))]

    @calls("proposal_resize_figures")
    def test_a_figure_gets_a_new_width_and_keeps_its_shape(self):
        host, members = self.picture()
        _, new = self.edit(host, members=members, resizes=[{"member": "BinData/image1.png", "width_mm": 100}])
        self.assertEqual(new.find(f".//{HP}pic/{HP}sz").attrib, {"width": "28346", "height": "14173"})

    @calls("proposal_replace_figure_assets")
    def test_a_figure_file_is_exchanged_for_one_of_the_workspace(self):
        host, members = self.picture()
        (self.root / "figures").mkdir()
        (self.root / "figures/F01.png").write_bytes(png((80, 40), "navy"))
        (self.root / "old.png").write_bytes(members[1][1])
        self.edit(host, members=members, replacements=[{"member": "BinData/image1.png", "path": "figures/F01.png", "expected_asset_sha256": digest(self.root / "old.png")}])
        with zipfile.ZipFile(self.root / "결과/새 양식.hwpx") as archive:
            self.assertEqual(archive.read("BinData/image1.png"), (self.root / "figures/F01.png").read_bytes())

    @calls("proposal_render_pdf")
    def test_the_asked_pages_are_drawn_to_files_and_shown(self):
        write_text_pdf(self.root / "검수.pdf", [text(60, 700, f"Page {number}") for number in range(1, 5)])
        contents = self.contents(path="검수.pdf", output_dir="결과/쪽", start_page=2, count=2, dpi=72)
        self.assertEqual(sorted(path.name for path in (self.root / "결과/쪽").iterdir()), ["page-002.png", "page-003.png"])
        for number, note, image in zip((2, 3), contents[::2], contents[1::2], strict=True):
            drawn = self.root / f"결과/쪽/page-{number:03}.png"
            self.assertEqual(json.loads(note.text)["path"], str(drawn))
            with Image.open(drawn) as page, Image.open(BytesIO(base64.b64decode(image.data))) as shown:
                self.assertEqual((page.size, shown.size, shown.mode), ((595, 842), (595, 842), "P"))
                self.assertLess(max(high for _, high in ImageChops.difference(page.convert("RGB"), shown.convert("RGB")).getextrema()), 48)

    @calls("proposal_render_pdf")
    def test_a_word_left_in_red_is_still_red_in_the_chat(self):
        # Many pale shades as in a photograph: a palette made from the most frequent colours alone would turn the word brown.
        shades = b"".join(f"{0.4 + n % 16 / 30:.2f} {0.5 + n // 16 % 8 / 16:.2f} {0.5 + n // 128 / 16:.2f} rg {20 + n % 32 * 17} {100 + n // 32 * 17} 17 17 re f ".encode() for n in range(1024))
        write_text_pdf(self.root / "검수.pdf", [shades + b"1 0 0 rg " + text(60, 780, "Guidance", 9)])
        shown = Image.open(BytesIO(base64.b64decode(self.contents(path="검수.pdf", output_dir="쪽")[1].data))).convert("RGB")
        words = shown.crop((85, 80, 160, 100)).getcolors(10_000)
        self.assertTrue(any(red > 200 and green < 60 and blue < 60 for _, (red, green, blue) in words), words)

    @calls("proposal_render_pdf")
    def test_pages_too_large_for_one_answer_are_left_to_the_next_call(self):
        write_text_pdf(self.root / "검수.pdf", [text(60, 700, f"Page {number}") for number in range(1, 5)])
        with patch.object(results, "PICTURE_CHARACTERS", 100):
            contents = self.contents(path="검수.pdf", output_dir="쪽", start_page=2, count=3, dpi=72)
        self.assertEqual(([item.type for item in contents], json.loads(contents[-1].text)["next_page"]), (["text", "image", "text"], 3))
        self.assertEqual([path.name for path in (self.root / "쪽").iterdir()], ["page-002.png"])
        with self.assertRaisesRegex(ToolError, "No such file: 없음.pdf"):
            self.contents(path="없음.pdf", output_dir="다른 쪽")
        self.assertFalse((self.root / "다른 쪽").exists())


if __name__ == "__main__":
    unittest.main()
