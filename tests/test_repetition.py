"""Read-only audit of copied wording across tables filled from one form."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape
import zipfile

from korea_rnd_mcp import documents
from korea_rnd_mcp.__main__ import main


NAMESPACES = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
COPIED = "각 3회×8시간 노출로 총 648시간 시험에 필요한 시료 기록을 확보함."
LABEL = "구입 필요성"


def paragraph(text):
    return f'<hp:p><hp:run><hp:t>{escape(text)}</hp:t></hp:run></hp:p>'


def table(identifier, rows):
    cells = []
    for row, values in enumerate(rows):
        tcs = "".join(f'<hp:tc><hp:subList>{paragraph(value)}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
                      f'<hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>' for col, value in enumerate(values))
        cells.append(f"<hp:tr>{tcs}</hp:tr>")
    return f'<hp:p><hp:run><hp:tbl id="{identifier}">{"".join(cells)}</hp:tbl></hp:run></hp:p>'


def document(*parts):
    return f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NAMESPACES}>{"".join(parts)}</hs:sec>'.encode("utf-8")


def write_hwpx(path, *parts):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Contents/section0.xml", document(*parts))
    return path


def form_table(identifier, first, second):
    return table(identifier, [[LABEL, first], ["주요 용도", second]])


class RepetitionAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def test_captured_output_survives_a_korean_code_page(self):
        copied = "오차 예산 22 µm 가운데 열변위 몫 9 µm를 만족하는지 시험으로 확인한다."
        source = write_hwpx(self.directory / "micro.hwpx", form_table("1", copied, "냉각수 온도를 바꾸며 열변위를 재는 시험에 투입한다."),
                            form_table("2", copied, "주축 회전수를 바꾸며 진동을 재는 시험에 투입한다."))
        for encoding in ("cp949", "cp1252"):
            result = subprocess.run([sys.executable, "-m", "korea_rnd_mcp", "audit-repetition", str(source)], capture_output=True,
                                    env={**os.environ, "PYTHONUTF8": "0", "PYTHONIOENCODING": encoding})
            self.assertEqual(result.returncode, 0, result.stderr.decode("ascii", "replace")[-300:])
            self.assertEqual(json.loads(result.stdout.decode(encoding))["groups"][0]["repeated"][0]["text"], copied)

    def test_copied_numbers_and_renamed_cells_are_reported_without_writing(self):
        source = write_hwpx(
            self.directory / "filled.hwpx",
            form_table("1", COPIED, "100 kW 후보 비교 시험에 투입할 냉매의 초기충전과 회수 시료를 확보한다."),
            form_table("2", COPIED, "500 kW 통합 시험에 투입할 냉매의 초기충전과 회수 시료를 확보한다."),
            form_table("3", "장기운전의 누설량을 질량수지로 산정하는 데 필요한 재고를 확보함.", "교체 작업의 정비시간을 가동률 계산에 반영하기 위한 부품을 확보함."),
        )
        before = sha256(source.read_bytes()).hexdigest()
        report = documents.audit_repetition(source)
        self.assertEqual(sha256(source.read_bytes()).hexdigest(), before)
        self.assertEqual([path.name for path in self.directory.iterdir()], ["filled.hwpx"])
        self.assertEqual((report["content_review"], report["fixed_text_excluded"]), ("pending", False))
        self.assertEqual(len(report["groups"]), 1)
        group = report["groups"][0]
        self.assertEqual(group["sentence_count"], 6)
        self.assertEqual(group["repeated_sentences"], 2)
        self.assertEqual(group["repeat_ratio"], round(2 / 6, 3))
        self.assertEqual((group["long_cells"], group["copied_cells"]), (6, 4))
        copied = group["repeated"][0]
        self.assertEqual((copied["text"], copied["tables"], copied["has_number"], copied["in_all_tables"]), (COPIED, 2, True, False))
        renamed = group["near_duplicates"][0]
        self.assertEqual((renamed["row"], renamed["col"], renamed["pairs"]), (1, 1, 1))
        self.assertGreaterEqual(renamed["ratio"], 0.8)
        self.assertEqual(len(renamed["para_indexes"]), 2)
        # Reported positions are the ones the edit tool takes.
        inspected = documents.inspect_document(source)["sections"][0]["paragraphs"]
        self.assertEqual(inspected[copied["places"][0]["para_index"]]["text"], COPIED)
        self.assertEqual(inspected[renamed["examples"][0]["para_index"]]["text"], renamed["examples"][0]["text"])

    def test_rewritten_cells_leave_no_candidates(self):
        source = write_hwpx(
            self.directory / "rewritten.hwpx",
            form_table("1", "2후보를 같은 경계에서 비교하려면 후보별 충전 시료가 각각 필요함.", "제조사 운전영역 자료가 있는 후보만 충전하여 후보선정표를 작성함."),
            form_table("2", "선정 냉매로 통합시제품을 충전하고 대체후보는 대조 시료로 제한함.", "누설·내압 검사를 마친 뒤에만 충전하고 질량대장을 이어서 관리함."),
        )
        report = documents.audit_repetition(source)
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["groups_checked"], 1)

    def test_template_excludes_form_fixed_sentences(self):
        fixed = "* 연차별 동일항목의 구매비용이 2천만원 이상인 경우 건별로 작성"
        source = write_hwpx(
            self.directory / "filled.hwpx",
            table("1", [[fixed, ""], [LABEL, "2후보를 같은 경계에서 비교하려면 후보별 충전 시료가 각각 필요함."]]),
            table("2", [[fixed, ""], [LABEL, "누설·내압 검사를 마친 뒤에만 충전하고 질량대장을 이어서 관리함."]]),
        )
        blank = write_hwpx(self.directory / "blank.hwpx", table("9", [[fixed, ""], [LABEL, ""]]))
        counted = documents.audit_repetition(source)
        self.assertEqual(counted["groups"][0]["repeated"][0]["text"], fixed)
        self.assertTrue(counted["groups"][0]["repeated"][0]["in_all_tables"])
        excluded = documents.audit_repetition(source, blank)
        self.assertTrue(excluded["fixed_text_excluded"])
        self.assertEqual(excluded["template_sha256"], sha256(blank.read_bytes()).hexdigest())
        self.assertEqual(excluded["groups"], [])

    def test_only_same_shaped_tables_are_compared(self):
        source = write_hwpx(
            self.directory / "shapes.hwpx",
            table("1", [[LABEL, COPIED], ["용도", "a"]]),
            table("2", [[LABEL, COPIED, "추가 열"], ["용도", "a", "b"]]),
            table("3", [[COPIED]]),
            table("4", [[COPIED]]),
        )
        report = documents.audit_repetition(source)
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["groups_checked"], 0)

    def test_review_notes_are_found_but_ordinary_sentences_are_not(self):
        source = write_hwpx(
            self.directory / "notes.hwpx",
            paragraph("8-3 재료구입의 동일 건 20,000천원과 일치한다. 단가는 가상 견적이다."),
            paragraph("연 20,000천원은 별첨 8과 일치함."),
            paragraph("계량 결과를 대조 완료."),
            paragraph("오류수정 완료 후 결과파일을 인수한다."),
            paragraph("구매검수 완료 후 설치한다."),
            paragraph("예측값과 측정값이 일치하는지 확인한다."),
        )
        report = documents.audit_repetition(source)
        self.assertEqual([note["para_index"] for note in report["review_notes"]], [0, 1, 2])
        self.assertEqual(report["review_notes_total"], 3)
        self.assertEqual(report["review_notes"][0]["text"], "8-3 재료구입의 동일 건 20,000천원과 일치한다.")

    def test_lists_are_limited_but_totals_stay_complete(self):
        sentences = [f"{n}번 항목의 시험 시료와 기록을 건별로 관리하는 동일한 문장임." for n in range(1, 6)]
        rows = [[LABEL, sentence] for sentence in sentences]
        source = write_hwpx(self.directory / "many.hwpx", table("1", rows), table("2", rows))
        group = documents.audit_repetition(source, max_items=2)["groups"][0]
        self.assertEqual((group["repeated_total"], len(group["repeated"])), (5, 2))
        self.assertEqual(group["repeated_sentences"], 10)

    def test_invalid_requests_are_rejected(self):
        source = write_hwpx(self.directory / "ok.hwpx", paragraph("본문"))
        text = self.directory / "note.txt"
        text.write_text("x", encoding="utf-8")
        for arguments in ({"source": text}, {"source": self.directory / "missing.hwpx"},
                          {"source": source, "template": text}, {"source": source, "min_chars": 1}, {"source": source, "similarity": 0.1}, {"source": source, "max_items": 0}):
            with self.assertRaises(ValueError):
                documents.audit_repetition(**arguments)

    def test_command_prints_the_same_report(self):
        fixed, second = "* 구매 비용이 큰 항목은 건별로 상세히 작성", "모든 온도 조건의 시험 기록을 같은 양식으로 남김"
        source = write_hwpx(self.directory / "filled.hwpx", *(table(name, [[LABEL, COPIED], ["안내", fixed], ["방법", second]]) for name in ("1", "2")))
        template = write_hwpx(self.directory / "blank.hwpx", table("1", [["안내", fixed]]))
        output = StringIO()
        with patch("sys.argv", ["korea_rnd_mcp", "audit-repetition", str(source), "--min-chars", "20", "--similarity", "0.95", "--max-items", "1", "--template", str(template)]), redirect_stdout(output):
            main()
        report = json.loads(output.getvalue())
        self.assertEqual((report["min_chars"], report["similarity"], report["fixed_text_excluded"]), (20, 0.95, True))
        self.assertEqual((report["groups"][0]["repeated_total"], [item["text"] for item in report["groups"][0]["repeated"]]), (2, [COPIED]))


if __name__ == "__main__":
    unittest.main()
