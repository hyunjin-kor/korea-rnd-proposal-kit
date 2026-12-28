"""Task cards, the budget ledger, the input gate and the final audit, against the public example and known defects."""

from copy import deepcopy
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import unicodedata
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
import zipfile

import pypdfium2 as pdfium

from korea_rnd_mcp import audits, documents
from korea_rnd_mcp.workspace import Workspace
from tests.test_pdf_output import smaller, text as pdf_text, write_text_pdf

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = (ROOT / "examples/task-depth-example.md").read_text(encoding="utf-8")
CARDS = json.loads(re.search(r"```json task-cards\n(.*?)```", EXAMPLE, re.S)[1])
BUDGET = json.loads(re.search(r"```json budget\n(.*?)```", EXAMPLE, re.S)[1])
PLAN = re.search(r"```text plan\n(.*?)```", EXAMPLE, re.S)[1]
REVIEW = "검토자: 자기\n\n| 카드 ID | 과업 | 판정 |\n|---|---|---|\n" + "\n".join(f"| {card['id']} | {card['title']} | 수행과 판정 연결됨 |" for card in CARDS["cards"])
THIN = "\n".join(f"o {card['title']}: 현장 자료를 분석하여 기준을 정하고 다음 과업에 인계함." for card in CARDS["cards"])
NAMESPACES = 'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
HEADER = ('<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"><hh:charPr id="1" textColor="#000000"/><hh:charPr id="2" textColor="#FF0000"/>'
          '<hh:charPr id="3" textColor="#0000FF"/></hh:head>')
LABEL_RUN = ('<hp:ctrl><hp:header id="1"><hp:subList><hp:p><hp:run><hp:t>가상 데이터로 작성한 완성 예시 · 실제 제출용 아님</hp:t></hp:run></hp:p></hp:subList></hp:header></hp:ctrl>')


def paragraph(text, char="1"):
    return f'<hp:p><hp:run charPrIDRef="{char}"><hp:t>{escape(text)}</hp:t></hp:run></hp:p>'


def runs(*pieces):
    """One paragraph of several runs: (text, charPrIDRef) pairs."""
    return "<hp:p>" + "".join(f'<hp:run charPrIDRef="{char}"><hp:t>{escape(text)}</hp:t></hp:run>' for text, char in pieces) + "</hp:p>"


def table(rows, char="1"):
    body = "".join("<hp:tr>" + "".join(
        f'<hp:tc><hp:subList>{paragraph(text, char)}</hp:subList><hp:cellAddr rowAddr="{r}" colAddr="{c}"/><hp:cellSpan rowSpan="1" colSpan="1"/></hp:tc>'
        for c, text in enumerate(row)) + "</hp:tr>" for r, row in enumerate(rows))
    return f'<hp:p><hp:run charPrIDRef="1"><hp:tbl rowCnt="{len(rows)}" colCnt="{len(rows[0])}">{body}</hp:tbl></hp:run></hp:p>'


def write_hwpx(path, *parts, label=True):
    lead = f'<hp:p><hp:run charPrIDRef="1">{LABEL_RUN if label else ""}<hp:t>표지</hp:t></hp:run></hp:p>'
    body = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {NAMESPACES}>{lead}{"".join(parts)}</hs:sec>'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("Contents/section0.xml", body.encode("utf-8"))
        archive.writestr("Contents/header.xml", HEADER.encode("utf-8"))
    return path


def rules(findings, severity=None):
    return {f["rule"] for f in findings if severity is None or f["severity"] == severity}


def body_parts(text=PLAN):
    lines = [line for line in text.splitlines() if line.strip()]
    return [paragraph("2-2. 연구개발 목표 및 내용")] + [paragraph(line) for line in lines] + [paragraph("2-3. 연구개발과제 수행일정")]


def write_work_files(project, plan=PLAN):
    """Fill a fictional project with the public example, the way the input gate wants its files."""
    for name in audits.REQUIRED_BEFORE_INPUT + ("FIELD_MAP.md", audits.HANDOFF_FILE):
        (project / name).write_text(plan if name == "PLAN.md" else REVIEW if name == "DEPTH_REVIEW.md" else f"작성한 {name}", encoding="utf-8")
    (project / audits.CARDS_FILE).write_text(json.dumps(CARDS, ensure_ascii=False), encoding="utf-8")
    (project / audits.BUDGET_FILE).write_text(json.dumps(BUDGET, ensure_ascii=False), encoding="utf-8")


class CardTests(unittest.TestCase):
    def test_public_example_passes(self):
        self.assertEqual(rules(audits.audit_cards(CARDS, "fictional"), "block"), set())

    def missing(self, slot):
        data = deepcopy(CARDS)
        del data["cards"][0][slot]
        return rules(audits.audit_cards(data, "fictional"), "block")

    def test_each_required_slot_is_enforced(self):
        for slot in ("decision", "hard_part", "limits", "inputs", "method", "criteria", "failure", "owner", "period", "outputs", "handoff", "alternatives"):
            self.assertIn("missing_slot", self.missing(slot), slot)

    def test_conditions_or_variables_are_required(self):
        data = deepcopy(CARDS)
        del data["cards"][0]["fixed_conditions"], data["cards"][0]["variables"]
        self.assertIn("missing_slot", rules(audits.audit_cards(data), "block"))

    def test_one_line_method_is_thin(self):
        data = deepcopy(CARDS)
        data["cards"][0]["method"] = ["자료를 분석함"]
        self.assertIn("thin_method", rules(audits.audit_cards(data), "block"))

    def test_slogan_method_is_flagged_for_review(self):
        data = deepcopy(CARDS)
        data["cards"][0]["method"][0] = "운전 방식을 고도화"
        self.assertIn("vague_method", rules(audits.audit_cards(data), "check"))

    def test_numbered_title_is_refused(self):
        data = deepcopy(CARDS)
        data["cards"][0]["title"] = "WP1"
        self.assertIn("bad_title", rules(audits.audit_cards(data), "block"))

    def test_failure_needs_condition_and_action(self):
        data = deepcopy(CARDS)
        data["cards"][0]["failure"] = [{"if": "미달"}]
        self.assertIn("failure_without_action", rules(audits.audit_cards(data), "block"))

    def test_criterion_needs_a_measurable_value(self):
        data = deepcopy(CARDS)
        data["cards"][1]["criteria"] = [{"text": "오차가 충분히 작음"}]
        self.assertIn("criterion_without_number", rules(audits.audit_cards(data), "block"))

    def test_kpi_targets_must_match(self):
        data = deepcopy(CARDS)
        data["kpis"][0]["targets"]["1"] = 4
        self.assertIn("kpi_value_mismatch", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["cards"][0]["criteria"][0].pop("kpi")
        self.assertIn("kpi_uncovered", rules(audits.audit_cards(data), "block"))

    def test_handoff_target_must_exist(self):
        data = deepcopy(CARDS)
        data["cards"][1]["handoff"][0]["to"] = "없는 과업"
        self.assertIn("unknown_handoff_target", rules(audits.audit_cards(data), "block"))

    def test_handoff_after_the_receiver_ends_is_refused(self):
        data = deepcopy(CARDS)
        data["cards"][1]["period"] = "2026.06~2027.01"
        self.assertIn("handoff_after_receiver_ends", rules(audits.audit_cards(data), "block"))
        data["cards"][1]["handoff"][0]["at"] = "2026.08"
        self.assertNotIn("handoff_after_receiver_ends", rules(audits.audit_cards(data)))

    def test_an_input_after_the_start_is_questioned(self):
        late = [f for f in audits.audit_cards(CARDS) if f["rule"] == "input_arrives_after_start"]
        self.assertEqual([(f["severity"], f["target"]) for f in late], [("check", "Y1-DEV-01")])
        self.assertIn("2026.08", late[0]["detail"])
        data = deepcopy(CARDS)
        data["cards"][0]["period"] = "2026.08~2026.11"
        self.assertNotIn("input_arrives_after_start", rules(audits.audit_cards(data)))

    def test_alternatives_on_every_task_is_questioned(self):
        data = deepcopy(CARDS)
        data["cards"] = [{**deepcopy(card), "id": f"{card['id']}-{n}", "title": f"{card['title']} {n}", "alternatives": deepcopy(CARDS["cards"][0]["alternatives"])} for n in range(3) for card in CARDS["cards"]]
        self.assertIn("alternatives_everywhere", rules(audits.audit_cards(data), "check"))

    def test_candidates_must_share_the_axes(self):
        data = deepcopy(CARDS)
        del data["cards"][0]["alternatives"]["candidates"][1]["values"]["비교 단위 수"]
        self.assertIn("comparison_not_on_common_axes", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["cards"][0]["alternatives"] = [{"name": "가", "reject_if": "나"}, {"name": "다", "reject_if": "라"}]
        self.assertIn("bad_comparison", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        del data["cards"][0]["alternatives"]["if_none_left"]
        self.assertIn("bad_comparison", rules(audits.audit_cards(data), "block"))

    def test_choice_needs_its_data_and_uses_its_axes(self):
        data = deepcopy(CARDS)
        del data["cards"][0]["alternatives"]["selection_data"]
        self.assertIn("bad_comparison", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["cards"][0]["alternatives"]["axes"].append("추가 비용")
        for item in data["cards"][0]["alternatives"]["candidates"]:
            item["values"]["추가 비용"] = "0천원"
        self.assertIn("axis_not_used", rules(audits.audit_cards(data), "check"))
        data = deepcopy(CARDS)
        data["cards"][0]["alternatives"]["selection_data"] = data["cards"][0]["criteria"][0]["sample"]
        self.assertIn("selection_same_as_judgement", rules(audits.audit_cards(data), "check"))

    def test_tests_cannot_consume_more_than_is_made(self):
        data = deepcopy(CARDS)
        del data["supply"]
        self.assertIn("no_supply_ledger", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["supply"][0]["used"][0]["count"] = 500
        self.assertIn("supply_short", rules(audits.audit_cards(data), "block"))
        data["supply"][0]["used"][0]["card"] = "없는 과업"
        self.assertIn("bad_supply", rules(audits.audit_cards(data), "block"))

    def test_template_wording_is_flagged(self):
        cards = [{"id": str(n), "title": f"과업제목{n}번"} for n in range(6)]
        lines = []
        for n in range(6):
            lines += [f"□ 과업제목{n}번", f"o 항목 {n}번은 측정 조건이 달라 비교가 어려운 점임", "- 가", "- 나"]
        self.assertIn("plan_repeated_phrase", rules(audits.audit_text_against_cards(lines, cards, "plan", "real")[0], "check"))

    def test_a_fixed_sentence_frame_is_refused_but_one_shared_label_is_not(self):
        cards = [{"id": str(n), "title": f"과업제목{n}번"} for n in range(6)]
        frame = ["□ 과업제목{n}번", "o 합격 기준은 치수 {n} 이하이며 측정한 값임", "- 고정 조건은 온도 {n}도로 두고 시험함", "o 이 과업에서 방식 {n}을 고르는 일을 맡음"]
        lines = [line.format(n=n) for n in range(6) for line in frame]
        self.assertIn("plan_stamped_openings", rules(audits.audit_text_against_cards(lines, cards, "plan", "real")[0], "block"))
        one_label = [line for n in range(6) for line in (f"□ 과업제목{n}번", "- 담당은 [확인필요] 책임자가 맡아 수행함", f"o 방식{n}의 고유한 문제를 먼저 풀어 설명함", f"- 측정{n}의 조건을 따로 정해 비교함")]
        self.assertNotIn("plan_stamped_openings", rules(audits.audit_text_against_cards(one_label, cards, "plan", "real")[0], "block"))

    def test_tie_path_is_required(self):
        data = deepcopy(CARDS)
        del data["cards"][0]["alternatives"]["if_tied"]
        self.assertIn("bad_comparison", rules(audits.audit_cards(data), "block"))

    def test_several_pass_rules_need_named_failure_paths(self):
        data = deepcopy(CARDS)
        card = data["cards"][1]
        card["criteria"].append({"text": "교정 기한 경과 계측기 0대", "value": 0, "unit": "대", "condition": "전수 점검", "sample": "계측기 전수"})
        self.assertIn("failure_without_target", rules(audits.audit_cards(data), "block"))
        card["failure"][0]["criterion"] = 0
        [found] = [item for item in audits.audit_cards(data) if item["rule"] == "criterion_without_failure_path"]
        self.assertEqual(found["severity"], "block")
        self.assertIn('Add a failure entry with "criterion": 1 ', found["detail"])

    def test_target_step_needs_its_means(self):
        data = deepcopy(CARDS)
        del data["kpis"][0]["raised_by"]
        self.assertIn("target_step_without_means", rules(audits.audit_cards(data), "block"))
        missing = audits.audit_stage_gates({"kpis": [{"id": "K1", "raised_by": {"2": "터보 압축기 임펠러 교체"}}]}, ["본문"], "plan")
        self.assertIn("plan_missing_target_means", rules(missing, "block"))

    def test_multi_year_plans_need_stage_gates(self):
        data = deepcopy(CARDS)
        data["years"] = [1, 2]
        data["coverage_exempt"] = [{"year": 2, "org": "개발 기능", "reason": "예시"}, {"year": 2, "org": "현장 기능", "reason": "예시"}]
        self.assertIn("no_stage_gate", rules(audits.audit_cards(data), "block"))
        data["stage_gates"] = [{"year": 1, "rule": "변동계수 5% 이하", "if_missed": "적용 범위 축소"}]
        self.assertNotIn("no_stage_gate", rules(audits.audit_cards(data)))
        self.assertIn("plan_missing_stage_gate", rules(audits.audit_stage_gates({"stage_gates": [{"year": 1, "rule": "전혀 다른 조건 문구"}]}, ["본문"], "plan")))
        # A condition written only as a number still has to appear in the text.
        self.assertIn("plan_missing_stage_gate", rules(audits.audit_stage_gates({"stage_gates": [{"year": 1, "rule": "≤ 25 µm"}]}, ["본문"], "plan")))
        self.assertEqual(audits.audit_stage_gates({"stage_gates": [{"year": 1, "rule": "≤ 25 µm"}]}, ["열변위는 25 µm 이하다."], "plan"), [])

    def test_selection_rule_that_repeats_the_pass_rule_is_questioned(self):
        data = deepcopy(CARDS)
        data["cards"][0]["alternatives"]["select_rule"] = "변동계수 5% 이하인 안"
        self.assertIn("rule_reuses_pass_criterion", rules(audits.audit_cards(data), "check"))

    def test_every_pass_rule_needs_a_path_and_an_end(self):
        data = deepcopy(CARDS)
        del data["cards"][1]["failure"][0]["still_failing"]
        self.assertIn("failure_without_escalation", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["cards"][0]["criteria"].append({"text": "제외 구간 10% 이하", "condition": "6개월", "sample": "전 구간"})
        self.assertIn("criterion_without_failure_path", rules(audits.audit_cards(data), "block"))
        self.assertIn('"criterion": 1 (', next(f["detail"] for f in audits.audit_cards(data) if f["rule"] == "criterion_without_failure_path"))
        data["cards"][0]["failure"].append({"criterion": 1, "if": "넘음", "then": "재측정", "still_failing": "범위 축소"})
        self.assertNotIn("criterion_without_failure_path", rules(audits.audit_cards(data)))

    def test_years_and_numbers_may_be_typed_as_text(self):
        plain = audits.audit_cards(CARDS)
        data = deepcopy(CARDS)
        data["years"] = [f"{year}차년도" for year in data["years"]]
        for card in data["cards"]:
            card["year"] = str(card["year"])
            for item in card["criteria"]:
                if item.get("value") is not None:
                    item["value"] = f"{item['value']:,}"
        for kpi in data["kpis"]:
            kpi["targets"] = {f"{year}차년도": f"{value} 이하" for year, value in kpi["targets"].items()}
            kpi["raised_by"] = {f"{year}차년도": means for year, means in kpi.get("raised_by", {}).items()}
        self.assertEqual(audits.audit_cards(data), plain)

    def test_periods_are_read_in_the_forms_people_write(self):
        april, december = (2026, 4), (2026, 12)
        for text in ("2026.04~2026.12", "2026.04~12", "2026. 4. 1. ~ 12. 31.", "2026.04.01~12.31", "2026-04-01~12-31", "2026.04-12", "2026년 4월부터 12월까지", "2026년 4월 1일 ~ 12월 31일", "'26.4.1~12.31",
                     "26.04~26.12", "2026.04부터 9개월", "2026.04~9개월", "2026년 1차년도 4~12월", "1차년도(2026.04~2026.12)", "2026년 2분기~4분기", "2026.2Q~2026.4Q", "2026년 4월~12월(9개월)"):
            self.assertEqual(audits._period(text), (april, december), text)
        for text, begin, end in (("2026.11~02", (2026, 11), (2027, 2)), ("2026.11~익년 2월", (2026, 11), (2027, 2)), ("2026년 하반기", (2026, 7), december), ("2026년 3분기", (2026, 7), (2026, 9)),
                                 ("2026년 4월, 6월, 9월", april, (2026, 9)), ("2026.04", april, april), ("2026-04-12", april, april), ("2026. 4. 1. ~ 30.", april, april), ("2026년 4월 10대", april, april),
                                 ("2026.04~2026.06, 2026.09", april, (2026, 9)), ("24개월(2026.04~2028.03)", april, (2028, 3))):
            self.assertEqual(audits._period(text), (begin, end), text)
        # What a period does not say is left open instead of guessed.
        for text, begin, end in (("2026.04~계속", april, None), ("2026년 4월 이후", april, None), ("2026.4.1~10", april, None), ("2026년 12월까지", None, december),
                                 ("착수 후 3개월", None, None), ("1차년도 3개월", None, None), ("2026년", None, None), ("", None, None), (None, None, None)):
            self.assertEqual(audits._period(text), (begin, end), text)

    def test_periods_in_months_of_the_project_or_a_plan_year_compare_with_their_own_kind(self):
        for text, begin, end in (("M3~M9", (0, 3), (0, 9)), ("M10 ~ 12", (0, 10), (0, 12)), ("M4", (0, 4), (0, 4)), ("1차년도 1~2개월", (1, 1), (1, 2)), ("2차 연도 3개월~9개월", (2, 3), (2, 9))):
            self.assertEqual(audits._period(text), (begin, end), text)
        for one, other, later in (("M9", "M3", True), ("M3", "M9", False), ("2차년도 1~2개월", "1차년도 3~9개월", True), ("2026.04", "M9", False), ("M9", "2026.04", False), ("2차년도 1~2개월", "M3", False), ("착수 후", "M3", False)):
            self.assertEqual(audits._later(audits._period(one)[0], audits._period(other)[0]), later, (one, other))
        self.assertEqual([audits._month_name(month) for month in ((2026, 4), (0, 9), (2, 3))], ["2026.04", "M9", "month 3 of year 2"])
        data = deepcopy(CARDS)
        for card in data["cards"]:
            card["period"] = "착수 후 3개월"
            for row in card.get("handoff") or []:
                row.pop("at", None)
        found = [f for f in audits.audit_cards(data) if f["rule"] in {"period_not_read", "input_arrives_after_start", "handoff_after_receiver_ends"}]
        self.assertEqual([(f["severity"], f["rule"]) for f in found], [("check", "period_not_read")])
        self.assertIn(CARDS["cards"][0]["id"], found[0]["detail"])
        self.assertNotIn("period_not_read", rules(audits.audit_cards(CARDS)))

    def test_a_handoff_date_with_the_year_written_once_is_compared(self):
        data = deepcopy(CARDS)
        giver = next(card for card in data["cards"] if any(row.get("to") == "Y1-DEV-01" for row in card["handoff"]))
        for row in giver["handoff"]:
            row.pop("at", None)
        receiver = next(card for card in data["cards"] if card["id"] == "Y1-DEV-01")
        receiver["period"] = "2026. 9. 1. ~ 11. 30."
        for period, rule in (("2026. 3. 1. ~ 8. 31.", None), ("2026. 3. 1. ~ 10. 31.", "input_arrives_after_start"), ("2026. 3. 1. ~ 12. 31.", "handoff_after_receiver_ends")):
            giver["period"] = period
            self.assertEqual(rules(audits.audit_cards(data)) & {"input_arrives_after_start", "handoff_after_receiver_ends"}, {rule} - {None}, period)

    def test_a_repeated_kpi_id_is_refused(self):
        data = deepcopy(CARDS)
        data["kpis"].insert(0, {"id": data["kpis"][0]["id"], "name": "아무 과업도 재지 않는 지표", "targets": {"1": 99}})
        self.assertIn(("duplicate_id", data["kpis"][0]["id"]), [(f["rule"], f["target"]) for f in audits.audit_cards(data)])

    def test_supply_counts_are_read_with_their_unit_and_refused_without_a_number(self):
        def supply(made, *used):
            data = deepcopy(CARDS)
            data["supply"] = [{"item": "병행 측정 표본", "made_by": "Y1-SITE-01", "made": made, "used": list(used)}]
            return {f["rule"] for f in audits.audit_cards(audits._normalized(data)) if f["target"] == "병행 측정 표본"}
        one, two = {"card": "Y1-SITE-01", "count": "300개"}, {"card": "Y1-DEV-01", "count": 300}
        self.assertEqual(supply("400개", one, two), {"supply_short"})
        self.assertEqual(supply("600개", one, two), set())
        for loose in ("Y1-SITE-01", {"card": "Y1-SITE-01"}, {"card": "Y1-SITE-01", "count": "여러 개"}):
            self.assertEqual(supply(400, loose), {"bad_supply"}, loose)

    def test_years_and_numbers_are_read_as_people_write_them(self):
        for text in ("1차년도", "1차 연도", "제1차년도", "1년차", "1년 차", "Y1", "1"):
            self.assertEqual(audits._year(text), 1, text)
        self.assertEqual(audits._year("1단계 1차년도"), "1단계 1차년도")
        for text, number in (("영하 30℃", -30), ("-30℃", -30), ("2만 회", 20000), ("10⁻⁶", 1e-6), ("90% 이상", 90), ("5~7", "5~7"), ("1/1000", "1/1000")):
            self.assertEqual(audits._number(text, True), number, text)

    def test_pass_rules_numbered_from_one_are_read_as_written(self):
        data = deepcopy(CARDS)
        card = data["cards"][1]
        card["criteria"] = [{"text": f"오차 {n} mm 이하", "condition": "상온", "sample": "5회 최댓값"} for n in (1, 2, 3)]
        card["failure"] = [{"criterion": n, "if": "넘음", "then": "재측정", "still_failing": "범위 축소"} for n in (1, 2, 3)]
        self.assertNotIn("criterion_without_failure_path", rules(audits.audit_cards(data)))
        del card["failure"][1]
        missing = [f["detail"] for f in audits.audit_cards(data) if f["rule"] == "criterion_without_failure_path"]
        self.assertEqual(len(missing), 1)
        self.assertIn("오차 2 mm 이하", missing[0])

    def test_pass_rule_needs_condition_and_sample_unless_counting(self):
        data = deepcopy(CARDS)
        del data["cards"][1]["criteria"][0]["sample"]
        self.assertIn("criterion_without_measure", rules(audits.audit_cards(data), "block"))
        data["cards"][1]["criteria"] = [{"text": "논문 2편", "kind": "count"}]
        found = audits.audit_cards(data)
        self.assertNotIn("criterion_without_measure", rules(found))
        self.assertIn("count_only_task", rules(found, "check"))

    def test_cost_needs_a_use(self):
        data = deepcopy(CARDS)
        del data["cards"][0]["costs"][0]["used_for"]
        self.assertIn("cost_without_use", rules(audits.audit_cards(data), "block"))

    def test_kpi_needs_definition_boundary_baseline_uncertainty(self):
        for slot in ("definition", "boundary", "baseline", "uncertainty"):
            data = deepcopy(CARDS)
            del data["kpis"][0][slot]
            self.assertIn(f"kpi_without_{slot}", rules(audits.audit_cards(data), "block"), slot)

    def test_step_smaller_than_uncertainty_is_questioned(self):
        data = deepcopy(CARDS)
        data["kpis"][0]["baseline"] = 6
        self.assertIn("step_below_uncertainty", rules(audits.audit_cards(data), "check"))

    def test_handoff_and_inputs_must_agree(self):
        data = deepcopy(CARDS)
        data["cards"][0]["inputs"] = ["자료"]
        self.assertIn("handoff_not_in_inputs", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["cards"][1]["handoff"] = [{"to": "추천 방법 비교", "item": "목록"}]
        self.assertIn("input_without_handoff", rules(audits.audit_cards(data), "block"))
        data = deepcopy(CARDS)
        data["cards"][0]["inputs"][1]["from"] = "없는 과업"
        self.assertIn("unknown_input_source", rules(audits.audit_cards(data), "block"))

    def test_tasks_waiting_on_each_other_are_refused(self):
        data = deepcopy(CARDS)
        data["cards"][0]["handoff"].append({"to": "Y1-SITE-01", "item": "구간 목록"})
        data["cards"][1]["inputs"].append({"from": "Y1-DEV-01", "item": "구간 목록"})
        self.assertIn("handoff_cycle", rules(audits.audit_cards(data), "block"))
        data["cards"][1]["handoff"][0]["at"] = "2026.07"
        self.assertNotIn("handoff_cycle", rules(audits.audit_cards(data)))

    def test_a_broken_link_or_entry_is_refused_by_its_own_rule(self):
        for rule, change in (("missing_scope", lambda data: data.update(years=[])),
                             ("bad_card", lambda data: data["cards"].append("과업")),
                             ("duplicate_id", lambda data: data["cards"][1].update(id=data["cards"][0]["id"])),
                             ("unknown_scope", lambda data: data["cards"][0].update(org="가상 협력 기능")),
                             ("bad_criterion", lambda data: data["cards"][0]["criteria"][0].pop("text")),
                             ("unknown_kpi", lambda data: data["cards"][0]["criteria"][0].update(kpi="K-없음")),
                             ("bad_handoff", lambda data: data["cards"][1]["handoff"][0].pop("item"))):
            data = deepcopy(CARDS)
            change(data)
            self.assertIn(rule, rules(audits.audit_cards(data, "fictional"), "block"), rule)

    def test_year_and_organization_coverage(self):
        data = deepcopy(CARDS)
        data["years"] = [1, 2]
        self.assertIn("coverage_gap", rules(audits.audit_cards(data), "block"))
        data["coverage_exempt"] = [{"year": 2, "org": "개발 기능", "reason": "1차년도에 종료"}, {"year": 2, "org": "현장 기능", "reason": "1차년도에 종료"}]
        self.assertNotIn("coverage_gap", rules(audits.audit_cards(data)))

    def test_same_step_in_two_tasks_is_refused(self):
        data = deepcopy(CARDS)
        data["cards"][1]["method"][0] = data["cards"][0]["method"][0]
        self.assertIn("duplicate_method", rules(audits.audit_cards(data), "block"))

    def test_unknowns_depend_on_mode(self):
        data = deepcopy(CARDS)
        data["cards"][1]["owner"] = "[확인필요: 현장 담당자]"
        self.assertIn("unknown_in_fictional", rules(audits.audit_cards(data, "fictional"), "block"))
        self.assertEqual(rules(audits.audit_cards(data, "real"), "block"), set())
        data["cards"][1]["method"][0] = "[확인필요] 방법은 나중에 정함"
        self.assertIn("unknown_in_design", rules(audits.audit_cards(data, "real"), "block"))
        data = deepcopy(CARDS)
        data["kpis"][0]["baseline"] = "[확인필요: 현재 변동계수]"
        self.assertEqual([f["target"] for f in audits.audit_cards(data, "fictional") if f["rule"] == "unknown_in_fictional"], ["K-CV"])

    def test_empty_seed_is_refused(self):
        self.assertIn("no_cards", rules(audits.audit_cards(audits.SEED_CARDS), "block"))


class TextTests(unittest.TestCase):
    def test_deep_manuscript_passes(self):
        findings, summary = audits.audit_text_against_cards(PLAN.splitlines(), CARDS["cards"], "plan", "fictional")
        self.assertEqual(rules(findings, "block"), set())
        self.assertGreaterEqual(min(item["sub_items"] for item in summary), 3)

    def test_one_paragraph_task_is_thin(self):
        findings, _ = audits.audit_text_against_cards(THIN.splitlines(), CARDS["cards"], "plan", "fictional")
        self.assertIn("plan_thin_task", rules(findings, "block"))
        self.assertIn("plan_missing_value", rules(findings, "block"))

    def test_a_number_hidden_in_a_longer_one_and_a_changed_gate_are_noted(self):
        card = deepcopy(CARDS["cards"][0])
        lines = [card["title"], "공작물 60개를 재고 흔들림을 기록함", "넘으면 재측정함", "결과를 넘김"]
        card["criteria"] = [{"text": "6급을 넘지 않음", "kind": "count"}]
        self.assertIn("plan_value_in_longer_number", rules(audits.audit_text_against_cards(lines, [card], "plan", "real")[0], "check"))
        self.assertNotIn("plan_missing_value", rules(audits.audit_text_against_cards(lines, [card], "plan", "real")[0]))
        gates = {"stage_gates": [{"year": 1, "rule": "흔들림 0.005 mm 이하일 때 2차년도 제작에 들어감", "if_missed": "범위 축소"}]}
        text = ["1차년도 흔들림 0.5 mm 이하일 때 2차년도 제작에 들어감", "다른 문장", "또 다른 문장", "규격 표의 0.005 mm는 관계없는 값임"]
        self.assertEqual(rules(audits.audit_stage_gates(gates, text, "plan"), "check"), {"plan_stage_gate_number"})
        self.assertEqual(audits.audit_stage_gates(gates, [text[0].replace("0.5", "0.005"), *text[1:]], "plan"), [])

    def test_a_line_that_repeats_the_task_name_stays_in_its_block(self):
        lines = PLAN.splitlines()
        title = CARDS["cards"][0]["title"]
        lines.insert(next(i for i, line in enumerate(lines) if title in line) + 2, f"- {title}에서 쓰는 자료는 현장 기능이 넘김")
        self.assertEqual(rules(audits.audit_text_against_cards(lines, CARDS["cards"], "plan", "fictional")[0], "block"), set())
        data = deepcopy(CARDS)
        data["cards"][1]["title"] = title
        self.assertIn("duplicate_title", rules(audits.audit_cards(data), "block"))

    def test_a_title_may_open_with_a_digit_and_the_next_part_ends_the_last_task(self):
        cards = [{"id": "A", "title": "1차 시제 제어기 결합과 중간 판정"}, {"id": "B", "title": "3D 지그 제작"}]
        lines = ["2-2. 연구개발 내용", "□ 1차 시제 제어기 결합과 중간 판정", "- 결합함", "### 2) 3D 지그 제작", "1-1. 준비", "- 제작함", "2-3. 추진 일정", "- 3D 지그 제작은 5월에 시작함", "- 일정 설명"]
        self.assertEqual(audits._task_blocks(lines, cards), {"A": lines[1:3], "B": lines[3:6]})
        self.assertEqual(audits._task_blocks(["앞의 1차 시제 제어기 결합과 중간 판정 결과"], cards), {})

    def test_missing_task_is_found(self):
        findings, _ = audits.audit_text_against_cards(["□ 다른 과업", "- 내용"], CARDS["cards"], "plan", "fictional")
        self.assertIn("plan_missing_task", rules(findings, "block"))

    def test_the_slot_filled_version_of_the_example_is_caught(self):
        version = re.search(r"## 2\. 칸만 채운 판.*?```text\n(.*?)```", EXAMPLE, re.S)[1]
        card = deepcopy(CARDS["cards"][0])
        card["title"] = "기준운전 구간 정의"
        findings, _ = audits.audit_text_against_cards(version.splitlines(), [card], "plan", "fictional")
        self.assertIn("plan_missing_measure", rules(findings, "block"))
        self.assertIn("plan_missing_escalation", rules(findings, "block"))

    def test_card_slots_in_the_manuscript_are_refused(self):
        slots = ["담당·기간 : 김도현", "결정할 것 : 기준 구간", "입력 : 기록", "고정 조건 : 경계", "변수 : 구간", "방법 1 : 계산", "판정 : 5% 이하", "미달 시 : 연장", "산출물·인계 : 목록", "본문 문장", "본문 문장 둘"]
        self.assertIn("plan_card_labels", rules(audits.audit_manuscript_style(slots, "plan"), "block"))
        self.assertEqual(audits.audit_manuscript_style(PLAN.splitlines(), "plan"), [])

    def test_results_of_research_not_yet_done_are_refused(self):
        lines = ["1D-CNN : 검출률 88% → 검출률 부족으로 탈락", "U-Net : 95%, 9 ms → 채택", "Transformer : 96%, 24 ms → 시간 초과로 탈락"] + ["문장"] * 8
        self.assertIn("plan_results_before_research", rules(audits.audit_manuscript_style(lines, "plan"), "block"))
        rule = ["세 후보의 흔들림을 재서 가장 작은 안으로 채택함", "변동계수가 5% 이하이면 A 방식으로 채택함", "두 조건을 모두 만족하면 직결 방식으로 채택한다"] + ["문장"] * 8
        self.assertEqual(audits.audit_manuscript_style(rule, "plan"), [])

    def test_candidate_numbers_need_a_source(self):
        data = deepcopy(CARDS)
        self.assertNotIn("candidate_value_without_basis", rules(audits.audit_cards(data)))
        for item in data["cards"][0]["alternatives"]["candidates"]:
            del item["basis"]
        self.assertIn("candidate_value_without_basis", rules(audits.audit_cards(data), "block"))
        data["cards"][0]["alternatives"]["candidates"][0]["values"] = {"수요·가동 대수 일치": "시험으로 확인", "비교 단위 수": "시험으로 확인"}
        self.assertNotIn("comparison_not_on_common_axes", rules(audits.audit_cards(data)))

    def test_written_products_must_hold(self):
        self.assertEqual(audits.audit_arithmetic(["판매 3라인 × 650백만원 = 1,950백만원"], "PLAN.md"), [])
        self.assertIn("arithmetic_mismatch", rules(audits.audit_arithmetic(["5수준 × 3수준 × 3수준 = 48조건"], "PLAN.md"), "block"))
        for right in ("인건비 3,600천원 × 30% × 9개월 = 9,720천원", "72,000×50%×2년=72,000", "정부지원 480,000/전체비용 660,000×100=72.73%", "0.714 × 100 = 71.4%", "2 × 10³ = 2,000", "1 × 10⁵ × 3웰 = 3 × 10⁵",
                      "10 × 10 mm, t = 2 mm", "2×2 요인설계 n = 8", "30분 × 4회 = 2시간", "500만원 × 12개월 = 0.6억원", "3명 × 12개월 = 3인년", "2 × 3 × 4 × 5 = 120", "10 - 2 × 3 = 4", "20 × 1,250천원 = 25백만원",
                      "시편 3종 × 5수준 × 반복 3회 = 45회", "저장고 120개소×장치 1대×80백만원=9,600백만원", "3유형×3유속×3부하=27조건 × 3반복", "3표×6연차+총수행기간=21행", "1,920 × 1,080 = 207만 화소", "24시간 × 30일 = 1개월", "2명 × 30일 = 2인월",
                      # units of one quantity, and constants the text leaves outside the product
                      "500 N × 40 mm = 20 N·m로 계산", "2.5 kW × 30분 = 1.25 kWh", "50 L/min × 8시간 = 24 m³", "24비트 × 51.2 kHz × 4채널 = 614.4 kB/s", "π × 80 × 500 = 125,664", "2π × 50 Hz = 314 rad/s", "√2 × 10 = 14.1", "Φ20 × 100 = 2종",
                      # one quantity written in two parts
                      "대당 2억 5천만원 × 10대 = 25억원", "1억 2천만원 × 3년 = 3억 6천만원", "1억 2천 5백만 원 × 2대 = 2억 5천만 원", "3만 5천원 × 20회 = 70만원", "1시간 30분 × 4회 = 6시간", "1분 20초 × 60개 = 80분"):
            self.assertEqual(audits.audit_arithmetic([right], "PLAN.md"), [], right)
        for wrong in ("3,600천원 × 30% × 9개월 = 9,270천원", "3라인 × 650백만원 = 19,500백만원", "3라인 × 650백만원 = 195억원", "3 × 650 = 19,500", "3명 × 12개월 = 35인월", "2 × 3 × 4 × 5 = 130", "4h×30=120h,8회×30=250회", "0.714 × 100 = 81.4%",
                      "650천원 × 3 = 1,950만원", "대당 2억 5천만원 × 10대 = 26억원", "1억 2천만원 × 3년 = 3억 5천만원", "1시간 30분 × 4회 = 7시간", "공작물 12개 × 5조건 = 600개", "5수준 × 3반복 = 150시편", "10 kg × 3회 = 300 kg", "30분 × 40회 = 2시간",
                      "시편 3종 × 5수준 × 반복 3회 = 54회", "24시간 × 30일 = 2개월"):
            self.assertEqual(rules(audits.audit_arithmetic([wrong], "PLAN.md"), "block"), {"arithmetic_mismatch"}, wrong)
        # Across physical units the text may leave a constant out, so the reader is asked instead of stopped.
        self.assertEqual([f["severity"] for f in audits.audit_arithmetic(["5 V × 2 A = 12 W"], "PLAN.md")], ["check"])

    def test_each_calculation_is_named_and_waived_on_its_own(self):
        lines = ["대당 2억 5천만원 × 10대 = 26억원임", "시편은 5수준 × 3수준 × 3반복 = 48개를 씀"]
        found = audits.audit_arithmetic(lines, "document")
        self.assertEqual([f["target"] for f in found], ["document: 2억 5천만원 × 10대 = 26억원임", "document: 5수준 × 3수준 × 3반복 = 48개를 씀"])
        self.assertEqual([f["detail"].rpartition("works out to ")[2] for f in found], ["25억원.", "45."])
        self.assertIn("arithmetic_mismatch", audits.WAIVABLE)

    def test_long_lines_of_figures_are_read_in_time(self):
        started = time.perf_counter()
        for line in ("1억 " + "1" * 40 + " = 3", "1억 2천" * 2000 + " = 3", "1×" * 4000 + "1 = 3", "1 가×" * 3000 + "1 = 3", "1시간 30분" * 2000 + " = 3"):
            audits.audit_arithmetic([line], "PLAN.md")
        self.assertLess(time.perf_counter() - started, 20)

    def test_limits_and_hard_part_must_reach_the_text(self):
        card = deepcopy(CARDS["cards"][1])
        self.assertEqual(rules(audits.audit_text_against_cards(PLAN.splitlines(), [card], "plan", "fictional")[0], "block"), set())
        card["hard_part"] = "보온재 철거 없이는 접근 불가"
        card["limits"] = "야간 저부하 표본 부족으로 판단 보류"
        findings, _ = audits.audit_text_against_cards(PLAN.splitlines(), [card], "plan", "fictional")
        self.assertIn("plan_missing_limits", rules(findings, "block"))
        self.assertIn("plan_missing_hard_part", rules(findings, "block"))

    def test_choice_paths_must_reach_the_text(self):
        card = deepcopy(CARDS["cards"][0])
        card["alternatives"]["if_tied"] = "야간 저부하 표본 부족 시 추첨"
        card["alternatives"]["if_none_left"] = "외부 위탁 전환"
        findings, _ = audits.audit_text_against_cards(PLAN.splitlines(), [card], "plan", "fictional")
        self.assertIn("plan_missing_if_tied", rules(findings, "block"))
        self.assertIn("plan_missing_if_none_left", rules(findings, "block"))

    def test_figure_lines_do_not_count_as_depth(self):
        lines = [f"□ {CARDS['cards'][1]['title']}", "[그림 F01 삽입 예정: 구성]", "그림 F01. 구성", "- 오차 3% 이내"]
        findings, _ = audits.audit_text_against_cards(lines, CARDS["cards"][1:], "plan", "real")
        self.assertIn("plan_thin_task", rules(findings, "block"))

    def missing_failures(self, then, *written):
        """Tasks whose failure path counts as missing when the first task's text also holds the given lines."""
        cards, lines = deepcopy(CARDS["cards"]), PLAN.splitlines()
        cards[0]["failure"][0]["then"] = then
        at = lines.index(next(line for line in lines if cards[0]["title"] in line)) + 1
        return [(f["severity"], f["target"]) for f in audits.audit_text_against_cards([*lines[:at], *written, *lines[at:]], cards, "plan", "real")[0] if f["rule"] == "plan_missing_failure"]

    def test_every_failure_path_of_the_card_must_be_written(self):
        """A word such as 초과 or 대체 elsewhere in the task is not the path."""
        then, missing = "유량계를 교체하고 배관 누설을 다시 확인함", [("block", CARDS["cards"][0]["id"])]
        self.assertEqual(self.missing_failures(then), missing)
        self.assertEqual(self.missing_failures(then, "- 기준을 초과한 값은 표에 따로 적음"), missing)
        self.assertEqual(self.missing_failures(then, "- 넘으면 유량계를 교체하고 배관 누설을 다시 확인함"), [])

    def test_other_particles_and_endings_say_the_same(self):
        self.assertEqual(audits._stems("변동이 큰 구간의 원인을 분리하고"), "변동 구간 원인 분리")
        self.assertEqual(self.missing_failures("모터 결선을 바꾸고 진동이 큰 축의 원인을 분리", "- 넘으면 모터 결선 교체, 진동 큰 축에서 원인 분리"), [])

    def test_arrows_that_show_a_procedure_do_not_decide_the_result(self):
        steps = ["조사 → 후보 비교 → 구조 선정", "시편 제작 → 시험 → 소재 선정", "모델 후보 비교 → 검증 → 모델 채택"]
        outcomes = ["1안 98점 → 채택", "2안 71점 → 탈락", "U-Net 95% → 채택"]
        decided = lambda lines: "plan_results_before_research" in rules(audits.audit_manuscript_style(lines, "plan"))
        self.assertEqual((decided(steps), decided(outcomes)), (False, True))


class BudgetTests(unittest.TestCase):
    def test_public_example_passes(self):
        self.assertEqual(audits.audit_budget(BUDGET, CARDS["cards"], "fictional"), [])

    def test_total_without_rows_is_refused(self):
        data = deepcopy(BUDGET)
        data["categories"][0]["amount"] = 25770
        self.assertIn("category_without_rows", rules(audits.audit_budget(data, [], "fictional"), "block"))

    def test_rows_that_do_not_add_up_to_a_category_are_refused(self):
        row = {"org": "주관", "year": 1, "category": "재료비", "kind": "현금"}
        steel = {**row, "name": "강재", "amount": 10}
        for rule, categories, details in (("bad_budget", {}, [steel]), ("bad_budget_row", [{**row, "amount": 10}], [steel, {**row, "name": "볼트", "amount": "소액"}]),
                                          ("bad_budget_row", [{**row, "amount": 10}, {**row, "amount": True}], [steel]),
                                          ("rows_without_category", [{**row, "amount": 10}], [steel, {**steel, "category": "시험비"}])):
            self.assertEqual(rules(audits.audit_budget({"categories": categories, "details": details}, [], "real"), "block"), {rule})

    def test_card_cost_must_be_a_ledger_row(self):
        data = deepcopy(BUDGET)
        data["details"][0]["name"] = "다른 비용"
        self.assertIn("card_cost_not_in_budget", rules(audits.audit_budget(data, CARDS["cards"], "fictional"), "block"))

    def test_an_empty_ledger_blocks_a_fictional_plan_and_is_named_in_a_real_one(self):
        self.assertEqual(rules(audits.audit_budget(audits.SEED_BUDGET, CARDS["cards"], "fictional"), "block"), {"empty_budget"})
        costs = sum(len(card.get("costs") or []) for card in CARDS["cards"])
        with TemporaryDirectory() as folder:
            for found in (audits.audit_budget(audits.SEED_BUDGET, CARDS["cards"], "real"), audits._ledger(Path(folder), CARDS["cards"], "real")[1]):
                self.assertEqual([(f["severity"], f["rule"]) for f in found], [("check", "budget_not_checked")])
                self.assertIn(f"{costs} costs", found[0]["detail"])

    def test_details_are_compared_before_the_categories_are_written(self):
        other = {**BUDGET["details"][0], "name": "다른 비용"}
        found = audits.audit_budget({"unit": "천원", "categories": [], "details": [other]}, CARDS["cards"], "real")
        self.assertEqual(rules(found, "block"), {"rows_without_category", "card_cost_not_in_budget"})

    def test_a_year_may_be_written_differently_in_both_lists(self):
        row = {"org": "주관", "category": "재료비", "kind": "현금", "amount": 10}
        self.assertEqual(audits.audit_budget({"categories": [{**row, "year": 1}], "details": [{**row, "year": "1차년도", "name": "강재"}]}, [], "real"), [])

    def test_amounts_printed_in_another_unit_count(self):
        def found(amount, unit, *text):
            row = {"org": "주관", "year": 1, "category": "재료비", "kind": "현금", "amount": amount}
            return {(f["severity"], f["rule"]) for f in audits.audit_budget_in_document({"unit": unit, "categories": [row], "details": [{**row, "name": "서보"}]}, list(text), set(), "real")}
        self.assertEqual(found(52000, "천원", "서보 52,000,000원"), set())
        self.assertEqual(found(52500, "천원", "서보 52.5백만원"), set())
        self.assertEqual(found(52, "백만 원", "52,000천원을 계상함"), set())
        self.assertEqual(found(52, "단위: 백만원", "52백만원을 계상함"), set())
        # Two digits may be any other number of the document.
        self.assertEqual(found(52000, "천원", "서보 52"), {("check", "detail_not_in_document"), ("check", "category_not_in_document")})
        self.assertEqual(found(52000, "천원", "서보 53,000"), {("block", "detail_not_in_document"), ("block", "category_not_in_document")})

    def test_budgeted_amounts_are_read_as_people_write_them(self):
        row = {"org": "주관", "year": 1, "category": "재료비", "kind": "현금", "amount": 52000}
        def claims(text):
            data = {"unit": "천원", "categories": [row], "details": [{**row, "name": "서보"}]}
            return [f["target"] for f in audits.audit_budget_in_document(data, ["52,000", text], set(), "real") if f["rule"] == "claimed_cost_missing"]
        for text in ("재료비 5천2백만원을 계상함", "재료비 5,200만 원을 계상함", "재료비 0.52억원을 계상함", "건당 300만원 이상 장비는 심의를 거쳐 계상함", "대당 3,000천원으로 계상함",
                     "월 3,600천원 × 30% × 9개월로 계상함", "현물 2천만원은 현금과 이중계상하지 않음", "학교 몫이 1억 6천만 원 수준이어서 계상하지 않음"):
            self.assertEqual(claims(text), [], text)
        self.assertEqual(claims("재료비 1억 2,000만원을 계상함"), ["120000000원"])
        self.assertEqual(claims("재료비 6,000천원을 계상함"), ["6,000천원"])

    def test_claimed_cost_must_exist(self):
        text = ["소모품·교정비 연 6,000천원은 연구활동비로 계상함", "계측 보정비 8,000 사용"]
        self.assertIn("claimed_cost_missing", rules(audits.audit_budget_in_document(BUDGET, text, set(), "fictional"), "block"))
        self.assertNotIn("claimed_cost_missing", rules(audits.audit_budget_in_document(BUDGET, ["교정비 8,000천원을 연구활동비로 계상함"], set(), "fictional")))

    def test_salary_rate_wording_is_not_a_budget_claim(self):
        text = ["윤하나 인건비(월 급여 3,600천원, 계상률 30%, 9개월)", "계측 보정비 8,000"]
        self.assertNotIn("claimed_cost_missing", rules(audits.audit_budget_in_document(BUDGET, text, set(), "fictional")))

    def test_ledger_amount_must_be_printed(self):
        self.assertIn("detail_not_in_document", rules(audits.audit_budget_in_document(BUDGET, ["금액 없음"], set(), "fictional"), "block"))

    def test_staff_of_later_years_is_not_asked_for_when_the_form_lists_the_current_year_only(self):
        staff = {"org": "주관", "category": "인건비", "kind": "현금"}
        data = {"unit": "천원", "categories": [{**staff, "year": 1, "amount": 42000}, {**staff, "year": "2차년도", "amount": 39600}],
                "details": [{**staff, "year": 1, "name": "김가상 인건비", "amount": 42000}, {**staff, "year": "2차년도", "name": "이가상 인건비", "amount": 21600}, {**staff, "year": "2차년도", "name": "박가상 인건비", "amount": 18000}]}
        form = {"o 참여연구자 인건비 현황표(x차년도) ※ 당해연도 내용만 작성"}
        missing = lambda text, form: [f["target"] for f in audits.audit_budget_in_document(data, text, form, "fictional") if f["rule"] in {"detail_not_in_document", "category_not_in_document"}]
        self.assertEqual(missing(["42,000", "39,600"], form), [])
        self.assertEqual(missing(["39,600"], form), ["김가상 인건비", "인건비"])
        self.assertEqual(missing(["42,000", "39,600"], set()), ["이가상 인건비", "박가상 인건비"])

    # The non-profit 5% sentence sorts first, so a bare "영리기관" pattern would read the wrong cap.
    CAP = {"◦ 가) 통합관리비(현금) : 통합관리기관으로 지정된 비영리기관에 한해 계상할 수 있으며 해당 비용은 수정직접비의 5% 이내로 계상할 수 있음",
           "◦ 간접비 비율은 (간접비 합계)/(수정직접비)의 비율로 작성하여야 하며, 영리기관(기업 및 공공기관 운영에 관한 법률에 따른 공기업[지방 직영기업, 지방공사, 지방공단을 포함])은 수정직접비의 10%이내, 비영리기관의 경우 고시 비율을 참고"}

    def ledger(self, indirect):
        rows = [("연구재료비", "현금", 420000), ("연구활동비", "현금", 95000), ("연구수당", "현금", 27000), ("인건비", "현물", 135917), ("간접비", "현금", indirect)]
        return {"unit": "천원", "categories": [{"org": "주관", "year": 2, "category": c, "kind": k, "amount": a} for c, k, a in rows]}

    def test_indirect_cost_cap_comes_from_the_form(self):
        over = audits.audit_indirect_rate(self.ledger(60000), self.CAP)
        self.assertEqual([(f["rule"], f["target"]) for f in over], [("indirect_over_cap", "주관")])
        self.assertIn("54,200", over[0]["detail"])
        self.assertEqual(audits.audit_indirect_rate(self.ledger(54000), self.CAP), [])
        unchecked = audits.audit_indirect_rate(self.ledger(60000), {"간접비는 기관 규정에 따름"})
        self.assertEqual([(f["severity"], f["rule"]) for f in unchecked], [("check", "indirect_cap_not_checked")])
        self.assertIn("indirect_over_cap", audits.WAIVABLE)

    def test_the_indirect_cap_binds_for_profit_organisations_only(self):
        rows = [{"org": org, "year": 1, "category": category, "kind": "현금", "amount": amount}
                for org in ("가상대학교 산학협력단", "가상기어정밀(주)") for category, amount in (("연구재료비", 100000), ("간접비", 15000))]
        found = audits.audit_indirect_rate({"unit": "천원", "categories": rows}, self.CAP)
        self.assertEqual([f["target"] for f in found], ["가상기어정밀(주)"])

    def test_the_indirect_cap_counts_over_the_whole_period(self):
        def found(*years):
            rows = [{"org": "가상기어정밀(주)", "year": year, "category": category, "kind": "현금", "amount": amount}
                    for year, amounts in enumerate(years, 1) for category, amount in zip(("연구재료비", "간접비"), amounts)]
            return [(f["severity"], f["rule"]) for f in audits.audit_indirect_rate({"unit": "천원", "categories": rows}, self.CAP)]
        self.assertEqual(found((400000, 30000), (300000, 33000)), [("check", "indirect_over_cap_in_a_year")])  # 63,000 of 700,000 = 9%
        self.assertEqual(found((400000, 40000), (300000, 30000)), [])
        self.assertEqual(found((400000, 41000), (300000, 30000)), [("block", "indirect_over_cap")])

    def test_costs_outside_the_modified_direct_cost_do_not_raise_the_cap(self):
        for outside in ("위탁연구개발비", "국제공동연구개발비", "연구개발부담비"):
            rows = [{"org": "가상기어정밀(주)", "year": 1, "category": category, "kind": "현금", "amount": amount}
                    for category, amount in (("연구재료비", 400000), (outside, 200000), ("간접비", 60000))]
            found = audits.audit_indirect_rate({"unit": "천원", "categories": rows}, self.CAP)
            self.assertEqual([f["rule"] for f in found], ["indirect_over_cap"], outside)

    def test_a_form_without_the_cap_sentence_says_the_cap_was_not_checked(self):
        rows = [{"org": org, "year": 1, "category": category, "kind": "현금", "amount": amount}
                for org in ("가상기어정밀(주)", "가상대학교 산학협력단") for category, amount in (("연구재료비", 400000), ("간접비", 200000))]
        found = audits.audit_indirect_rate({"unit": "천원", "categories": rows}, {"간접비는 직접비(현금)의 10%이내로 계상"})
        self.assertEqual([(f["severity"], f["rule"], f["target"]) for f in found], [("check", "indirect_cap_not_checked", "가상기어정밀(주)")])
        self.assertEqual(audits.audit_indirect_rate({"unit": "천원", "categories": rows[2:]}, set()), [])

    def test_the_cap_covers_local_public_corporations_and_companies_named_institute(self):
        for org in ("가상시설관리공단", "(주)가상소재연구소"):
            rows = [{"org": org, "year": 1, "category": category, "kind": "현금", "amount": amount}
                    for category, amount in (("연구재료비", 400000), ("간접비", 60000))]
            found = audits.audit_indirect_rate({"unit": "천원", "categories": rows}, self.CAP)
            self.assertEqual([f["rule"] for f in found], ["indirect_over_cap"], org)


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def fields(self, *parts, mode="fictional", template=None, label=True):
        path = write_hwpx(self.root / "doc.hwpx", *parts, label=label)
        return audits.audit_fields(path, mode, template)[0]

    def test_memos_are_not_plan_text_but_are_reported_as_left_over(self):
        memo = '<hp:p><hp:run charPrIDRef="1"><hp:ctrl><hp:fieldBegin id="1" type="MEMO"><hp:subList><hp:p><hp:run charPrIDRef="1"><hp:t>단가 확인필요 OO</hp:t></hp:run></hp:p></hp:subList></hp:fieldBegin></hp:ctrl><hp:t>본문 문장이다.</hp:t></hp:run></hp:p>'
        findings, roots, _ = audits.audit_fields(write_hwpx(self.root / "doc.hwpx", memo), "fictional")
        self.assertNotIn("placeholder_left", rules(findings))
        self.assertEqual([text for text in audits.paragraphs_of(roots) if "본문" in text or "단가" in text], ["본문 문장이다."])
        self.assertIn("1 memos and 0 paragraphs", next(f["detail"] for f in findings if f["rule"] == "review_marks_left"))
        self.assertNotIn("review_marks_left", rules(self.fields(paragraph("본문 문장이다."))))

    def test_colon_label_followed_by_a_table_is_blank(self):
        findings = self.fields(paragraph("① CTE1 :"), table([["구 분", "단계"]]))
        self.assertIn("colon_blank", rules(findings, "block"))

    def test_colon_label_followed_by_a_note_is_still_blank(self):
        findings = self.fields(paragraph("② CTE2 :"), paragraph("* 음영표시된 TRL 1, 9단계는 원칙적으로 정부 R&D 비지원 영역임"))
        self.assertIn("colon_blank", rules(findings, "block"))

    def test_form_footnote_marks_are_not_placeholders(self):
        self.assertNotIn("placeholder_left", rules(self.fields(paragraph("중앙행정기관명2)"), paragraph("전문기관명3)"))))
        self.assertIn("placeholder_left", rules(self.fields(paragraph("[주관연구개발기관 : 기업명1]")), "block"))

    def test_a_sentence_that_introduces_a_table_or_a_list_is_not_a_blank_label(self):
        for following in (table([["조건", "값"], ["온도", "20"]]), paragraph("① 30분 예열한 뒤 측정함"), paragraph("실내 온도 20 ℃에서 측정함")):
            self.assertNotIn("colon_blank", rules(self.fields(paragraph("시험 조건은 다음과 같음:"), following)))
        self.assertIn("colon_blank", rules(self.fields(paragraph("시험 조건은 다음과 같음:")), "block"))

    def test_a_ledger_that_names_roles_takes_the_names_from_the_headings(self):
        rows = [{"org": org, "year": 1, "category": category, "kind": "현금", "amount": amount} for org in ("주관", "공동1", "공동") for category, amount in (("재료비", 1000), ("간접비", 300))]
        def over(*headings):
            return [f["target"] for f in audits.audit_indirect_rate({"unit": "천원", "categories": rows}, {"간접비: 영리기관은 수정직접비의 10% 이내"}, list(headings))]
        lead, first, second = "[주관연구개발기관(㈜가상제어)]", "[공동연구개발기관1(가상대학교 산학협력단)]", "[공동연구개발기관2 : 가상정밀(주)]"
        self.assertEqual(over(lead, first, "[공동연구개발기관1(해당 없음)]"), ["주관"])
        self.assertEqual(over(lead, first, second), ["공동", "주관"])
        self.assertEqual(over("본문"), ["공동", "공동1", "주관"])

    def test_the_cap_binds_companies_and_not_non_profit_institutes(self):
        form = {"간접비: 영리기관은 수정직접비의 10% 이내"}
        def over(org, kind="현물"):
            rows = [{"org": org, "year": 1, "category": "재료비", "kind": "현금", "amount": 1000}, {"org": org, "year": 1, "category": "장비비", "kind": kind, "amount": 5000}, {"org": org, "year": 1, "category": "간접비", "kind": "현금", "amount": 300}]
            return [f["rule"] for f in audits.audit_indirect_rate({"unit": "천원", "categories": rows}, form)]
        for name in ("한국기계연구원(대전)", "(재)가상테크노파크", "한국산업기술시험원", "(사)가상기계협회", "국립가상대", "KAIST", "한국과학기술원"):
            self.assertEqual(over(name), [], name)
        for name in ("가상정밀(주)", "㈜가상정밀기술연구소", "대한기계", "가상모빌리티 주식회사"):
            self.assertEqual(over(name), ["indirect_over_cap"], name)
        self.assertEqual(over("가상정밀(주)", "기관부담현물"), ["indirect_over_cap"])

    def test_the_same_word_typed_in_another_unicode_form_is_the_same(self):
        import unicodedata
        self.assertEqual(audits._squash(unicodedata.normalize("NFD", "직결 구동 테이블")), audits._squash("직결\u200b 구동 테이블\ufeff"))

    def test_colon_label_with_children_or_a_neighbour_cell_is_fine(self):
        findings = self.fields(paragraph("□ 기술거래 유형 :"), paragraph("o 특허권 양수 해당 없음"), table([["연구책임자:", "한도윤(가상)"]]))
        self.assertNotIn("colon_blank", rules(findings))

    def test_lone_bullet_in_body_only(self):
        self.assertIn("lone_symbol", rules(self.fields(paragraph("⋅")), "block"))
        self.assertNotIn("lone_symbol", rules(self.fields(table([["-", "-"]]))))

    def test_words_doubled_by_an_edit_block_the_document(self):
        self.assertEqual(rules(self.fields(paragraph("보정을 통합 판정 판정의 사전 가열 규칙으로 정함")), "block"), {"duplicated_words"})

    def test_placeholders_depend_on_mode(self):
        self.assertIn("placeholder_left", rules(self.fields(paragraph("담당: 미정")), "block"))
        self.assertIn("unknown_value_open", rules(self.fields(paragraph("담당: 미정"), mode="real"), "check"))
        self.assertIn("placeholder_left", rules(self.fields(paragraph("책임자: 홍길동"), mode="real"), "block"))

    def test_words_and_institute_names_are_not_placeholders(self):
        for text in ("공동연구개발기관: 한국과학기술연구원(KIST)", "KISTEP 2025년 연구개발활동조사", "분포 밖 자료(OOD) 탐지", "COOLANT 유량과 TOOL HOLDER", "기관명 2곳을 비교함", "미정렬 시편은 제외함", "추후 양산 시 원가를 다시 봄"):
            self.assertEqual(rules(self.fields(paragraph(text), mode="fictional")) & {"placeholder_left", "unknown_value_open"}, set(), text)
        for text in ("OO대학교", "김OO", "○○명", "◯◯◯◯원", "(KISTA)", "YYYY. MM. DD", "추후 확정", "(기관명 2)"):
            self.assertIn("placeholder_left", rules(self.fields(paragraph(text), mode="fictional"), "block"), text)

    def test_a_file_the_research_handles_is_only_noted(self):
        project = self.root / "과제"
        (project / "figures").mkdir(parents=True)
        (project / "figures/추진체계.svg").write_text("<svg/>", encoding="utf-8")
        document = write_hwpx(self.root / "doc.hwpx", paragraph("설비 기록은 log.csv로 저장함"), paragraph("추진체계.svg를 고친 그림"), paragraph("원본: F03_구성.png를 씀"))
        found = [(f["severity"], f["detail"].rsplit(": ", 1)[1]) for f in audits.audit_fields(document, "real", None, project)[0] if f["rule"] == "work_file_in_document"]
        self.assertEqual(found, [("check", "설비 기록은 log.csv로 저장함"), ("block", "추진체계.svg를 고친 그림"), ("block", "F03_구성.png를 씀")])

    def test_form_example_colour_on_input_is_found(self):
        template = write_hwpx(self.root / "form.hwpx", paragraph("고정 안내", "2"), label=False)
        findings = self.fields(paragraph("고정 안내", "2"), paragraph("새 입력값", "2"), table([["성명", ""]]), template=template)
        self.assertEqual([(f["target"], f["paragraphs"]) for f in findings if f["rule"] == "colored_input"], [("section 0 body: 새 입력값", [[3, "새 입력값"]])])

    def test_coloured_input_is_reported_once_per_table_with_the_numbers_the_edit_takes(self):
        template = write_hwpx(self.root / "form.hwpx", paragraph("안내"), label=False)
        red = lambda text: paragraph(text, "2")
        memo = '<hp:p><hp:run charPrIDRef="1"><hp:ctrl><hp:fieldBegin id="1" type="MEMO"><hp:subList>' + red("메모") + "</hp:subList></hp:fieldBegin></hp:ctrl><hp:t>안내</hp:t></hp:run></hp:p>"
        cells = table([["성명", "소속"], ["AA", "BB"]]).replace(paragraph("AA"), red("한도윤")).replace(paragraph("BB"), red("가상대학교"))
        found = {f["target"]: f["paragraphs"] for f in self.fields(memo, red("첫째"), cells, red("둘째"), template=template) if f["rule"] == "colored_input"}
        self.assertEqual({target: [text for _, text in rows] for target, rows in found.items()}, {"section 0 body: 첫째, and 1 more": ["첫째", "둘째"], "section 0 table 0: 한도윤, and 1 more": ["한도윤", "가상대학교"]})
        shown = {p["para_index"]: p["text"] for p in documents.inspect_document(self.root / "doc.hwpx")["sections"][0]["paragraphs"]}
        self.assertEqual([shown[index] for rows in found.values() for index, _ in rows], ["첫째", "둘째", "한도윤", "가상대학교"])

    def test_a_short_coloured_answer_is_found_even_when_the_form_prints_the_words_in_black(self):
        template = write_hwpx(self.root / "form.hwpx", paragraph("※ 없으면 해당 없음으로 적는다"), paragraph("00000000", "2"), paragraph("(필수)", "2"), label=False)
        findings = self.fields(paragraph("해당 없음", "2"), runs(("(필수)", "2"), (" 값", "1")), mode="real", template=template)
        self.assertEqual([f["paragraphs"] for f in findings if f["rule"] == "colored_input"], [[[2, "해당 없음"]]])

    def test_a_form_table_left_blank_blocks_until_filled_or_marked(self):
        blank = [["책임자", "성명", ""], ["기관명", "", ""], ["부서", "", ""]]
        signature = [["년 월 일", ""], ["연구책임자:", ""], ["(인)", ""], ["", ""]]
        template = write_hwpx(self.root / "form.hwpx", table(blank), table(signature), label=False)
        left = self.fields(table(blank), table(signature), mode="real", template=template)
        self.assertEqual(sum(f["rule"] == "form_table_blank" for f in left), 1)
        self.assertEqual(rules(left, "block") & {"form_table_blank"}, {"form_table_blank"})
        marked = [["책임자", "성명", "해당 없음"], ["기관명", "", ""], ["부서", "", ""]]
        self.assertNotIn("form_table_blank", rules(self.fields(table(marked), mode="real", template=template)))
        self.assertIn("form_table_blank", audits.WAIVABLE)

    def test_a_label_line_with_empty_brackets_is_blank(self):
        self.assertIn("colon_blank", rules(self.fields(paragraph("가. 기관명:    (역할:    )"), mode="real"), "block"))
        self.assertNotIn("colon_blank", rules(self.fields(paragraph("가. 기관명: 해당 없음 (역할: 해당 없음)"), mode="real")))

    def guidance(self, template_parts, *parts):
        template = write_hwpx(self.root / "form.hwpx", *template_parts, label=False)
        return [f for f in self.fields(*parts, mode="real", template=template) if f["rule"] in {"form_guidance_left", "form_notice_left"}]

    FORM = (paragraph("※ 주석으로 된 파란글씨 및 작성요령 표는 삭제 후 제출", "3"),
            runs(("4-2. 연구개발성과의 기대효과  ", "1"), ("※ 연구개발성과로부터 해당하는 측면에 대해 기재", "3")),
            paragraph("※ 상기 검토 결과, 한 가지 항목이라도 예가 있을 경우, 보안 과제로 분류", "3"),
            table([["작성 요령"], ["연구개발계획서 작성 후 작성 요령 표는 삭제"]]),
            table([["※ AI 관련 R&D 과제의 경우 아래의 사항을 고려하여 작성 요망"]], "2"))

    def test_guidance_the_form_orders_deleted_is_found(self):
        findings = self.guidance(self.FORM,
                                 paragraph("※ 주석으로 된 파란글씨 및 작성요령 표는 삭제 후 제출", "3"),
                                 runs(("4-2. 연구개발성과의 기대효과  ", "1"), ("※ 연구개발성과로부터 해당하는 측면에 대해 기재", "3")),
                                 table([["작성 요령"], ["연구개발계획서 작성 후 작성 요령 표는 삭제"]]),
                                 table([["※ AI 관련 R&D 과제의 경우 아래의 사항을 고려하여 작성 요망"]], "2"))
        blocking = sorted(f["target"] for f in findings if f["severity"] == "block")
        self.assertEqual(len(blocking), 3, blocking)
        self.assertTrue(any("연구개발성과로부터" in target for target in blocking))
        # The box is named with the number that proposal_delete_blocks takes.
        self.assertIn("section 0 table 0: 작성 요령 | 연구개발계획서 작성 후 작성 요령 표는 삭제", blocking)
        self.assertEqual([f["rule"] for f in findings if f["severity"] == "check"], ["form_notice_left"])
        self.assertIn("form_guidance_left", audits.WAIVABLE)

    # Another official form orders its boxes deleted once, on the page behind the cover; most boxes do not repeat it.
    BOX = [["", "작성 요령", ""], ["", "", ""], ["※ 학력은 박사, 석사, 학사 순으로 기재", "", ""]]

    def test_every_box_of_instructions_goes_when_the_form_orders_it_once(self):
        order = paragraph("※ 연구개발계획서 제출 시 본 ‘작성요령’ 및 본문의 ‘작성요령’은 삭제(미제출)")
        written = [["해당 없음", "작성 요령", ""], ["", "", ""], ["※ 학력은 박사, 석사, 학사 순으로 기재", "", ""]]
        data = [["성명", "학교명"], ["한도윤", "가상대학교"]]
        for box, first in ((self.BOX, "작성 요령"), (written, "해당 없음 | 작성 요령"), ([["< 작성요령(계속) >"], ["TRL 단계별 정의"]], "< 작성요령(계속) >")):
            with self.subTest(first=first):
                template = write_hwpx(self.root / "form.hwpx", order, table(data), table(self.BOX), label=False)
                findings = self.fields(table(data), table(box), mode="real", template=template)
                found, = [f for f in findings if f["rule"] in {"form_guidance_left", "form_notice_left", "form_table_blank"}]
                self.assertEqual((found["severity"], found["rule"]), ("block", "form_guidance_left"))
                self.assertTrue(found["target"].startswith(f"section 0 table 1: {first} | "), found["target"])
                self.assertIn("proposal_delete_blocks with table_index 1", found["detail"])

    def test_a_box_of_instructions_without_an_order_is_only_mentioned(self):
        found, = self.guidance((table(self.BOX),), table(self.BOX))
        self.assertEqual((found["severity"], found["rule"]), ("check", "form_notice_left"))
        self.assertEqual(self.guidance((table(self.BOX),), table([["구분", "작성 요령 반영"], ["학력", "박사부터 기재"]])), [])

    def test_only_an_order_for_every_submission_counts(self):
        orders = ("※ 제출 시 삭제 必", "‘작성요령’은 삭제(미제출)", "작성방법을 모두 삭제하고 제출", "안내문은 삭제한 후 제출", "연구개발계획서 작성 후 작성 요령 표는 삭제")
        others = ("공동연구개발기관이 없을 경우 삭제", "일반과제는 삭제", "행을 추가‧삭제할 수 있음", "작성요령은 삭제하지 마십시오", "제출 시 삭제 금지", "작성요령 표는 삭제할 수 없음", "신청 시 미제출")
        self.assertEqual([text for text in orders + others if audits._DELETE_ORDER.search(text)], list(orders))

    def test_cleaned_document_passes_the_guidance_check(self):
        findings = self.guidance(self.FORM, paragraph("4-2. 연구개발성과의 기대효과"), paragraph("o 정밀 기어 국산화로 수입 대체"))
        self.assertEqual(findings, [])

    def test_blue_notes_stay_when_the_form_does_not_order_them_deleted(self):
        findings = self.guidance(self.FORM[1:3], *self.FORM[1:3])
        self.assertEqual(findings, [])

    def test_fictional_label_is_required(self):
        self.assertIn("fictional_label_missing", rules(self.fields(paragraph("본문"), label=False), "block"))
        self.assertNotIn("fictional_label_missing", rules(self.fields(paragraph("본문"))))
        self.assertNotIn("fictional_label_missing", rules(self.fields(paragraph("본문"), mode="real", label=False)))

    def test_share_without_sales_and_wrong_sales(self):
        rows = [["구분", "2029", "2030"], ["시장점유율(%)", "0.1", "0.2"], ["판매량(단위: 라인)", "0", "1"], ["판매단가($)", "0", "450,000"], ["해외매출액(백만$)", "0.0", "0.45"]]
        self.assertIn("share_without_sales", rules(self.fields(table(rows)), "block"))
        rows[1][1] = "0"
        self.assertEqual(rules(self.fields(table(rows))) & {"share_without_sales", "sales_mismatch"}, set())
        rows[4][2] = "0.90"
        self.assertIn("sales_mismatch", rules(self.fields(table(rows)), "block"))

    def test_sales_are_compared_in_the_units_of_the_row_labels(self):
        def found(price_label, price, sales_label, sales):
            rows = [["구분", "2029"], ["시장점유율(%)", "1"], ["판매량(대)", "3"], [price_label, price], [sales_label, sales]]
            return rules(self.fields(table(rows))) & {"sales_mismatch"}
        for right in (("판매단가(백만원)", "650", "매출액(백만원)", "1,950"), ("판매단가(천원)", "650,000", "매출액(백만원)", "1,950"), ("판매단가(원)", "650,000,000", "매출액(억원)", "19.5"),
                      ("판매단가(원)", "4,133,333", "매출액(백만원)", "12"), ("판매단가", "650", "매출액", "1,950")):
            self.assertEqual(found(*right), set(), right)
        for wrong in (("판매단가(백만원)", "650", "매출액(백만원)", "1,590"), ("판매단가(천원)", "650,000", "매출액(백만원)", "19,500"), ("판매단가", "650", "매출액", "1,590")):
            self.assertEqual(found(*wrong), {"sales_mismatch"}, wrong)

    def test_example_marks_of_official_forms_are_found_in_every_mode(self):
        marks = ["[공동연구개발기관N(기관명 기입)]", "[N차년도 목표]", "0,000,000", "00%", "00.0", "00.00.01~00.00.31", "XXXXX", "박oo", "oo전자", "보안담당자 부서 및 성명: ㅇㅇ보안팀 ㅇㅇㅇ", "기술거래 계약체결일: 0000년 00월 00일",
                 "현물부담 신청액: 0000원", "특허권 00건 양수", "연구개발 성과(ooo) 관련 논문 게재", "p.00~00", "‘2x.00.xx", "20××년", "yy.mm.dd"]
        template = write_hwpx(self.root / "form.hwpx", *map(paragraph, marks), label=False)
        for mode in ("real", "fictional"):
            found = [f["target"] for f in self.fields(*map(paragraph, marks), mode=mode, template=template) if f["rule"] == "placeholder_left" and f["severity"] == "block"]
            self.assertEqual(found, [f"section 0: {mark[:40]}" for mark in marks for name, pattern in audits._PLACEHOLDER.items() if re.search(pattern, mark)])
            self.assertEqual(len(set(found)), len(marks))

    def test_a_part_the_form_numbers_n_is_filled_or_deleted(self):
        found = [f["detail"] for f in self.fields(paragraph("[1차년도 목표]"), paragraph("[N차년도 목표]"), paragraph("해당 없음"), paragraph("[공동연구개발기관N]")) if f["rule"] == "placeholder_left"]
        self.assertRegex(found[0], r"\[N차년도 목표\] \(para_index 3\)\. N stands for a number.*proposal_delete_blocks.*해당 없음 under it does not settle it")
        self.assertEqual(found[1:], ["기관N: [공동연구개발기관N] (para_index 5)"])

    def test_zeros_that_are_values_are_no_example_marks(self):
        values = ["055-000-0010", "000-81-24680", "’00.10.02", "1998.03~2000.02", "10,000,000원", "0.00%", "100%", "10 000원", "시각 00:00", "오전 00시 30분", "GH-000", "1.00", "0.001 mm", "2차년도 기관 네 곳", "ZOOM 회의", "o 목표", "ㅇ 목표"]
        self.assertNotIn("placeholder_left", rules(self.fields(*map(paragraph, values), mode="real")))

    def test_example_rows_of_the_form_must_not_stay(self):
        rows = [["기관", "연차", "장비명", "금액", "구입 시기"], ["KEIT", "2021", "워크스테이션", "30,000", "‘21년6월"], ["연구지원비", "안전관리비", "1,000", "", ""], ["상", "3", "50% 초과", "즉시 개선", ""]]
        template = write_hwpx(self.root / "form.hwpx", table(rows), label=False)
        found = lambda *kept: [(f["severity"], f["target"]) for f in self.fields(table([rows[0], *kept]), mode="real", template=template) if f["rule"] == "form_example_left"]
        self.assertEqual(found(rows[1], rows[3]), [("block", "section 0 table 0: KEIT | 2021 | 워크스테이션 | 30,000 | ‘21년6월")])
        self.assertEqual(found(rows[2]), [("check", "section 0 table 0: 연구지원비 | 안전관리비 | 1,000")])
        self.assertEqual(found(["가상기어정밀(주)", "2026", "워크스테이션", "30,000", "’26년 6월"], rows[3]), [])
        self.assertIn("form_example_left", audits.WAIVABLE)

    def test_example_colours_of_any_shade_count(self):
        reds, blues = ["#FF0000", "#C00000", "#FF3300", "#C23E9A"], ["#0000FF", "#0C0CFF", "#0070C0", "#00B0F0", "#4472C4", "#2E75B6"]
        self.assertTrue(all(map(audits._example_color, reds + blues)))
        self.assertEqual([color for color in reds + blues if audits._example_color(color, blue_only=True)], blues)
        for color in ("#000000", "#808080", "#A6A6A6", "#008000", "#1F4E79", "#002060", "#FFFFFF", "", None, "none"):
            self.assertFalse(audits._example_color(color), color)

    def test_a_coloured_value_is_found_even_when_the_form_prints_it(self):
        """1,000 stands in black in the form's own example, 80% in red: neither may stay coloured in a finished plan."""
        template = write_hwpx(self.root / "form.hwpx", paragraph("1,000"), paragraph("80%", "2"), paragraph("(필수)", "2"), paragraph("※ 3,000만원 이상이면 건별로 작성", "2"), label=False)
        found = self.fields(paragraph("1,000", "2"), paragraph("80%", "2"), paragraph("(필수)", "2"), paragraph("※ 3,000만원 이상이면 건별로 작성", "2"), mode="real", template=template)
        self.assertEqual([[text for _, text in f["paragraphs"]] for f in found if f["rule"] == "colored_input"], [["1,000", "80%"]])


class ReviewRoundTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()

    def audit(self, header, rounds=0):
        table = "\n".join(f"| {n + 1}회 | 독립 | 0 | 0 | 9 | 1 | 고침 | 남김 |" for n in range(rounds))
        (self.root / "DEPTH_REVIEW.md").write_text(f"{header}\n\n{table}\n" + REVIEW.split("\n", 1)[1], encoding="utf-8")
        return audits.audit_depth_review(self.root, CARDS["cards"])

    def test_an_independent_review_records_its_rounds(self):
        self.assertIn("depth_review_no_rounds", rules(self.audit("검토자: 독립"), "check"))
        self.assertNotIn("depth_review_no_rounds", rules(self.audit("검토자: 독립", 1), "check"))

    def test_an_untouched_reviewer_line_declares_nothing(self):
        for template in ("DEPTH_REVIEW.md", "RESEARCH.md"):
            lines = (ROOT / "templates" / template).read_text(encoding="utf-8").splitlines()
            line = next(line for line in lines if line.startswith(("검토자:", "대조자:")))
            self.assertEqual(audits._declared(line, line[:3]), "", line)
        for header in ("검토자: (독립 또는 자기)", "검토자: 입력(독립 / 자기)", "검토자: 입력"):
            self.assertIn("depth_review_no_reviewer", rules(self.audit(header)), header)
        for header in ("검토자: 새 세션(독립)", "검토자: 독립, 작성에 참여하지 않은 세션"):
            self.assertNotIn("depth_review_no_reviewer", rules(self.audit(header)), header)

    def test_a_self_review_is_not_asked_for_rounds(self):
        self.assertNotIn("depth_review_no_rounds", rules(self.audit("검토자: 자기"), "check"))

    def test_chasing_the_grade_is_flagged(self):
        self.assertNotIn("depth_review_many_rounds", rules(self.audit("검토자: 독립", 3), "check"))
        self.assertIn("depth_review_many_rounds", rules(self.audit("검토자: 독립", 4), "check"))

    def test_the_grade_comes_from_the_task_own_row(self):
        first, second = (card["id"] for card in CARDS["cards"][:2])
        def below(*rows):
            (self.root / "DEPTH_REVIEW.md").write_text("검토자: 자기\n\n| 카드 ID | 판정 | 가장 큰 공백 |\n|---|---|---|\n" + "\n".join(rows), encoding="utf-8")
            return [f["target"] for f in audits.audit_depth_review(self.root, CARDS["cards"]) if f["rule"] in {"depth_review_below_line", "depth_review_incomplete"}]
        good, weak = "수행과 판정 연결됨", "이름·의도만 있음"
        self.assertEqual(below(f"| {first} | {good} | {second}의 표본을 같이 씀 |", f"| {second} | {weak} | 판정 없음 |"), [second])
        self.assertEqual(below(f"| {first} | {weak} | {second}로 미룸 |", f"| {second} | {good} | - |"), [first])
        self.assertEqual(below(f"| {first} | {weak} | 고치면 {good}이 됨 |", f"| {second} | {good} | - |"), [first])
        self.assertEqual(below(f"| {first} | {good} | {second}로 미룸 |"), [second])


def research_row(identifier, topic, state="확인", source="https://example.org/a", checked="2026-11-09"):
    return (identifier, topic, "5-1", "질문", state, source, "2025년", checked, "원문 내용", "수입 의존 현황을 적음")


FULL_RESEARCH = [research_row("R01", "기술"), research_row("R02", "기술"), research_row("R03", "시장"), research_row("R04", "시장"), research_row("R05", "특허"), research_row("R06", "표준")]


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()

    def audit(self, *rows, paragraphs=None, reviewer="대조자: 독립"):
        (self.root / audits.RESEARCH_FILE).write_text(reviewer + "\n" + "\n".join("| " + " | ".join(row) + " |" for row in rows), encoding="utf-8")
        return audits.audit_research(self.root, paragraphs)

    def test_the_cross_check_is_reported_when_not_independent(self):
        self.assertIn("research_not_cross_checked", rules(self.audit(*FULL_RESEARCH, reviewer="대조자: 자기"), "check"))
        self.assertIn("research_not_cross_checked", rules(self.audit(*FULL_RESEARCH, reviewer=""), "check"))

    def test_a_complete_ledger_passes(self):
        self.assertEqual(self.audit(*FULL_RESEARCH), [])

    def test_the_ledger_is_required(self):
        self.assertIn("research_missing", rules(audits.audit_research(self.root), "block"))

    def test_a_confirmed_fact_needs_a_source_and_a_date(self):
        unsourced = [research_row("R01", "기술", source="기억으로 확인"), *FULL_RESEARCH[1:]]
        self.assertIn("research_unsourced", rules(self.audit(*unsourced), "block"))
        undated = [research_row("R01", "기술", checked="입력"), *FULL_RESEARCH[1:]]
        self.assertIn("research_incomplete", rules(self.audit(*undated), "block"))

    def test_every_topic_needs_its_minimum(self):
        found = self.audit(*FULL_RESEARCH[:5])
        self.assertIn("research_missing_topic", rules(found, "block"))
        self.assertEqual([f["target"] for f in found if f["rule"] == "research_missing_topic"], ["표준"])

    def test_a_state_may_carry_a_qualifier(self):
        qualified = [research_row("R01", "기술", state="확인 (서지 정보까지)"), *FULL_RESEARCH[1:]]
        self.assertEqual(self.audit(*qualified), [])
        unknown = [research_row("R01", "기술", state="아마도"), *FULL_RESEARCH[1:]]
        self.assertIn("research_bad_row", rules(self.audit(*unknown), "block"))

    def test_the_seed_row_is_refused(self):
        self.assertIn("research_bad_row", rules(self.audit(("R01", "기술/시장/특허/표준", "입력", "입력", "확인/없음/조사불가", "입력", "입력", "YYYY-MM-DD", "입력", "입력")), "block"))

    def test_not_found_must_name_where_it_looked(self):
        vague = [research_row("R01", "기술", state="없음", source="못 찾음"), *FULL_RESEARCH[1:]]
        self.assertIn("research_no_path", rules(self.audit(*vague), "block"))
        named = [research_row("R01", "기술", state="없음", source="KIPRIS 검색어: 호빙 전자기어"), *FULL_RESEARCH[1:]]
        self.assertEqual(self.audit(*named), [])

    def test_no_web_tool_is_reported_not_blocked(self):
        rows = [research_row(row[0], row[1], state="조사불가", source="웹 도구 없음") for row in FULL_RESEARCH]
        found = self.audit(*rows)
        self.assertEqual(rules(found, "block"), set())
        self.assertIn("research_not_done", rules(found, "check"))

    def test_an_unused_confirmed_fact_is_flagged(self):
        self.assertIn("research_not_used", rules(self.audit(*FULL_RESEARCH, paragraphs=["다른 내용만 있음"]), "check"))
        # In a long plan the words of any fact stand somewhere, but no paragraph uses it.
        magnet = (*research_row("R01", "기술")[:8], "초전도 자석의 임계 전류 밀도는 절대온도와 자기장에 따라 달라짐", "초전도 자석 임계 전류 밀도 비교표를 부록에 수록")
        plan = [f"{word} 외에 다른 일을 함께 다루는 문단" for word in ("자석", "임계", "전류", "밀도", "비교표를", "부록에", "수록", "수입 의존 현황을 적음")]
        self.assertEqual([f["target"] for f in self.audit(magnet, *FULL_RESEARCH[1:], paragraphs=plan) if f["rule"] == "research_not_used"], ["R01"])
        self.assertEqual(self.audit(*FULL_RESEARCH, paragraphs=["수입 의존 현황을 적음"]), [])

    def test_real_projects_need_it_and_fictional_ones_do_not(self):
        workspace = Workspace(self.root)
        workspace.create("실제", "펌프", "real", [])
        workspace.create("가상", "펌프", "fictional", [])
        real = audits.audit_project_cards(self.root / "실제")
        self.assertIn(audits.RESEARCH_FILE, [f["target"] for f in real["blocking"] if f["rule"] == "work_file_unwritten"])
        self.assertIn("research_bad_row", rules(real["blocking"]))
        fictional = audits.audit_project_cards(self.root / "가상")
        self.assertNotIn(audits.RESEARCH_FILE, [f["target"] for f in fictional["blocking"]])
        self.assertFalse({"research_bad_row", "research_missing_topic"} & rules(fictional["blocking"]))


def request_row(identifier, kind="기관", state="요청"):
    return f"| {identifier} | {kind} | 연구책임자 투입률 | 엑셀, % 단위 | 3-3, 8장 | 인건비와 연구역량 점수 | {state} |"


class DataRequestTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()

    def audit(self, lines, *rows, receipts=""):
        if rows:
            (self.root / audits.DATA_REQUEST_FILE).write_text("\n".join(rows) + "\n\n## 받은 자료 기록\n\n" + receipts, encoding="utf-8")
        return audits.audit_data_request(self.root, lines, "plan")

    def test_marks_need_the_list_and_a_known_row(self):
        self.assertIn("data_request_missing", rules(self.audit(["투입률 [확인필요: D01]"])[0], "block"))
        found, summary = self.audit(["투입률 [확인필요: D01 책임자]", "인건비 [확인필요: D01]"], request_row("D01"))
        self.assertEqual(found, [])
        self.assertEqual(summary["open_marks"], 2)
        self.assertIn("data_request_untagged", rules(self.audit(["투입률 [확인필요]"], request_row("D01"))[0], "block"))
        self.assertIn("data_request_unknown_id", rules(self.audit(["투입률 [확인필요: D09]"], request_row("D01"))[0], "block"))

    def test_received_data_must_replace_its_marks(self):
        self.assertIn("data_request_still_open", rules(self.audit(["[확인필요: D01]"], request_row("D01", state="받음"), receipts="| 2026-11-10 | 인력.xlsx | D01 | 확인 | 없음 |")[0], "block"))
        self.assertEqual(self.audit(["투입률 30%"], request_row("D01", state="반영"), receipts="| 2026-11-10 | 인력.xlsx | D01 | 확인 | 없음 |")[0], [])
        self.assertIn("data_request_receipt_missing", rules(self.audit(["투입률 30%"], request_row("D01", state="반영"))[0], "check"))

    def test_a_request_with_no_mark_is_reported_not_blocked(self):
        found = self.audit(["[확인필요: D01]"], request_row("D01"), request_row("D02", "결정"))[0]
        self.assertEqual(rules(found, "block"), set())
        self.assertEqual([f["target"] for f in found if f["rule"] == "data_request_unplaced"], ["D02"])

    def test_the_template_row_is_ignored_and_bad_rows_refused(self):
        seed = "| D01 | 기관/기술/결정 | 입력 | 입력 | 입력 | 입력 | 요청 |"
        self.assertEqual(self.audit(["본문"], seed)[0], [])
        self.assertIn("data_request_bad_row", rules(self.audit(["[확인필요: D01]"], request_row("D01", kind="기타"))[0], "block"))
        self.assertIn("data_request_duplicate_id", rules(self.audit(["[확인필요: D01]"], request_row("D01"), request_row("D01"))[0], "block"))

    def test_tagged_marks_leave_the_field_checks(self):
        path = write_hwpx(self.root / "doc.hwpx", paragraph("담당: [확인필요: D01 담당자]"), label=False)
        self.assertNotIn("unknown_value_open", rules(audits.audit_fields(path, "real")[0]))
        path = write_hwpx(self.root / "doc2.hwpx", paragraph("담당: [확인필요]"), label=False)
        self.assertIn("unknown_value_open", rules(audits.audit_fields(path, "real")[0], "check"))

    def test_the_project_audit_reads_the_manuscript_marks(self):
        workspace = Workspace(self.root)
        workspace.create("실제", "펌프", "real", [])
        (self.root / "실제/PLAN.md").write_text("o 투입률 [확인필요]\n", encoding="utf-8")
        result = audits.audit_project_cards(self.root / "실제")
        self.assertIn("data_request_untagged", rules(result["blocking"]))
        workspace.create("가상", "펌프", "fictional", [])
        (self.root / "가상/PLAN.md").write_text("o 투입률 [확인필요]\n", encoding="utf-8")
        self.assertNotIn("data_request_untagged", rules(audits.audit_project_cards(self.root / "가상")["blocking"]))

    PARTNER = "| D03 | 결정 | 공동연구개발기관(가상대학교) 참여 여부, 책임자, 예산 | 한 줄 결정 | 표지, 2-2, 8장 | 회의록에서 미정 | {state} |"
    FORM = {"(2) 공동연구개발기관책임자   ※ 과제의 공동연구개발기관이 없을 경우 삭제", "[공동연구개발기관 : 기관명]", "공동연구개발기관 1차년도", "공동연구개발기관 2차년도",
            "공동연구개발기관 현물", "공동연구개발기관 현금", "주관연구개발기관"}

    def partner(self, state="요청"):
        (self.root / audits.DATA_REQUEST_FILE).write_text(self.PARTNER.format(state=state) + "\n", encoding="utf-8")

    def test_an_undecided_partner_is_not_deleted_as_absent(self):
        self.partner()
        work = self.root / "work"
        work.mkdir()
        block = {"table_index": 4, "first_text": "[공동연구개발기관 : 기관명]", "reason": "공동연구개발기관이 없는 경우 생략(양식)"}
        with self.assertRaisesRegex(ValueError, r"Block 1: DATA_REQUEST\.md row D03 .*공동연구개발기관"):
            audits.deletion_waits_on_request(work / "doc.hwpx", [{"table_index": 0, "first_text": "작성 요령", "reason": "작성 요령 표는 삭제 후 제출"}, block], self.root)
        note = {"para_index": 2, "old_text": "※ 과제의 공동연구개발기관이 없을 경우 삭제", "text_only": True, "reason": "파란글씨 주석 삭제(공동연구개발기관이 없을 경우 삭제)"}
        audits.deletion_waits_on_request(work / "doc.hwpx", [note], self.root)  # the form's note itself may go
        self.partner("반영")
        audits.deletion_waits_on_request(work / "doc.hwpx", [block], self.root)  # decided: the form's condition applies

    def test_other_ways_to_ask_whether_a_part_applies_hold_it_too(self):
        def words(kind, asked):
            (self.root / audits.DATA_REQUEST_FILE).write_text(f"| D03 | {kind} | {asked} | 한 줄 | 2-2 | 미정 | 요청 |\n", encoding="utf-8")
            return [words for _, _, words in audits.open_questions(self.root)]
        for asked in ("함께할 공동연구개발기관(없으면 없음으로 회신)", "공동연구개발기관을 둘지 결정", "공동연구개발기관이 참여하는지", "공동연구개발기관 유무"):
            self.assertEqual(words("결정", asked), [{"공동연구개발기관"}], asked)
        self.assertEqual(words("기관", "공동연구개발기관 인력 현황(있으면 재직증명서)"), [])
        self.assertEqual(words("결정", "공동연구개발기관 책임자"), [])

    def test_the_final_audit_finds_partner_parts_removed_while_undecided(self):
        self.partner()
        removed = audits.audit_conditional_parts(self.root, self.FORM, ["주관연구개발기관", "공동연구개발기관 참여는 협의 중 [확인필요: D03]"])
        self.assertEqual([(f["rule"], f["target"]) for f in removed], [("conditional_part_removed", "공동연구개발기관: D03")])
        self.assertIn("conditional_part_removed", audits.WAIVABLE)
        self.assertEqual(audits.audit_conditional_parts(self.root, self.FORM, sorted(self.FORM)), [])
        self.partner("반영")
        self.assertEqual(audits.audit_conditional_parts(self.root, self.FORM, ["주관연구개발기관"]), [])


class RealProjectTests(unittest.TestCase):
    """A real plan answers for its facts: each was looked up, and each value still open names the request that will bring it."""

    def reports(self, research, state):
        """The audit of the work files and the final audit of a finished real project with these research rows and one request in this state."""
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        Workspace(root).create("실제", "순환수 펌프", "real", [])
        project = root / "실제"
        plan = PLAN + "\n- 수입 의존 현황을 적음. 연구책임자 투입률은 [확인필요: D01 투입률]\n"
        write_work_files(project, plan)
        (project / audits.RESEARCH_FILE).write_text("대조자: 독립\n" + "\n".join("| " + " | ".join(row) + " |" for row in research), encoding="utf-8")
        (project / audits.DATA_REQUEST_FILE).write_text(request_row("D01", state=state) + "\n", encoding="utf-8")
        document = write_hwpx(project / "output/최종.hwpx", *body_parts(plan), paragraph("계측 보정비 8,000"), label=False)
        waivers = [{"rule": "pdf_not_audited", "target": "pdf", "reason": "한글이 없는 환경"}, {"rule": "template_not_given", "target": "template", "reason": "공식 양식이 없음"}]
        return audits.audit_project_cards(project), audits.audit_final(project, document, waivers=waivers)

    def test_looked_up_facts_and_open_values_with_their_request_pass(self):
        for report in self.reports(FULL_RESEARCH, "요청"):
            self.assertEqual((report["passed"], report["mode"], report["blocking"]), (True, "real", []))
            self.assertEqual((report["data_request"]["open_marks"], report["data_request"]["states"]), (1, {"요청": 1}))

    def test_a_fact_without_its_source_and_received_data_not_entered_block(self):
        unsourced = [research_row("R01", "기술", source="기억으로 확인"), *FULL_RESEARCH[1:]]
        for report in self.reports(unsourced, "받음"):
            self.assertFalse(report["passed"])
            self.assertEqual({(f["rule"], f["target"]) for f in report["blocking"]}, {("research_unsourced", "R01"), ("data_request_still_open", "D01")})


class SupplyTextTests(unittest.TestCase):
    """The ledger can balance while the reader still sees 628 test pieces needed and 100 provided."""

    def setUp(self):
        self.data = deepcopy(CARDS)
        self.data["external_recipients"].append("가상소재(주)")
        self.data["supply"].append({"item": "교정용 배관 시편", "made_by": "가상소재(주)", "made": 40, "used": [{"card": "Y1-SITE-01", "count": 40}]})

    def missing(self, lines):
        return [f["target"] for f in audits.audit_supply_in_text(self.data, lines, "plan")]

    def test_what_a_task_makes_for_itself_is_not_asked_for(self):
        self.assertEqual(audits.audit_supply_in_text(CARDS, PLAN.splitlines(), "plan"), [])

    def test_supply_from_elsewhere_must_be_written(self):
        self.assertEqual(self.missing(PLAN.splitlines()), ["교정용 배관 시편"])
        self.assertEqual(self.missing(["- 시험은 40분 동안 이어감"]), ["교정용 배관 시편"])
        self.assertEqual(self.missing(["- 교정용 배관 시편 40개를 2026.06에 받음"]), [])
        self.assertEqual(self.missing(["- 가상소재(주)가 2026.06에 40개를 보냄"]), [])

    def test_a_table_row_counts_as_one_line(self):
        with TemporaryDirectory() as folder:
            parts = body_parts()
            parts.insert(-1, table([["시편", "수량", "공급"], ["교정용 배관 시편", "40개", "가상소재(주)"]]))
            path = write_hwpx(Path(folder) / "plan.hwpx", *parts)
            _, roots, _ = audits.audit_fields(path, "fictional", None)
        headings = (r"2\s*-\s*2\s*\.", r"2\s*-\s*3\s*\.")
        lines = [text for text, _ in audits.plan_part(roots, *headings)[0]]
        self.assertIn("| 교정용 배관 시편 | 40개 | 가상소재(주)", lines)
        self.assertEqual(self.missing(lines), [])
        self.assertEqual(self.missing([line for line in lines if not line.startswith("|")]), ["교정용 배관 시편"])


class HandoffTests(unittest.TestCase):
    def test_the_final_audit_asks_for_a_note_that_names_the_audited_file(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            Workspace(root).create("과제", "펌프", "fictional", [])
            project = root / "과제"
            write_work_files(project)
            document = write_hwpx(project / "output/최종2.hwpx", paragraph("본문"))
            asked = lambda: [f["detail"] for f in audits.audit_final(project, document)["checks"] if f["rule"] == "handoff_outdated"]
            self.assertIn("Does not name 최종2.hwpx", asked()[0])
            for name in ("최종2.hwpx", unicodedata.normalize("NFD", "최종2.hwpx")):
                (project / audits.HANDOFF_FILE).write_text(f"최신 파일: output/{name}", encoding="utf-8")
                self.assertEqual(asked(), [])
            (project / audits.HANDOFF_FILE).unlink()
            self.assertEqual(len(asked()), 1)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.workspace = Workspace(self.root)
        self.workspace.create("과제", "펌프", "fictional", [])
        self.project = self.root / "과제"
        self.document = self.project / "output/work.hwpx"
        self.document.write_bytes(b"x")

    def write_all(self, plan=PLAN):
        write_work_files(self.project, plan)

    def test_new_project_is_closed_with_seed_files(self):
        with self.assertRaisesRegex(ValueError, "Input gate"):
            audits.input_gate(self.document, self.root, 3)
        result = audits.audit_project_cards(self.project)
        self.assertFalse(result["passed"])
        self.assertIn("no_cards", rules(result["blocking"]))
        self.assertIn("work_file_unwritten", rules(result["blocking"]))

    def test_the_handoff_note_must_say_where_the_work_stands(self):
        """A conversation that is summarized in the middle of the input work resumes from this note."""
        started = (self.project / audits.HANDOFF_FILE).read_text(encoding="utf-8")
        self.write_all()
        (self.project / audits.HANDOFF_FILE).write_text(started, encoding="utf-8")
        result = audits.audit_project_cards(self.project)
        self.assertEqual([(f["rule"], f["target"]) for f in result["blocking"]], [("work_file_unwritten", audits.HANDOFF_FILE)])
        (self.project / audits.HANDOFF_FILE).write_text("현재: 과업 카드 통과. 다음: 2-2 입력", encoding="utf-8")
        self.assertTrue(audits.audit_project_cards(self.project)["passed"])
        (self.project / audits.HANDOFF_FILE).write_text("현재: 2-2 입력 끝. 다음: 표", encoding="utf-8")
        self.assertEqual(audits.input_gate(self.document, self.root, 1), {"gate": "open"})

    def test_passing_audit_opens_and_editing_closes(self):
        self.write_all()
        self.assertTrue(audits.audit_project_cards(self.project)["passed"])
        self.assertEqual(audits.input_gate(self.document, self.root, 500), {"gate": "open"})
        (self.project / "PLAN.md").write_text(PLAN + "\n추가", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after the audit"):
            audits.input_gate(self.document, self.root, 1)

    def test_a_value_in_the_wrong_shape_is_named_by_its_path(self):
        self.write_all()
        for change, path in ((lambda d: d["cards"][0]["handoff"][0].update(to=["Y1-SITE-01", "추천 방법 비교"]), r"cards\[0\]\.handoff\[0\]\.to must be one text or number, not a list"),
                             (lambda d: d["cards"][0]["criteria"][0].update(kpi=["K-CV"]), r"cards\[0\]\.criteria\[0\]\.kpi"),
                             (lambda d: d["kpis"][0].update(raised_by="같은 구간끼리 묶음"), r"kpis\[0\]\.raised_by must be an object"),
                             (lambda d: d.update(organizations=[{"name": "주관"}]), r"organizations\[0\]")):
            data = deepcopy(CARDS)
            change(data)
            (self.project / audits.CARDS_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, path):
                audits.audit_project_cards(self.project)

    def test_a_ledger_that_cannot_be_read_is_named_with_the_reason(self):
        self.write_all()
        cards = self.project / audits.CARDS_FILE
        for content, message in (("[]", "Task cards must be a JSON object"), ('{"cards": [', "Task cards is not valid JSON")):
            cards.write_text(content, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, message):
                audits.audit_project_cards(self.project)
        cards.unlink()
        with self.assertRaisesRegex(ValueError, "Task cards is missing: TASK_CARDS.json"):
            audits.audit_project_cards(self.project)

    def test_a_fictional_plan_without_its_budget_or_its_manuscript_does_not_pass(self):
        self.write_all()
        (self.project / audits.BUDGET_FILE).unlink()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts(), paragraph("계측 보정비 8,000"))
        self.assertEqual(rules(audits.audit_project_cards(self.project)["blocking"]), {"budget_missing"})
        self.assertEqual(rules(audits.audit_final(self.project, document)["blocking"]), {"budget_missing", "pdf_not_audited", "template_not_given"})
        self.write_all()
        (self.project / "PLAN.md").unlink()
        self.assertEqual({(f["rule"], f["target"]) for f in audits.audit_project_cards(self.project)["blocking"]}, {("plan_missing", "PLAN.md"), ("work_file_missing", "PLAN.md")})

    def test_thin_manuscript_keeps_it_closed(self):
        self.write_all(THIN)
        result = audits.audit_project_cards(self.project)
        self.assertFalse(result["passed"])
        self.assertIn("plan_thin_task", rules(result["blocking"]))
        with self.assertRaisesRegex(ValueError, "Input gate"):
            audits.input_gate(self.document, self.root, 1)

    def test_failing_again_removes_the_stamp(self):
        self.write_all()
        audits.audit_project_cards(self.project)
        (self.project / "PLAN.md").write_text(THIN, encoding="utf-8")
        audits.audit_project_cards(self.project)
        self.assertFalse((self.project / audits.STAMP_FILE).exists())

    def test_pilot_is_limited_and_logged(self):
        self.assertEqual(audits.input_gate(self.document, self.root, 30, "표지 양식 시험")["gate"], "pilot")
        with self.assertRaisesRegex(ValueError, "pilot limit"):
            audits.input_gate(self.document, self.root, 11, "또 시험")
        self.assertIn("표지 양식 시험", (self.project / audits.GATE_LOG).read_text(encoding="utf-8"))

    def test_a_form_outside_the_project_does_not_pass_by_the_gate(self):
        form = self.root / "양식.hwpx"
        form.write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "Input gate"):
            with audits.gated_input(form, self.project / "output/a.hwpx", self.root, 3):
                self.fail("the edit must not run")
        with audits.gated_input(form, self.root / "a.hwpx", self.root, 3) as gate:
            self.assertIsNone(gate)

    def test_a_pilot_counts_only_when_the_edit_succeeds(self):
        for _ in range(5):
            with self.assertRaisesRegex(ValueError, "wrong index"):
                with audits.gated_input(self.document, self.document, self.root, 30, "양식 시험"):
                    raise ValueError("wrong index")
        self.assertFalse((self.project / audits.GATE_LOG).exists())
        (self.project / audits.GATE_LOG).write_text('{"paragraphs": 3\n{"paragraphs": 4}\n', encoding="utf-8")
        self.assertEqual(audits.input_gate(self.document, self.root, 30, "양식 시험")["pilot_paragraphs_used"], 34)

    def test_only_the_audit_writes_its_stamp(self):
        for name in ("DEPTH_AUDIT.json", "FINAL_AUDIT.json"):
            with self.assertRaisesRegex(ValueError, "run the audit instead"):
                self.workspace.write(f"과제/{name}", '{"passed": true}')
        (self.project / audits.STAMP_FILE).write_text('{"passed": true}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "was not written by proposal_audit_task_cards"):
            audits.input_gate(self.document, self.root, 3)

    def test_depth_review_rules(self):
        self.write_all()
        review = self.project / "DEPTH_REVIEW.md"
        for line in ("**검토자**: 독립(다른 대화)", "검토자： 독립"):
            graph = "| 과업 | 기관 |\n|---|---|\n" + "".join(f"| {card['id']} | {card['org']} |\n" for card in CARDS["cards"])
            review.write_text(REVIEW.replace("검토자: 자기", f"{line}\n\n{graph}"), encoding="utf-8")
            self.assertEqual({r for r in rules(audits.audit_project_cards(self.project)["blocking"]) if r.startswith("depth_review")}, set(), line)
        review.write_text(REVIEW.replace("검토자: 자기", "검토자 미상"), encoding="utf-8")
        self.assertIn("depth_review_no_reviewer", rules(audits.audit_project_cards(self.project)["blocking"]))
        review.write_text(REVIEW.replace("수행과 판정 연결됨", "이름·의도만 있음", 1), encoding="utf-8")
        self.assertIn("depth_review_below_line", rules(audits.audit_project_cards(self.project)["blocking"]))
        review.write_text("검토자: 자기\n\n| Y1-DEV-01 | 수행과 판정 연결됨 |", encoding="utf-8")
        self.assertIn("depth_review_incomplete", rules(audits.audit_project_cards(self.project)["blocking"]))
        review.write_text(REVIEW.replace("수행과 판정 연결됨", "우수", 1), encoding="utf-8")
        self.assertEqual([(f["rule"], f["target"]) for f in audits.audit_project_cards(self.project)["blocking"]], [("depth_review_incomplete", CARDS["cards"][0]["id"])])
        review.unlink()
        result = audits.audit_project_cards(self.project)
        self.assertIn("depth_review_missing", rules(result["blocking"]))

    def test_outside_a_project_and_old_projects_are_not_gated(self):
        outside = self.root / "loose.hwpx"
        outside.write_bytes(b"x")
        self.assertIsNone(audits.input_gate(outside, self.root, 500))
        state = json.loads((self.project / "PROJECT_STATE.json").read_text(encoding="utf-8"))
        del state["gate"]
        (self.project / "PROJECT_STATE.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertIsNone(audits.input_gate(self.document, self.root, 500))

    def test_final_audit_writes_its_record(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts(), paragraph("계측 보정비 8,000"))
        report = audits.audit_final(self.project, document)
        self.assertEqual(rules(report["blocking"]), {"pdf_not_audited", "template_not_given"})
        self.assertIsNone(report["template"])
        self.assertFalse(report["passed"])
        self.assertIn("run this audit again", report["next_step"])
        waivers = [{"rule": "pdf_not_audited", "target": "pdf", "reason": "한글이 없는 환경"}, {"rule": "template_not_given", "target": "template", "reason": "공식 양식이 없음"}]
        report = audits.audit_final(self.project, document, waivers=waivers)
        self.assertTrue(report["passed"])
        self.assertIsNone(report["template"])
        self.assertIsNone(report["next_step"])
        self.assertEqual({item["reason"] for item in report["waived"]}, {"한글이 없는 환경", "공식 양식이 없음"})
        saved = json.loads((self.project / audits.FINAL_FILE).read_text(encoding="utf-8"))
        self.assertEqual((saved["visual_review"], saved["content_review"]), ("pending", "pending"))

    def test_final_audit_records_the_form_it_compared_with(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts(), paragraph("계측 보정비 8,000"))
        form = write_hwpx(self.project / "output/form.hwpx", paragraph("2-2. 연구개발 목표 및 내용"), label=False)
        report = audits.audit_final(self.project, document, template=form)
        self.assertNotIn("template_not_given", rules(report["blocking"]))
        self.assertEqual((report["template"], len(report["template_sha256"])), ("form.hwpx", 64))
        with self.assertRaisesRegex(ValueError, "blank form as .hwpx"):
            audits.audit_final(self.project, document, template=self.project / "output/form.hwp")
        with self.assertRaisesRegex(ValueError, "pdf: there is no file 검수.pdf"):
            audits.audit_final(self.project, document, self.project / "output/검수.pdf", form)
        filled = next(f for f in audits.audit_final(self.project, document, template=document)["blocking"] if f["rule"] == "template_not_given")
        self.assertIn("already holds this project's tasks", filled["detail"])

    def test_final_audit_refuses_a_document_or_a_pdf_of_another_kind(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts())
        with self.assertRaisesRegex(ValueError, "convert the HWP first"):
            audits.audit_final(self.project, self.project / "output/final.hwp")
        with self.assertRaisesRegex(ValueError, "give a .pdf file"):
            audits.audit_final(self.project, document, pdf=document)

    def test_final_audit_blocks_a_heading_left_at_the_foot_of_a_pdf_page(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts(), paragraph("계측 보정비 8,000"))
        pdf, frame = self.project / "output/final.pdf", b"0 0 0 RG 50 80 495 650 re S "
        write_text_pdf(pdf, [frame + pdf_text(60, 90, "(2) Second item"), frame + pdf_text(60, 700, "Body of the second item")])
        report = audits.audit_final(self.project, document, pdf=pdf)
        self.assertEqual({(f["rule"], f["target"]) for f in report["blocking"]}, {("page_end_heading", "page 1"), ("pdf_of_another_version", "pdf"), ("template_not_given", "template")})

    def test_final_audit_refuses_a_pdf_with_two_pages_on_a_sheet(self):
        self.write_all()
        paper = '<hp:p><hp:run charPrIDRef="1"><hp:secPr><hp:pagePr landscape="{}" width="59528" height="84188"/></hp:secPr></hp:run></hp:p>'
        for turned, sheets, two_up in (("WIDELY", (842, 842, 595), True), ("WIDELY", (842, 595), False), ("NARROWLY", (842, 842), False)):
            with self.subTest(turned=turned, sheets=sheets):
                document = write_hwpx(self.project / "output/final.hwpx", paper.format(turned), *body_parts(), paragraph("계측 보정비 8,000"))
                pdf = pdfium.PdfDocument.new()
                for width in sheets:
                    pdf.new_page(width, 595 if width == 842 else 842).close()
                pdf.save(self.project / "output/final.pdf")
                pdf.close()
                found = [f["detail"] for f in audits.audit_final(self.project, document, pdf=self.project / "output/final.pdf")["blocking"] if f["rule"] == "pdf_two_up"]
                self.assertEqual(len(found), two_up)
                self.assertTrue(not found or found[0].startswith(f"2 of {len(sheets)} PDF pages are sideways") and "method 0" in found[0], found)

    def test_final_audit_looks_for_the_end_of_a_table_only_in_a_pdf_of_this_document(self):
        self.write_all()
        page, rows = UnprintedTests.UPRIGHT, UnprintedTests().rows()
        document = write_hwpx(self.project / "output/final.hwpx", f'<hp:p><hp:run charPrIDRef="1"><hp:secPr>{page}</hp:secPr></hp:run></hp:p>', *body_parts(), paragraph("계측 보정비 8,000"),
                              f'<hp:p><hp:run charPrIDRef="1">{UnprintedTests.table(rows)}</hp:run></hp:p>')
        pdf, printed = self.project / "output/final.pdf", b"".join(pdf_text(60, 800 - 26 * row, f"Sample row {row:03}") for row in range(30))
        cut = lambda findings: [f["target"] for f in findings if f["rule"] == "table_cut_at_page_end"]
        # The side lines of the table run down to the end of the paper, which the page alone shows as well; on the second page nothing else tells.
        lines = b"0 0 0 RG 50 -200 m 50 810 l S 545 -200 m 545 810 l S "
        write_text_pdf(pdf, [lines + printed, lines])
        report = audits.audit_final(self.project, document, pdf=pdf)
        self.assertIn("pdf_of_another_version", rules(report["blocking"]))
        self.assertEqual(cut(report["blocking"]), ["page 1", "page 2"])
        waivers = [{"rule": "table_cut_at_page_end", "target": target, "reason": "빈 행만 잘렸음"} for target in ("section 0 table 0", "page 2")]
        with patch.object(audits, "audit_pdf_match", return_value=[]):
            # One defect, one finding: the page of the named table is not reported again.
            self.assertEqual(cut(audits.audit_final(self.project, document, pdf=pdf)["blocking"]), ["page 2", "section 0 table 0"])
            report = audits.audit_final(self.project, document, pdf=pdf, waivers=waivers)
            self.assertEqual((cut(report["blocking"]), cut(report["waived"])), ([], ["page 2", "section 0 table 0"]))
            # One line that the PDF does not give back is only a hint, so the page still says what its lines show.
            write_text_pdf(pdf, [lines + b"".join(pdf_text(60, 800 - 19 * row, f"Sample row {row:03}") for row in range(39))])
            report = audits.audit_final(self.project, document, pdf=pdf)
        self.assertEqual((cut(report["blocking"]), cut(report["checks"])), (["page 1"], ["section 0 table 0"]))

    def test_final_audit_names_missing_columns_beside_a_page_that_is_cut_off(self):
        self.write_all()
        kit = UnprintedTests()
        # The budget is written as well, so that its check stays out of it; the last column is empty, and the lines of its cells alone show that it is gone.
        document = write_hwpx(self.project / "output/final.hwpx", f'<hp:p><hp:run charPrIDRef="1"><hp:secPr>{kit.SIDEWAYS}</hp:secPr></hp:run></hp:p>', *body_parts(), paragraph("계측 보정비 8,000"),
                              f'<hp:p><hp:run charPrIDRef="1">{kit.grid("")}</hp:run></hp:p>')
        with zipfile.ZipFile(document) as archive:
            section = archive.read("Contents/section0.xml")
        with zipfile.ZipFile(document, "w") as archive:
            archive.writestr("Contents/section0.xml", section)
            archive.writestr("Contents/header.xml", HEADER.replace("</hh:head>", '<hh:borderFill id="2"><hh:rightBorder type="SOLID" color="#000000"/></hh:borderFill></hh:head>').encode("utf-8"))
        pdf = self.project / "output/final.pdf"
        write_text_pdf(pdf, [kit.boxes(2) + b"0 0 0 RG 5 -200 m 5 300 l S 8 -200 m 8 300 l S "], {0: (842, 595)})
        with patch.object(audits, "audit_pdf_match", return_value=[]):
            report = audits.audit_final(self.project, document, pdf=pdf)
        self.assertEqual({(f["rule"], f["target"]) for f in report["blocking"] if f["rule"] in ("table_cut_at_page_end", "columns_not_printed")},
                         {("table_cut_at_page_end", "page 1"), ("columns_not_printed", "section 0 table 0")})

    def test_final_audit_knows_where_a_paragraph_puts_its_table(self):
        self.write_all()
        kit = UnprintedTests()
        table, words = kit.people()
        document = write_hwpx(self.project / "output/final.hwpx", f'<hp:p><hp:run charPrIDRef="1"><hp:secPr>{kit.SIDEWAYS}</hp:secPr></hp:run></hp:p>', *body_parts(), paragraph("계측 보정비 8,000"), f'<hp:p paraPrIDRef="7"><hp:run charPrIDRef="1">{table}</hp:run></hp:p>')
        with zipfile.ZipFile(document) as archive:
            section = archive.read("Contents/section0.xml")
        for align, lost in (("CENTER", ["section 0 table 0"]), ("LEFT", [])):
            with zipfile.ZipFile(document, "w") as archive:
                archive.writestr("Contents/section0.xml", section)
                archive.writestr("Contents/header.xml", HEADER.replace("</hh:head>", f'<hh:paraPr id="7"><hh:align horizontal="{align}"/></hh:paraPr></hh:head>').encode("utf-8"))
            write_text_pdf(self.project / "output/final.pdf", [b"".join(pdf_text(x, 500 - 20 * row, text) for row, line in enumerate(words) for x, text in zip((107, 397), line))], {0: (842, 595)})
            with patch.object(audits, "audit_pdf_match", return_value=[]):
                report = audits.audit_final(self.project, document, pdf=self.project / "output/final.pdf")
            self.assertEqual([f["target"] for f in report["blocking"] if f["rule"] == "columns_not_printed"], lost)

    def test_files_older_than_what_they_describe_are_questioned(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts())
        for path in self.project.glob("*.*"):
            written = 1_700_000_000 if path.name in ("DEPTH_REVIEW.md", "SECTION_PLAN.md") else 1_700_000_060
            os.utime(path, (written, written))
        self.assertIn("depth_review_older_than_plan", rules(audits.audit_project_cards(self.project)["checks"]))
        self.assertEqual([f["target"] for f in audits.audit_final(self.project, document)["checks"] if f["rule"] == "work_file_older_than_ledger"], ["SECTION_PLAN.md"])

    def test_final_audit_finds_working_ids_in_the_document(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts(), paragraph("계측 보정비 8,000"), paragraph("Y1-DEV-01의 결과를 입력으로 씀"))
        report = audits.audit_final(self.project, document)
        self.assertIn("internal_id_in_document", rules(report["blocking"]))

    def test_final_audit_finds_thin_body_and_refuses_waiver_for_it(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", *body_parts(THIN), paragraph("계측 보정비 8,000"))
        waiver = [{"rule": "document_thin_task", "target": CARDS["cards"][0]["id"], "reason": "나중에"}]
        report = audits.audit_final(self.project, document, waivers=waiver)
        self.assertIn("document_thin_task", rules(report["blocking"]))
        self.assertEqual(report["waived"], [])

    def test_budget_amounts_are_compared_as_amounts(self):
        row = {"org": "주관", "year": 1, "category": "재료비", "kind": "현금"}
        data = {"unit": "백만원", "categories": [{**row, "amount": 30.3}, {**row, "category": "시험비", "amount": 52.0}],
                "details": [{**row, "name": "강재", "amount": 10.1}, {**row, "name": "베어링", "amount": 20.2}, {**row, "category": "시험비", "name": "현장 시험", "amount": 52.0}]}
        self.assertEqual(audits.audit_budget(data, [], "real"), [])
        document = ["강재 10.1, 베어링 20.2, 재료비 30.3", "현장 시험 52", "현장 시험에 52백만원을 계상함", "재료비 30.3백만원을 계상함", "1차년도에 82,300천원을 계상함"]
        self.assertEqual(audits.audit_budget_in_document(data, document, set(), "real"), [])
        self.assertEqual(rules(audits.audit_budget_in_document(data, [*document, "시편 제작에 7.5백만원을 계상함"], set(), "real"), "block"), {"claimed_cost_missing"})
        cents = {"unit": "천원", "categories": [], "details": [{**row, "name": "볼트", "amount": 250}]}
        self.assertEqual(rules(audits.audit_budget_in_document(cents, ["강재 1,250"], set(), "real"), "check"), {"detail_not_in_document"})
        self.assertEqual(audits.audit_budget_in_document(cents, ["볼트 250,000원"], set(), "real"), [])
        data["categories"][0]["amount"] = 30.4
        self.assertIn("Category 30.4 but detail rows sum to 30.3;", audits.audit_budget(data, [], "real")[0]["detail"])

    def test_a_waiver_covers_one_item_and_says_when_it_does_nothing(self):
        self.write_all()
        form = write_hwpx(self.project / "output/form.hwpx", paragraph("2-2. 연구개발 목표 및 내용"), label=False)
        parts = [*body_parts(), paragraph("계측 보정비 8,000"), paragraph("기관장 직인 :")]
        document = write_hwpx(self.project / "output/final.hwpx", *parts)
        first = next(f for f in audits.audit_final(self.project, document, template=form)["blocking"] if f["rule"] == "colon_blank")
        self.assertTrue(first["waivable"])
        waivers = [{"rule": "colon_blank", "target": first["target"], "reason": "제출 때 날인"}, {"rule": "document_thin_task", "target": "Y1-DEV-01", "reason": "나중에"},
                   {"rule": "blank_page", "target": "page 9", "reason": "양식"}, {"rule": "colon_blank", "target": first["target"], "reason": " "}]
        report = audits.audit_final(self.project, document, template=form, waivers=waivers)
        self.assertEqual([w["target"] for w in report["waived"]], [first["target"]])
        self.assertEqual([w["why"].split(";")[0] for w in report["waivers_ignored"]],
                         ["this rule cannot be waived", "write the reason", "no finding has this rule and target"])
        for wrong, named in (({"check": "colon_blank", "target": first["target"], "reason": "양식"}, "it has check, target, reason"), ({"rule": "colon_blank", "target": ["section 0"], "reason": "양식"}, "each as text"),
                             ("전부", "it has '전부'"), ({**waivers[0], "note": "추가"}, "it has rule, target, reason, note")):
            with self.assertRaisesRegex(ValueError, r"waivers\[1\] takes rule, target and reason.*" + named):
                audits.audit_final(self.project, document, template=form, waivers=[waivers[0], wrong])
        later = write_hwpx(self.project / "output/later.hwpx", *parts, paragraph("연구책임자 성명 :"))
        again = audits.audit_final(self.project, later, template=form, waivers=waivers)
        self.assertEqual([f["target"] for f in again["blocking"] if f["rule"] == "colon_blank"], ["section 0: 연구책임자 성명 :"])

    def test_final_audit_skips_the_table_of_contents(self):
        self.write_all()
        contents = [paragraph("2-2. 연구개발 목표 및 내용 ………… 8"), paragraph("2-3. 수행일정 ………… 13")]
        document = write_hwpx(self.project / "output/final.hwpx", *contents, *body_parts(), paragraph("계측 보정비 8,000"))
        report = audits.audit_final(self.project, document)
        self.assertNotIn("document_missing_task", rules(report["blocking"]))
        self.assertEqual(len(report["tasks"]), 2)

    def test_final_audit_reports_when_the_part_is_not_found(self):
        self.write_all()
        document = write_hwpx(self.project / "output/final.hwpx", paragraph("다른 양식"))
        report = audits.audit_final(self.project, document)
        self.assertIn("plan_part_not_found", rules(report["blocking"]))
        report = audits.audit_final(self.project, document, start_heading="다른", end_heading="없음")
        self.assertNotIn("plan_part_not_found", rules(report["blocking"]))
        # A heading typed as printed may be no valid expression, and this document does not print it.
        report = audits.audit_final(self.project, document, start_heading="1) 연구개발 내용", end_heading="2) 추진 일정")
        self.assertIn("plan_part_not_found", rules(report["blocking"]))

    def test_the_research_part_is_found_under_the_heading_a_form_prints(self):
        self.write_all()
        core = [paragraph(line) for line in PLAN.splitlines() if line.strip()]
        boxed = [f'<hp:p><hp:run charPrIDRef="1"><hp:tbl rowCnt="1" colCnt="1"><hp:tr><hp:tc><hp:subList>{"".join(core)}</hp:subList><hp:cellAddr rowAddr="0" colAddr="0"/>'
                 '<hp:cellSpan rowSpan="1" colSpan="1"/></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>']

        def audit(start, end, body, *before, **headings):
            document = write_hwpx(self.project / "output/final.hwpx", *before, paragraph(start), *body, paragraph(end), paragraph("계측 보정비 8,000"))
            return audits.audit_final(self.project, document, **headings)

        typed = (("1) 연구개발 내용", "2) 추진 일정"), ("[본문 1] 연구개발 내용", "[본문 2] 추진 일정"), ("Ⅱ. 연구개발 목표 및 내용(10쪽 이내)", "Ⅲ. 추진 체계"),
                 ("2-2. 연구개발 목표 및 내용 ※ 연차별 개발 목표와 내용을 구체적으로 기재하며 단계가 구분되는 경우 단계별로 작성함(표와 그림 사용 가능)", "2-3. 일정"))
        for start, end in typed:
            report = audit(start, end, core, start_heading=start, end_heading=end)
            self.assertEqual(rules(report["blocking"]), {"pdf_not_audited", "template_not_given"}, start)
            self.assertEqual(len(report["tasks"]), 2)
        # "2.2" read as an expression also matches "2026년"; the heading the form prints comes first.
        dated = [paragraph("2026년 4월부터 9개월 동안 수행한다."), *core]
        self.assertEqual(len(audit("2.1 연구개발 내용", "2.2 추진 일정", dated, start_heading="2.1", end_heading="2.2")["tasks"]), 2)
        self.assertEqual(len(audit("2-2. 연구개발 목표 및 내용", "2-3. 일정", boxed)["tasks"]), 2)
        other = audit("3. 연구개발 목표 및 내용", "4. 추진 체계", core, paragraph("2-2. 국내외 연구 동향"), paragraph("동향 문장"), paragraph("2-3. 문제점"))
        found = [f for f in other["blocking"] if f["rule"] == "plan_part_without_tasks"]
        self.assertEqual(len(found), 1)
        self.assertIn("3. 연구개발 목표 및 내용", found[0]["detail"])
        self.assertNotIn("document_missing_task", rules(other["blocking"]))

    def test_every_file_the_audit_read_closes_the_gate_when_it_changes(self):
        """A request row marked as received, or a ledger added after the pass, has not been audited."""
        self.workspace.create("실제 과제", "펌프", "real", [])
        project = self.root / "실제 과제"
        write_work_files(project)
        (project / "RESEARCH.md").write_text("조사", encoding="utf-8")
        requests, ledger = project / audits.DATA_REQUEST_FILE, project / audits.BUDGET_FILE
        document, before, money = project / "output/work.hwpx", requests.read_bytes(), ledger.read_bytes()
        document.write_bytes(b"x")
        ledger.unlink()
        with patch.object(audits, "audit_research", return_value=[]):
            self.assertEqual([f["rule"] for f in audits.audit_project_cards(project)["blocking"]], [])
        self.assertEqual(audits.input_gate(document, self.root, 1), {"gate": "open"})
        for path, changed, original in ((requests, before + "\n추가".encode(), before), (requests, None, before), (ledger, money, None)):
            path.write_bytes(changed) if changed is not None else path.unlink()
            with self.assertRaisesRegex(ValueError, f"{path.name} changed after the audit"):
                audits.input_gate(document, self.root, 1)
            path.write_bytes(original) if original is not None else path.unlink()
            self.assertEqual(audits.input_gate(document, self.root, 1), {"gate": "open"})

    def test_a_work_file_in_another_encoding_is_named(self):
        self.write_all()
        for name in ("PLAN.md", "DEPTH_REVIEW.md", audits.CARDS_FILE):
            path = self.project / name
            kept = path.read_bytes()
            path.write_bytes(kept.decode("utf-8").encode("cp949", errors="replace"))
            with self.assertRaisesRegex(ValueError, f"{name} is not saved as UTF-8"):
                audits.audit_project_cards(self.project)
            path.write_bytes(kept)
        self.assertTrue(audits.audit_project_cards(self.project)["passed"])


class CellAlignmentTests(unittest.TestCase):
    """Values typed into a blank form cell inherit its justified paragraph and land at the left; the audit lists them per table."""

    @staticmethod
    def cell(row, col, lines, align="1", width=100, vert="CENTER"):
        body = "".join(f'<hp:p paraPrIDRef="{align}"><hp:run charPrIDRef="1"><hp:t>{escape(line)}</hp:t></hp:run></hp:p>' for line in lines)
        return (f'<hp:tc><hp:subList vertAlign="{vert}">{body}</hp:subList><hp:cellAddr rowAddr="{row}" colAddr="{col}"/>'
                f'<hp:cellSpan rowSpan="1" colSpan="1"/><hp:cellSz width="{width}" height="100"/></hp:tc>')

    def test_left_top_and_padded_values_are_listed_and_labels_are_not(self):
        rows = [[self.cell(0, 0, ["구분"]), self.cell(0, 1, ["25"]), self.cell(0, 2, ["DIN 5급"], align="2")],
                [self.cell(1, 0, ["1차", ""], align="2"), self.cell(1, 1, ["0.005"], align="2", vert="TOP"), self.cell(1, 2, ["접촉식 프로브"], width=200)],
                [self.cell(2, 0, ["[ √ ] 해당"]), self.cell(2, 1, ["2차 자체(입회), 3차 공인 시험 성적서 확보와 판정"]), self.cell(2, 2, ["", ""])]]
        body = "".join("<hp:tr>" + "".join(row) + "</hp:tr>" for row in rows)
        section = ET.fromstring(f'<hs:sec {NAMESPACES}><hp:p><hp:run charPrIDRef="1"><hp:tbl rowCnt="3" colCnt="3"><hp:sz width="300" height="300"/>{body}</hp:tbl></hp:run></hp:p></hs:sec>')
        findings = audits.audit_cell_alignment([(2, section)], {"1": "JUSTIFY", "2": "CENTER"}, {"구분", "1차"})
        self.assertEqual(len(findings), 1)
        finding = findings[0]
        self.assertEqual((finding["severity"], finding["target"]), ("block", "section 2 table 0"))
        self.assertEqual((finding["cells"], finding["top_cells"], finding["padded_cells"]), ([[0, 1]], [[1, 1]], [[1, 0]]))
        self.assertIn("cell_alignment", audits.WAIVABLE)
        self.assertEqual(audits.audit_cell_alignment([(2, section)], {"1": "CENTER", "2": "CENTER"}, {"구분", "1차"})[0]["cells"], [])


    def test_blank_lines_are_still_seen_after_hancom_saved_the_file(self):
        cache = '<hp:linesegarray><hp:lineseg textpos="0"/></hp:linesegarray></hp:p>'
        row = "".join(self.cell(0, col, lines, align="2").replace("</hp:p>", cache) for col, lines in enumerate((["구분", ""], ["25", ""], ["30"])))
        section = ET.fromstring(f'<hs:sec {NAMESPACES}><hp:p><hp:run charPrIDRef="1"><hp:tbl rowCnt="1" colCnt="3"><hp:sz width="300" height="100"/><hp:tr>{row}</hp:tr></hp:tbl></hp:run></hp:p></hs:sec>')
        # The label's blank line may be the form's own; the one beside the typed value is not.
        self.assertEqual([finding["padded_cells"] for finding in audits.audit_cell_alignment([(0, section)], {"2": "CENTER"}, {"구분"})], [[[0, 1]]])


class TaskTextTests(unittest.TestCase):
    """Which lines of a manuscript or a document count as the text of a task."""

    first, second = (card["title"] for card in CARDS["cards"])
    lines = [line for line in PLAN.splitlines() if line.strip()]
    cut = next(index for index, line in enumerate(PLAN.replace("\n\n", "\n").splitlines()) if CARDS["cards"][1]["title"] in line)

    def problems(self, lines, cards=CARDS["cards"]):
        return {(f["rule"], f["target"]) for f in audits.audit_text_against_cards(lines, cards, "plan", "real")[0] if f["severity"] == "block"}

    def final(self, *parts, **options):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            write_work_files(project)
            (project / "PROJECT_STATE.json").write_text('{"mode": "fictional", "gate": 1}', encoding="utf-8")
            write_hwpx(project / "form.hwpx", paragraph("2-2. 연구개발 목표 및 내용"), paragraph("2-3. 연구개발과제 수행일정"))
            report = audits.audit_final(project, write_hwpx(project / "final.hwpx", *parts, paragraph("계측 보정비 8,000천원")), None, project / "form.hwpx", [], **options)
        return {(f["rule"], f["target"]) for f in report["blocking"]} - {("pdf_not_audited", "pdf")}

    def test_a_title_is_found_behind_any_item_mark(self):
        for mark in ("□ ", "o ", "- ", "1) ", "(1) ", "⑪ ", "### ", "**", "가. ", "가) ", "(가) ", "㉮ ", "ⓐ ", "▶ ", "• ", "ㅁ ", "☐ ", "➊ ", "❶ ", "‣ ", "「", "[", "< ", "Ⅰ. ", "A. ", "ii) ", "1차년도 ", "1차 연도 ", "2-2-1. ", "[1차] ",
                     "[과업 1] ", "세부과업 1. ", "핵심기술 1) ", "WP1. ", "T-1 ", "[Y1-DEV-01] ", "\uf0a7 ", "\u200b□ ", "\u3000□ "):
            self.assertEqual(audits._task_blocks([mark + self.first, "- 시험함"], CARDS["cards"][:1]), {"Y1-DEV-01": [mark + self.first, "- 시험함"]}, mark)
        for before in ("앞에서 말한 ", "| ", "산출물은 ", "o 현장 ", "기술개발 "):
            self.assertEqual(audits._task_blocks([before + self.first, "- 시험함"], CARDS["cards"][:1]), {}, before)
        started = time.perf_counter()
        audits._task_blocks([(mark * 20_000) + self.first for mark in ("o", "1", "과업1", "가.", "연구개발", "A.", "ii.")], CARDS["cards"])
        self.assertLess(time.perf_counter() - started, 5)

    def test_items_numbered_like_the_forms_headings_stay_in_their_task(self):
        def numbered(number, title, items):
            return [title] + [f"{number}-{index}. {line.lstrip('o- ')}" for index, line in enumerate(items, 1)]
        for first, second in ((1, 2), (3, 4)):
            for title in ("{}. ", "({}) ", "### {}. "):
                plan = ["2-2. 연구개발 목표 및 내용", *numbered(first, title.format(first) + self.first, self.lines[1:self.cut]), *numbered(second, title.format(second) + self.second, self.lines[self.cut + 1:]), "2-3. 추진 일정", "3-1. 추진전략", "- 뒤 장"]
                self.assertEqual(self.problems(plan), set(), (first, title))
                self.assertEqual(self.final(*map(paragraph, plan)), set(), (first, title))
        cards = [{"id": name, "title": f"{name} 장치 시험"} for name in "ABC"]
        plan = ["2-2. 연구개발 내용", "□ A 장치 시험", "1-1. 입력", "1-2. 방법", "□ B 장치 시험", "2-1. 입력", "2-2. 방법", "2-3. 판정", "□ C 장치 시험", "3-1. 입력", "3-2. 방법", "2-3. 추진 일정", "- 일정"]
        self.assertEqual({name: len(block) for name, block in audits._task_blocks(plan, cards).items()}, {"A": 3, "B": 4, "C": 3})

    def test_the_text_of_later_chapters_is_not_the_last_tasks(self):
        thin = [*self.lines[:self.cut], f"□ {self.second}"]
        later = ["- 유량 구간 4개를 100개 표본으로 비교하고 오차 3% 이내이면 신뢰함", "- 병행 측정은 직관부에서만 가능해 다른 위치의 오차는 모름", "- 초과하면 휴대용 계측기를 기준으로 측정 기간을 늘림"]
        for before, after in (("## 연구내용·방법·일정", "## 추진체계·역량"), ("## 1) 연구개발 내용", "## 2) 추진체계"), ("#[2-2] 연구개발 내용", "#[3-1] 추진체계"), ("2-2. 연구개발 내용", "2-3. 추진 일정"), ("1차년도", "(2) 2차년도 연구개발 목표 및 내용"),
                              ("[주관연구개발기관(가상정밀)]", "[공동연구개발기관1(가상대학교)]")):
            self.assertIn(("plan_thin_task", "Y1-SITE-01"), self.problems([before, *thin, after, *later]), after)
            self.assertEqual(self.problems([before, *self.lines, after, *later]), set(), after)

    def test_a_list_that_names_the_tasks_again_is_not_their_text(self):
        goals = [f"- {self.first}: 구간 목록", f"- {self.second}: 신뢰 판정표"]
        schedule = [f"- {self.second}: 2026.06~2026.08", f"- {self.first}: 2026.06~2026.11", *["- 사업화는 가상 A공장에서 시작함"] * 20]
        self.assertEqual(self.problems(["1) 목표", *goals, "2) 연구개발 내용", *self.lines, "3) 추진 일정", *schedule]), set())
        # A sentence or a handoff list may name the next task in the middle of this one's text.
        for mention in (f"- {self.second} 결과를 받아 구간을 다시 고름", f"- {self.second}: 구간 목록을 2026.11에 넘김"):
            self.assertEqual(self.problems([*self.lines[:3], mention, *self.lines[3:]]), set(), mention)

    def test_the_longer_of_two_titles_opens_the_line(self):
        cards = [{"id": "A", "title": "제어기 시제품 제작"}, {"id": "B", "title": "제어기 시제품 제작 및 시험"}]
        plan = ["□ 제어기 시제품 제작", "- 만듦", "□ 제어기 시제품 제작 및 시험", "- 시험함", "- 판정함"]
        self.assertEqual(audits._task_blocks(plan, cards), {"A": plan[:2], "B": plan[2:]})

    def test_tables_and_frames_of_the_document_are_read(self):
        condition = next(line for line in self.lines if "구간당 100개 표본" in line)
        short = condition.replace("유량 구간 4개에서 구간당 100개 표본으로 ", "")
        self.assertNotEqual(short, condition)
        rows = table([["시험", "조건", "표본"], ["병행 측정", "유량 구간 4개", "구간당 100개"]])
        text = [short if line == condition else line for line in self.lines]
        at = text.index(short) + 1
        heads = [paragraph("2-2. 연구개발 목표 및 내용"), paragraph("2-3. 연구개발과제 수행일정")]
        self.assertEqual(self.final(heads[0], *map(paragraph, text[:at]), rows, *map(paragraph, text[at:]), heads[1]), set())
        self.assertEqual({rule for rule, _ in self.final(heads[0], *map(paragraph, text), heads[1])}, {"document_missing_measure"})
        framed = f'<hp:p><hp:run charPrIDRef="1"><hp:tbl><hp:tr><hp:tc><hp:subList>{"".join(map(paragraph, self.lines[self.cut:]))}</hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>'
        self.assertEqual(self.final(heads[0], *map(paragraph, self.lines[:self.cut]), framed, heads[1]), set())
        self.assertEqual(audits._sub_items(["□ 과업", "- 방법", "| 시험 | 조건", "| 가 | 나", "- 판정"]), 3)

    def test_the_part_may_run_over_two_sections(self):
        body = [f'<hs:sec {NAMESPACES}>{"".join(map(paragraph, lines))}</hs:sec>' for lines in (["2-2. 연구개발 목표 및 내용", *self.lines[:self.cut]], [*self.lines[self.cut:], "2-3. 연구개발과제 수행일정", "뒤 장"])]
        part, ended = audits.plan_part([(index, ET.fromstring(text)) for index, text in enumerate(body)], r"2\s*-\s*2\s*\.", r"2\s*-\s*3\s*\.")
        self.assertEqual(([text for text, _ in part][1:], ended), (self.lines, True))

    def test_a_missing_next_heading_is_said(self):
        body = [paragraph("1) 연구개발 내용"), *map(paragraph, self.lines), paragraph("2) 추진 일정"), paragraph("뒤 장")]
        self.assertEqual(self.final(*body, start_heading="1) 연구개발 내용"), {("plan_part_end_not_found", "document")})
        self.assertEqual(self.final(*body, start_heading="1) 연구개발 내용", end_heading="2) 추진일정표"), {("plan_part_end_not_found", "document")})
        self.assertEqual(self.final(*body, start_heading="1) 연구개발 내용", end_heading="2) 추진 일정"), set())
        self.assertEqual(self.final(*body[:-2], start_heading="1) 연구개발 내용", end_heading=""), set())
        self.assertEqual(audits._shown(r"2\s*-\s*3\s*\."), "2-3.")

    def test_digits_of_a_cards_name_are_not_values(self):
        cards = deepcopy(CARDS["cards"])
        cards[1]["id"] = "SITE-977"
        cards[0]["criteria"][0]["text"] = "변동계수 5% 이하이고 SITE-977의 몫 이하"
        self.assertEqual(self.problems(PLAN.splitlines(), cards), set())
        cards[0]["criteria"][0]["text"] = "변동계수 5% 이하이고 977 W 이하"
        self.assertEqual(self.problems(PLAN.splitlines(), cards), {("plan_missing_value", "Y1-DEV-01")})


class SectionFigureTests(unittest.TestCase):
    """Every year-and-institution block of 2-2 needs its own picture; the table of contents, the form's unnamed blocks and years marked 해당 없음 do not count."""

    def test_blocks_without_a_picture_are_listed(self):
        picture = '<hp:p><hp:run charPrIDRef="1"><hp:pic/></hp:run></hp:p>'
        lines = ["2-2. 개발목표 및 개발내용\t10", "2-3. 수행일정\t27", "2-2. 연구개발 목표 및 내용", "(1) 1차년도", "[주관연구개발기관(가상기어정밀(주))]", "목표",
                 "[공동연구개발기관1(가상대학교)]", "목표", "[주관연구개발기관(가상기어정밀(주))]", "□ 시험대 구축", picture,
                 "[공동연구개발기관1(가상대학교)]", "□ 측정 체계", "[국외기관(기관명 기입)]", "(2) 2차년도", "[주관연구개발기관(가상기어정밀(주))]", "□ 시작품",
                 "(3) 3차년도", "[주관연구개발기관(가상기어정밀(주))]", "해당 없음(총 연구개발기간 2년)", "[공동연구개발기관1(가상대학교)]", "o 해당없음",
                 "2-3. 연구개발과제 수행일정"]
        body = "".join(line if line.startswith("<hp:p>") else paragraph(line) for line in lines)
        section = ET.fromstring(f'<hs:sec {NAMESPACES}>{body}</hs:sec>')
        findings = audits.audit_section_figures(audits.plan_part([(2, section)], r"2\s*-\s*2\s*\.", r"2\s*-\s*3\s*\.")[0])
        self.assertEqual([f["target"] for f in findings], ["1차년도 공동연구개발기관1(가상대학교)", "2차년도 주관연구개발기관(가상기어정밀(주))"])
        self.assertEqual({f["severity"] for f in findings}, {"block"})
        self.assertIn("section22_block_without_figure", audits.WAIVABLE)

    def test_blocks_are_seen_under_the_headings_real_plans_use(self):
        def targets(*lines):
            section = ET.fromstring(f'<hs:sec {NAMESPACES}>{"".join(map(paragraph, ("2-2. 연구개발 목표 및 내용", *lines, "2-3. 일정")))}</hs:sec>')
            return [(f["rule"], f["target"]) for f in audits.audit_section_figures(audits.plan_part([(2, section)], r"2\s*-\s*2\s*\.", r"2\s*-\s*3\s*\.")[0])]
        rule, work = "section22_block_without_figure", ["□ 시험대 구축과 흔들림 측정", "o 현행 장비의 흔들림을 10회 측정함", "- 넘으면 베어링을 바꾸고 다시 잼"]
        for heading, name in (("[주관연구개발기관([확인필요: 기관명])]", "주관연구개발기관([확인필요: 기관명])"), ("[주관연구개발기관 : 가상프레스(주)]", "주관연구개발기관(가상프레스(주))"),
                              ("[공동연구개발기관 2(수요기업, [확인필요: 기관명])]", "공동연구개발기관2(수요기업, [확인필요: 기관명])"), ("[주관연구개발기관]", "주관연구개발기관"), ("[주관연구개발기관(기관명 기입)]", "주관연구개발기관(기관명 기입)")):
            self.assertEqual(targets("2차년도 (2027.01~2027.12)", heading, *work, "2차년도에 정한 구조를 3차년도에 넓힘"), [(rule, f"2차년도 {name}")], heading)
        self.assertEqual(targets("(1) 1차년도", "[주관연구개발기관(기관명 기입)]", "□"), [("section22_blocks_not_found", "document")])
        self.assertEqual(targets("1차년도", "주관기관의 과업", *work), [("section22_blocks_not_found", "document")])
        self.assertEqual(targets("2차년도", "[공동연구개발기관N(가상대학교)]", *work), [(rule, "2차년도 공동연구개발기관N(가상대학교)")])
        # A year the project does not have: the form's blocks stay and say so.
        unused = ["3차년도", "[공동연구개발기관1(해당 없음)]", "o 해당 없음", "[공동연구개발기관N(기관명 기입)]", "o 해당 없음", "[국외기관(해당 없음)]", "o 총 연구개발기간이 24개월임"]
        self.assertEqual(targets("2차년도", "[주관연구개발기관(가상제어)]", *work, *unused), [(rule, "2차년도 주관연구개발기관(가상제어)")])

    def test_years_are_told_apart_however_the_form_writes_them(self):
        picture = '<hp:p><hp:run charPrIDRef="1"><hp:pic/></hp:run></hp:p>'
        def targets(first, second):
            block = ["[주관연구개발기관(가상제어)]", "□ 시험대 구축과 흔들림 측정"]
            parts = [*map(paragraph, ("2-2. 연구개발 목표 및 내용", first, *block)), picture, *map(paragraph, (second, *block, "2-3. 일정"))]
            section = ET.fromstring(f'<hs:sec {NAMESPACES}>{"".join(parts)}</hs:sec>')
            return [f["target"] for f in audits.audit_section_figures(audits.plan_part([(2, section)], r"2\s*-\s*2\s*\.", r"2\s*-\s*3\s*\.")[0])]
        for first, second in (("(1) 1차년도", "(2) 2차년도"), ("1년차", "2년차"), ("□ 1차연도 연구개발 내용", "□ 2차연도 연구개발 내용"), ("제1차년도", "제2차년도"), ("▶ 1차 년도 추진 내용", "▶ 2차 년도 추진 내용")):
            self.assertEqual(targets(first, second), ["2차년도 주관연구개발기관(가상제어)"], second)
        for first, second in (("1단계 1차년도", "2단계 1차년도"), ("(1단계 1년차)", "(2단계 1년차)")):
            self.assertEqual(targets(first, second), ["2단계 1차년도 주관연구개발기관(가상제어)"], second)


class DeletedSentenceTests(unittest.TestCase):
    def test_a_path_deleted_from_the_text_is_noted_even_when_its_words_recur(self):
        def found(text):
            return [f for f in audits.audit_text_against_cards(text.splitlines(), CARDS["cards"], "document", "fictional")[0] if f["rule"] == "document_no_paragraph_for"]

        self.assertEqual(found(PLAN), [])
        sentence = " 교체 뒤에도 넘으면 휴대용 계측기의 교정 상태와 설치 위치를 다시 확인하며 측정 기간을 1개월 늘리고, 그래도 넘는 유량 구간은 기준운전 산정에서 뺌."
        self.assertIn(sentence, PLAN)
        # "휴대용", "계측기", "측정" still stand in the method, so counting words over the whole task sees nothing.
        cards = deepcopy(CARDS["cards"])
        cut = PLAN.replace(sentence, "").replace("신뢰 기준으로 삼음", "신뢰 판단에 씀")
        notes = [f for f in audits.audit_text_against_cards(cut.splitlines(), cards, "document", "fictional")[0] if f["target"] == "Y1-SITE-01" and "기간을" in f["detail"]]
        self.assertEqual([(f["severity"], f["rule"]) for f in notes], [("check", "document_no_paragraph_for")])


    def test_a_gate_whose_words_only_stand_here_and_there_is_noted(self):
        rule = "1차년도 말에 테이블 시험대가 흔들림 0.005 mm를 만족하고 상세 설계가 승인되어야 2차년도 제작에 들어간다"
        data = {"stage_gates": [{"year": 1, "rule": rule}], "kpis": [{"id": "K1", "raised_by": {"1": "직결 구동 테이블로 바꾸고 예압을 조정하여 편심을 없앰"}}]}
        whole = [f"- {rule}.", "- 직결 구동 테이블로 바꾸고 예압을 조정하여 편심을 없앤다"]
        self.assertEqual(audits.audit_stage_gates(data, whole, "document"), [])
        parts = ["1차년도 말에 보고함", "테이블 시험대가 도착함", "흔들림 0.005 mm를 목표로 함", "계약 조건을 만족하고 통보함", "상세 설계가 끝남", "승인되어야 함", "2차년도 제작에 쓸 소재",
                 "직결 방식을 검토함", "구동 전원을 확인함", "예압을 재고 기록함", "편심을 잼"]
        found = audits.audit_stage_gates(data, parts, "document")
        self.assertEqual({(f["severity"], f["rule"], f["target"]) for f in found}, {("check", "document_no_paragraph_for", "stage gate 1"), ("check", "document_no_paragraph_for", "K1")})


class LongLineTests(unittest.TestCase):
    """A line a model writes by mistake (one factor or mark repeated a thousand times) must not hang the audit."""

    def test_no_pattern_grows_faster_than_the_square_of_the_line(self):
        import re
        import time
        patterns = [value for value in vars(audits).values() if isinstance(value, re.Pattern)] + [re.compile(value) for value in audits._PLACEHOLDER.values()]
        for unit in ("10⁻³×", "1,×", "10³ m² × ", "1×1=", "1 % × ", "2026.04~", " ", "·", "[주관연구개발기관(", "2차년도 ", "→ 채택 "):
            for length in (80, 400):
                line = (unit * length)[:length]
                for pattern in patterns:
                    started = time.perf_counter()
                    for _ in pattern.finditer(line):
                        pass
                    self.assertLess(time.perf_counter() - started, 1.0, (pattern.pattern[:60], unit))


class TableRoomTests(unittest.TestCase):
    """A picture must fit the cell or page body that holds it, and a row must not keep a height from content taken out of it."""

    PAGE = '<hp:p><hp:run charPrIDRef="1"><hp:secPr><hp:pagePr width="59528" height="84188"><hp:margin left="5669" right="5669" gutter="0"/></hp:pagePr></hp:secPr></hp:run></hp:p>'

    @staticmethod
    def row(r, height, text, picture_width=None):
        inner = f'<hp:pic><hp:sz width="{picture_width}" height="20000"/></hp:pic>' if picture_width else ""
        return (f'<hp:tr><hp:tc><hp:subList><hp:p><hp:run charPrIDRef="1"><hp:t>{text}</hp:t>{inner}</hp:run></hp:p></hp:subList>'
                f'<hp:cellAddr rowAddr="{r}" colAddr="0"/><hp:cellSpan rowSpan="1" colSpan="1"/><hp:cellSz width="38570" height="{height}"/>'
                '<hp:cellMargin left="141" right="141" top="141" bottom="141"/></hp:tc></hp:tr>')

    def findings(self, *rows, outside=""):
        section = ET.fromstring(f'<hs:sec {NAMESPACES}>{self.PAGE}<hp:p><hp:run charPrIDRef="1"><hp:tbl>{"".join(rows)}</hp:tbl></hp:run></hp:p>{outside}</hs:sec>')
        return audits.audit_table_room([(2, section)], {"1": 1000})

    def test_a_picture_wider_than_its_cell_or_the_page_blocks(self):
        found = self.findings(self.row(0, 3046, "추진체계", picture_width=42519))
        self.assertEqual([(f["rule"], f["severity"]) for f in found], [("figure_wider_than_room", "block")])
        self.assertEqual(self.findings(self.row(0, 3046, "추진체계", picture_width=38000)), [])
        wide = '<hp:p><hp:run charPrIDRef="1"><hp:pic><hp:sz width="52000" height="20000"/></hp:pic></hp:run></hp:p>'
        self.assertEqual([f["rule"] for f in self.findings(self.row(0, 3046, "칸"), outside=wide)], ["figure_wider_than_room"])
        self.assertNotIn("figure_wider_than_room", audits.WAIVABLE)

    def test_a_sideways_page_is_as_wide_as_the_paper_is_tall(self):
        # Hancom keeps the upright paper size and marks the section landscape="NARROWLY".
        sideways = self.PAGE.replace('height="84188"', 'height="84188" landscape="NARROWLY"')
        picture = '<hp:p><hp:run charPrIDRef="1"><hp:pic><hp:sz width="{}" height="20000"/></hp:pic></hp:run></hp:p>'
        for width, rules_found in ((72000, []), (73500, ["figure_wider_than_room"])):
            section = ET.fromstring(f'<hs:sec {NAMESPACES}>{sideways}{picture.format(width)}</hs:sec>')
            self.assertEqual([f["rule"] for f in audits.audit_table_room([(2, section)], {"1": 1000})], rules_found, width)

    def test_a_row_left_tall_after_its_content_left_blocks(self):
        found = self.findings(self.row(0, 29697, "1단계-1차년도 가상기어정밀이 오차를 분해한다"), self.row(1, 3046, "2차년도"))
        self.assertEqual([(f["rule"], f["target"]) for f in found], [("table_row_left_tall", "section 2 table 0 row 0")])
        self.assertIn("fit_rows [0]", found[0]["detail"])
        # A tall row that holds a picture or a long text is sized by its content.
        self.assertEqual(self.findings(self.row(0, 29697, "그림", picture_width=38000)), [])
        self.assertEqual(self.findings(self.row(0, 29697, "가" * 900)), [])

    def test_a_working_file_name_in_a_caption_blocks(self):
        with TemporaryDirectory() as folder:
            path = write_hwpx(Path(folder) / "doc.hwpx", paragraph("<그림 3> 추진체계(편집 원본: F03_추진체계.svg)"), paragraph("IRIS에 PDF로 제출한다"))
            found = [f for f in audits.audit_fields(path, "real")[0] if f["rule"] == "work_file_in_document"]
        self.assertEqual(len(found), 1)
        self.assertIn("F03_추진체계.svg", found[0]["detail"])


class UnprintedTests(unittest.TestCase):
    """What Hancom keeps on one page and what lies too far to the right is not always on the paper."""

    UPRIGHT = '<hp:pagePr landscape="WIDELY" width="59528" height="84188"><hp:margin left="5669" right="5669" top="5668" bottom="4252" header="0" footer="0" gutter="0"/></hp:pagePr>'
    SIDEWAYS = '<hp:pagePr landscape="NARROWLY" width="59528" height="84188"><hp:margin left="2500" right="2500" top="2835" bottom="2835" header="0" footer="0" gutter="0"/></hp:pagePr>'

    @staticmethod
    def cell(row, column, text, width=20000, height=1500, span=1, inner="", across=1, fill="1"):
        return (f'<hp:tc borderFillIDRef="{fill}"><hp:subList>{paragraph(text)}{inner}</hp:subList><hp:cellAddr rowAddr="{row}" colAddr="{column}"/>'
                f'<hp:cellSpan rowSpan="{span}" colSpan="{across}"/><hp:cellSz width="{width}" height="{height * span}"/></hp:tc>')

    @staticmethod
    def table(rows, character="1", split="CELL"):
        return f'<hp:tbl rowCnt="{len(rows)}" pageBreak="{split}"><hp:pos treatAsChar="{character}"/>{"".join("<hp:tr>" + "".join(row) + "</hp:tr>" for row in rows)}</hp:tbl>'

    def rows(self, count=40, merged=0, **size):
        """A numbered line in every row, behind one merged cell over the rows from 1 on when merged is given."""
        first = lambda row: [self.cell(row, 0, "Partner", span=merged, **size)] if merged and row == 1 else [] if merged and 1 < row <= merged else [self.cell(row, 0, "", **size)]
        return [first(row) + [self.cell(row, 1, f"Sample row {row:03}", **size)] for row in range(count)]

    def audit(self, tables, *printed, page=None, turn=False, align="JUSTIFY"):
        """The findings for these tables with a PDF of the printed pages, given as words with their places and as content streams, or without a PDF. Cells with the fill 2 have a line at the right, align is that of the paragraph with the tables."""
        section = ET.fromstring(f'<hs:sec {NAMESPACES}><hp:p><hp:run charPrIDRef="1"><hp:secPr>{page or self.UPRIGHT}</hp:secPr></hp:run></hp:p><hp:p paraPrIDRef="7"><hp:run charPrIDRef="1">{tables}</hp:run></hp:p></hs:sec>')
        if not printed:
            return audits.audit_unprinted([(2, section)], None, set(), {})
        with TemporaryDirectory() as folder:
            write_text_pdf(Path(folder) / "out.pdf", [b"".join(item if isinstance(item, bytes) else pdf_text(*item) for item in lines) for lines in printed], dict.fromkeys(range(len(printed)), ("595 842] /Rotate 90 /CropBox [0 0 595 842",) if turn else (842, 595)) if page else None)
            return audits.audit_unprinted([(2, section)], Path(folder) / "out.pdf", {"2"}, {"7": align})

    @staticmethod
    def printed(count, first=800, step=26):
        return [(60, first - step * row, f"Sample row {row:03}") for row in range(count)]

    def test_rows_kept_on_one_page_and_missing_from_the_paper_block(self):
        for options, reason in (({}, "treated as a character"), ({"character": "0", "split": "NONE"}, "page_break NONE"), ({"character": "0", "split": "TABLE"}, "Rows 1–39 are joined by a merged cell")):
            with self.subTest(reason=reason):
                finding, = self.audit(self.table(self.rows(merged=39), **options), self.printed(30))
                self.assertEqual((finding["rule"], finding["severity"], finding["target"], finding["pages"]), ("table_cut_at_page_end", "block", "section 2 table 0", [1]))
                for part in (reason, "not on the paper of page 1 of this PDF: 10 lines from “Sample row 030” on", "as_character false, page_break CELL and repeat_header true"):
                    self.assertIn(part, finding["detail"])
        self.assertIn("table_cut_at_page_end", audits.WAIVABLE)

    def test_the_heights_of_the_rows_are_worked_out_once_for_a_table(self):
        # Once for every row of a table that breaks between its rows took minutes for some thousand rows.
        table = self.table(self.rows(30), character="0", split="TABLE")
        with patch.object(audits, "row_heights", wraps=audits.row_heights) as worked:
            self.assertEqual(self.audit(table, self.printed(30)), [])
        worked.assert_called_once()
        rows = [[self.cell(0, column, "", height=height) for column, height in enumerate((900, 2500, 1500))], [self.cell(1, 0, "", height=700)]]
        self.assertEqual(documents.row_heights(ET.fromstring(self.table(rows).replace("<hp:tbl", f"<hp:tbl {NAMESPACES}", 1))), {0: 2500, 1: 700})

    def test_rows_that_may_go_on_overleaf_are_left_alone(self):
        for merged, split in ((39, "CELL"), (0, "TABLE")):
            self.assertEqual(self.audit(self.table(self.rows(merged=merged), character="0", split=split), self.printed(30)), [], split)
        self.assertEqual(self.audit(self.table(self.rows(30)), self.printed(30)), [])

    def test_one_line_counts_when_it_is_drawn_below_the_paper(self):
        rows, last_below = self.rows(10), self.printed(9) + [(60, -20, "Sample row 009")]
        # One line the PDF does not hold at all may be one whose letters it dropped, so that is no more than a hint.
        for printed, severity in ((last_below, "block"), (self.printed(9), "check")):
            finding, = self.audit(self.table(rows), printed)
            self.assertEqual(finding["severity"], severity)
            self.assertIn("1 line from “Sample row 009” on", finding["detail"])
        # The paper can end inside the last row.
        inside = self.rows(9) + [[self.cell(9, 0, ""), self.cell(9, 1, "Sample row 009", inner="".join(map(paragraph, ("Signature of the partner", "Date of the agreement"))))]]
        finding, = self.audit(self.table(inside), self.printed(10))
        self.assertIn("2 lines from “Signature of the partner” on", finding["detail"])

    def test_a_form_filled_in_for_two_partners_is_looked_for_page_by_page(self):
        form = lambda partner: self.table([[self.cell(0, 0, f"Application of the {partner} partner"), self.cell(0, 1, "")]] + self.rows(31)[1:])
        page = lambda partner, count: [(60, 820, f"Application of the {partner} partner")] + self.printed(count)[1:]
        first, second = page("first", 31), page("second", 21)
        finding, = self.audit(form("first") + form("second"), first, second)
        self.assertEqual((finding["target"], finding["severity"], finding["pages"]), ("section 2 table 1", "block", [2]))
        self.assertIn("page 2 of this PDF: 10 lines from “Sample row 021” on", finding["detail"])
        self.assertEqual([(f["target"], f["pages"]) for f in self.audit(form("first") + form("second"), page("first", 21), page("second", 31))], [("section 2 table 0", [1])])
        self.assertEqual(self.audit(form("first") + form("second"), first, page("second", 31)), [])
        # A table without a line of its own is on the page between its neighbours that holds most of it.
        name = lambda partner: self.table([[self.cell(0, 0, f"Name of the {partner} partner")]])
        page, plain = lambda partner: [(60, 700, f"Name of the {partner} partner")], self.table(self.rows(30))
        finding, = self.audit(name("first") + plain + name("second") + plain, page("first"), self.printed(20), page("second"), self.printed(30))
        self.assertEqual((finding["target"], finding["pages"]), ("section 2 table 1", [2]))

    def test_a_table_without_words_of_its_own_is_looked_for_on_every_page_between_its_neighbours(self):
        # Fourteen partners fill in the same form; the last two end in other rows than the twelve before them.
        ends = ["Usual"] * 12 + ["Other"] * 2
        lines = lambda end: [f"{'Sample' if row < 20 else end} {row:03}" for row in range(30)]
        table = lambda end: self.table([[self.cell(row, 0, line)] for row, line in enumerate(lines(end))])
        page = lambda end: [(60, 800 - 26 * row, line) for row, line in enumerate(lines(end))]
        self.assertEqual(self.audit("".join(map(table, ends)), *map(page, ends)), [])

    def filled(self, rows, **options):
        return self.table([[self.cell(number, column, words) for column, words in enumerate(row)] for number, row in enumerate(rows)], **options)

    @staticmethod
    def laid(rows, first=800):
        return [(60 + 40 * column, first - 20 * number, words) for number, row in enumerate(rows) for column, words in enumerate(row) if words]

    def test_two_tables_with_the_same_labels_are_told_apart_by_the_order_of_their_lines(self):
        staff = lambda seed: [("Name", "Grade", "Pay", "Share")] + [(("Kim", "Lee", "Park")[row * seed % 3], ("Senior", "Junior")[(row + seed) % 2], f"{(row * 37 + seed * 11) % 90 + 10}00", f"{row * seed % 9 + 1}0") for row in range(20)]
        first, second = staff(1), staff(2)
        for shown in (17, 9, 6):
            with self.subTest(shown=shown):
                finding, = self.audit(self.filled(first) + self.filled(second), self.laid(first[:shown]), self.laid(second))
                self.assertEqual((finding["target"], finding["severity"], finding["pages"]), ("section 2 table 0", "block", [1]))
                self.assertIn(f"{4 * (21 - shown)} lines from “{first[shown][0]}” on", finding["detail"])
        self.assertEqual(self.audit(self.filled(first) + self.filled(second), self.laid(first), self.laid(second)), [])
        # A cell with a single figure stands between its neighbours, too.
        first, second = ([("Design", "Parts", "Acme", count, "61"), ("Design", "Bolts", "Acme", count, amount)] for count, amount in (("0", "42"), ("", "43")))
        self.assertEqual(self.audit(self.filled(first) + self.filled(second), self.laid(first), self.laid(second)), [])

    def test_a_table_is_found_when_the_pdf_has_its_lines_in_another_order(self):
        rows = [("Name", "1", "2", "3")] + [(("Kim", "Lee", "Park")[row * row % 3], "0", "0", "0") for row in range(12)]
        by_columns = lambda count: sorted(self.laid(rows[:count]))
        self.assertEqual(self.audit(self.filled(rows), by_columns(13)), [])
        finding, = self.audit(self.filled(rows), by_columns(9))
        self.assertEqual((finding["severity"], finding["pages"]), ("block", [1]))
        self.assertIn("4 lines from", finding["detail"])

    def test_a_floating_table_may_be_printed_behind_the_text_that_follows_it(self):
        months, none = [str(month) for month in range(1, 13)], ["0"] * 12
        head, behind = ("Item", *months), [(60, 60, "Words behind the table")]
        short, long = [head] + [("Pay", *none)] * 3, [head] + [("Pay", *none)] * 12 + [("Sum", *none)]
        body = lambda first: "".join(self.filled(rows, character="0", split="NONE") for rows in (first, long)) + paragraph("Words behind the table")
        others = [[(60, 800, "Another page")]] * 2
        for between in (0, 1):
            with self.subTest(between=between):
                self.assertEqual(self.audit(body(short), self.laid(short) + behind, *others[:between], self.laid(long)), [])
                finding, = self.audit(body(short), self.laid(short) + behind, *others[:between], self.laid(long[:9]))
                self.assertEqual((finding["target"], finding["severity"], finding["pages"]), ("section 2 table 1", "block", [between + 2]))
        # Still further back it is not looked for, and the page of another table with the same first row is not taken for its own.
        rent = [head, ("Rent", *months)]
        self.assertEqual(self.audit(body(rent), self.laid(rent) + behind, *others, self.laid(long)), [])
        twice = "".join(self.filled(long, character="0", split="NONE") + paragraph(words) for words in ("Words between the two", "Words behind the table"))
        finding, = self.audit(twice, self.laid(long[:9]), [(60, 800, "Words between the two")], *others, self.laid(long) + behind)
        self.assertEqual((finding["target"], finding["pages"]), ("section 2 table 0", [1]))

    def test_a_table_that_is_on_no_page_at_all_blocks(self):
        name = lambda partner: self.table([[self.cell(0, 0, f"Name of the {partner} partner")]])
        page = lambda partner: [(60, 700, f"Name of the {partner} partner")]
        tables = name("first") + self.table(self.rows(20)) + name("second")
        finding, = self.audit(tables, page("first"), page("second"))
        self.assertEqual((finding["severity"], finding["target"], finding["pages"]), ("block", "section 2 table 1", []))
        self.assertIn("not on the paper of this PDF: 20 lines from “Sample row 000” on", finding["detail"])
        # It may be on a page that is only a picture.
        self.assertEqual(self.audit(tables, page("first"), [], page("second")), [])
        # One line that another page has as well does not make that page the one of the table.
        plain = self.table(self.rows(30))
        self.assertEqual(self.audit(name("first") + plain + name("second") + plain, page("first"), self.printed(30), page("second"), [], self.printed(1)), [])

    def test_words_that_stand_elsewhere_on_the_page_do_not_hide_a_lost_end(self):
        # One of the lost lines is printed at another place too.
        rows = self.rows(25) + [[self.cell(25, 0, ""), self.cell(25, 1, "Checked by hand")]] + self.rows(30)[26:]
        finding, = self.audit(self.table(rows), self.printed(20) + [(300, 100, "Checked by hand")])
        self.assertEqual(finding["severity"], "block")
        self.assertIn("9 lines from “Sample row 020” on", finding["detail"])
        # The first word of every lost row is there again in another table, so only the lines that the document has once tell it.
        rows = [[self.cell(row, 0, "Item"), self.cell(row, 1, f"Sample row {row:03}")] for row in range(40)]
        finding, = self.audit(self.table(rows), self.printed(30) + [(400, 800 - 20 * row, "Item") for row in range(40)])
        self.assertEqual(finding["severity"], "block")
        self.assertIn("10 lines from “Sample row 030” on", finding["detail"])

    def test_notes_in_a_cell_are_not_looked_for_in_the_table(self):
        note = '<hp:p><hp:run charPrIDRef="1"><hp:ctrl><hp:endNote number="1"><hp:subList>' + "".join(map(paragraph, ("Source of the figures given here", "Second line of that source"))) + '</hp:subList></hp:endNote></hp:ctrl></hp:run></hp:p>'
        noted = self.table(self.rows(9) + [[self.cell(9, 0, ""), self.cell(9, 1, "Sample row 009", inner=note)]])
        printed = [(60, 800, "Source of the figures given here"), (60, 780, "Second line of that source")]
        self.assertEqual(self.audit(noted, self.printed(10)), [])
        self.assertEqual(self.audit(noted, self.printed(10), printed), [])
        # Printed at the end of the document, they say nothing about the page of the table after them.
        name = lambda partner, inner="": self.table([[self.cell(0, 0, f"Name of the {partner} partner", inner=inner)]])
        page, plain = lambda partner: [(60, 700, f"Name of the {partner} partner")], self.table(self.rows(30))
        finding, = self.audit(name("first", note) + plain + name("second") + plain, page("first"), self.printed(20), page("second"), self.printed(30), printed)
        self.assertEqual((finding["target"], finding["pages"]), ("section 2 table 1", [2]))

    def test_a_hint_about_some_rows_does_not_hide_the_lost_end_of_later_ones(self):
        # Each half of the rows is joined by a merged cell, so each stays on one page.
        half = lambda start: [[self.cell(start, 0, "Partner", span=10), self.cell(start, 1, f"Sample row {start:03}")]] + [[self.cell(row, 1, f"Sample row {row:03}")] for row in range(start + 1, start + 10)]
        table, printed = self.table(half(0) + half(10), character="0", split="TABLE"), self.printed(20)
        finding, = self.audit(table, printed[:9], printed[10:16])
        self.assertEqual((finding["severity"], finding["pages"]), ("block", [2]))
        self.assertTrue(finding["detail"].startswith("Rows 10–19 are joined by a merged cell"), finding["detail"])
        for later in (printed[10:], printed[10:19]):
            finding, = self.audit(table, printed[:9], later)
            self.assertEqual((finding["severity"], finding["pages"]), ("check", [1]))

    def test_a_table_whose_text_the_pdf_does_not_give_back_gives_no_finding(self):
        self.assertEqual(self.audit(self.table(self.rows(30)), [(60, 700, "Another text altogether")]), [])
        # Where lines are missing all over, those at the end tell nothing.
        self.assertEqual(self.audit(self.table(self.rows(30)), self.printed(30)[::3]), [])

    def test_a_table_inside_a_cell_counts_for_the_height_of_its_row(self):
        for character, severities in (("1", ["block"]), ("0", [])):
            inner = f'<hp:p><hp:run charPrIDRef="1">{self.table(self.rows(height=2000), character=character)}</hp:run></hp:p>'
            found = [f for f in self.audit(self.table([[self.cell(0, 0, "Partner", inner=inner)]], character="0", split="TABLE")) if f["target"] == "section 2 table 0"]
            self.assertEqual([f["severity"] for f in found], severities)
            self.assertTrue(all(f["detail"].startswith("This table has page_break TABLE, so Hancom keeps row 0 on one page, but it takes at least 282 mm") for f in found), found)

    def test_a_table_printed_over_the_page_number_is_a_hint(self):
        # Hardly higher than the page body, so the heights alone do not tell.
        table, last = self.table(self.rows(height=1870)), self.printed(40, step=19.5)
        finding, = self.audit(table, last + [(290, 30, "- 8 -")])
        self.assertEqual(finding["severity"], "check")
        self.assertIn("its end is printed over the bottom margin and the page number on page 1 of this PDF", finding["detail"])
        self.assertEqual(self.audit(table, last), [])

    def test_stored_heights_alone_tell_a_table_that_cannot_fit(self):
        for height, severity, words in ((1800, None, ""), (1900, "check", "printed over the bottom margin and the page number"), (2000, "block", "at least 282 mm and the paper ends 277 mm below the top margin")):
            found = self.audit(self.table(self.rows(height=height)))
            self.assertEqual([f["severity"] for f in found], [severity] if severity else [], height)
            self.assertTrue(all(words in f["detail"] for f in found), found)

    def test_a_table_inside_a_reported_one_is_not_reported_again(self):
        inner = f'<hp:p><hp:run charPrIDRef="1">{self.table(self.rows())}</hp:run></hp:p>'
        self.assertEqual([f["target"] for f in self.audit(self.table([[self.cell(0, 0, "Partner", inner=inner)]]), self.printed(30))], ["section 2 table 0"])

    def test_columns_too_far_to_the_right_of_a_sideways_page_block(self):
        columns = lambda last: (lambda row: f"Goal of year {row:03}", lambda row: f"Test method {row:03}", last)
        table = lambda last, count=3: self.table([[self.cell(row, column, words(row), width=30000) for column, words in enumerate(columns(last))] for row in range(count)], character="0")
        printed = lambda last, shown, rows=range(3), size=1.0: [(int((40 + 270 * column) * size), int(500 - 20 * (row - rows[0])), words(row)) for column, words in enumerate(columns(last)[:shown]) for row in rows]
        # Words of their own, words every row repeats, and values so short that the page has their digits elsewhere.
        for last, quoted in ((lambda row: f"Basis of goal {row:03}", "“Basis of goal 000”"), (lambda row: "KOLAS report", "“KOLAS report”"), (lambda row: f"{98 - row} %", "“98 %”")):
            with self.subTest(quoted=quoted):
                finding, = self.audit(table(last), printed(last, 2), page=self.SIDEWAYS)
                self.assertEqual((finding["rule"], finding["severity"], finding["target"]), ("columns_not_printed", "block", "section 2 table 0"))
                for part in (quoted, "20 cm from the left edge", "proposal_convert_document", "on another PC when this one has no Hancom", "docs/PDF_OUTPUT_REPAIR.md"):
                    self.assertIn(part, finding["detail"])
                self.assertEqual(self.audit(table(last), printed(last, 3), page=self.SIDEWAYS), [])
                # A print at a smaller size has the column, only further to the left.
                self.assertEqual(self.audit(table(last), printed(last, 3, size=0.7), page=self.SIDEWAYS), [])
                # A page that is only a picture has no words to compare.
                self.assertEqual(self.audit(table(last), [b"0 0 0 RG 40 40 300 500 re S "], page=self.SIDEWAYS), [])
        self.assertIn("columns_not_printed", audits.WAIVABLE)

    def test_the_columns_of_a_table_over_two_sideways_pages_are_looked_for_on_both(self):
        columns = ("Goal of year", "Test method", "Basis of goal")
        table = self.table([[self.cell(row, column, f"{name} {row:03}", width=30000) for column, name in enumerate(columns)] for row in range(6)], character="0")
        printed = lambda rows, shown: [(40 + 270 * column, 500 - 20 * (row - rows[0]), f"{name} {row:03}") for column, name in enumerate(columns[:shown]) for row in rows]
        # Most of it is on the second page.
        for shown, found in ((3, []), (2, [("columns_not_printed", [1, 2])])):
            self.assertEqual([(f["rule"], f["pages"]) for f in self.audit(table, printed(range(2), shown), printed(range(2, 6), shown), page=self.SIDEWAYS)], found)

    def test_digits_of_another_table_on_the_page_do_not_stand_in_for_those_of_missing_columns(self):
        # The budgets of two partners have the same digits in every column, and no line at the right.
        amounts = lambda column: [("Labour", "Material", "Sum")[row] if column == 0 else ("1,234", "4,321")[column - 1] for row in range(3)]
        table = self.table([[self.cell(row, column, amounts(column)[row], width=30000) for column in range(3)] for row in range(3)], character="0")
        printed = lambda shown: [(40 + 270 * column, top - 20 * row, amounts(column)[row]) for top in (500, 300) for column in range(shown) for row in range(3)]
        self.assertEqual([(f["rule"], f["target"]) for f in self.audit(table * 2, printed(2), page=self.SIDEWAYS)], [("columns_not_printed", "section 2 table 0"), ("columns_not_printed", "section 2 table 1")])
        self.assertEqual(self.audit(table * 2, printed(3), page=self.SIDEWAYS), [])

    def amounts(self, rows, columns=6, step=135, same=False):
        """A budget without lines on a sideways page, and what Hancom prints of it: the last column begins more than 20 cm from the left edge. The one before it begins in time and has its amounts beyond that."""
        words = lambda row, column: ("Item", "Year 1", "Year 2", "Year 3", "Year 4", "Total")[column] if row == 0 else f"Cost {row:02}" if column == 0 else "250,000" if same else f"{(row * 7919 + column * 104729) % 900000 + 100000:,}"
        table = self.table([[self.cell(row, column, words(row, column), width=step * 100) for column in range(columns)] for row in range(rows)], character="0")
        return table, [(25 + step * column + (30 if column == columns - 2 else 0), 500 - 20 * row, words(row, column)) for row in range(rows) for column in range(columns)]

    def test_a_last_column_of_amounts_is_missed_beside_another_one_as_far_to_the_right(self):
        far = lambda item: item[0] >= 25 + 5 * 135
        for same in (True, False):  # The same amount in every cell, or another one in each.
            table, printed = self.amounts(9, same=same)
            self.assertTrue(any(570 < x and not far((x,)) for x, _, _ in printed))
            self.assertEqual([(f["rule"], f["target"], f["pages"]) for f in self.audit(table, [item for item in printed if not far(item)], page=self.SIDEWAYS)], [("columns_not_printed", "section 2 table 0", [1])])
            self.assertEqual(self.audit(table, printed, page=self.SIDEWAYS), [])
        # A narrow column in which the PDF tears every amount still has it.
        torn = [piece for x, y, words in printed for piece in ([(x, y, words[:3]), (x, y - 8, words[3:])] if far((x,)) else [(x, y, words)])]
        self.assertEqual(self.audit(table, sorted(torn, key=lambda item: -item[1]), page=self.SIDEWAYS), [])

    def test_a_page_shown_sideways_is_judged_like_a_sideways_one(self):
        table, printed = self.amounts(9)
        turned = lambda items: b"0 1 -1 0 595 0 cm " + b"".join(pdf_text(*item) for item in items)
        for items, found in ((printed, []), ([item for item in printed if item[0] < 700], ["columns_not_printed"])):
            self.assertEqual([f["rule"] for f in self.audit(table, [turned(items)], page=self.SIDEWAYS, turn=True)], found)

    def test_the_lost_rows_of_a_sideways_page_are_no_missing_columns(self):
        table, printed = self.amounts(20)
        table = table.replace('treatAsChar="0"', 'treatAsChar="1"')
        shown = [item for item in printed if item[1] > 500 - 20 * 7]
        for turn, lines in ((False, shown), (True, [b"0 1 -1 0 595 0 cm " + b"".join(pdf_text(*item) for item in shown)])):
            finding, = self.audit(table, lines, page=self.SIDEWAYS, turn=turn)
            self.assertEqual((finding["rule"], finding["pages"]), ("table_cut_at_page_end", [1]))

    def test_the_last_months_of_a_schedule_are_missed_although_a_budget_has_their_digits(self):
        starts = [25] + [155 + 55 * month for month in range(12)]
        words = lambda row, column: ("Task", *map(str, range(1, 13)))[column] if row == 0 else f"Task {row}" if column == 0 else "●"
        table = self.table([[self.cell(row, column, words(row, column), width=5500 if column else 13000) for column in range(13)] for row in range(5)], character="0")
        budget = self.table([[self.cell(0, 0, "Labour"), self.cell(0, 1, "9,101,112")]], character="0")
        printed = lambda last: [(x, 500 - 20 * row, words(row, column)) for row in range(5) for column, x in enumerate(starts) if x < last and "●" != words(row, column)] + [(25, 300, "Labour"), (200, 300, "9,101,112")]
        self.assertEqual([(f["rule"], f["target"]) for f in self.audit(table + budget, printed(581), page=self.SIDEWAYS)], [("columns_not_printed", "section 2 table 0")])
        self.assertEqual(self.audit(table + budget, printed(842), page=self.SIDEWAYS), [])

    # Three columns of 290, 290 and 220 points, the last one beginning 605 points from the left edge of the paper.
    WIDTHS = (29000, 29000, 22000)

    def grid(self, last, rows=4, fill="2", heading=False, height=4000, halves=False):
        """A table on a sideways page with a last column that begins more than 20 cm from the left edge, under a heading over the last two columns or in two halves when that is asked for."""
        top = [[self.cell(0, 0, "Item", self.WIDTHS[0], height, fill=fill), self.cell(0, 1, "Schedule", sum(self.WIDTHS[1:]), height, across=2, fill=fill)]] if heading else []
        widths, ends = (self.WIDTHS[:2] + (11000, 11000), (last, "")) if halves else (self.WIDTHS, (last,))
        body = [[self.cell(row, column, words, width, height, fill=fill) for column, (words, width) in enumerate(zip((f"Task {row:03}", f"Method {row:03}", *ends), widths))]
                for row in range(len(top), len(top) + rows)]
        return self.table(top + body, character="0")

    def boxes(self, columns, last="", rows=4, heading=False, size=1.0, height=40):
        """The same table as Hancom prints it: a box round every cell, 13 points further to the left than the document says."""
        out, top = b"", 560
        for row in range(rows + heading):
            left, spans = 12, (WIDTHS := [width / 100 for width in self.WIDTHS])[:columns]
            if heading and row == 0:
                spans = [WIDTHS[0], WIDTHS[1] + WIDTHS[2]]
            for column, width in enumerate(spans):
                out += f"0 0 0 RG {left} {top - height} {width} {height} re S ".encode()
                left += width
            if not (heading and row == 0):
                out += b"".join(pdf_text(x, top - 20, words) for x, words in ((20, f"Task {row:03}"), (310, f"Method {row:03}"), (600, last))[:columns])
            top -= height
        return smaller(out, size) if size < 1 else out

    def test_columns_without_words_are_missed_by_the_lines_of_their_rows(self):
        rows_found = lambda *arguments, **options: [(f["rule"], f["severity"], f["target"], f["pages"]) for f in self.audit(*arguments, page=self.SIDEWAYS, **options)]
        lost = [("columns_not_printed", "block", "section 2 table 0", [1])]
        # Empty cells, a mark, and a digit the page has elsewhere.
        for last in ("", "●", "1"):
            with self.subTest(last=last):
                self.assertEqual(rows_found(self.grid(last), [self.boxes(2)]), lost)
                self.assertEqual(rows_found(self.grid(last), [self.boxes(3, last)]), [])
        finding, = self.audit(self.grid(""), [self.boxes(2)], page=self.SIDEWAYS)
        self.assertTrue(finding["detail"].startswith("The columns at the right of this sideways page are not in this PDF: "), finding["detail"])
        # Of two missing columns the rows end where the first begins, and another sideways page behind them has nothing to do with it.
        self.assertEqual(rows_found(self.grid("●", halves=True), [self.boxes(2)], [(60, 500, "Another page")]), lost)
        self.assertEqual(rows_found(self.grid("●", halves=True), [self.boxes(3, "●")], [(60, 500, "Another page")]), [])
        # The line at the right of a heading over these columns is there all the same.
        self.assertEqual(rows_found(self.grid("●", heading=True), [self.boxes(2, heading=True)]), lost)
        self.assertEqual(rows_found(self.grid("●", heading=True), [self.boxes(3, heading=True)]), [])
        # Without a line at the right nothing tells an empty column from one that is not there.
        self.assertEqual(rows_found(self.grid("", fill="1"), [self.boxes(2)]), [])

    def test_missing_columns_of_a_table_in_a_frame_are_no_lost_rows_of_the_frame(self):
        # Only the last row says something in the last column.
        inner = self.grid("Basis of the goal").replace(paragraph("Basis of the goal"), paragraph(""), 3)
        frame = self.table([[self.cell(0, 0, "", width=80000, inner=f'<hp:p><hp:run charPrIDRef="1">{inner}</hp:run></hp:p>')]])
        self.assertEqual([(f["rule"], f["target"]) for f in self.audit(frame, [self.boxes(2)], page=self.SIDEWAYS)], [("columns_not_printed", "section 2 table 1")])
        self.assertEqual(self.audit(frame, [self.boxes(3, "Basis of the goal")], page=self.SIDEWAYS), [])

    def test_a_smaller_print_and_another_table_on_the_page_are_no_missing_columns(self):
        for size in (0.9, 0.8, 0.76, 0.7, 0.5):
            with self.subTest(size=size):
                self.assertEqual(self.audit(self.grid("●"), [self.boxes(3, size=size)], page=self.SIDEWAYS), [])
        # Another table that ends where the last column of this one begins.
        beside = b"0 0 0 RG 300 20 292 300 re S "
        for halves in (False, True):
            self.assertEqual(self.audit(self.grid("●", halves=halves), [self.boxes(3), beside], page=self.SIDEWAYS), [])
            self.assertEqual([f["pages"] for f in self.audit(self.grid("●", halves=halves), [self.boxes(2), beside], page=self.SIDEWAYS)], [[1]])
        # In a smaller print no row ends at the right edge of the table, but those of another table may end near the last column, or a few of them at it.
        for other in (b"0 0 0 RG 100 20 400 300 re S ", b"0 0 0 RG 500 20 92 60 re S "):
            self.assertEqual(self.audit(self.grid("●"), [self.boxes(3, size=0.8), other], page=self.SIDEWAYS), [])

    def test_only_a_line_that_shows_counts_as_one_at_the_right(self):
        lines = {"1": "", "2": '<hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/>', "3": '<hh:rightBorder type="NONE" width="0.1 mm" color="#000000"/>',
                 "4": '<hh:rightBorder type="SOLID" width="0.12 mm" color="#FFFFFF"/>', "5": '<hh:rightBorder type="DOT" width="0.12 mm" color="#7f7f7f"/>', "6": '<hh:rightBorder type="SOLID" color="#e6F2fF"/>'}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "doc.hwpx"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Contents/header.xml", f'<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head">{"".join(f"""<hh:borderFill id="{number}">{line}</hh:borderFill>""" for number, line in lines.items())}</hh:head>')
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(audits._lined_fills(archive), {"2", "5"})

    def test_a_table_begins_where_hancom_prints_it(self):
        # Measured in its prints of tables 200 and 270 mm wide on paper of 297 mm with margins of 20 mm, and of one 74 mm wide in a cell of 116 mm that begins at 161 mm.
        page, cell = ((5669, 72850), (0, 84188)), ((46179, 31830), (45669, 32850))
        own = lambda align, offset=0, of="COLUMN": f'treatAsChar="0" horzRelTo="{of}" horzAlign="{align}" horzOffset="{offset}"'
        character = 'treatAsChar="1" horzRelTo="PARA" horzAlign="LEFT" horzOffset="0"'
        for place, align, width, room, begin in (
                (character, "JUSTIFY", 56695, page, 20.0), (character, "CENTER", 56695, page, 48.5), (character, "RIGHT", 56695, page, 77.0), (character, "CENTER", 76500, page, 20.0), (character, "RIGHT", 76500, page, 20.0),
                (own("LEFT"), "RIGHT", 56695, page, 20.0), (own("CENTER"), "RIGHT", 56695, page, 48.5), (own("RIGHT"), "LEFT", 56695, page, 77.0), (own("CENTER"), "LEFT", 76500, page, 13.6), (own("RIGHT"), "LEFT", 76500, page, 7.2),
                (own("LEFT", 4000), "LEFT", 56695, page, 34.2), (own("CENTER", 2000), "LEFT", 56695, page, 55.6), (own("RIGHT", 2000), "LEFT", 56695, page, 69.9), (own("LEFT", 4294965296), "LEFT", 56695, page, 13.0), (own("RIGHT", 4294965296), "LEFT", 56695, page, 84.1),
                (own("LEFT", of="PAPER"), "LEFT", 56695, page, 0.1), (own("CENTER", of="PAPER"), "LEFT", 56695, page, 48.5), (own("RIGHT", of="PAPER"), "LEFT", 56695, page, 97.0), (own("LEFT", 9000, "PAPER"), "LEFT", 56695, page, 31.8),
                (character, "RIGHT", 21000, cell, 201.0), (own("RIGHT"), "LEFT", 21000, cell, 201.0), (own("LEFT", of="PAPER"), "LEFT", 21000, cell, 161.0), (own("RIGHT", of="PAPER"), "LEFT", 21000, cell, 202.8)):
            with self.subTest(place=place, align=align, width=width):
                table = ET.fromstring(f'<hp:tbl {NAMESPACES}><hp:pos {place}/></hp:tbl>')
                self.assertAlmostEqual(documents._table_left(table, width, align, *room) * 25.4 / 7200, begin, delta=0.2)

    def people(self, first=29000, character="1", place="", rows=3):
        """A table whose narrow last column begins 190 mm behind its left edge, or further with a wider first one, and the words of its rows."""
        words = [[f"{name} {row:03}" for name in ("Partner", "Role", "Person")] for row in range(rows)]
        table = self.table([[self.cell(row, column, text, width=width) for column, (text, width) in enumerate(zip(line, (first, 25000, 6000)))] for row, line in enumerate(words)], character)
        return table.replace(f'treatAsChar="{character}"', f'treatAsChar="{character}" {place}'), words

    def test_lost_columns_are_missed_wherever_the_table_stands(self):
        hold = lambda inner: f'<hp:p paraPrIDRef="7"><hp:run charPrIDRef="1">{inner}</hp:run></hp:p>'
        note = lambda kind: f'<hp:ctrl><hp:{kind}><hp:subList>{hold(self.people(first=35000)[0])}</hp:subList></hp:{kind}></hp:ctrl>'
        frame = self.table([[self.cell(0, 0, "Partners", width=20000), self.cell(0, 1, "", width=59000, inner=hold(self.people()[0]))]])
        # Where its columns are printed, in points; only the last one begins more than 20 cm from the edge.
        centred, plain, inner, wide = (107, 397, 647), (11, 301, 551), (212, 502, 752), (11, 361, 611)
        for name, tables, align, places, target in (("centred by its paragraph", self.people()[0], "CENTER", centred, 0), ("centred by itself", self.people(character="0", place='horzAlign="CENTER"')[0], "LEFT", centred, 0),
                                                    ("in the second cell", frame, "LEFT", inner, 1), *((kind, note(kind), "LEFT", wide, 0) for kind in ("header", "footer", "footNote", "endNote"))):
            with self.subTest(name):
                printed = [(x, 500 - 20 * row, text) for row, line in enumerate(self.people()[1]) for x, text in zip(places, line)] + ([(15, 520, "Partners")] if target else [])
                self.assertEqual(self.audit(tables, printed, page=self.SIDEWAYS, align=align), [])
                self.assertEqual([(f["rule"], f["target"]) for f in self.audit(tables, [item for item in printed if item[0] != places[2]], page=self.SIDEWAYS, align=align)], [("columns_not_printed", f"section 2 table {target}")])
        # At the left the last column begins in time, so that something else has to be the matter when it is not there. A binding margin moves it too far.
        for gutter, lost in ((0, False), (4000, True)):
            printed = [(x + gutter / 100, 500 - 20 * row, text) for row, line in enumerate(self.people()[1]) for x, text in zip(plain[:2], line)]
            found = self.audit(self.people()[0], printed, page=self.SIDEWAYS.replace('gutter="0"', f'gutter="{gutter}"'))
            self.assertEqual("columns_not_printed" in [f["rule"] for f in found], lost, gutter)


class FigureUnitSplitTests(unittest.TestCase):
    def test_a_number_and_its_unit_on_two_lines_are_found_and_words_are_not(self):
        lines = [("800", "145", "Fp 22 µm 배분, 제곱합 18.4"), ("800", "182", "µm가 22 µm 이하이면 통과"),
                 ("800", "300", "2029년 120"), ("800", "337", "원팩·모듈 단위 분리"), ("400", "300", "안전지그·수집 v1"), ("400", "337", "개발 60개 확보"),
                 ("1200", "300", "시편 3"), ("1200", "337", "개를 시험")]
        body = "".join(f'<text x="{x}" y="{y}" font-size="29">{escape(text)}</text>' for x, y, text in lines)
        with TemporaryDirectory() as folder:
            svg = Path(folder) / "F04.svg"
            svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 730"><!-- note -->{body}</svg>', encoding="utf-8")
            self.assertEqual(audits._svg_unit_splits(svg), ["배분, 제곱합 18.4 / µm가 22 µm 이하", "시편 3 / 개를 시험"])
        self.assertIn("figure_number_unit_split", audits.WAIVABLE)

    def test_lines_inside_one_text_are_compared_and_words_are_no_units(self):
        def splits(body):
            with TemporaryDirectory() as folder:
                svg = Path(folder) / "F04.svg"
                svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 730">{body}</svg>', encoding="utf-8")
                return audits._svg_unit_splits(svg)
        self.assertEqual(splits('<text x="10" y="20"><tspan x="10">제곱합 18.4</tspan><tspan x="10" dy="1.2em">µm 이하</tspan></text>'), ["제곱합 18.4 / µm 이하"])
        self.assertEqual(splits('<text x="10" y="20">제곱합 18.4<tspan x="10" dy="1.2em">µm 이하</tspan></text>'), ["제곱합 18.4 / µm 이하"])
        # An exponent moves up without starting a line.
        self.assertEqual(splits('<text x="10" y="20">10<tspan dy="-4">3</tspan><tspan dy="4">N 하중</tspan></text>'), [])
        for first, second in (("공차 22", "초과 시 재시험"), ("단계 2", "회의 결과 반영"), ("단계 3", "회로 설계"), ("항목 2", "V자 홈"), ("공정 1", "A안 비교"), ("구간 4", "m당 결함 수")):
            self.assertEqual(splits(f'<text x="10" y="20">{first}</text><text x="10" y="50">{second}</text>'), [], second)


class DuplicatedWordsTests(unittest.TestCase):
    def test_words_left_doubled_by_an_edit_are_found_and_normal_repeats_are_not(self):
        self.assertEqual(audits.duplicated_words("합격률이 못 미치면 열변위 모델 열변위 보정 모델 또는 예산"), ["열변위 모델 열변위 보정 모델"])
        self.assertEqual(audits.duplicated_words("보정을 7축 통합 판정 판정의 사전 가열 규칙으로"), ["판정 판정의"])
        for normal in ("위상 오차를 오차 예산 배분표와 대조한다", "공작물을 가공하고 가공 직후 기록한다", "연 1회 교정(교정 주기 1년)", "3차년도 (3차년도)"):
            self.assertEqual(audits.duplicated_words(normal), [], normal)
        self.assertIn("duplicated_words", audits.WAIVABLE)


class LayoutFindingTests(unittest.TestCase):
    def test_a_table_title_or_section_heading_at_the_page_foot_blocks(self):
        def found(line):
            finding = audits.layout_finding({"kind": "page_end_heading", "page": 9, "last_line": line})
            return finding["severity"], finding["target"]
        self.assertEqual(found("<연구개발성과 성능 목표>"), ("block", "page 9"))
        self.assertIn("keep_with_next", audits.layout_finding({"kind": "page_end_heading", "page": 9, "last_line": "<연구개발성과 성능 목표>"})["detail"])
        self.assertEqual(found("<표 3> 연차별 목표"), ("block", "page 9"))
        self.assertEqual(found("2-1. 최종목표"), ("block", "page 9"))
        self.assertEqual(found("<그림 F01> 현행 대비 목표"), ("check", "page 9"))
        self.assertEqual(found("o 현행 장비의 한계"), ("check", "page 9"))
        self.assertEqual(found("(1) 본 과제를 통한 생산 계획"), ("block", "page 9"))
        self.assertEqual(found("사. 그 밖의 수상경력 등 대표적 실적"), ("block", "page 9"))
        # A wrapped body line that merely starts with a syllable and a full stop is not a sub-heading.
        self.assertEqual(found("소. 정량 수치는 판매 계획 확정 후 제시"), ("check", "page 9"))
        self.assertIn("first line of a longer paragraph", audits.layout_finding({"kind": "page_end_heading", "page": 9, "last_line": "o 현행 장비의 한계"})["detail"])
        self.assertEqual(audits.layout_finding({"kind": "sparse_page", "page": 9, "bottom_blank_ratio": 0.7})["detail"], "0.7")
        self.assertIn("page_end_heading", audits.WAIVABLE)
        cut = audits.layout_finding({"kind": "table_cut_at_page_end", "page": 9, "last_line": "행 40"})
        self.assertEqual((cut["severity"], cut["target"]), ("block", "page 9"))
        self.assertIn("last line on it: “행 40”", cut["detail"])

    def test_a_waiver_for_one_broken_number_leaves_the_next_one_on_the_page(self):
        target = lambda kind, value: audits.layout_finding({"kind": kind, "page": 65, "value": value})["target"]
        self.assertEqual([target("split_number", value) for value in ("1,250,0 / 00", "15,200, / 000")], ["page 65: 1,250,0 / 00", "page 65: 15,200, / 000"])
        self.assertEqual(target("split_token", "GH / -250"), "page 65: GH / -250")
        self.assertEqual(target("tiny_text", "비고 " * 30), "page 65: " + ("비고 " * 30)[:40])


class ContentsTests(unittest.TestCase):
    """The contents list must give the page every heading is printed on."""

    LIST = ("목 차", "1. 연구개발과제의 필요성", "1-1. 개발 대상 기술·제품의 개요\t{}", "1-2. 연구개발과제의 배경 및 필요성\t{}",
            "7-1. 연구책임자(주관연구개발기관책임자) 및 참여연구자등 현황", "{}", "[별첨3] 외주 용역 활용계획서 (해당 기관만 작성)\t{}")
    # The second page of the list gives back one dot of each leader or none, as PDFs of Hancom do.
    PRINTED = ((None, "목 차", "1-1.개발 대상 기술·제품의 개요 ········1", "1-2.연구개발과제의 배경 및 필요성 ········2", "2-1.최종목표 ········4"),
               ("2", "7-1.연구책임자(주관연구개발기관책임자) 및 참여연구자등 현황· 5", "7-2.연구시설·장비 보유현황 ········6", "8-1.연구개발비 ········7", "8-2.연구개발비 사용계획 ········8", "[별첨3] 외주 용역 활용계획서 9"),
               ("1", "1. 연구개발과제의 필요성", "1-1. 개발 대상 기술·제품의 개요", "o 개발 대상은 제상 제어기이다."),
               ("2", "o 필요성은 1-2에 적는다.", "1-2. 연구개발과제의 배경 및 필요성"),
               ("5", "7-1. 연구책임자(주관연구개발기관책임자) 및"),
               ("8", "별첨 3– 외주 용역 활용 계획서", "1-2. 시험 항목"),
               ("9", "별첨4 [해당 기관별 작성] 외주 용역 활용계획서"))

    def audit(self, *given, printed=None):
        body = ["1-1. 개발 대상 기술·제품의 개요", "o 개발 대상은 제상 제어기이다.", "1", "합계\t12"]
        pages = [{"printed_page": number, "rows": [{"text": text} for text in rows]} for number, *rows in printed or self.PRINTED]
        found = audits.audit_contents([line.format(given[i - 2 if i < 4 else i - 3]) if "{}" in line else line for i, line in enumerate(self.LIST)] + body, pages)
        return {f["rule"]: (f["severity"], f["detail"]) for f in found}

    def test_the_right_pages_pass(self):
        self.assertEqual(self.audit(1, 2, 5, 9), {})
        # An annex list printed on another page holds the same title; either page is accepted.
        self.assertEqual(self.audit(1, 2, 5, 8), {})

    def test_a_wrong_page_blocks_and_names_the_printed_one(self):
        found = self.audit(1, 3, 6, 7)
        self.assertEqual(list(found), ["contents_page_wrong"])
        severity, detail = found["contents_page_wrong"]
        self.assertEqual(severity, "block")
        for part in ("3 lines give another page", "1-2. 연구개발과제의 배경 및 필요성: 3, printed on 2", "참여연구자등 현황: 6, printed on 5", "[별첨3] 외주 용역 활용계획서 (해당 기관만 작성): 7, printed on 8 or 9"):
            self.assertIn(part, detail)

    def test_the_page_mark_of_the_form_blocks_and_every_line_gets_its_page(self):
        severity, detail = self.audit(*["(페이지 표기)"] * 4)["contents_page_left"]
        self.assertEqual(severity, "block")
        for part in ("4 lines have no page number yet", "1-1. 개발 대상 기술·제품의 개요: 1;", "1-2. 연구개발과제의 배경 및 필요성: 2;", "참여연구자등 현황: 5;", "[별첨3] 외주 용역 활용계획서 (해당 기관만 작성): 8 or 9"):
            self.assertIn(part, detail)
        detail = self.audit(*["(페이지 표기)"] * 4, printed=self.PRINTED[:3])["contents_page_left"][1]
        self.assertIn("1-2. 연구개발과제의 배경 및 필요성: not found", detail)

    def test_a_list_that_prints_nothing_behind_its_dots_waits_for_its_pages_too(self):
        dotted = lambda title: f'<hp:p><hp:run charPrIDRef="1"><hp:t>{title}</hp:t></hp:run><hp:run charPrIDRef="1"><hp:t><hp:tab width="21332" leader="3" type="2"/></hp:t></hp:run></hp:p>'
        titles = ("1-1. 개발 대상 기술·제품의 개요", "1-2. 연구개발과제의 배경 및 필요성", "7-1. 연구책임자 현황", "[별첨3] 외주 용역 활용계획서")
        plain = '<hp:p><hp:run charPrIDRef="1"><hp:t>[별첨4] 기술준비도 목표<hp:tab width="156" leader="0" type="1"/></hp:t></hp:run></hp:p>'
        # Without its numbers the list prints the same words as the headings; its own page number must not be given as theirs.
        pages = [{"printed_page": page, "rows": [{"text": text} for text in rows]} for page, rows in (
            ("3", ("목 차", *(f"{title} ·" for title in titles))),
            ("6", ("1-1. 개발 대상 기술·제품의 개요", "o 개발 대상은 제상 제어기이다.", "o 시험은 두 대로 한다.")),
            ("7", ("1-2. 연구개발과제의 배경 및 필요성", "o 필요성은 전력비에서 나온다.")), ("9", ("7-1. 연구책임자 현황", "성명 한도윤")), ("40", ("별첨3 외주 용역 활용계획서", "해당 없음")))]
        for ending in ("", "12"):
            with TemporaryDirectory() as folder:
                path = write_hwpx(Path(folder) / "doc.hwpx", *[dotted(title).replace('type="2"/>', f'type="2"/>{ending}') for title in titles], plain)
                with zipfile.ZipFile(path) as archive:
                    marked = audits._with_page_marks(audits._document_paragraphs(archive))
            self.assertEqual(marked[-1], "[별첨4] 기술준비도 목표")
            finding, = audits.audit_contents(marked, pages)
            self.assertEqual(finding["rule"], "contents_page_wrong" if ending else "contents_page_left")
            self.assertIn("1-1. 개발 대상 기술·제품의 개요: 12, printed on 6;" if ending else "1-1. 개발 대상 기술·제품의 개요: 6; 1-2. 연구개발과제의 배경 및 필요성: 7; 7-1. 연구책임자 현황: 9; [별첨3] 외주 용역 활용계획서: 40", finding["detail"])

    def test_a_small_heading_is_looked_up_by_its_whole_row(self):
        listed = ["1-1. 대상기술 현황\t{}", "(1) 개발대상기술\t{}", "(2) 선행특허 분석\t{}", "1-2. 시장 현황\t{}", "2-1. 최종 목표\t{}", "(1) 시험 방법\t{}"]
        pages = [{"printed_page": page, "rows": [{"text": text} for text in rows]} for page, *rows in (
            ("1", "1-1. 대상기술 현황", "(1) 개발대상기술"), ("2", "(2) 선행특허 분석", "1-2. 시장 현황"), ("4", "2-1. 최종 목표", "(1) 시험 방법과 판정"))]
        finding, = audits.audit_contents([line.format("(페이지 표기)") for line in listed], pages)
        self.assertEqual(finding["rule"], "contents_page_left")
        self.assertIn("1-1. 대상기술 현황: 1; (1) 개발대상기술: 1; (2) 선행특허 분석: 2; 1-2. 시장 현황: 2; 2-1. 최종 목표: 4; (1) 시험 방법: not found", finding["detail"])
        finding, = audits.audit_contents([line.format(page) for line, page in zip(listed, (1, 2, 2, 2, 4, 9))], pages)
        self.assertEqual(finding["rule"], "contents_page_wrong")
        self.assertIn(" (1) 개발대상기술: 2, printed on 1. Headings not found in the PDF, so check these lines by eye: (1) 시험 방법: 9", finding["detail"])

    def test_what_cannot_be_looked_up_is_left_to_the_reader(self):
        # Headings missing from the PDF text, pages without a printed number, and a document without a contents list.
        self.assertEqual(self.audit(1, 9, 9, 9, printed=self.PRINTED[:3]), {})
        self.assertEqual(self.audit(9, 9, 9, 9, printed=[(None, *rows) for _, *rows in self.PRINTED]), {})
        self.assertEqual(audits.audit_contents(["1. 시험 온도\t25", "2. 시험 습도\t60", "본문"], [{"printed_page": "3", "rows": [{"text": "1. 시험 온도 25"}]}]), [])

    def test_an_annex_the_form_names_twice_in_slightly_different_words(self):
        listed = ["1-1. 개발 대상 기술·제품의 개요\t1", "[별첨7] 영리기관의 신규 참여연구자 채용(예정) 확인서(영리기관 작성)\t{}", "[별첨2] 시약·재료구입 및 활용계획서\t9"]
        pages = [{"printed_page": page, "rows": [{"text": text}]} for page, text in (("1", "1-1. 개발 대상 기술·제품의 개요"), ("90", "별첨1 연구시설·장비 구입 또는 임차 활용계획서"), ("112", "별첨7 [해당 기관별 작성] 영리기관 신규 참여연구자 채용(예정) 확인서"))]
        self.assertEqual(audits.audit_contents([line.format(112) for line in listed], pages), [])
        finding, = audits.audit_contents([line.format(108) for line in listed], pages)
        self.assertIn("1 lines give another page", finding["detail"])
        self.assertIn("108, printed on 112", finding["detail"])
        self.assertTrue(finding["detail"].endswith("check these lines by eye: [별첨2] 시약·재료구입 및 활용계획서: 9"), finding["detail"])

    def test_both_can_be_waived(self):
        self.assertLessEqual({"contents_page_left", "contents_page_wrong"}, audits.WAIVABLE)


class FigureTests(unittest.TestCase):
    """A picture in the document is traced to its file and same-named SVG; labels must print at 8 pt or more at the inserted width."""

    IMAGE = b"\x89PNG\r\n\x1a\nfigure-bytes"
    SVG = ('<?xml version="1.0"?>\n<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'
           '<svg xmlns="http://www.w3.org/2000/svg" width="453.543307pt" height="238.1pt" viewBox="0 0 453.543307 238.1">'
           '<text style="font-size: 9px">주 라벨</text><text style="font-size: {small}px">주석</text></svg>')

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "figures").mkdir()
        self.document = self.root / "doc.hwpx"
        xml = ('<s xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"><hp:p><hp:run>'
               '<hp:pic id="20"><hc:img binaryItemIDRef="image1"/><hp:sz width="45354" height="23621"/></hp:pic></hp:run></hp:p></s>')
        with zipfile.ZipFile(self.document, "w") as archive:
            archive.writestr("Contents/section0.xml", xml)
            archive.writestr("Contents/content.hpf", '<m xmlns:o="http://www.idpf.org/2007/opf/"><o:item id="image1" href="BinData/image1.PNG" media-type="image/png" isEmbeded="1"/></m>')
            archive.writestr("BinData/image1.PNG", self.IMAGE)

    def figure(self, small=None):
        (self.root / "figures/F01.png").write_bytes(self.IMAGE)
        if small is not None:
            (self.root / "figures/F01.svg").write_text(self.SVG.format(small=small), encoding="utf-8")
        return [(f["rule"], f["severity"], f["target"]) for f in audits.audit_figures(self.root, self.document)]

    def test_labels_below_8_pt_at_the_inserted_width_block(self):
        self.assertEqual(self.figure(7), [("figure_text_small", "block", "figures/F01.png")])
        self.assertIn("figure_text_small", audits.WAIVABLE)
        self.assertEqual(self.figure(8), [])

    def test_label_sizes_are_read_wherever_an_svg_states_them(self):
        box, end = '<svg xmlns="http://www.w3.org/2000/svg" width="453.5" height="238.1" viewBox="0 0 453.5 238.1">', "</svg>"
        svg = self.root / "figures/size.svg"
        svg.parent.mkdir(exist_ok=True)
        for body, sizes in (('<style>.s{font-size:7px}</style><text class="s">라벨</text>', [7]), ("<style>text{font-size:7px} g.big text{font-size:20px}</style><g class='big'><text>큰</text></g><text>라벨</text>", [20, 7]),
                            ("<text style=\"font: 10px 'DejaVu Sans'; text-anchor: middle\">0.5</text>", [10]), ('<g transform="scale(0.5)"><text font-size="14">라벨</text></g>', [7]),
                            ('<g transform="matrix(2 0 0 2 5 5)" font-size="6"><text>라벨</text></g>', [12]), ('<text font-size="10">10<tspan font-size="6">-3</tspan></text>', [10]),
                            ('<g font-size="6"/><text font-size="9">라벨<tspan x="1" dy="11">둘째 줄</tspan></text>', [9, 9]), ('<text font-size="9pt">라벨</text>', [12])):
            svg.write_text(box + body + end, encoding="utf-8")
            width, found = audits._svg_label_sizes(svg)
            self.assertEqual((width, [round(size, 3) for size in found]), (453.5, sizes), body)
        for attributes, side in (('width="auto" height="auto"', 0), ('width="100%"', 0), ('viewBox="0 0 none 100"', 0), ('width="160mm"', 604.7)):
            svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" {attributes}><text font-size="9">라벨</text></svg>', encoding="utf-8")
            self.assertAlmostEqual(audits._svg_label_sizes(svg)[0], side, places=1, msg=attributes)

    def test_a_picture_without_its_file_or_editable_source_is_reported(self):
        self.assertEqual(audits.audit_figures(self.root, self.document)[0]["rule"], "figure_file_missing")
        self.assertEqual(self.figure(), [("figure_source_missing", "check", "figures/F01.png")])

    def test_a_value_split_from_its_unit_blocks_and_labels_nobody_can_read_are_reported(self):
        self.figure()
        svg = self.root / "figures/F01.svg"
        svg.write_text(self.SVG.split("<text")[0] + '<text x="100" y="100" font-size="9">시편 3</text><text x="100" y="111" font-size="9">개를 시험</text></svg>', encoding="utf-8")
        self.assertEqual([(f["rule"], f["severity"], f["target"]) for f in audits.audit_figures(self.root, self.document)], [("figure_number_unit_split", "block", "figures/F01.png")])
        svg.write_text("<svg", encoding="utf-8")
        self.assertEqual([(f["rule"], f["severity"]) for f in audits.audit_figures(self.root, self.document)], [("figure_labels_not_measured", "check")])
        svg.rename(svg.with_suffix(".pptx"))
        self.assertEqual([(f["rule"], f["severity"]) for f in audits.audit_figures(self.root, self.document)], [("figure_labels_not_measured", "check")])

    def test_a_figure_crowded_with_text_blocks(self):
        # 160 mm wide, 84 mm tall at print: about 13,440 mm²; 35 characters per 1000 mm² allows about 470.
        sentence = "판정은 시뮬레이션 위상 오차가 기준 이하인지 본다" * 3
        crowded = "".join(f'<text style="font-size: 9px" x="10" y="{20 + 12 * i}">{sentence}</text>' for i in range(10))
        (self.root / "figures/F01.png").write_bytes(self.IMAGE)
        (self.root / "figures/F01.svg").write_text(self.SVG.split("<text")[0] + crowded + "</svg>", encoding="utf-8")
        rules_found = [f["rule"] for f in audits.audit_figures(self.root, self.document)]
        self.assertEqual(rules_found, ["figure_text_dense"])
        self.assertIn("figure_text_dense", audits.WAIVABLE)
        self.assertEqual(self.figure(9), [])


if __name__ == "__main__":
    unittest.main()
