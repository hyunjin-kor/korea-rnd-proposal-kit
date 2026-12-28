"""Deleting form-approved guidance blocks from a copy of a HWPX."""

import asyncio
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET
import zipfile

from korea_rnd_mcp import documents
from korea_rnd_mcp.server import create_server


NAMESPACES = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
REASON = "연구개발계획서 작성 후 작성 요령 표는 삭제"


def paragraph(text, attributes=""):
    return f'<hp:p{attributes}><hp:run charPrIDRef="1"><hp:t>{escape(text)}</hp:t></hp:run></hp:p>'


def table(identifier, text, inner=""):
    return (f'<hp:tbl id="{identifier}" rowCnt="1" colCnt="1"><hp:tr><hp:tc><hp:subList>{paragraph(text)}{inner}</hp:subList>'
            '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc></hp:tr></hp:tbl>')


def hosted(content, extra_text=""):
    return f'<hp:p><hp:run charPrIDRef="1">{content}<hp:t>{escape(extra_text)}</hp:t></hp:run></hp:p>'


def write_hwpx(path, *parts):
    body = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NAMESPACES}>{"".join(parts)}</hs:sec>'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Contents/section0.xml", body.encode("utf-8"))
    return path


def texts(path):
    root = ET.fromstring(zipfile.ZipFile(path).read("Contents/section0.xml"))
    return ["".join(t.text or "" for t in p.iter(HP + "t")) for p in root.iter(HP + "p")]


class DeleteBlocksTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.output = self.root / "out.hwpx"

    def source(self, *parts):
        path = write_hwpx(self.root / "in.hwpx", *parts)
        return path, sha256(path.read_bytes()).hexdigest()

    def rejected(self, source, digest, blocks, message):
        with self.assertRaisesRegex(ValueError, message):
            documents.delete_blocks(source, self.output, 0, blocks, digest)
        self.assertFalse(self.output.exists())

    def test_deletes_guidance_table_and_its_empty_host(self):
        source, digest = self.source(paragraph("제목"), hosted(table(1, "작성 요령 표")), paragraph("본문"), hosted(table(2, "입력 표")))
        report = documents.delete_blocks(source, self.output, 0, [{"table_index": 0, "first_text": "작성 요령", "reason": REASON}], digest)
        # 표를 품은 문단과 칸 안 문단이 같은 글자를 함께 보여 준다.
        self.assertEqual(texts(self.output), ["제목", "본문", "입력 표", "입력 표"])
        self.assertEqual((report["tables_deleted"], report["paragraphs_deleted"]), (1, 0))
        self.assertEqual(report["deleted"][0]["reason"], REASON)
        self.assertEqual(sha256(source.read_bytes()).hexdigest(), digest)
        self.assertFalse(report["rendered_verified"])

    def test_deletes_paragraph_only_when_text_matches(self):
        source, digest = self.source(paragraph("제목"), paragraph("※ 파란 안내"), paragraph("본문"))
        self.rejected(source, digest, [{"para_index": 1, "old_text": "다른 글", "reason": REASON}], "no longer matches")
        report = documents.delete_blocks(source, self.output, 0, [{"para_index": 1, "old_text": "※ 파란 안내", "reason": REASON}], digest)
        self.assertEqual(texts(self.output), ["제목", "본문"])
        self.assertEqual(report["paragraphs_deleted"], 1)

    def test_indices_refer_to_the_inspected_file_when_deleting_several(self):
        source, digest = self.source(paragraph("가"), paragraph("나"), hosted(table(1, "작성 요령 1")), paragraph("다"), hosted(table(2, "작성 요령 2")))
        blocks = [{"table_index": 1, "first_text": "작성 요령 2", "reason": REASON}, {"para_index": 1, "old_text": "나", "reason": REASON},
                  {"table_index": 0, "first_text": "작성 요령 1", "reason": REASON}]
        documents.delete_blocks(source, self.output, 0, blocks, digest)
        self.assertEqual(texts(self.output), ["가", "다"])

    def test_table_with_text_in_its_host_keeps_that_text(self):
        source, digest = self.source(hosted(table(1, "작성 요령"), "표 옆 글자"), paragraph("본문"))
        documents.delete_blocks(source, self.output, 0, [{"table_index": 0, "first_text": "작성 요령", "reason": REASON}], digest)
        self.assertEqual(texts(self.output), ["표 옆 글자", "본문"])

    def test_counts_page_break_removed_with_a_block(self):
        source, digest = self.source(paragraph("앞"), paragraph("안내", ' pageBreak="1"'), paragraph("뒤"))
        report = documents.delete_blocks(source, self.output, 0, [{"para_index": 1, "old_text": "안내", "reason": REASON}], digest)
        self.assertEqual(report["page_breaks_removed"], 1)

    def test_the_tool_answers_with_counts_and_does_not_repeat_the_request(self):
        root = self.output.parent
        source, digest = self.source(*(paragraph(f"안내 {number}") for number in range(150)), paragraph("본문"))
        blocks = [{"para_index": number, "old_text": f"안내 {number}", "reason": REASON} for number in range(150)]
        answer = asyncio.run(create_server(root).call_tool("proposal_delete_blocks", {
            "source": source.name, "output": "지움.hwpx", "section": 0, "blocks": blocks, "expected_sha256": digest}))
        text = getattr(answer, "content", answer)[0].text
        self.assertLess(len(text), 1500)
        self.assertEqual({key: value for key, value in json.loads(text).items() if key.endswith(("_deleted", "_cleared", "_removed"))},
                         {"paragraphs_deleted": 150, "tables_deleted": 0, "texts_cleared": 0, "page_breaks_removed": 0})

    def test_rejects_unsafe_targets(self):
        inner = hosted(table(2, "안쪽 표"))
        source, digest = self.source(hosted(table(1, "바깥 표", inner)), hosted("<hp:secPr/>", ""), paragraph("본문"))
        self.rejected(source, digest, [{"table_index": 1, "first_text": "안쪽", "reason": REASON}], "Nested tables")
        self.rejected(source, digest, [{"table_index": 0, "first_text": "다른 표", "reason": REASON}], 'the first text in it is "바깥 표')
        self.rejected(source, digest, [{"table_index": 0, "first_text": "", "reason": REASON}], 'the first text in it is "바깥 표')
        self.rejected(source, digest, [{"para_index": 3, "old_text": "안쪽 표", "reason": REASON}], "must keep one paragraph")
        self.rejected(source, digest, [{"para_index": 4, "old_text": "", "reason": REASON}], "")

    def test_a_guidance_line_leaves_a_cell_that_keeps_another_paragraph(self):
        cache = '<hp:linesegarray><hp:lineseg vertpos="0"/></hp:linesegarray>'
        value = paragraph("값").replace("</hp:p>", cache + "</hp:p>")
        source, digest = self.source(paragraph("제목"), hosted(table(1, "※ 안내", value + paragraph("※ 둘째 안내"))).replace("</hp:p>", cache + "</hp:p>"))
        guidance = [{"para_index": 2, "old_text": "※ 안내", "reason": REASON}, {"para_index": 4, "old_text": "※ 둘째 안내", "reason": REASON}]
        self.rejected(source, digest, [*guidance, {"para_index": 3, "old_text": "값", "reason": REASON}], "Block 2: A table cell must keep one paragraph")
        report = documents.delete_blocks(source, self.output, 0, guidance, digest)
        self.assertEqual((texts(self.output)[-1], report["paragraphs_deleted"]), ("값", 2))
        section = ET.fromstring(zipfile.ZipFile(self.output).read("Contents/section0.xml"))
        self.assertEqual(len(section.findall(f".//{HP}tc/{HP}subList/{HP}p")), 1)
        # What stays in the cell moved up and the row is lower, so the stored lines of neither may stay.
        self.assertEqual(list(section.iter(HP + "lineseg")), [])
        cleared = self.root / "글자만.hwpx"
        documents.delete_blocks(self.output, cleared, 0, [{"para_index": 2, "old_text": "값", "text_only": True, "reason": REASON}], report["output_sha256"])
        self.assertEqual(texts(cleared)[-1], "")

    def test_only_paragraphs_of_the_text_or_of_a_cell_are_deleted(self):
        note = f'<hp:ctrl><hp:footNote><hp:subList>{paragraph("각주")}</hp:subList></hp:footNote></hp:ctrl>'
        source, digest = self.source(hosted(note, "본문"), paragraph("끝"))
        self.rejected(source, digest, [{"para_index": 1, "old_text": "각주", "reason": REASON}], "text itself or of a table cell")

    def test_a_table_without_text_is_deleted_by_an_empty_first_text(self):
        source, digest = self.source(hosted(table(1, "")), paragraph("본문"))
        self.rejected(source, digest, [{"table_index": 0, "first_text": "표", "reason": REASON}], "holds no text")
        report = documents.delete_blocks(source, self.output, 0, [{"table_index": 0, "first_text": "", "reason": REASON}], digest)
        self.assertEqual(report["tables_deleted"], 1)

    def test_requires_reason_hash_and_unique_targets(self):
        source, digest = self.source(paragraph("가"), paragraph("나"))
        self.rejected(source, digest, [{"para_index": 0, "old_text": "가"}], "reason")
        self.rejected(source, digest, [{"para_index": 0, "old_text": "가", "reason": "  "}], "reason")
        self.rejected(source, "0" * 64, [{"para_index": 0, "old_text": "가", "reason": REASON}], "Source changed")
        self.rejected(source, digest, [{"para_index": 0, "old_text": "가", "reason": REASON}] * 2, "once")
        self.rejected(source, digest, [], "at least one block")

    def test_error_names_the_failing_block(self):
        source, digest = self.source(paragraph("가"), paragraph("나"), paragraph("다"))
        blocks = [{"para_index": 0, "old_text": "가", "reason": REASON}, {"para_index": 1, "old_text": "틀림", "reason": REASON}]
        self.rejected(source, digest, blocks, "Block 1:")

    def test_deletes_paragraph_with_line_break_but_not_control(self):
        broken = '<hp:p><hp:run charPrIDRef="1"><hp:t>안내<hp:lineBreak/>둘째 줄</hp:t></hp:run></hp:p>'
        control = '<hp:p><hp:run charPrIDRef="1"><hp:ctrl/><hp:t>제어 문단</hp:t></hp:run></hp:p>'
        source, digest = self.source(paragraph("앞"), broken, control)
        text = documents._paragraph_text(ET.fromstring(zipfile.ZipFile(source).read("Contents/section0.xml")).findall(HP + "p")[1])[0]
        self.rejected(source, digest, [{"para_index": 2, "old_text": "제어 문단", "reason": REASON}], "cannot be deleted")
        documents.delete_blocks(source, self.output, 0, [{"para_index": 1, "old_text": text, "reason": REASON}], digest)
        self.assertEqual(texts(self.output), ["앞", "제어 문단"])

    def test_section_keeps_a_paragraph(self):
        source, digest = self.source(paragraph("하나"))
        self.rejected(source, digest, [{"para_index": 0, "old_text": "하나", "reason": REASON}], "at least one paragraph")


if __name__ == "__main__":
    unittest.main()
