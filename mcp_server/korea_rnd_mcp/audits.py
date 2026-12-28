"""Task cards and the budget ledger as data: structural depth audits, the input gate, and the final audit.

These checks read structure, numbers and links. They cannot tell whether a method is technically sound.
"""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import difflib
from hashlib import sha256
from itertools import chain, pairwise
import json
import math
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

from .documents import (GO_ON_OVERLEAF, HH, HP, _has_tracked_changes, _paragraph_text, _parse, _picture_assets, _sections, body_width, cell_margins, cell_room,
                        far_right_cells, kept_together, page_heights, row_heights, unsplit_rows)

CARDS_FILE, BUDGET_FILE, STAMP_FILE, GATE_LOG, FINAL_FILE = "TASK_CARDS.json", "BUDGET.json", "DEPTH_AUDIT.json", "GATE_LOG.jsonl", "FINAL_AUDIT.json"
REQUIRED_BEFORE_INPUT = ("REQUIREMENTS.md", "PROJECT_BRIEF.md", "SECTION_PLAN.md", "PLAN.md", "DEPTH_REVIEW.md")
HANDOFF_FILE, HANDOFF_START = "HANDOFF.md", "현재: 원본 분석 전."  # the line a new project starts with
RESEARCH_FILE = "RESEARCH.md"
RESEARCH_MINIMUM = {"기술": 2, "시장": 2, "특허": 1, "표준": 1}
RESEARCH_STATES = ("확인", "없음", "조사불가")
DATA_REQUEST_FILE = "DATA_REQUEST.md"
DATA_KINDS = ("기관", "기술", "결정")
DATA_STATES = ("요청", "받음", "반영", "해당없음")
_MARKER = re.compile(r"\[확인\s?필요([^\]]*)\]")
_REQUEST_ID = re.compile(r"(?<![A-Za-z0-9])D\d{2,3}(?![A-Za-z0-9])")
DEPTH_LEVELS = {"선택·한계까지 판단 가능": 3, "수행과 판정 연결됨": 2, "이름·의도만 있음": 1, "빠짐": 0}
PILOT_LIMIT = 40
LABEL = "가상 데이터로 작성한 완성 예시"
SEED_CARDS = {"schema": 2, "years": [], "organizations": [], "external_recipients": [], "kpis": [], "stage_gates": [], "coverage_exempt": [], "supply": [], "cards": []}
SEED_BUDGET = {"unit": "천원", "categories": [], "details": []}

# "미정" and "추후" as open values, not as part of 미정렬, 미정의 or "추후 양산 시".
_UNDECIDED = r"미정(?![가-힣])|미정(?=임|이다|이며|이고|이나|이라|인\b|으로|상태|사항)"
_LATER = r"추후\s*(?:에\s*)?(?:확정|결정|협의|보완|작성|기재|입력|제출|선정|산정|논의|확인|정함|정할|통보|기입|별도)"
_UNKNOWN = re.compile(rf"확인\s?필요|{_UNDECIDED}|{_LATER}|(?<![A-Za-z])TBD(?![A-Za-z])", re.I)
_VAGUE = re.compile(r"고도화|최적화|플랫폼화|지능화|효율화|체계화|강화")
_CONCRETE = re.compile(r"\d|입력|변수|조건|산식|기준|비교|측정|시험|계산|=")
_BAD_TITLE = re.compile(r"^(?:WP|Task|세부과제|과업)\s*-?\d", re.I)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"[가-힣A-Za-z]{2,}")
# What may stand before a task's title at the start of its line: signs of any kind, item numbers such as 1), 2-1., 가., ㉮, Ⅱ. and A), a year, or a label such as "세부과업 2" or WP1.
_BEFORE_TITLE = re.compile(r"(?:[\W_\d\u2160-\u2188\u2460-\u24ff\u2776-\u2793\u3200-\u32ff]|[oOㅇㅁㆍ]|[가나다라마바사아자차카타파하][.)．]|[A-NP-Za-np-z][.)．]|[ivxIVX]{2,5}[.)．]|[A-Z]{1,4}-?(?=\d)"
                           r"|(?<=\d)차(?:[년연]도)?|(?:세부|핵심|주요|단위|연구|개발)*(?:과업|과제|목표|기술|내용)(?=[\W\d]))*+")
_SENTENCE_END = re.compile(r"[다함음임됨]\s*[.。]?\s*$")
_FIGURE_LINE = re.compile(r"^\s*(?:\[그림|【\s*그림|그림\s*F?\d|\[[^\]]*(?:기관|국외)[^\]]*\]|#)")
# OO stands alone: COOLANT, HOLDER's neighbours OOD and OOP are words. The form prints (KISTA) in a cell of its own; KIST, KISTI and KISTEP are real institutes.
_PLACEHOLDER = {"미정": _UNDECIDED, "확인필요": r"확인\s?필요", "추후": _LATER, "TBD": r"(?<![A-Za-z])TBD(?![A-Za-z])", "OO": r"(?<![A-Za-z])O{2,}(?![A-Za-z])|[○〇◯]{2,}|O[○〇◯]|[○〇◯]O",
                "홍길동": r"홍길동", "KISTA": r"^\(?KISTA\)?$", "YYYY": r"YYYY|20XX|20xx", "기업명": r"(?:^|[\s:(\[])(?:기업명|기관명)\s?\d+(?!\d)(?!\s*(?:곳|개|가지|종|건|차|월|년))",
                "기관명 기입": r"(?:기관명|기업명|회사명|성명|이름)\s*기입", "기관N": r"기관\s*N(?![A-Za-z])|(?<![A-Za-z0-9])N\s*차\s*[년연]도", "박oo": r"[가-힣(]o{2,}(?![A-Za-z])|(?<![A-Za-z])o{2,}[가-힣]", "ㅇㅇ": r"ㅇ{2,}",
                "XXXXX": r"(?<![A-Za-z0-9])[Xx]{3,}(?![A-Za-z0-9])|(?<!\d)20×{2}|['’‘]\dx\.|(?<![A-Za-z0-9])([A-Z])\1{4,}(?![A-Za-z0-9])", "yy.mm": r"(?<![A-Za-z])yy\s?\.\s?mm(?![A-Za-z])",
                # 00%, 0000원, 00월 00일, 00.00.01, 0,000,000; not 055-000-0010, 10 000원, ’00년 or 00시.
                "0000": r"(?<![\dA-Za-z.,:\-])(?<!\d\s)(?:0{2,}(?:[.,]0+)+(?!\d)|0(?:,0{3})+(?![\d,]))|(?<![\dA-Za-z.,:\-'’‘])(?<!\d\s)(?:0{3,}\s*년|0{2,}\s*(?:월|일|원|천원|백만원|만원|%|건|명|개))|^0{2,}$|(?<=p\.)0{2,}"}
_EXAMPLE_VALUES = set(_PLACEHOLDER) - {"미정", "확인필요", "추후", "TBD"}
# A value rather than a label: an amount (30,000), a year or date (2021, ‘21년6월) or a percentage.
_AMOUNT_OR_DATE = re.compile(r"(?<![\d,.])\d{1,3}(?:,\d{3})+(?![\d,])|['’‘]\d\d\s*[.년]|(?<!\d)20\d\d(?!\d)")
_SHORT_VALUE = re.compile(rf"(?=.{{1,30}}$)(?![※*◦(]).*(?:{_AMOUNT_OR_DATE.pattern}|\d\s*%)")
_LONE_SYMBOL = {"o", "O", "-", "–", "ㅇ", "□", "■", "○", "◦", "·", "⋅", "ㆍ", "*", "※"}
# Each character of a factor can be read in one way only (number, exponent, unit); otherwise a long chain of factors is tried in 2ⁿ ways.
_FACTOR = r"\d+(?:,\d+)*(?:\.\d+)?[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]*(?![⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻])[^\d×xX*=\n]{0,8}"
_PRODUCT = re.compile(rf"(?<![A-Za-zΦφØø⌀\d.^])(?<!\d,)({_FACTOR}(?:[×xX*]\s*(?:[가-힣]{{1,8}}\s*)?{_FACTOR})+)=\s*({_FACTOR}(?:[×xX*]\s*{_FACTOR})*)")
_POWERS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
# One quantity written in parts: 2억 5천만 원, 1시간 30분. Every part but the last needs its unit, so a long number is read in one way only.
_WRITTEN = r"\d+(?:,\d+)*(?:\.\d+)?"
_MONEY_PARTS = re.compile(rf"(?<![\d.,]){_WRITTEN}\s*[억만천](?:(?:\s*{_WRITTEN}\s*(?:천만|백만|십만|[억만천백십])){{1,4}}(?:\s*{_WRITTEN})?|\s*{_WRITTEN})(?=\s*원)")
_TIME_PARTS = re.compile(r"(?<![\d.,])(\d+)\s*(시간|분)\s*(\d+)\s*(분|초)(?![기석할류])")
_TIME = re.compile(r"인(?:월|년|일|시)|맨먼스|M/?M(?![A-Za-z])|초(?!과)|분(?![석할류])|시간|일(?!차)|주(?![기요관])|개?월|반기|개?년|연|(?:s|sec|min|h|hr|hrs|day|days)(?![A-Za-z/·])")
_COUNT = re.compile(r"(?:EA|ea|set|SET|pcs|lot|LOT|run|batch|ch)(?![A-Za-z/·])")
_MONEY = {"십억": 1e9, "천만": 1e7, "백만": 1e6, "십만": 1e5, "억": 1e8, "만": 1e4, "천": 1e3, "": 1.0}
_SLOT_LABEL = re.compile(r"^\s*[-·⋅o]?\s*(?:담당·기간|담당|결정할 것|입력|고정 조건|변수|방법\s*\d*|후보 비교|후보|판정|미달 시|산출물·인계|산출물|인계)\s*[:：]")
_RESULT_DECIDED = re.compile(r"(?:→|⇒|->)\s*[^.]*?(?:채택|탈락|선정)\s*$|(?:으로|로)\s*채택(?:함|한다)?\s*$")
# A rule for choosing later ("오차가 가장 작은 방식으로 채택함") is how a plan should read; only a stated outcome counts.
_CHOICE_RULE = re.compile(r"이면|으면|하면|되면|나면|경우|때[에는,\s]|중에서|가운데|후보\s*중|가장|안(?:에|으로)\s*(?:드|들)|만족|충족|통과한|남은|작은|낮은|높은|적은|짧은|시험으로|결과에\s*따라")
# An amount the text budgets; a price per piece ("대당 3,000천원"), a threshold ("300만원 이상"), a factor ("3,600천원 × 30%") and "계상하지 않음" are none.
_BUDGETED = re.compile(r"(당\s*|단가\D{0,3})?(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s*(천원|백만원|만원|억원|원)(?!\s*(?:이상|이하|미만|초과|이내|[×xX*/]))[^.,;]{0,30}(?<!이중)계상(?!률|하지|되지|치\s*않|할\s*수\s*없)")
_SECTION_HEADING = re.compile(r"^\s*\d+(?:-\d+)?\.\s*[가-힣]")
# A working file name ("편집 원본: F03_추진체계.svg") printed in a caption or the body.
_WORK_FILE = re.compile(r"[\w가-힣\-]+\.(?:svg|png|jpe?g|py|json|md|pptx|drawio|csv|xlsx|hwpx?)(?![A-Za-z0-9])", re.I)
# A numbered sub-heading ("(1) 본 과제를 통한 생산 계획", "사. 그 밖의 수상경력") left at a page foot; a wrapped line that merely starts with "소." is not one.
_SUB_HEADING = re.compile(r"^\s*(?:\(\d{1,2}\)|[가나다라마바사아자차카타파하]\.)\s*\S")
# A table title left at the foot of a page while its table starts on the next ("<연구개발성과 성능 목표>", "<표 3> …"); figure captions sit under their figure.
_TABLE_TITLE = re.compile(r"^\s*(?:<(?!\s*그림)[^<>]{2,60}>\s*$|<\s*표\s*\d)")
# Guidance the form itself orders removed before submission: the order sentence, the boxes headed 작성요령, and blue notes when the form says blue notes go.
_DELETE_ORDER = re.compile(r"삭제\s*(?:한\s*)?(?:후|하고|하여)\s*제출|(?:제출\s*시\s*(?:반드시\s*|상기\s*문구\s*)?|작성\s*(?:요령|방법|안내)\s*[’'”\"」>\])]*\s*표?\s*[은는을를]?\s*(?:모두\s*|반드시\s*)?)삭제(?!\s*(?:하지|금지|불가|할\s*수))")
_GUIDE_TITLE = re.compile(r"[<\[【〈《(]?(?:(?:앞|뒤|뒷)?표지)?(작성(?:요령|방법|안내))(?:\([^()]{1,40}\))?[>\]】〉》)]?")
_DELETE_BLUE = re.compile(r"파란\s*글씨.{0,20}삭제")
_GUIDANCE_FIX = ("Delete it: proposal_edit_hwpx with old_text set to the note and new_text \"\" (a heading's tail or a table cell), "
                 "or proposal_delete_blocks for a whole paragraph (text_only for one that holds controls).")
# The form's own cap on indirect costs, e.g. "영리기관(…)은 수정직접비의 10%이내".
_INDIRECT_CAP = re.compile(r"(?<!비)영리기관.{0,80}?수정직접비의\s*(\d+(?:\.\d+)?)\s*%\s*이내")
_NON_PROFIT = re.compile(r"대학|대(?:학교)?(?:\s*(?:산학|\(|$))|산학협력단|연구원|연구소|시험원|평가원|기술원|진흥원|재단|협회|학회|조합|테크노파크|병원|[(（](?:재|사)[)）]|재단법인|사단법인|KAIST|GIST|UNIST|POSTECH|포스텍", re.I)
_COMPANY = re.compile(r"주식회사|유한회사|[(（](?:주|유)[)）]|㈜|\b(?:Inc|Ltd|Corp|LLC)\b", re.I)
_OUTSIDE_BASE = re.compile(r"위탁연구|국제공동|연구개발부담비")
# "참여연구자 인건비 현황표(x차년도) ※ 당해연도 내용만 작성"
_STAFF_THIS_YEAR = re.compile(r"인건비\s*현황표.*당해\s*연?년?도\s*내용만")
# Parts the form drops only when something is absent ("공동연구개발기관이 없을 경우 삭제") stay while the request list still asks whether it is.
_CONDITIONAL = re.compile(r"([^\s,.()※·]{4,30}?)\s*(?:이|가)\s*없(?:을|는)\s*경우(?:에는|에)?\s*(?:삭제|생략)")
_ABSENT = re.compile(r"없(?:을|는)\s*경우|없음|해당\s*없|비해당|미참여|불참")
_GUIDE_WORDS = re.compile(r"경우|삭제|생략|※|작성")
_PARTICLE = re.compile(r"(?:으로|을|를|이|가|은|는|의|와|과|로|에)$")
# Figures: labels print at 8 pt or more at the inserted width (docs/FIGURE_GUIDE.md 3절); the editable source sits next to the inserted image under the same name.
FIGURE_MIN_PT = 8.0
# Text a reader can take in at a glance: past this many printed characters per 1000 mm² a figure reads as a page of small type.
FIGURE_MAX_CHARS_PER_1000MM2 = 35.0
_NUMBER_END = re.compile(r"(?<![A-Za-z가-힣])\d(?:[\d,.]*\d)?$")
_UNIT_START = re.compile(r"(?!초과|초도|회의|회로|명도|대가)(?:(?:µm|㎛|mm|cm|nm|arcmin|arcsec|rpm|Hz|kHz|N·m|kN|kW|kg|%|℃|°C|[mNWVAg](?![자안당형급축점면조]))(?![A-Za-z])|(?:천원|백만원|억원|원|개월|시간|분|초|개|회|대|건|명)(?:$|[^가-힣]|(?:가|를|을|이|의|로|으로|에|와|과|은|는|도|씩|당|째|이하|이상|까지|부터)(?![가-힣])))")
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}
_EDITABLE_SUFFIXES = (".svg", ".pptx", ".drawio", ".vsdx", ".odg")
WAIVABLE = {"split_number", "split_token", "tiny_text", "page_end_heading", "sparse_page", "blank_page", "pdf_not_audited", "pdf_of_another_version", "template_not_given", "form_text_placeholder", "colon_blank", "colored_input", "claimed_cost_missing",
            "form_guidance_left", "indirect_over_cap", "conditional_part_removed", "figure_text_small", "figure_number_unit_split", "figure_text_dense", "form_table_blank", "form_example_left", "duplicated_words", "placeholder_left", "work_file_in_document", "arithmetic_mismatch", "sales_mismatch", "cell_alignment", "section22_block_without_figure", "table_row_left_tall",
            "contents_page_left", "contents_page_wrong", "pdf_two_up", "table_cut_at_page_end", "columns_not_printed"}


def _squash(text: str) -> str:
    """Text without spaces, for comparing; Hangul copied in decomposed form and zero-width marks compare as what a reader sees."""
    return re.sub(r"[\s\u200b\u2060\ufeff]+", "", unicodedata.normalize("NFC", text or ""))


def _finding(severity: str, rule: str, target: str, detail: str) -> dict:
    return {"severity": severity, "rule": rule, "target": target, "detail": detail}


def _filled(value: object) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(_filled(item) for item in value)
    if isinstance(value, dict):
        return any(_filled(item) for item in value.values())
    return value is not None


def _number_tokens(text: str) -> list[str]:
    return [token.replace(",", "") for token in _NUMBER.findall(text or "")]


def _plain_number(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return str(int(value)) if float(value).is_integer() else str(value)


def _amount(value: float) -> str:
    """An amount the way a table prints it: 2,600 for 2600.0, 30.3 for 10.1 + 20.2."""
    return f"{round(value, 6):,.6f}".rstrip("0").rstrip(".")


def _overlap(text: str, block: str) -> float:
    """Share of the words of a text that stand in the block; its numbers when it has no words, as in "≤ 25 µm"."""
    words = _WORD.findall(text or "") or _number_tokens(text or "")
    if not words:
        return 1.0
    squeezed = _squash(block)
    return sum(word in squeezed for word in words) / len(words)


_ENDING = re.compile(r"(?:하고|하여|하며|하면|해서|했을|한다|하는|해|함|된|되면|으로|에서|부터|까지|보다|을|를|이|가|은|는|의|와|과|로|에|도|만)$")


def _stems(text: str) -> str:
    """The words of a text without particles and common endings: "변동이 큰 구간의" and "큰 변동 구간" name the same things."""
    return " ".join(stem if len(stem := _ENDING.sub("", word)) >= 2 else word for word in _WORD.findall(text))


def _best_share(text: str, squeezed: list[str]) -> float:
    """The largest share of the words of a text that one paragraph (given without spaces) carries."""
    words = _WORD.findall(text or "")
    return max((sum(word in line for word in words) for line in squeezed), default=0) / len(words) if words else 1.0


def _numbers_not_near(text: str, lines: list[str]) -> list[str]:
    """Numbers of a work-file sentence that are absent around the paragraphs that say the most of it; the digits of K4 or GH-250 are names."""
    wanted = {float(token): token for token in _number_tokens(re.sub(r"[A-Za-z]+-?\d+", "", text))}
    words = set(_WORD.findall(text))
    if not wanted or not words or not lines:
        return []
    shared = [sum(word in line for word in words) for line in lines]
    best = [index for index in sorted(range(len(lines)), key=lambda index: -shared[index])[:3] if shared[index] >= 0.6 * max(shared)]
    printed = {float(token) for index in best for line in lines[max(0, index - 1):index + 2] for token in _number_tokens(line)}
    return [token for value, token in wanted.items() if value not in printed]


# The ways plans write a period: 2026.04~2026.12, 2026. 4. 1. ~ 12. 31., 2026년 4월부터 9개월, '26.11~02, 2026년 2분기~4분기, 2026년 하반기.
_DATED_YEAR = re.compile(r"(?:(?<!\d)(20\d\d)|['’‘](\d\d)|(?<![\d.])(2\d)(?=\s*(?:\.\s*(?:0[1-9]|1[0-2])(?!\d)|년\s*\d{1,2}\s*월)))"
                         r"(\s*(?:년도?|[.\-/])|(?=\s*(?:Q|[상하]반기)|\s+\d{1,2}\s*월))\s*(?:\(?\s*\d\s*차\s*(?:[년연]도|년)\s*\)?\s*)?")
_MONTHS = re.compile(r"(?:(익년|다음\s*해|이듬해|내년)\s*(?:의\s*)?)?(?:([상하])반기|Q\s*([1-4])(?!\d)|([1-4])\s*(?:[/·]\s*4\s*)?(?:분기|Q)"
                     r"|(1[0-2]|0?[1-9])(?!\d)(?!\s*(?:개|주(?![가-힣])|차|단계|회(?!의)|년|명|건(?![가-힣])|대(?![가-힣])|%|[억만천]))(?:(\s*월\s*|\s*[.\-/]\s*)([0-3]?\d)(?!\d)(?!\s*(?:월|개월|분기|Q|차|년)))?)")
_PERIOD_LINK = re.compile(r"(?:\s*(?:월|일|\.|초순?|중순?|하순|말|경|\([^()]*\)))*\s*(?:([~∼〜～–—→\-]|부터|에서|이후)|[,·ㆍ/+]|및|와|과)\s*")
# Months counted from the start of the project or of a plan year: M3~M9, 1차년도 1~2개월.
_COUNTED = re.compile(r"\s*(?:M\s*(\d{1,2})(?:\s*[~∼〜～–—-]\s*M?\s*(\d{1,2}))?|(\d)\s*차\s*[년연]도\s*\(?\s*(\d{1,2})\s*(?:개월)?\s*[~∼〜～–—-]\s*(\d{1,2})\s*개월(?:차|째)?\s*\)?)\s*")
_MONTHS_LONG = re.compile(r"\s*+[(,]?\s*+(?:총|약)?\s*+(\d{1,2})\s*개월(?!\s*(?:차|마다|간격))")


def _months_later(month: tuple[int, int], length: int) -> tuple[int, int]:
    """The last month of a stretch of this many months: nine months from April end in December."""
    years, index = divmod(month[0] * 12 + month[1] - 2 + length, 12)
    return years, index + 1


def _period(text: object) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    """First and last month of a written period as (year, month); None for a side that is open or cannot be read for certain.

    A period in months of the project has year 0, one in months of a plan year has that year, so only periods of one kind compare."""
    if counted := _COUNTED.fullmatch(str(text or "")):
        start, stop, year, begin, end = counted.groups()
        return ((0, int(start)), (0, int(stop or start))) if start else ((int(year), int(begin)), (int(year), int(end)))
    text, first, last, position, found, open_end, ranged = re.sub(r"\s+", " ", str(text or "")), None, None, 0, False, False, False

    def months(at: int, mark: str) -> tuple[bool, int, int, bool, bool, int] | None:
        """The date part at this place: whether it names the next year, its first and last month, whether it names a day, whether it can only be a month or date, and its end."""
        match = _MONTHS.match(text, at)
        if not match:
            return None
        later, half, front, back, month, join, day = match.groups()
        if half:
            return bool(later), *((1, 6) if half == "상" else (7, 12)), False, True, match.end()
        if quarter := front or back:
            return bool(later), int(quarter) * 3 - 2, int(quarter) * 3, False, True, match.end()
        # 2026-04-12 names a day; the line in 2026.04-12 is a range mark.
        dated = bool(day) and (join.strip() != "-" or mark == "-")
        end = match.end() if dated else match.end(5)
        return bool(later), int(month), int(month), dated, dated or bool(re.match(r"\s*월", text[end:])), end

    while year := _DATED_YEAR.search(text, position):
        now, mark = int(year[1] or f"20{year[2] or year[3]}"), (year[4] or "").strip()
        part = months(year.end(), mark)
        position = part[-1] if part else year.end()
        if not part:
            continue
        _, month, stop, dated, _, _ = part
        begin, end, single, ranged = (now, month), (now, stop), not ranged, False
        while link := _PERIOD_LINK.match(text, position):
            following, length = months(link.end(), mark), _MONTHS_LONG.match(text, link.end()) if single else None
            if _DATED_YEAR.match(text, link.end()):
                ranged = bool(link[1])
                break
            if following and not (link[1] and dated and not following[4]):
                later, start, stop, dated, _, position = following
                now += later or start < month
                month, end, single = start, (now, stop), False
            elif length:
                end, position, single = _months_later(begin, int(length[1])), length.end(), False
            else:
                # "2026. 4. 1. ~ 30." ends in the same month; "2026.04~계속" and "2026.4.1~10" do not say when.
                same = re.match(r"(1[3-9]|2\d|3[01])(?!\d)|\d{1,2}\s*일", text[link.end():])
                open_end = open_end or bool(link[1]) and not (dated and same)
                break
        if single and (length := _MONTHS_LONG.match(text, position)):
            end = _months_later(begin, int(length[1]))
        if not found:
            first = None if single and re.match(r"(?:\s*(?:월|일|\.|말|초))*\s*까지", text[position:]) else begin
        found, last = True, max(last or end, end)
    return first, None if open_end else last


def _later(one: tuple[int, int] | None, other: tuple[int, int] | None) -> bool:
    """Whether a month comes after another; False when one is unknown or they count from different starts."""
    kinds = {(month[0] > 0) + (month[0] > 1900) for month in (one, other) if month}
    return bool(one and other) and len(kinds) == 1 and one > other


def _month_name(month: tuple[int, int]) -> str:
    return f"M{month[1]}" if not month[0] else f"{month[0]}.{month[1]:02d}" if month[0] > 1900 else f"month {month[1]} of year {month[0]}"


def _work_text(path: Path) -> str:
    """A work file's text, or an error that names the file."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path.name} is not saved as UTF-8. Save it again in that encoding (메모장: 다른 이름으로 저장, 인코딩 UTF-8).") from None


def load_json(path: Path, label: str) -> dict:
    try:
        data = json.loads(_work_text(path))
    except FileNotFoundError:
        raise ValueError(f"{label} is missing: {path.name}.") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"{label} is not valid JSON: {error}") from None
    if not isinstance(data, dict):
        raise ValueError(f"{label} must be a JSON object.")
    return data


# Shapes of the JSON work files (docs/TASK_CARDS.md). "text" is one text or number, "texts" a list of them, "map" an object holding them;
# [shape] is a list whose objects follow shape, {...} an object. Entries of another kind are left to the audit's own rules.
_CARD_SHAPE = {
    "years": "texts", "organizations": "texts", "external_recipients": "texts",
    "kpis": [{"id": "text", "targets": "map", "raised_by": "map"}],
    "stage_gates": [{"year": "text"}],
    "coverage_exempt": [{"year": "text", "org": "text"}],
    "supply": [{"made_by": "text", "used": [{"card": "text"}]}],
    "cards": [{"id": "text", "year": "text", "org": "text", "title": "text", "inputs": [{"from": "text"}], "method": "list", "outputs": "list",
               "alternatives": {"axes": "texts"}, "criteria": [{"kpi": "text"}], "failure": "list", "handoff": [{"to": "text"}],
               "costs": [{"name": "text", "amount": "text"}]}],
}
_BUDGET_SHAPE = {group: [{key: "text" for key in ("org", "year", "category", "kind", "name", "amount")}] for group in ("categories", "details")}


def _shape_problems(value: object, shape: object, path: str) -> list[str]:
    """Values the audits cannot read, each named by its JSON path; null and missing keys belong to the slot checks."""
    if value is None:
        return []
    got = "a list" if isinstance(value, list) else "an object" if isinstance(value, dict) else "a text" if isinstance(value, str) else "true/false" if isinstance(value, bool) else "a number"
    if shape == "text":
        return [f"{path} must be one text or number, not {got}" + (" (write one entry for each)" if isinstance(value, list) else "")] if isinstance(value, (list, dict)) else []
    if shape == "map":
        if not isinstance(value, dict):
            return [f'{path} must be an object such as {{"1": …, "2": …}}, not {got}']
        return [problem for key, item in value.items() for problem in _shape_problems(item, "text", f"{path}.{key}")]
    if isinstance(shape, dict):
        return [problem for key, inner in shape.items() for problem in _shape_problems(value.get(key), inner, f"{path}.{key}" if path else key)] if isinstance(value, dict) else []
    if not isinstance(value, list):
        return [f"{path} must be a list, not {got}"]
    inner = "text" if shape == "texts" else shape[0] if isinstance(shape, list) else None
    return [problem for index, item in enumerate(value) for problem in _shape_problems(item, inner, f"{path}[{index}]")] if inner else []


def load_work_file(path: Path, label: str, shape: dict) -> dict:
    """A JSON work file whose values have the documented shapes, or an error naming what to correct."""
    data = load_json(path, label)
    problems = _shape_problems(data, shape, "")
    if problems:
        more = f"; and {len(problems) - 12} more" if len(problems) > 12 else ""
        raise ValueError(f"{path.name} has values in the wrong shape (docs/TASK_CARDS.md): {'; '.join(problems[:12])}{more}.")
    return data


def _year(value: object) -> object:
    """A year as the audits compare it: 1 for 1, "1", "1차년도", "1년차" and "Y1"."""
    match = re.fullmatch(r"\s*(?:제\s*|Y\s*)?(\d+)\s*(?:차\s*[년연]\s*도|차\s*년|년\s*차|차|[년연]도|년)?\s*", value) if isinstance(value, str) else None
    return int(match[1]) if match else value


def _number(value: object, worded: bool = False) -> object:
    """A number typed as text, such as "1,950"; with worded also the one number a phrase states: "90% 이상", "영하 30℃", "2만 회", "10⁻⁶". Anything else is returned unchanged."""
    found = _number_tokens(value) if isinstance(value, str) else []
    if len(found) != 1 or not worded and re.search(r"[^\d.,\s\-−]", value):
        return value
    power = re.search(r"\d([⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)", value)
    large = re.search(r"\d\s*(십억|천만|백만|십만|억|만|천)(?=\s|$|원|달러|개|회|명|대|건|매|장|톤|화소|시간)", value)
    plain = float(found[0]) ** (int(power[1].translate(_POWERS)) if power else 1) * (_MONEY[large[1]] if large else 1)
    plain = -plain if re.match(r"\s*(?:영하|[\-−])", value) else plain
    return int(plain) if plain.is_integer() else plain


def _normalized(data: dict) -> dict:
    """A copy of the cards in which years and numbers have one form, whatever way they were typed."""
    def rows(items: object, /, **forms) -> object:
        return [{**item, **{key: form(item[key]) for key, form in forms.items() if key in item}} if isinstance(item, dict) else item for item in items] if isinstance(items, list) else items

    by_year = lambda value: {str(_year(str(key))): item for key, item in value.items()} if isinstance(value, dict) else value
    data = {**data, "years": [_year(year) for year in data["years"]] if isinstance(data.get("years"), list) else data.get("years")}
    data["stage_gates"] = rows(data.get("stage_gates"), year=_year)
    data["coverage_exempt"] = rows(data.get("coverage_exempt"), year=_year)
    data["kpis"] = rows(data.get("kpis"), baseline=_number, uncertainty=_number, raised_by=by_year,
                        targets=lambda value: {key: _number(item, True) for key, item in by_year(value).items()} if isinstance(value, dict) else value)
    pieces = lambda value: _number(value, True)
    data["supply"] = rows(data.get("supply"), made=pieces, used=lambda value: rows(value, count=pieces))
    data["cards"] = rows(data.get("cards"), year=_year, criteria=lambda value: rows(value, value=pieces), costs=lambda value: rows(value, amount=_number))
    return data


def audit_cards(data: dict, mode: str = "real") -> list[dict]:
    """Check each task card's slots, its links, and the KPI values against the yearly targets."""
    data, findings = _normalized(data), []
    cards, years, organizations = data.get("cards"), data.get("years"), data.get("organizations")
    if not isinstance(cards, list) or not cards:
        return [_finding("block", "no_cards", CARDS_FILE, "Write at least one card per year and organization.")]
    if not isinstance(years, list) or not years or not isinstance(organizations, list) or not organizations:
        findings.append(_finding("block", "missing_scope", CARDS_FILE, "years and organizations must list the plan's years and organizations."))
        years, organizations = [], []
    ids = Counter(card.get("id") for card in cards if isinstance(card, dict))
    known = {identifier for identifier in ids if identifier}
    titles = Counter(_squash(str(card.get("title") or "")) for card in cards if isinstance(card, dict))
    external = set(data.get("external_recipients") or [])
    kpis = {k.get("id"): k for k in data.get("kpis") or [] if isinstance(k, dict)}
    for identifier, count in Counter(k.get("id") for k in data.get("kpis") or [] if isinstance(k, dict)).items():
        if count > 1:
            findings.append(_finding("block", "duplicate_id", str(identifier), f"{count} entries of kpis share this id, and only the last one would be checked. KPI ids must be unique."))
    seen_kpi: dict[tuple, list] = {}
    received: dict[str, list[str]] = {}
    handoffs: list[tuple[str, dict, dict]] = []
    for position, card in enumerate(cards):
        if not isinstance(card, dict):
            findings.append(_finding("block", "bad_card", f"cards[{position}]", "Each card must be an object."))
            continue
        name = str(card.get("id") or f"cards[{position}]")
        if ids[card.get("id")] > 1:
            findings.append(_finding("block", "duplicate_id", name, "Card ids must be unique."))
        if card.get("year") not in years or card.get("org") not in organizations:
            findings.append(_finding("block", "unknown_scope", name, "year and org must come from years and organizations."))
        title = str(card.get("title") or "")
        if not title.strip() or _BAD_TITLE.match(title.strip()):
            findings.append(_finding("block", "bad_title", name, "Name the research content in title; numbers such as WP1 or Task 2 do not describe it."))
        elif titles[_squash(title)] > 1:
            findings.append(_finding("block", "duplicate_title", name, f"Another card has the same title, so the text cannot be matched to one of them. Name what this year's or this institution's task does: {title[:50]}"))
        for slot, meaning in (("decision", "what this task decides"), ("hard_part", "what actually makes this difficult on this topic, or the bottleneck in current practice"), ("limits", "what the result will not show and where it stops"), ("inputs", "what it starts from"), ("method", "the procedure, with formulas where they apply"), ("criteria", "the numeric pass rule"),
                              ("failure", "what happens if the rule is missed"), ("owner", "who is responsible"), ("period", "when it runs"), ("outputs", "what it produces")):
            if not _filled(card.get(slot)):
                findings.append(_finding("block", "missing_slot", name, f"{slot}: {meaning}."))
        if not _filled(card.get("fixed_conditions")) and not _filled(card.get("variables")):
            findings.append(_finding("block", "missing_slot", name, "fixed_conditions or variables: state what is held fixed and what is varied."))
        alternatives = card.get("alternatives")
        if not _filled(alternatives) and not _filled(card.get("alternatives_na")):
            findings.append(_finding("block", "missing_slot", name, "alternatives, or alternatives_na with the reason there is no choice to make."))
        if _filled(alternatives):
            candidates = alternatives.get("candidates") if isinstance(alternatives, dict) else None
            axes = alternatives.get("axes") if isinstance(alternatives, dict) else None
            if not isinstance(candidates, list) or len(candidates) < 2 or not isinstance(axes, list) or not _filled(axes) or not _filled(alternatives.get("select_rule")) or not _filled(alternatives.get("if_none_left")) or not _filled(alternatives.get("if_tied")) or not _filled(alternatives.get("selection_data")):
                findings.append(_finding("block", "bad_comparison", name, "alternatives needs axes, at least two candidates, select_rule, if_none_left, if_tied and selection_data (what the choice is made on)."))
            else:
                for item in candidates:
                    values = item.get("values") if isinstance(item, dict) else None
                    if not _filled(item.get("name") if isinstance(item, dict) else None) or not isinstance(values, dict) or any(not _filled(values.get(axis)) for axis in axes):
                        findings.append(_finding("block", "comparison_not_on_common_axes", name, f"Each candidate must state a value on every axis {axes}, so the candidates are really compared."))
                        break
                    if any(_NUMBER.search(str(value)) for value in values.values()) and not _filled(item.get("basis")):
                        findings.append(_finding("block", "candidate_value_without_basis", name, f"{item.get('name')}: where do these numbers come from (a calculation, a source, a preliminary test)? If this research will measure them, write 시험으로 확인 and let select_rule decide."))
                for axis in axes:
                    if _overlap(str(axis), str(alternatives.get("select_rule"))) < 0.3:
                        findings.append(_finding("check", "axis_not_used", name, f"The selection rule does not use the axis {str(axis)[:30]}; drop it or say how it counts."))
                samples = " ".join(str(item.get("sample")) for item in card.get("criteria") or [] if isinstance(item, dict) and item.get("sample"))
                if samples and _overlap(str(alternatives.get("selection_data")), samples) >= 0.6:
                    findings.append(_finding("check", "selection_same_as_judgement", name, "The choice and the final judgement appear to use the same data; a sample used to choose or tune cannot also prove the result."))
                rule_numbers = set(_number_tokens(str(alternatives.get("select_rule"))))
                pass_numbers = {token for item in card.get("criteria") or [] if isinstance(item, dict) for token in _number_tokens(str(item.get("text")))}
                if rule_numbers and rule_numbers <= pass_numbers:
                    findings.append(_finding("check", "rule_reuses_pass_criterion", name, "The selection rule only repeats the pass criterion; a candidate that cannot meet the goal is not a real alternative."))
        method = card.get("method") if isinstance(card.get("method"), list) else []
        if card.get("method") and len([step for step in method if _filled(step)]) < 2:
            findings.append(_finding("block", "thin_method", name, "method needs at least two distinct steps, as a list."))
        for step in method:
            if isinstance(step, str) and _VAGUE.search(step) and not _CONCRETE.search(step):
                findings.append(_finding("check", "vague_method", name, f"States an aim, not a procedure: {step[:60]}"))
        covered = set()
        for item in card.get("failure") or []:
            if not isinstance(item, dict) or not _filled(item.get("if")) or not _filled(item.get("then")):
                findings.append(_finding("block", "failure_without_action", name, "Each failure entry needs if and then."))
                continue
            if not _filled(item.get("still_failing")):
                findings.append(_finding("block", "failure_without_escalation", name, f"What happens if the first response also fails (scope cut, stop, decision by whom)? {str(item.get('if'))[:40]}"))
            target = item.get("criterion", "all")
            covered.update(str(value) for value in (target if isinstance(target, list) else [target]))
        criteria = [item for item in card.get("criteria") or [] if isinstance(item, dict)]
        if len(criteria) >= 2 and "all" in covered:
            findings.append(_finding("block", "failure_without_target", name, "This task has several pass rules; name the criterion each failure path answers, so a rule with no path cannot hide behind a general one."))
        if card.get("failure") and "all" not in covered:
            # Counted from 0; a card that numbers its pass rules 1..n, and so names no rule 0, is read the way it was written.
            base = 1 if str(len(criteria)) in covered and "0" not in covered else 0
            for number, item in enumerate(criteria, base):
                if not {str(number), str(item.get("kpi"))} & covered:
                    named = f"\"criterion\": \"{item['kpi']}\"" if item.get("kpi") else f"\"criterion\": {number}"
                    findings.append(_finding("block", "criterion_without_failure_path", name, f"No failure path for this pass rule: {str(item.get('text'))[:50]}. Add a failure entry with {named} (criterion is the KPI id, or the place in criteria counted from {base})."))
        if criteria and all(item.get("kind") == "count" for item in criteria) and not _filled(card.get("alternatives")):
            findings.append(_finding("check", "count_only_task", name, "Pass rules only count outputs; say what makes each output good enough."))
        for item in card.get("costs") or []:
            if isinstance(item, dict) and not _filled(item.get("used_for")):
                findings.append(_finding("block", "cost_without_use", name, f"{item.get('name')}: which step or pass rule does this cost serve?"))
        for item in card.get("criteria") or []:
            if not isinstance(item, dict) or not _filled(item.get("text")):
                findings.append(_finding("block", "bad_criterion", name, "Each criterion needs text."))
                continue
            if not _NUMBER.search(str(item["text"])) and item.get("value") is None and not _UNKNOWN.search(str(item["text"])):
                findings.append(_finding("block", "criterion_without_number", name, f"No measurable value: {str(item['text'])[:60]}"))
            if item.get("kind") != "count":
                for slot, meaning in (("condition", "the test condition"), ("sample", "the sample size and statistic")):
                    if not _filled(item.get(slot)):
                        findings.append(_finding("block", "criterion_without_measure", name, f"{slot}: {meaning} for {str(item['text'])[:40]}. Use kind=count only for counting outputs."))
            kpi = item.get("kpi")
            if kpi:
                if kpi not in kpis:
                    findings.append(_finding("block", "unknown_kpi", name, f"{kpi} is not in kpis."))
                else:
                    seen_kpi.setdefault((kpi, str(card.get("year"))), []).append(item.get("value"))
        for item in card.get("handoff") or []:
            if not isinstance(item, dict) or not _filled(item.get("to")) or not _filled(item.get("item")):
                findings.append(_finding("block", "bad_handoff", name, "Each handoff needs to and item."))
                continue
            if item["to"] not in known and item["to"] not in external:
                findings.append(_finding("block", "unknown_handoff_target", name, f"{item['to']} is neither a card id nor listed in external_recipients."))
            else:
                received.setdefault(item["to"], []).append(str(item["item"]))
                handoffs.append((name, card, item))
        if not _filled(card.get("handoff")) and not _filled(card.get("handoff_na")):
            findings.append(_finding("block", "missing_slot", name, "handoff: which card receives this task's output; handoff_na with a reason if it ends here."))
        if mode == "fictional":
            for slot in ("decision", "inputs", "fixed_conditions", "variables", "method", "criteria", "failure", "owner", "period", "outputs", "costs"):
                if _UNKNOWN.search(json.dumps(card.get(slot) or "", ensure_ascii=False)):
                    findings.append(_finding("block", "unknown_in_fictional", name, f"{slot} holds an undecided value; the fictional ledger must set it."))
        else:
            for slot in ("decision", "method", "failure"):
                if _UNKNOWN.search(json.dumps(card.get(slot) or "", ensure_ascii=False)):
                    findings.append(_finding("block", "unknown_in_design", name, f"{slot} is the research design and cannot wait for facts; only owner, costs and measured values may stay [확인필요]."))
    by_id = {card.get("id"): card for card in cards if isinstance(card, dict)}
    late: dict[str, list[str]] = {}
    for name, card, item in handoffs:
        receiver = by_id.get(item["to"])
        if receiver is None:
            continue
        sent = next(filter(None, _period(item.get("at"))), None) or _period(card.get("period"))[1]
        begins, ends = _period(receiver.get("period"))
        if _later(sent, ends):
            findings.append(_finding("block", "handoff_after_receiver_ends", name, f"Hands {str(item['item'])[:30]} to {item['to']} at {_month_name(sent)}, after that task ends at {_month_name(ends)}. Fix the periods, or give the delivery month in at."))
        elif _later(sent, begins):
            late.setdefault(item["to"], []).append(f"{str(item['item'])[:30]} ({_month_name(sent)}, from {name})")
    for receiver, items in late.items():
        begins = _period(by_id[receiver].get("period"))[0]
        findings.append(_finding("check", "input_arrives_after_start", receiver, f"Starts at {_month_name(begins)}, but these inputs arrive later: {'; '.join(items)}. Say in the plan what this task does before they arrive, or move its start."))
    unread = [str(card.get("id")) for card in cards if isinstance(card, dict) and _filled(card.get("period")) and not any(_period(card["period"]))]
    if unread:
        findings.append(_finding("check", "period_not_read", CARDS_FILE, f"No month could be read from period in {', '.join(unread[:8])}{f' and {len(unread) - 8} more' if len(unread) > 8 else ''}, so whether inputs arrive in time was not compared. Write 2026.04~2026.12 or M3~M9."))
    axis_counts = Counter(len(card["alternatives"].get("axes") or []) for card in cards if isinstance(card, dict) and isinstance(card.get("alternatives"), dict))
    if sum(axis_counts.values()) >= 5 and len(axis_counts) == 1:
        findings.append(_finding("check", "uniform_axes", CARDS_FILE, "Every comparison uses the same number of axes; each choice should use the criteria that actually decide it."))
    if isinstance(years, list) and len(years) >= 2:
        gates = {item.get("year") for item in data.get("stage_gates") or [] if isinstance(item, dict) and _filled(item.get("rule")) and _filled(item.get("if_missed"))}
        for year in years[:-1]:
            if year not in gates:
                findings.append(_finding("block", "no_stage_gate", str(year), "stage_gates: what must be true to enter the next year, and what changes if it is not (scope, target, stop)."))
    measured = any(isinstance(item, dict) and item.get("kind") != "count" for card in cards if isinstance(card, dict) for item in card.get("criteria") or [])
    if measured and not _filled(data.get("supply")) and not _filled(data.get("supply_na")):
        findings.append(_finding("block", "no_supply_ledger", CARDS_FILE, "supply: list what the tests consume (workpieces, samples, data sets) with made_by, made and used by each task, so plans cannot test more than they produce."))
    for item in data.get("supply") or []:
        if not isinstance(item, dict) or not isinstance(item.get("made"), (int, float)) or not isinstance(item.get("used"), list) or item.get("made_by") not in known | external:
            findings.append(_finding("block", "bad_supply", CARDS_FILE, f"Each supply entry needs item, made_by (a card id or external recipient), a numeric made and used:[{{card, count}}]: {str(item)[:60]}"))
            continue
        counted = lambda row: isinstance(row, dict) and isinstance(row.get("count"), (int, float)) and not isinstance(row["count"], bool)
        if not all(map(counted, item["used"])):
            uncounted = next(row for row in item["used"] if not counted(row))
            findings.append(_finding("block", "bad_supply", str(item.get("item")), f"Each entry of used needs card and a numeric count (0 for pieces that are only measured again): {json.dumps(uncounted, ensure_ascii=False)[:60]}"))
        used = [row for row in item["used"] if isinstance(row, dict)]
        unknown = [str(row.get("card")) for row in used if row.get("card") not in known]
        total = sum(row["count"] for row in used if counted(row))
        if unknown:
            findings.append(_finding("block", "bad_supply", str(item.get("item")), f"Unknown cards in used: {', '.join(unknown)}."))
        if total > item["made"]:
            findings.append(_finding("block", "supply_short", str(item.get("item")), f"Tasks use {total:g} but {item['made_by']} makes {item['made']:g}. Add production, or count units that several tests only measure, without using them up, once."))
    chosen = sum(1 for card in cards if isinstance(card, dict) and _filled(card.get("alternatives")))
    if len(cards) >= 6 and chosen == len(cards):
        findings.append(_finding("check", "alternatives_everywhere", CARDS_FILE, "Every task compares alternatives. Tasks with no real choice should say so in alternatives_na instead of inventing options."))
    senders: dict[str, set[str]] = {}
    for card in cards:
        if not isinstance(card, dict):
            continue
        for item in card.get("inputs") or []:
            if isinstance(item, dict):
                source = item.get("from")
                if source not in known and source not in external:
                    findings.append(_finding("block", "unknown_input_source", str(card.get("id")), f"{source} is neither a card id nor listed in external_recipients."))
                senders.setdefault(str(card.get("id")), set()).add(str(source))
    edges: dict[str, set[str]] = {}
    sent_to: dict[str, set[str]] = {}
    for name, card, item in handoffs:
        sent_to.setdefault(item["to"], set()).add(name)
        if item["to"] in known:
            if name not in senders.get(item["to"], set()):
                findings.append(_finding("block", "handoff_not_in_inputs", item["to"], f"{name} hands over {str(item['item'])[:30]}, but this task's inputs do not list it with from={name}."))
            if not _filled(item.get("at")):
                edges.setdefault(name, set()).add(item["to"])
    for receiver, sources in senders.items():
        for source in sources:
            if source in known and source not in sent_to.get(receiver, set()):
                findings.append(_finding("block", "input_without_handoff", receiver, f"Lists an input from {source}, but {source} has no handoff to it."))
    first_year = min((card.get("year") for card in cards if isinstance(card, dict) and isinstance(card.get("year"), int)), default=None)
    for card in cards:
        if isinstance(card, dict) and isinstance(card.get("year"), int) and first_year is not None and card["year"] > first_year and not senders.get(str(card.get("id"))):
            findings.append(_finding("check", "no_input_from_other_tasks", str(card.get("id")), "A later-year task with no input from any other task; is it really connected?"))
    state: dict[str, int] = {}

    def visit(node: str, trail: list[str]) -> None:
        state[node] = 1
        for following in edges.get(node, ()):
            if state.get(following) == 1:
                findings.append(_finding("block", "handoff_cycle", following, f"Tasks wait on each other: {' -> '.join(trail + [node, following])}. Give the first delivery month in at."))
            elif following not in state:
                visit(following, trail + [node])
        state[node] = 2

    for node in list(edges):
        if node not in state:
            visit(node, [])
    texts = []
    for card in cards:
        if isinstance(card, dict):
            for step in card.get("method") or []:
                if isinstance(step, str) and len(_squash(step)) >= 20:
                    texts.append((str(card.get("id")), step))
    for i, (first, a) in enumerate(texts):
        for second, b in texts[i + 1:]:
            if first == second:
                continue
            if _squash(a) == _squash(b):
                findings.append(_finding("block", "duplicate_method", f"{first}, {second}", f"Same step in two tasks: {a[:50]}"))
            elif difflib.SequenceMatcher(None, _squash(a), _squash(b)).ratio() >= 0.85:
                findings.append(_finding("check", "similar_method", f"{first}, {second}", f"Nearly the same step: {a[:50]}"))
    exempt = {(item.get("year"), item.get("org")) for item in data.get("coverage_exempt") or [] if isinstance(item, dict) and _filled(item.get("reason"))}
    present = {(card.get("year"), card.get("org")) for card in cards if isinstance(card, dict)}
    for year in years:
        for organization in organizations:
            if (year, organization) not in present and (year, organization) not in exempt:
                findings.append(_finding("block", "coverage_gap", f"{year}/{organization}", "No task for this year and organization; add one or list it in coverage_exempt with a reason."))
    for identifier, kpi in kpis.items():
        for slot, meaning in (("definition", "formula and unit"), ("boundary", "what is inside the measurement"), ("baseline", "the current value the targets improve on"), ("uncertainty", "how far repeated measurements differ")):
            if not _filled(kpi.get(slot)):
                findings.append(_finding("block", f"kpi_without_{slot}", identifier, f"{slot}: {meaning}."))
            elif mode == "fictional" and _UNKNOWN.search(str(kpi.get(slot))):
                findings.append(_finding("block", "unknown_in_fictional", identifier, f"{slot} holds an undecided value."))
        ladder = [value for value in [kpi.get("baseline")] + [(kpi.get("targets") or {}).get(str(year)) for year in years] if isinstance(value, (int, float)) and not isinstance(value, bool)]
        uncertainty = kpi.get("uncertainty")
        if isinstance(uncertainty, (int, float)) and not isinstance(uncertainty, bool):
            for before, after in zip(ladder, ladder[1:]):
                if abs(after - before) < 2 * uncertainty:
                    findings.append(_finding("check", "step_below_uncertainty", identifier, f"The step from {before} to {after} is smaller than twice the measurement uncertainty {uncertainty}; the test cannot tell them apart."))
        previous = kpi.get("baseline")
        for year in years:
            step = (kpi.get("targets") or {}).get(str(year))
            if step is None:
                continue
            if step != previous and not _filled((kpi.get("raised_by") or {}).get(str(year))):
                findings.append(_finding("block", "target_step_without_means", identifier, f"Year {year} moves this from {previous} to {step}. raised_by: what is changed in the design or process that produces this step?"))
            previous = step
        for year, target in (kpi.get("targets") or {}).items():
            if target is None:
                continue
            values = seen_kpi.get((identifier, str(year)))
            if not values:
                findings.append(_finding("block", "kpi_uncovered", identifier, f"Year {year} target {target} has no task whose criterion measures it."))
            elif not any(value == target for value in values):
                findings.append(_finding("block", "kpi_value_mismatch", identifier, f"Year {year} target is {target}; tasks state {values}."))
    return findings


_PART_NUMBER = re.compile(r"[\s#*]*(\d+)\s*-\s*(\d+)\.\s*[^\W\d]")
_MARKDOWN_HEADING = re.compile(r"\s*(#{1,6})(?=[\s\[])")
# "(2) 2차년도", "□ 2차년도 연구개발 목표 및 내용", "<2차년도>" without spaces; not "2차년도: 시제품을 만듦".
_YEAR_LINE = re.compile(r"[\W_]*+(?:\d{1,2}[.)])?[\W_]*+(?:\d단계[\W_]*+)?제?(\d{1,2})(?:차[년연]도|년차)(?:연구|개발|목표|및|내용|범위|계획|\([^()]*\)|[\W_])*+")


def _texts(value: object) -> list[str]:
    """Every text and number inside a card's value."""
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts(item)]
    return [text for item in value for text in _texts(item)] if isinstance(value, list) else [str(value)]


def _opened_tasks(line: str, titles: list[tuple[str, str]]) -> tuple[list[str], bool]:
    """Cards whose title opens this line (given without spaces), the longest title only, and whether the line goes on as a sentence about the task instead of naming it."""
    found = []
    if not line.startswith("|"):  # a table row lists tasks, it does not open one
        for identifier, title in titles:
            before, hit, rest = line.partition(title)
            if title and hit and len(before) <= 40 and _BEFORE_TITLE.fullmatch(before.replace(_squash(identifier), "")):
                found.append((len(title), identifier, rest))
    longest = max((length for length, *_ in found), default=0)
    rest = next((rest for length, _, rest in found if length == longest), "")
    return [identifier for length, identifier, _ in found if length == longest], bool(re.match(r"[가-힣]", rest)) and (len(rest) > 15 or bool(_SENTENCE_END.search(rest)))


def _numbered_parts(lines: list[str], squeezed: list[str], levels: list[int], titled: set[int]) -> list[tuple[int, tuple[int, int]]]:
    """Lines such as "2-3. 추진 일정" that open the next part of the form. Below a task the same numbers are its items: 2-1., 2-2. and 2-3. under the second task."""
    parts, run, task = [], None, 0
    for index, line in enumerate(lines):
        if index in titled:
            own = re.match(r"[\W_]*(\d{1,2})[.)]", squeezed[index])
            task = int(own[1]) if own else 0
            continue
        match = _PART_NUMBER.match(line)
        if not match:
            continue
        number = (int(match[1]), int(match[2]))
        if parts:
            opened, part = parts[-1]
            if (number <= part or run == (number[0], number[1] - 1) or number[1] == 1 and (task == number[0] or run and run[0] == number[0] - 1)
                    or len(squeezed[index]) > 45 or _SENTENCE_END.search(squeezed[index]) or levels[opened] and not 0 < levels[index] <= levels[opened]):
                run = number
                continue
        parts.append((index, number))
        run = None
    return parts


def _task_blocks(lines: list[str], cards: list[dict], whole: bool = False) -> dict:
    """Map each card to its text: from the title to the next task, the next year or institution, or the next part of the plan. With `whole` the lines are one part already, so a number such as 2-3. is an item.

    A title may open several places, such as a goal list, the research content and a schedule; the task's text is the place that carries most of the card's words."""
    known = {str(card.get("id")): card for card in cards if isinstance(card, dict) and card.get("title")}
    titles, squeezed = [(identifier, _squash(str(card["title"]))) for identifier, card in known.items()], [_squash(line) for line in lines]
    named, spoken = {}, {}
    for index, line in enumerate(squeezed):
        opened, sentence = _opened_tasks(line, titles)
        for identifier in opened:
            (spoken if sentence else named).setdefault(identifier, []).append(index)
    # "기준 산정 결과를 받아 …" speaks of a task; it opens the task only when nothing else does.
    starts = spoken | named
    titled = {index for found in starts.values() for index in found}
    levels = [len(match[1]) if (match := _MARKDOWN_HEADING.match(line)) else 0 for line in lines]
    parts = [] if whole else _numbered_parts(lines, squeezed, levels, titled)
    years = {index: int(match[1]) for index, line in enumerate(squeezed) if (match := _YEAR_LINE.fullmatch(line))}
    institutions = [index for index, line in enumerate(lines) if _institution(line.strip()) and re.search(r"\]\s*(?:\([^()]*\))?\s*$", line)]

    def limit(start: int, year: object) -> int:
        """The first line below the title that cannot belong to the task."""
        own, part = levels[start], next((number for index, number in reversed(parts) if index < start), None)
        above = next((levels[i] for i in range(start - 1, -1, -1) if levels[i] and i not in titled and (not own or levels[i] <= own)), own - 1 if own else 0)
        return min([index for index, number in parts if part and index > start and number > part]
                   + [index for index, found in years.items() if index > start and found != year]
                   + [index for index in institutions if index > start]
                   + [index for index in range(start + 1, len(lines)) if 0 < levels[index] <= above and index not in titled and not re.match(r"[#\s]*\[?\s*그림", lines[index])], default=len(lines))

    chosen = {}
    for identifier, found in starts.items():
        words, year = set(_WORD.findall(" ".join(_texts({key: value for key, value in known[identifier].items() if key not in ("id", "title", "year", "org")})))), _year(known[identifier].get("year"))
        places = []
        for start in found:
            end = min(limit(start, year), next((index for index in sorted(titled) if index > start), len(lines)))
            text = "".join(squeezed[start:end])
            places.append((sum(word in text for word in words), end - start, -start))
        chosen[identifier] = -max(places)[2]
    blocks = {}
    for identifier, start in chosen.items():
        # Another task's name inside the text, such as the one that receives a result, ends nothing; behind the last task it opens a list of tasks.
        after = [index for index in chosen.values() if index > start] or [index for index in titled if index > start and index not in starts[identifier]]
        blocks[identifier] = lines[start:min([limit(start, _year(known[identifier].get("year"))), *after])]
    return blocks


def _sub_items(block: list[str]) -> int:
    """Lines under the title that say something; a table counts once."""
    count, table = 0, False
    for line in block[1:]:
        row = line.lstrip().startswith("|")
        count += bool(line.strip()) and not _FIGURE_LINE.match(line) and not (row and table)
        table = row
    return count


def audit_text_against_cards(lines: list[str], cards: list[dict], where: str, mode: str, whole: bool = False) -> tuple[list[dict], list[dict]]:
    """Every card must appear with its sub-items, numbers and failure branch, in the manuscript or the document."""
    findings, summary = [], []
    blocks = _task_blocks(lines, cards, whole)
    prose = [[line for line in block if not line.lstrip().startswith("|")] for block in blocks.values()]  # tables repeat their header rows
    endings = Counter(ending for block in prose for ending in {_squash(sentence)[-6:] for sentence in re.split(r"[.\n]", "\n".join(block)) if len(_squash(sentence)) >= 12})
    for ending, count in sorted(endings.items(), key=lambda item: (-item[1], item[0]))[:3]:
        if len(blocks) >= 6 and count >= len(blocks) * 0.7:
            findings.append(_finding("check", f"{where}_repeated_phrase", ending, f"{count} of {len(blocks)} tasks use the same closing words. Repeated wording reads as a template; say it the way this task needs."))
    # One shared label such as the owner line is normal; several shared openings mean the card fields were merged into a fixed sentence frame.
    openings = Counter(opening for block in prose for opening in {_squash(line).lstrip("oOㅇ○◦-–⋅·")[:5] for line in block[1:] if len(_squash(line)) >= 12})
    stamped = [opening for opening, count in sorted(openings.items(), key=lambda item: (-item[1], item[0]))[:8] if len(blocks) >= 6 and count >= len(blocks) * 0.7]
    if len(stamped) >= 3:
        findings.append(_finding("block", f"{where}_stamped_openings", " / ".join(stamped), f"{len(stamped)} sentence openings repeat in most of the {len(blocks)} tasks, so the text is a fixed frame filled from the cards. Rewrite each task the way its own problem needs; do not generate the manuscript from the card fields."))
    ids = {str(value) for card in cards if isinstance(card, dict) for value in (card.get("id"), *(item.get("kpi") for item in card.get("criteria") or [] if isinstance(item, dict))) if value}
    # The 1 of Y1-BASE is part of a card's name, not a value the text has to state.
    unnamed = re.compile("|".join(rf"(?<![A-Za-z0-9-]){re.escape(name)}(?![A-Za-z0-9-])" for name in sorted(ids, key=len, reverse=True)) or r"(?!)")
    for card in cards:
        if not isinstance(card, dict) or not card.get("title"):
            continue
        name = str(card.get("id"))
        block = blocks.get(name)
        if not block:
            findings.append(_finding("block", f"{where}_missing_task", name, f"Title not found at the start of a line: {str(card['title'])[:50]}"))
            continue
        text = "\n".join(block)
        squeezed = _squash(text).replace(",", "")
        printed = {float(token) for token in _number_tokens(text)}
        items = _sub_items(block)
        summary.append({"card": name, "sub_items": items, "chars": len(_squash(text))})
        if items < 3:
            findings.append(_finding("block", f"{where}_thin_task", name, f"{items} line(s) under the title. Write input, method, pass rule, failure branch and handoff as separate lines."))
        for criterion in card.get("criteria") or []:
            if not isinstance(criterion, dict):
                continue
            values = _number_tokens(unnamed.sub(" ", str(criterion.get("text")))) or ([_plain_number(criterion.get("value"))] if criterion.get("value") not in (None, 0, 1, 100) else [])
            missing = [value for value in values if value and value not in squeezed]
            if missing and not _UNKNOWN.search(str(criterion.get("text"))):
                findings.append(_finding("block", f"{where}_missing_value", name, f"Pass rule value not written: {', '.join(missing)} ({str(criterion.get('text'))[:50]})"))
            inside = [value for value in values if value and value not in missing and float(value) not in printed]
            if inside:
                findings.append(_finding("check", f"{where}_value_in_longer_number", name, f"Pass rule value found only inside a longer number, such as 6 in 60; confirm the text states it: {', '.join(inside)} ({str(criterion.get('text'))[:50]})"))
            if criterion.get("kind") != "count":
                for slot in ("condition", "sample"):
                    absent = [value for value in _number_tokens(unnamed.sub(" ", str(criterion.get(slot) or ""))) if value not in squeezed]
                    if absent:
                        findings.append(_finding("block", f"{where}_missing_measure", name, f"{slot} not written: {', '.join(absent)} ({str(criterion.get(slot))[:40]})"))
        scattered, paragraphs = [], [_squash(line) for line in block]

        def written(value: object, share: float) -> bool:
            """Enough of the words stand in the task's text; a value whose words no single paragraph carries is noted, since a deleted sentence often leaves its words elsewhere."""
            if _overlap(str(value), text) < share and not ((stems := _stems(str(value))) and _overlap(stems, text) >= 0.5):
                return False
            if _best_share(str(value), paragraphs) < 0.3:
                scattered.append(str(value))
            return True

        for slot, meaning in (("limits", "where the result stops"), ("hard_part", "what makes the task difficult")):
            if _filled(card.get(slot)) and not written(card[slot], 0.25):
                findings.append(_finding("block", f"{where}_missing_{slot}", name, f"{meaning} is not written: {str(card[slot])[:40]}"))
        alternatives = card.get("alternatives") if isinstance(card.get("alternatives"), dict) else {}
        for slot, meaning in (("if_none_left", "what happens when no candidate is left"), ("if_tied", "how a tie is broken")):
            if _filled(alternatives.get(slot)) and not written(alternatives[slot], 0.3):
                findings.append(_finding("block", f"{where}_missing_{slot}", name, f"{meaning} is not written: {str(alternatives[slot])[:40]}"))
        for item in card.get("failure") or []:
            if isinstance(item, dict) and _filled(item.get("then")) and not written(item["then"], 0.3):
                findings.append(_finding("block", f"{where}_missing_failure", name, f"What happens when the pass rule is missed is not written: {str(item['then'])[:60]}"))
            if isinstance(item, dict) and _filled(item.get("still_failing")) and not written(item["still_failing"], 0.3):
                findings.append(_finding("block", f"{where}_missing_escalation", name, f"The path after a failed retry is not written: {str(item['still_failing'])[:40]}"))
        if scattered:
            findings.append(_finding("check", f"{where}_no_paragraph_for", name, f"No single paragraph of this task carries: {' / '.join(value[:60] for value in scattered)}. Its words only stand here and there; confirm the text still says it."))
        if _overlap(str(card.get("decision") or ""), text) < 0.25:
            findings.append(_finding("check", f"{where}_decision_not_visible", name, "What this task decides is not visible in the text."))
        for output in card.get("outputs") or []:
            if isinstance(output, str) and _overlap(output, text) < 0.34:
                findings.append(_finding("check", f"{where}_output_not_visible", name, f"Output not mentioned: {output[:40]}"))
        for handoff in card.get("handoff") or []:
            if isinstance(handoff, dict) and _overlap(str(handoff.get("item")), text) < 0.34:
                findings.append(_finding("check", f"{where}_handoff_not_visible", name, f"Handoff not mentioned: {str(handoff.get('item'))[:40]}"))
        owner = str(card.get("owner") or "")
        if mode == "fictional" and owner and _overlap(owner, text) < 0.5:
            findings.append(_finding("check", f"{where}_owner_not_visible", name, f"Owner not mentioned: {owner[:30]}"))
    return findings, summary


def audit_supply_in_text(data: dict, lines: list[str], where: str) -> list[dict]:
    """The supply ledger balances the test pieces for the writer; an evaluator only sees what the plan part says."""
    findings = []
    cards = {card.get("id"): card for card in data.get("cards") or [] if isinstance(card, dict)}
    for item in data.get("supply") if isinstance(data.get("supply"), list) else []:
        made = _plain_number(item.get("made")) if isinstance(item, dict) else ""
        if not made:
            continue
        maker, users = item.get("made_by"), {use.get("card") for use in item.get("used") or [] if isinstance(use, dict)}
        if users <= {maker}:
            continue  # What a task makes and uses itself is already held by the sample slot of its pass rule.
        name = str(item.get("item") or "")
        makers = [_squash(str(value)) for value in ((cards[maker].get("title"), cards[maker].get("org")) if maker in cards else (maker,)) if value]
        if not any(made in _number_tokens(line) and (_overlap(name, line) >= 0.3 or any(value in _squash(line) for value in makers)) for line in lines):
            findings.append(_finding("block", f"{where}_supply_not_written", name[:60],
                                     f"Other tasks test with these, but the plan part never says that {made} are provided. Write how many, who provides them ({str(maker)[:30]}) and when, on a line or table row that names them."))
    return findings


def audit_manuscript_style(lines: list[str], where: str) -> list[dict]:
    """The manuscript is prose for evaluators: not the card's slots, and not results of research that has not run."""
    findings = []
    body = [line for line in lines if line.strip()]
    labelled = [line for line in body if _SLOT_LABEL.match(line)]
    if len(body) >= 10 and len(labelled) / len(body) >= 0.2:
        findings.append(_finding("block", f"{where}_card_labels", where, f"{len(labelled)} of {len(body)} lines start with a card slot such as {labelled[0][:14]!r}. Write sentences for an evaluator; the cards are working files."))
    # Two arrows describe a procedure ("조사 → 후보 비교 → 구조 선정"), one states an outcome.
    decided = [line for line in body if _RESULT_DECIDED.search(line) and not _CHOICE_RULE.search(line) and len(re.findall(r"→|⇒|->", line)) < 2]
    if len(decided) >= 3:
        findings.append(_finding("block", f"{where}_results_before_research", where, f"{len(decided)} lines state which candidate won, such as {decided[0][-40:]!r}. A plan states how the choice will be made. Keep a stated choice only where a calculation or source already settles it, and say which."))
    return findings


def audit_stage_gates(data: dict, lines: list[str], where: str) -> list[dict]:
    """The condition for each next year and what raises each target are written. Over a whole plan their words nearly always stand somewhere, so a sentence that no paragraph carries is noted."""
    text, squeezed = "\n".join(lines), [_squash(line) for line in lines]
    findings = [_finding("block", f"{where}_missing_stage_gate", str(item.get("year")), f"The condition for entering the next year is not written: {str(item.get('rule'))[:50]}")
                for item in data.get("stage_gates") or [] if isinstance(item, dict) and _filled(item.get("rule")) and _overlap(str(item["rule"]), text) < 0.3]
    for item in data.get("stage_gates") or []:
        if not isinstance(item, dict) or not _filled(item.get("rule")):
            continue
        absent = _numbers_not_near(str(item["rule"]), lines)
        if _best_share(str(item["rule"]), squeezed) < 0.5:
            findings.append(_finding("check", f"{where}_no_paragraph_for", f"stage gate {item.get('year')}", f"No single paragraph states this condition for entering the next year; confirm the text says it: {str(item['rule'])[:70]}"))
        elif absent:
            findings.append(_finding("check", f"{where}_stage_gate_number", str(item.get("year")), f"The text about this stage gate does not print {', '.join(absent)}; confirm it states the card's rule: {str(item['rule'])[:70]}"))
    for kpi in data.get("kpis") or []:
        if isinstance(kpi, dict):
            for year, means in (kpi.get("raised_by") or {}).items():
                if _filled(means) and _overlap(str(means), text) < 0.3:
                    findings.append(_finding("block", f"{where}_missing_target_means", str(kpi.get("id")), f"What produces the year {year} step is not written: {str(means)[:50]}"))
                elif _filled(means) and _best_share(str(means), squeezed) < 0.35:
                    findings.append(_finding("check", f"{where}_no_paragraph_for", str(kpi.get("id")), f"No single paragraph states what produces the year {year} step; confirm the text says it: {str(means)[:70]}"))
    return findings


def _money_scale(unit: str) -> float | None:
    """Won in one unit: 천원 1,000, 백만원 1,000,000; None for anything that is not won."""
    match = re.match(r"(십억|천만|백만|십만|억|만|천)?\s*원", unit)
    return _MONEY[match[1] or ""] if match else None


def _in_one_part(line: str) -> tuple[str, list[tuple[int, int]]]:
    """The line with quantities written in two parts as one number, and how many characters each place lost."""
    lost = []

    def shorter(match: re.Match, text: str) -> str:
        gone = len(match[0]) - len(text)
        lost.append((match.end() - sum(n for _, n in lost) - gone, gone))
        return text

    def one(match: re.Match) -> str:
        if match[2]:
            hours = match[3] == "시간"
            return shorter(match, f"{int(match[2]) * 60 + int(match[4])}{'분' if hours else '초'}") if match[5] == ("분" if hours else "초") else match[0]
        total = group = 0.0
        for number, small, large in re.findall(r"(\d+(?:,\d+)*(?:\.\d+)?)\s*([천백십]?)([억만]?)", match[1]):
            group += float(number.replace(",", "")) * {"천": 1000, "백": 100, "십": 10}.get(small, 1)
            if large:
                total, group = total + group * {"억": 1e8, "만": 1e4}[large], 0.0
        return shorter(match, f"{total + group:.0f}")

    return re.sub(f"({_MONEY_PARTS.pattern})|{_TIME_PARTS.pattern}", one, line), lost


def _written_value(text: str) -> tuple[float, float, list[str]]:
    """One side of a written product, "3,600천원 × 30% × 9개월": the numbers alone, with 천·만·억 counted in, and the unit after each number."""
    value, scale, units = 1.0, 1.0, []
    for number, power, unit in re.findall(r"(\d[\d,]*(?:\.\d+)?)([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]*)([^\d×xX*=\n]*)", text):
        factor = float(number.replace(",", "")) ** (int(power.translate(_POWERS)) if power else 1)
        unit = unit.strip()
        if unit.startswith(("%", "％")):
            factor, unit = factor / 100, unit[1:].strip()
        if large := re.match(r"(십억|천만|백만|십만|억|만|천)\s*(?=원|달러|개|회|명|대|건|매|장|주(?!기)|톤|화소|시간|$)", unit):
            scale, unit = scale * _MONEY[large[1]], unit[large.end():]
        value *= factor
        units.append(unit)
    return value, value * scale, units


def _unit_kind(unit: str) -> tuple[str, str]:
    """What a unit counts (money, time, count, physical, or nothing) and its word without a particle behind it."""
    word = (re.match(r"[A-Za-zµμ㎛㎜㎝㎡㎥㎏℃°Ω%²³⁻¹·/]+|[가-힣]+", unit) or [""])[0]
    if not word:
        return "none", ""
    if word.startswith(("원", "달러")):
        return "money", word[:1]
    if _TIME.match(word):
        return "time", _TIME.match(word)[0]
    if re.match(r"톤|그램|킬로|미터|리터|비트|바이트|와트|마력|기압", word) or not re.match(r"[가-힣]", word) and not _COUNT.match(word):
        return "physical", word
    return "count", word


def _explained(ratio: float, physical: bool) -> bool:
    """A ratio that two units of one quantity can explain: hours and minutes, person-months, and for physical units also powers of ten (N×mm to N·m, W×min to kWh)."""
    if not physical:
        return any(abs(max(ratio, 1 / ratio) / step - 1) <= 0.01 for step in (7, 8, 12, 20, 21, 22, 24, 30, 60, 168, 365, 720, 1440, 3600, 8760, 86400))
    powers = [math.log10(value) for step in (1, 8, 24, 60, 720, 1440, 3600, 8760, 86400) for value in (ratio * step, ratio / step)]
    return any(abs(power - round(power)) <= 0.0043 for power in powers)


def _unit_change(ratio: float) -> bool:
    """A ratio two units of one quantity can explain: a power of ten, or minutes, hours, days, weeks and months."""
    larger = max(ratio, 1 / ratio)
    return any(abs(larger / step - 1) <= 0.01 for step in (7, 12, 24, 60, 1440, 3600, 86400, *(10.0 ** n for n in range(1, 13))))


def audit_arithmetic(lines: list[str], where: str) -> list[dict]:
    """Written products such as 3 x 650 = 1,950 must hold; the rest of the arithmetic is the reviewer's. What cannot be read for certain is left alone."""
    findings = []
    for written in lines:
        if "=" not in written:
            continue
        line, lost = _in_one_part(written[:8_000])  # reading time grows with the square of a line's length
        for match in _PRODUCT.finditer(line):
            before = line[:match.start()].rstrip()
            if re.search(r"(?:\S\s*[+\-−–~∼±/÷×xX*]|[√π^])\s*\(?$|\d[^=,;]{0,30}[/÷][^=,;\d]{0,30}$", before):
                continue  # the tail of a longer expression: 10 - 2 × 3 = 4, π × 80 × 500, 정부지원 480,000/전체비용 660,000 × 100 = 72.7%
            try:
                (product, scaled, units), (result, result_scaled, result_units), first = _written_value(match[1]), _written_value(match[2]), _written_value(re.split(r"[×xX*]", match[2])[0])
            except (OverflowError, ValueError, ZeroDivisionError):
                continue
            named = units[-1].rstrip(") ")
            # "10 × 10 mm, t = 2" and "2×2 요인설계 n = 8": the equals sign belongs to the name before it, not to the product.
            if not result or not product or re.search(r"[,;:+−]|\s\S", named) or re.fullmatch(r"[a-ln-ru-z]", named) or result_units[0].startswith(("~", "∼", "±")) or re.search(r"[π√]", match[0]):
                continue
            decimals = re.search(r"\d\.(\d+)", match[2])
            rounding = 0.5 * 10.0 ** -len(decimals[1] if decimals else "") / (100 if "%" in match[2] else 1)
            kinds, (result_kind, result_word) = [_unit_kind(unit) for unit in units], _unit_kind(result_units[0])
            money = result_kind == "money" and any(kind == "money" for kind, _ in kinds)
            if not money and abs(product - result) <= max(0.01 if result >= 1 else 0, abs(result) * 0.01, rounding):
                continue
            if abs(scaled / result_scaled - 1) <= 0.01 or abs(scaled - result_scaled) <= rounding * result_scaled / result:
                continue
            if first[1] and abs(scaled / first[1] - 1) <= 0.01:
                continue  # 3유형 × 3유속 × 3부하 = 27조건 × 3반복
            if "%" in match[2] and abs(product / 100 - result) <= max(abs(result) * 0.01, rounding):
                continue  # 0.714 × 100 = 71.4%
            same = any(word == result_word or kind == "count" and word and result_word.startswith(word) for kind, word in kinds) if result_word else all(kind == "none" for kind, _ in kinds)
            found = {kind for kind, _ in kinds} | {result_kind}
            if not same and not money and found & {"time", "physical"} and any(_explained(value, "physical" in found) for value in (product / result, scaled / result_scaled)):
                continue
            place = [at + sum(gone for end, gone in lost if end <= at) for at in match.span()]
            quoted = written[place[0]:place[1]].strip()
            value = f"{product:,.10g}"
            if money:  # in the unit of the written result: 1,950백만원
                value = f"{scaled * result / result_scaled:,.10g}" + re.search(r"(?:십억|천만|백만|십만|억|만|천)?\s*(?:원|달러)", match[2])[0]
            # Physics shorthand may leave a constant out, so a product across physical units is only pointed out.
            findings.append(_finding("check" if "physical" in found and not same else "block", "arithmetic_mismatch", f"{where}: {quoted[:60]}", f"{quoted} works out to {value}."))
    return findings


def _declared(text: str, label: str) -> str:
    """'독립' or '자기' as written after the label. The template's own line, which offers both, declares nothing."""
    match = re.search(rf"{label}\s*:\s*(.*)", text)
    value = match[1].strip() if match else ""
    if re.fullmatch(r"(입력\s*)?\(?\s*독립\s*(또는|/)\s*자기\s*\)?", value):
        return ""
    found = re.search(r"독립|자기", value)
    return found[0] if found else ""


def audit_depth_review(project: Path, cards: list[dict]) -> list[dict]:
    """The second pass must cover every task, name who reviewed, and leave no task below the line."""
    path = project / "DEPTH_REVIEW.md"
    if not path.is_file():
        return [_finding("block", "depth_review_missing", "DEPTH_REVIEW.md", "Review the manuscript with prompts/DEPTH_REVIEW_PROMPT.md and save the result.")]
    text = re.sub(r"[*_`]", "", _work_text(path)).replace("：", ":")
    findings = []
    reviewer = _declared(text, "검토자")
    if not reviewer:
        findings.append(_finding("block", "depth_review_no_reviewer", "DEPTH_REVIEW.md", "State 검토자: 독립 or 검토자: 자기, so the reader knows how independent the review is."))
    if reviewer == "자기":
        findings.append(_finding("check", "self_review_only", "DEPTH_REVIEW.md", "Only the author reviewed this. In testing, authors graded their own tasks far higher than an independent reviewer did; report it as a self-review and get an independent one where possible."))
    rounds = [line for line in text.splitlines() if re.match(r"^\|\s*\d+회\s*\|", line.strip())]
    if reviewer == "독립" and not rounds:
        findings.append(_finding("check", "depth_review_no_rounds", "DEPTH_REVIEW.md", "Record each independent review as a round. The grade moved when findings were fixed and a new reviewer judged again; see prompts/DEPTH_REVIEW_PROMPT.md."))
    if len(rounds) > 3:
        findings.append(_finding("check", "depth_review_many_rounds", "DEPTH_REVIEW.md", f"{len(rounds)} rounds recorded. Stop after two revisions and report what remains instead of chasing the grade."))
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in text.splitlines() if line.strip().startswith("|")]
    ids = {re.sub(r"[*_`]", "", str(card.get("id"))) for card in cards if isinstance(card, dict)} - {""}
    any_id = re.compile("(?<![A-Za-z0-9\\-])(?:" + "|".join(map(re.escape, sorted(ids, key=len, reverse=True))) + ")(?![A-Za-z0-9\\-])")
    # A row belongs to the task its first id-like cell names; a remark such as "T16으로 이월" further on names another one.
    owned = [(set(any_id.findall(next((cell for cell in row if any_id.match(cell)), ""))) if ids else set(), row) for row in rows]
    levels = []
    for card in cards:
        identifier = str(card.get("id")) if isinstance(card, dict) else ""
        plain = re.sub(r"[*_`]", "", identifier)
        own = [row for owners, row in owned if plain in owners] or [row for owners, row in owned if not owners and plain in any_id.findall(" | ".join(row))]
        grades = [next((value for cell in row for name, value in DEPTH_LEVELS.items() if cell.startswith(name)), next((value for name, value in DEPTH_LEVELS.items() if name in " | ".join(row)), None)) for row in own]
        if not own:
            findings.append(_finding("block", "depth_review_incomplete", identifier, "This task has no row in DEPTH_REVIEW.md."))
            continue
        level = next((grade for grade in grades if grade is not None), None)
        if level is None:
            findings.append(_finding("block", "depth_review_incomplete", identifier, f"Use one of {list(DEPTH_LEVELS)}."))
            continue
        levels.append(level)
        if level < 2:
            findings.append(_finding("block", "depth_review_below_line", identifier, "Reviewed as name or intent only; rewrite the task and review it again."))
    if len(levels) >= 6 and not any(level == 3 for level in levels):
        findings.append(_finding("check", "depth_review_no_selection", "DEPTH_REVIEW.md", "No task reaches the level where choices and limits can be judged; the core tasks should."))
    plan = project / "PLAN.md"
    if plan.is_file() and path.stat().st_mtime + 1 < plan.stat().st_mtime:
        findings.append(_finding("check", "depth_review_older_than_plan", "DEPTH_REVIEW.md", "The manuscript changed after this review. Read the tasks whose method, numbers or failure paths changed again; if only wording or line lengths changed, say so under the table instead of adding a round."))
    return findings


def _research_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.strip().startswith("|") and re.fullmatch(r"R\d+", cells[0]):
            rows.append(cells)
    return rows


def audit_research(project: Path, paragraphs: list[str] | None = None) -> list[dict]:
    """Public facts are looked up before they are left open, and a confirmed fact needs a source a reader can open."""
    path = project / RESEARCH_FILE
    if not path.is_file():
        return [_finding("block", "research_missing", RESEARCH_FILE, "Look up public facts with docs/PUBLIC_RESEARCH.md and save them here.")]
    findings, topics, confirmed, unable, attempted = [], Counter(), [], [], 0
    blank = lambda cell: not cell or cell == "입력"
    text = _work_text(path)
    if _declared(text, "대조자") != "독립":
        findings.append(_finding("check", "research_not_cross_checked", RESEARCH_FILE, "In testing every value matched its source but sentences still overstated them. Have an independent reviewer use prompts/SOURCE_CHECK_PROMPT.md; if only the author checked, write 대조자: 자기 and report it."))
    for cells in _research_rows(text):
        identifier = cells[0]
        # A qualifier such as "확인 (서지 정보까지)" is useful; only the leading state word is fixed.
        state = next((name for name in RESEARCH_STATES if len(cells) == 10 and cells[4].startswith(name)), None)
        if state is None or cells[1] not in RESEARCH_MINIMUM:
            findings.append(_finding("block", "research_bad_row", identifier, f"Use the template's 10 columns, a topic from {list(RESEARCH_MINIMUM)} and a state starting with one of {list(RESEARCH_STATES)}."))
            continue
        topic, source, period, checked, found, use = cells[1], cells[5], cells[6], cells[7], cells[8], cells[9]
        topics[topic] += 1
        attempted += 1
        if state == "확인":
            confirmed.append((identifier, use, found))
            if not re.search(r"https?://\S+|(?<![A-Za-z0-9])S\d+(?![A-Za-z0-9])", source):
                findings.append(_finding("block", "research_unsourced", identifier, "A confirmed fact needs the exact URL or a source ID from the evidence ledger."))
            if blank(period) or blank(found) or blank(use) or not re.search(r"\d{4}-\d{2}-\d{2}", checked):
                findings.append(_finding("block", "research_incomplete", identifier, "Fill the reference period, the date checked as YYYY-MM-DD, what the source says, and how the plan will use it."))
        elif state == "없음" and (blank(source) or len(source) < 8):
            findings.append(_finding("block", "research_no_path", identifier, "Name the sites and search terms tried, so the next person does not repeat them."))
        elif state == "조사불가":
            unable.append(identifier)
    for topic, minimum in RESEARCH_MINIMUM.items():
        if topics[topic] < minimum:
            findings.append(_finding("block", "research_missing_topic", topic, f"Needs at least {minimum} question(s) on this topic; {topics[topic]} found."))
    if unable:
        findings.append(_finding("check", "research_not_done", ", ".join(unable[:8]), "These public facts could not be looked up. Say so in the report and ask the user for the data."))
    elif attempted and not confirmed:
        findings.append(_finding("check", "research_nothing_found", RESEARCH_FILE, "Nothing was confirmed; try the primary sources in docs/PUBLIC_RESEARCH.md before leaving every value open."))
    if paragraphs is not None:
        # Over a whole plan nearly every word stands somewhere, so one paragraph has to carry the fact or its use.
        squeezed = [_squash(text) for text in paragraphs]
        for identifier, use, found in confirmed:
            told = [use, found] if len(_WORD.findall(found)) >= 4 else [use]
            if max(_best_share(text, squeezed) for text in told) < 0.3:
                findings.append(_finding("check", "research_not_used", identifier, "Confirmed but not visible in the document; use it, or remove what no longer applies."))
    return findings


def _tagged_only(text: str) -> bool:
    """Every 확인필요 in the text is a bracketed mark that names a request row."""
    marks = list(_MARKER.finditer(text))
    return bool(marks) and all(_REQUEST_ID.search(mark[0]) for mark in marks) and not re.search(_PLACEHOLDER["확인필요"], _MARKER.sub("", text))


def audit_data_request(project: Path, lines: list[str], where: str) -> tuple[list[dict], dict]:
    """Every open [확인필요] points at a row of the list the user receives, and data marked as received is used."""
    marks = [(match[0], line) for line in lines for match in _MARKER.finditer(line)]
    path = project / DATA_REQUEST_FILE
    if not path.is_file():
        if marks:
            return [_finding("block", "data_request_missing", DATA_REQUEST_FILE, f"{len(marks)} [확인필요] marks in the {where} but no request list. Copy templates/DATA_REQUEST.md and give each mark a row ID such as [확인필요: D01].")], {"open_marks": len(marks)}
        return [], {}
    text = _work_text(path)
    findings, rows = [], {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|") or not re.fullmatch(r"D\d{2,3}", cells[0]):
            continue
        identifier = cells[0]
        if cells[1:3] == ["기관/기술/결정", "입력"]:
            continue  # the template's example row; an untouched list with no marks is fine
        state = next((name for name in DATA_STATES if len(cells) == 7 and cells[6].startswith(name)), None)
        if state is None or cells[1] not in DATA_KINDS or any(not cell or cell == "입력" for cell in cells[2:6]):
            findings.append(_finding("block", "data_request_bad_row", identifier, f"Use the template's 7 columns, a kind from {list(DATA_KINDS)}, a state starting with one of {list(DATA_STATES)}, and say what is needed, in what form, where it goes and why."))
            continue
        if identifier in rows:
            findings.append(_finding("block", "data_request_duplicate_id", identifier, "Each row needs its own ID."))
        rows[identifier] = (cells[1], state)
    received_part = text.split("## 받은 자료", 1)[1] if "## 받은 자료" in text else ""
    receipts = set(_REQUEST_ID.findall(received_part))
    untagged, unknown, used = [], set(), Counter()
    for mark, line in marks:
        identifiers = _REQUEST_ID.findall(mark)
        if not identifiers:
            untagged.append(line)
        for identifier in identifiers:
            if identifier in rows:
                used[identifier] += 1
            else:
                unknown.add(identifier)
    if untagged:
        findings.append(_finding("block", "data_request_untagged", where, f"{len(untagged)} [확인필요] marks name no request row; write [확인필요: D03 what is missing]. First: {untagged[0][:60]}"))
    if unknown:
        findings.append(_finding("block", "data_request_unknown_id", ", ".join(sorted(unknown)[:8]), "Marks point at IDs that are not rows of DATA_REQUEST.md."))
    for identifier, (kind, state) in rows.items():
        if state != "요청" and used[identifier]:
            findings.append(_finding("block", "data_request_still_open", identifier, f"Marked {state}, but {used[identifier]} mark(s) remain in the {where}. Enter the value from the received file and remove the marks, or set the row back to 요청."))
        elif state == "요청" and not used[identifier]:
            findings.append(_finding("check", "data_request_unplaced", identifier, f"Requested but no mark in the {where} points here; mark where the value will go, or drop the row."))
        if state in ("받음", "반영") and identifier not in receipts:
            findings.append(_finding("check", "data_request_receipt_missing", identifier, "Record which file it came from and what was cross-checked under 받은 자료 기록."))
    summary = {"rows": len(rows), "open_marks": len(marks), "states": dict(Counter(state for _, state in rows.values())), "kinds": dict(Counter(kind for kind, _ in rows.values()))}
    return findings, summary


def audit_budget(data: dict, cards: list[dict], mode: str) -> list[dict]:
    """Every category amount must come from detail rows, and every card cost from the ledger."""
    findings = []
    categories, details = data.get("categories"), data.get("details")
    if not isinstance(categories, list) or not isinstance(details, list):
        return [_finding("block", "bad_budget", BUDGET_FILE, "categories and details must be lists.")]
    costs = [(card, cost) for card in cards if isinstance(card, dict) for cost in card.get("costs") or [] if isinstance(cost, dict) and not _UNKNOWN.search(str(cost))]
    if not categories and not details:
        if mode == "fictional":
            return [_finding("block", "empty_budget", BUDGET_FILE, "The fictional ledger must set the budget.")]
        return [_finding("check", "budget_not_checked", BUDGET_FILE, f"The ledger holds no amounts, so no money was compared: {len(costs)} costs of the task cards, the sums of the budget tables, indirect costs. "
                         "Fill it as soon as the budget is known (docs/TASK_CARDS.md), and until then report that the money was not checked.")]
    totals: Counter = Counter()
    for row in details:
        if not isinstance(row, dict) or not {"org", "year", "category", "kind", "name", "amount"} <= set(row) or isinstance(row["amount"], bool) or not isinstance(row["amount"], (int, float)):
            findings.append(_finding("block", "bad_budget_row", BUDGET_FILE, f"Detail needs org, year, category, kind, name and a numeric amount: {str(row)[:80]}"))
            continue
        totals[(row["org"], _year(row["year"]), row["category"], row["kind"])] += row["amount"]
    declared = set()
    for row in categories:
        if not isinstance(row, dict) or not {"org", "year", "category", "kind", "amount"} <= set(row) or isinstance(row["amount"], bool) or not isinstance(row["amount"], (int, float)):
            findings.append(_finding("block", "bad_budget_row", BUDGET_FILE, f"Category needs org, year, category, kind and a numeric amount: {str(row)[:80]}"))
            continue
        key = (row["org"], _year(row["year"]), row["category"], row["kind"])
        declared.add(key)
        if abs(totals[key] - row["amount"]) > 1e-6:
            findings.append(_finding("block", "category_without_rows", f"{row['org']}/{row['year']}/{row['category']}/{row['kind']}",
                                     f"Category {_amount(row['amount'])} but detail rows sum to {_amount(totals[key])}; write the missing rows instead of adjusting the total."))
    for key in sorted(set(totals) - declared, key=str):
        findings.append(_finding("block", "rows_without_category", "/".join(map(str, key)), f"Detail rows sum to {_amount(totals[key])} but no category states it."))
    amounts = Counter((row.get("name"), row.get("amount")) for row in details if isinstance(row, dict))
    for card, cost in costs:
        if not amounts[(cost.get("name"), _number(cost.get("amount")))]:
            findings.append(_finding("block", "card_cost_not_in_budget", str(card.get("id")), f"{cost.get('name')} {cost.get('amount')} is not a detail row of the budget."))
    return findings


def _ledger(project: Path, cards: list[dict], mode: str) -> tuple[dict, list[dict]]:
    """BUDGET.json with its findings; without the file the money counts as not checked."""
    if (project / BUDGET_FILE).is_file():
        data = load_work_file(project / BUDGET_FILE, "Budget ledger", _BUDGET_SHAPE)
        return data, audit_budget(data, cards, mode)
    if mode == "fictional":
        return {}, [_finding("block", "budget_missing", BUDGET_FILE, "The fictional ledger must include BUDGET.json.")]
    return {}, audit_budget(SEED_BUDGET, cards, mode)


def audit_budget_in_document(data: dict, paragraphs: list[str], template_text: set[str], mode: str) -> list[dict]:
    """Ledger amounts must be printed; amounts the text says are budgeted must exist in the ledger."""
    findings = []
    squeezed = _squash("\n".join(paragraphs))
    numbers = {float(token) for text in paragraphs for token in _number_tokens(text)}
    named = re.sub(r"^\W*단위\W*", "", _squash(str(data.get("unit") or "")))
    unit = _money_scale(named) or _money_scale(f"{named}원") or 1000.0
    known: Counter = Counter()
    years = [year for row in data.get("details") or [] if isinstance(row, dict) and isinstance(year := _year(row.get("year")), int)]
    this_year_only = any(map(_STAFF_THIS_YEAR.search, template_text))
    for group, rule in (("details", "detail_not_in_document"), ("categories", "category_not_in_document")):
        for row in data.get(group) or []:
            if not isinstance(row, dict) or isinstance(row.get("amount"), bool) or not isinstance(row.get("amount"), (int, float)):
                continue
            shown, year = _amount(row["amount"]), _year(row.get("year"))
            not_asked = this_year_only and group == "details" and "인건비" in _squash(str(row.get("category"))) and isinstance(year, int) and year > min(years)
            # The same amount in won, 천원, 만원, 백만원 or 억원; two digits such as 52 may be any other number.
            printed = [value for scale in (1, 1e3, 1e4, 1e6, 1e8) if (value := round(row["amount"] * unit / scale, 6)) in numbers]
            name, stated = str(row.get("name") or row.get("category")), f"{shown} {data.get('unit', '')}"
            if not row["amount"] or not_asked or any(value == row["amount"] or len(re.sub(r"\D", "", _amount(value))) >= 3 for value in printed):
                pass
            elif printed:
                findings.append(_finding("check", rule, name, f"{stated} appears only as {_amount(printed[0])}, which may be another number; confirm that the document prints it in its own unit."))
            elif shown in squeezed or shown.replace(",", "") in squeezed:
                findings.append(_finding("check", rule, name, f"{stated} appears only inside a longer number, as 250 does in 1,250; confirm that the document prints it."))
            else:
                findings.append(_finding("block", rule, name, f"{stated} is in the ledger but not in the document."))
            # The text may budget a row, or a sum such as one year's or one institution's total.
            known[(group, "row", len(known))] += row["amount"]
            keys = [str(row.get(key)) for key in ("org", "year", "category", "kind")]
            for mask in range(16):
                known[(group, *(key if mask >> place & 1 else "" for place, key in enumerate(keys)))] += row["amount"]
    if not data.get("categories"):
        return findings
    budgeted = {round(amount * unit) for amount in known.values()}
    for text in paragraphs:
        if text in template_text:
            continue
        for each, number, named in _BUDGETED.findall(_in_one_part(text)[0]):
            amount = round(float(number.replace(",", "")) * _money_scale(named))
            if amount and not each and amount not in budgeted:
                findings.append(_finding("block", "claimed_cost_missing", f"{number}{named}", f"The text budgets this amount but the ledger has no such row or sum: {text[:80]}"))
    return findings


def _indirect_cap_exempt(org: object, headings: dict[str, str]) -> bool:
    """The form's cap binds for-profit organisations only; a name shows most of the others. A ledger may write the role alone ("공동", "공동1"), whose name stands in the document's headings."""
    role = re.fullmatch(r"(주관|공동|위탁|참여)(?:연구(?:개발)?)?(?:기관)?(\d*)", _squash(str(org)))
    names = [name for heading, name in headings.items() if heading.startswith(role[1]) and role[2] in {"", re.sub(r"\D", "", heading)}] if role else []
    return all(_NON_PROFIT.search(name) and not _COMPANY.search(name) for name in names or [str(org)])


def audit_indirect_rate(data: dict, template_text: set[str], paragraphs: list[str] | tuple = ()) -> list[dict]:
    """Indirect costs against the form's cap. 수정직접비 leaves out in-kind, commissioned (위탁), international joint and 연구개발부담비 costs,
    and the rate is defined over the whole research period, so one year above it is only reported (연구개발비 사용 기준 제2조제9호, 고시 제2026-82호)."""
    headings = {role: name for role, name in filter(None, map(_institution, paragraphs)) if name and not _NOT_APPLICABLE.match(name)}
    match = next((m for m in map(_INDIRECT_CAP.search, sorted(template_text)) if m), None)
    if not match:
        orgs = sorted({str(row.get("org")) for row in data.get("categories") or [] if isinstance(row, dict)
                       and "간접비" in _squash(str(row.get("category"))) and not _indirect_cap_exempt(row.get("org"), headings)})
        return [_finding("check", "indirect_cap_not_checked", ", ".join(orgs), "Indirect costs were not compared with a cap: the form text has no sentence like 영리기관은 수정직접비의 10% 이내. "
                         "Compare them by hand with the rate in the call or the current 간접비고시비율.")] if orgs else []
    cap, unit = float(match[1]), data.get("unit", "")
    indirect: Counter = Counter()
    base: Counter = Counter()
    for row in data.get("categories") or []:
        if not isinstance(row, dict) or isinstance(row.get("amount"), bool) or not isinstance(row.get("amount"), (int, float)):
            continue
        key, name = (row.get("org"), row.get("year")), _squash(str(row.get("category")))
        if "간접비" in name:
            indirect[key] += row["amount"]
        elif "현물" not in str(row.get("kind")) and not _OUTSIDE_BASE.search(name):
            base[key] += row["amount"]
    findings = []
    for org in sorted({key[0] for key in indirect}, key=str):
        if _indirect_cap_exempt(org, headings):
            continue
        years = sorted({key[1] for key in (*indirect, *base) if key[0] == org}, key=str)
        spent, direct = sum(indirect[org, year] for year in years), sum(base[org, year] for year in years)
        if spent > direct * cap / 100 + 0.5:
            findings.append(_finding("block", "indirect_over_cap", str(org),
                                     f"Indirect costs {spent:,} {unit} of all years exceed {cap:g}% of 수정직접비 {direct:,} {unit} (limit {direct * cap / 100:,.0f}), the form's cap for for-profit organisations. "
                                     "Lower it and record the change in DATA_REQUEST.md for the applicant to approve, or waive with the rate that applies to a non-profit organisation."))
            continue
        over = [f"{year}: {indirect[org, year]:,} (limit {base[org, year] * cap / 100:,.0f})" for year in years if indirect[org, year] > base[org, year] * cap / 100 + 0.5]
        if over:
            findings.append(_finding("check", "indirect_over_cap_in_a_year", str(org),
                                     f"The {cap:g}% cap holds over the whole period, but not in {'; '.join(over)} {unit}. The rate is defined over the whole period (연구개발비 사용 기준 제2조제9호), or over each stage of a project with stages; "
                                     "check whether this call asks for it year by year."))
    return findings


_ASKS_IF = re.compile(r"유무|(?:는|은|을|인|할|될|둘|쓸)지(?=[를은는가]|[^가-힣]|$)|(?:없|있)으면")


def open_questions(project: Path) -> list[tuple[str, str, set[str]]]:
    """Request rows still at 요청 that ask whether something applies: (ID, what is asked, the 4+ letter words naming it).
    공동연구개발기관 참여 여부 is the wording the template asks for; a 결정 row may also say 참여하는지 or 없으면 없음으로 회신."""
    path = project / DATA_REQUEST_FILE
    if not path.is_file():
        return []
    rows = []
    for line in _work_text(path).splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.strip().startswith("|") and len(cells) == 7 and re.fullmatch(r"D\d{2,3}", cells[0]) and cells[6].startswith("요청") and (
                question := re.search("여부", cells[2]) or (_ASKS_IF.search(cells[2]) if cells[1].startswith("결정") else None)):
            asked = cells[2][:question.start()]
            words = {word for word in (_PARTICLE.sub("", w) if len(w) > 4 else w for w in re.findall(r"[가-힣]{4,}", asked)) if len(word) >= 4}
            rows.append((cells[0], _squash(asked), words))
    return rows


def deletion_waits_on_request(document: Path, blocks: list, root: Path) -> None:
    """Refuse to delete a part as absent while the project's request list still asks whether it applies."""
    project = next((folder for folder in document.parents if folder.is_relative_to(root) and (folder / DATA_REQUEST_FILE).is_file()), None)
    questions = open_questions(project) if project else []
    for position, block in enumerate(blocks if questions and isinstance(blocks, list) else []):
        if not isinstance(block, dict):
            continue
        reason, own = str(block.get("reason") or ""), str(block.get("old_text") or block.get("first_text") or "")
        if not _ABSENT.search(reason) or own.lstrip().startswith("※"):
            continue  # not deleted as absent, or the block is the form's own note
        for identifier, _, words in questions:
            word = next((w for w in sorted(words) if w in reason), None)
            if word:
                raise ValueError(f"Block {position}: {DATA_REQUEST_FILE} row {identifier} still asks whether {word} applies, so the form's 'delete if absent' does not apply yet. "
                                 f"Keep this part and mark it [확인필요: {identifier}]; delete it once the user decides and the row records the decision.")


def audit_conditional_parts(project: Path, template_text: set[str], paragraphs: list[str]) -> list[dict]:
    """The form drops these parts only when the thing is absent; while the request list asks whether it is, most of them must remain."""
    subjects = {match[1] for text in template_text for match in _CONDITIONAL.finditer(text)}
    questions = open_questions(project) if subjects else []
    present = set(paragraphs)
    findings = []
    for subject in sorted(subjects):
        rows = [identifier for identifier, asked, _ in questions if subject in asked]
        if not rows:
            continue
        form = sum(subject in text and not _GUIDE_WORDS.search(text) for text in template_text)
        kept = sum(subject in text and not _GUIDE_WORDS.search(text) for text in present)
        if form >= 4 and kept * 2 < form:
            findings.append(_finding("block", "conditional_part_removed", f"{subject}: {', '.join(rows)}",
                                     f"The form drops the {subject} parts only when there is none, but {', '.join(rows)} still asks whether it takes part, and {kept} of the form's {form} paragraphs naming it remain. "
                                     "Restore them from the form and mark them [확인필요], or waive with the user's decision."))
    return findings


def layout_finding(item: dict) -> dict:
    """A layout candidate as a finding: broken numbers, tiny or blank pages, and a section heading, numbered sub-heading or table title left at a page foot block."""
    kind = item["kind"]
    detail = str(item.get("value") or item.get("last_line") or item.get("bottom_blank_ratio") or "")
    title = kind == "page_end_heading" and bool(_TABLE_TITLE.match(detail))
    heading = kind == "page_end_heading" and bool(_SECTION_HEADING.match(detail) or _SUB_HEADING.match(detail))
    severity = "block" if kind in {"split_number", "split_token", "tiny_text", "blank_page", "table_cut_at_page_end"} or title or heading else "check"
    note = " - table title at the page foot; set keep_with_next on it (proposal_format_paragraphs) so it moves with its table" if title else ""
    if kind == "page_end_heading" and severity == "check":
        note = " - a heading left behind, or only the first line of a longer paragraph; look at the page"
    # Each broken number or small line is an item of its own, so a waiver for one does not cover the next one on the page.
    target = f"page {item['page']}" + (f": {detail[:40]}" if kind in {"split_number", "split_token", "tiny_text"} else "")
    if kind == "table_cut_at_page_end":
        return _finding(severity, kind, target, f"A table is drawn up to the very end of the paper here (last line on it: “{detail[:40]}”), and what lies below is not printed. Either {GO_ON_OVERLEAF}, or make it lower. Then export the PDF again.")
    return _finding(severity, kind, target, detail[:80] + note)


_SVG_UNITS = {"pt": 96 / 72, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0}


def _svg_root(svg: Path) -> ET.Element | None:
    """The drawing, or None when it cannot be read. A plain DOCTYPE (as matplotlib writes) is dropped; one with an internal subset is not read."""
    data = re.sub(rb"<!DOCTYPE[^\[>]*>", b"", svg.read_bytes(), count=1)
    try:
        return _parse(data)
    except (ValueError, ET.ParseError):
        return None


def _svg_box(root: ET.Element) -> tuple[float, float]:
    """Drawing width and height in user units, 0 for a side the file does not state (auto, 100%)."""
    def side(value: str | None) -> float:
        match = re.fullmatch(r"\s*(\d+(?:\.\d*)?|\.\d+)\s*(px|pt|mm|cm|in)?\s*", value or "")
        return float(match[1]) * _SVG_UNITS.get(match[2], 1) if match else 0.0

    box = (root.get("viewBox") or "").replace(",", " ").split()
    width, height = box[2:4] if len(box) == 4 else (root.get("width"), root.get("height"))
    return side(width), side(height)


def _svg_text_nodes(root: ET.Element) -> list[ET.Element]:
    return [node for node in root.iter() if isinstance(node.tag, str) and _local_tag(node) == "text"]


def _svg_font_rules(root: ET.Element) -> list[tuple[tuple, list[tuple[str, str, set[str]]], tuple[str, str]]]:
    """Font sizes set in <style>, weakest first: (weight, selector steps as (tag, id, classes), (number, unit))."""
    rules = []
    css = " ".join("".join(node.itertext()) for node in root.iter() if isinstance(node.tag, str) and _local_tag(node) == "style")
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", " ", css, flags=re.S)):
        size = _declared_size(body)
        for selector in selectors.split(",") if size else []:
            steps = [(re.match(r"[\w-]*", step)[0], (re.search(r"#([\w-]+)", step) or ["", ""])[1], set(re.findall(r"\.([\w-]+)", step))) for step in selector.replace(">", " ").split()]
            if steps and not re.search(r"[\[:+~]", selector):
                rules.append(((sum(bool(step[1]) for step in steps), sum(len(step[2]) for step in steps), sum(bool(step[0]) for step in steps), len(rules)), steps, size))
    return sorted(rules, key=lambda rule: rule[0])


def _declared_size(declarations: str) -> tuple[str, str] | None:
    """font-size, or the size in the font shorthand ("font: 7px Malgun Gothic")."""
    found = re.findall(r"(?:^|[;\s])(?:font-size\s*:\s*|font\s*:[^;]*?(?<![\w.]))(\d+(?:\.\d+)?|\.\d+)\s*(px|pt|mm|cm|in|em|rem|%)?", declarations)
    return found[-1] if found else None


def _svg_label_sizes(svg: Path) -> tuple[float, list[float]]:
    """The drawing width in user units and the size of every printed label in the same units: attributes, style, <style> rules, inherited sizes and scaled groups. Raised or lowered marks (10⁻³) are small on purpose and left out."""
    root = _svg_root(svg)
    if root is None:
        return 0.0, []
    rules, sizes = _svg_font_rules(root), []

    def fits(step: tuple[str, str, set[str]], node: ET.Element) -> bool:
        return (not step[0] or step[0] == _local_tag(node)) and (not step[1] or step[1] == node.get("id")) and step[2] <= set((node.get("class") or "").split())

    def walk(node: ET.Element, trail: list[ET.Element], size: float, scale: float) -> None:
        if not isinstance(node.tag, str) or _local_tag(node) in {"defs", "style", "title", "desc", "metadata"}:
            return
        style, own = node.get("style") or "", None
        if node.get("font-size"):
            own = _declared_size(f"font-size:{node.get('font-size')}")
        for _, steps, declared in rules:
            above = iter(reversed(trail))
            if fits(steps[-1], node) and all(any(fits(step, parent) for parent in above) for step in reversed(steps[:-1])):
                own = declared
        own = _declared_size(style) or own
        before = size
        if own:
            number, unit = float(own[0]), own[1]
            size = number * {**_SVG_UNITS, "em": size, "rem": 16.0, "%": size / 100}.get(unit, 1)
        for name, values in re.findall(r"(scale|matrix)\(([^)]*)\)", node.get("transform") or ""):
            numbers = [float(value) for value in re.findall(r"-?(?:\d+(?:\.\d+)?|\.\d+)(?:e-?\d+)?", values)]
            if name == "scale" and numbers:
                scale *= abs(numbers[-1])
            elif name == "matrix" and len(numbers) == 6:
                scale *= abs(numbers[0] * numbers[3] - numbers[1] * numbers[2]) ** 0.5
        if _local_tag(node) in {"text", "tspan"}:
            written = (node.text or "").strip()
            mark = _local_tag(node) == "tspan" and (node.get("baseline-shift") or "baseline-shift" in style or size < 0.85 * before and len(written) <= 4)
            if written and not mark:
                sizes.append(size * scale)
            sizes.extend(size * scale for child in node if (child.tail or "").strip())
        for child in node:
            walk(child, [*trail, node], size, scale)

    walk(root, [], 16.0, 1.0)
    return _svg_box(root)[0], sizes


def _svg_text_chars(svg: Path) -> tuple[float, float, int]:
    """Drawing width and height in user units and the number of printed text characters (spaces excluded)."""
    root = _svg_root(svg)
    if root is None:
        return 0.0, 0.0, 0
    return *_svg_box(root), sum(len(re.sub(r"\s", "", "".join(node.itertext()))) for node in _svg_text_nodes(root))


def _svg_unit_splits(svg: Path) -> list[str]:
    """Lines of an SVG where a number ends one line and its unit opens the next one ("18.4" / "µm"): two texts at the same x, or two tspans of one text."""
    root = _svg_root(svg)
    if root is None:
        return []
    texts = []
    for node in _svg_text_nodes(root):
        # A tspan with its own x opens a new line; one that only moves up or down is an exponent or index.
        lines = [node.text or ""]
        for child in node:
            words = "".join(child.itertext()) if isinstance(child.tag, str) else ""
            lines[-1:] = [lines[-1], words] if child.get("x") else [lines[-1] + words]
            lines[-1] += child.tail or ""
        lines = [line.strip() for line in lines if line.strip()] or [""]
        try:
            place = float(node.get("x") or "nan"), float(node.get("y") or "nan")
        except ValueError:
            place = math.nan, math.nan
        texts.append((*place, lines))
    pairs = [pair for *_, lines in texts for pair in zip(lines, lines[1:])]
    pairs += [(lines[-1], following[0]) for (x, y, lines), (next_x, next_y, following) in zip(texts, texts[1:]) if abs(x - next_x) <= 1 and 0 < next_y - y < 200]
    return [f"{text[-12:]} / {following[:12]}" for text, following in pairs if _NUMBER_END.search(text) and _UNIT_START.match(following)]


def audit_figures(project: Path, document: Path) -> list[dict]:
    """Each picture in the document is found among the project's image files, keeps an editable source of the same name, and prints its labels at FIGURE_MIN_PT or larger."""
    with zipfile.ZipFile(document) as archive:
        pictures = [item for item in _picture_assets(archive) if item.get("sha256")]
    if not pictures:
        return []
    images = {}
    for path in project.rglob("*"):
        if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES and "sources" not in path.relative_to(project).parts:
            images.setdefault(sha256(path.read_bytes()).hexdigest(), path)
    findings, unmeasured = [], []
    for item in pictures:
        width_mm = int((item.get("frame") or {}).get("width") or 0) * 25.4 / 7200
        image = images.get(item["sha256"])
        if image is None:
            findings.append(_finding("check", "figure_file_missing", item["member"], "This picture is not among the project's image files; keep the inserted file and its editable source in the project folder."))
            continue
        target = image.relative_to(project).as_posix()
        source = image.with_suffix(".svg")
        if not source.is_file():
            if not any(image.with_suffix(suffix).is_file() for suffix in _EDITABLE_SUFFIXES):
                findings.append(_finding("check", "figure_source_missing", target, "No editable source (SVG, PPTX, drawio) with the same name; keep one so the figure can be corrected."))
            else:
                unmeasured.append(target)
            continue
        splits = _svg_unit_splits(source)
        if splits:
            findings.append(_finding("block", "figure_number_unit_split", target,
                                     f"{len(splits)} labels in {source.name} break a number from its unit across lines ({', '.join(splits[:3])}). "
                                     "Keep each value and unit on one line (wrap before the number, or use a no-break space), export again and replace the picture."))
        box_width, box_height, chars = _svg_text_chars(source)
        if box_width > 0 and width_mm > 0 and chars:
            area = width_mm * width_mm * box_height / box_width
            density = chars / area * 1000
            if density > FIGURE_MAX_CHARS_PER_1000MM2:
                findings.append(_finding("block", "figure_text_dense", target,
                                         f"{source.name} prints {chars} characters on {area:.0f} mm² ({density:.0f} per 1000 mm², limit {FIGURE_MAX_CHARS_PER_1000MM2:g}). "
                                         "Move sentences to the body or caption, keep one focal drawing with short labels, "
                                         "or give the picture more height (proposal_replace_figure_assets with reframe) instead of shrinking type."))
        drawing_width, sizes = _svg_label_sizes(source)
        if not sizes or drawing_width <= 0 or width_mm <= 0:
            unmeasured.append(source.relative_to(project).as_posix())
            continue
        printed = [size / drawing_width * width_mm / 25.4 * 72 for size in sizes]
        small = [pt for pt in printed if pt < FIGURE_MIN_PT - 0.05]
        if small:
            findings.append(_finding("block", "figure_text_small", target,
                                     f"At {width_mm:.0f} mm wide, {len(small)} of {len(printed)} labels in {source.name} print below {FIGURE_MIN_PT:g} pt (smallest {min(printed):.1f} pt). "
                                     "Enlarge them in the source, re-lay boxes and lines, export again and replace the picture; main labels 9-10 pt."))
    if unmeasured:
        findings.append(_finding("check", "figure_labels_not_measured", "figures", f"Label sizes were not measured in {len(unmeasured)} figure(s): {', '.join(unmeasured[:6])}. Only an SVG with text elements and a viewBox can be read; "
                                 f"look at the printed page and confirm labels of {FIGURE_MIN_PT:g} pt or more."))
    return findings


def _document_paragraphs(archive: zipfile.ZipFile) -> list[tuple[int, ET.Element]]:
    """The sections as they print. The words of memos and hidden comments are left out, or a reviewer's note would count as plan text."""
    rows = []
    for section, member in _sections(archive):
        root = _parse(archive.read(member))
        # Numbered first, so a finding names the para_index that proposal_inspect_document shows.
        for index, paragraph in enumerate(root.iter(HP + "p")):
            paragraph.set("para_index", str(index))
        for note in [*root.iter(HP + "hiddenComment"), *(field for field in root.iter(HP + "fieldBegin") if field.get("type") == "MEMO")]:
            for words in note.findall(HP + "subList"):
                note.remove(words)
        rows.append((section, root))
    return rows


def _table_grids(root: ET.Element) -> list[dict[int, list[tuple[int, str]]]]:
    grids = []
    for table in root.iter(HP + "tbl"):
        grid: dict[int, list[tuple[int, str]]] = {}
        for cell in table.findall(HP + "tr/" + HP + "tc"):
            address = cell.find(HP + "cellAddr")
            if address is None:
                continue
            words = []
            for sub in cell.findall(HP + "subList"):
                for paragraph in sub.findall(HP + "p"):
                    words.append(_paragraph_text(paragraph)[0].strip())
            grid.setdefault(int(address.get("rowAddr", "0")), []).append((int(address.get("colAddr", "0")), " ".join(w for w in words if w)))
        grids.append(grid)
    return grids


def _row_numbers(cells: list[tuple[int, str]]) -> list[float | None]:
    values = []
    for _, text in sorted(cells):
        cleaned = text.replace(",", "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", cleaned):
            values.append(float(cleaned))
        elif values:
            values.append(None)
    return values


def _label_unit(label: str) -> tuple[float, str]:
    """Multiplier and currency in the brackets of a row label: 판매단가(천원), 해외매출액(백만$), 판매량(천대)."""
    inside = re.search(r"\((?:단위:?)?([^()]*)\)", label)
    match = re.match(r"(십억|천만|백만|십만|억|만|천)?(원|\$|달러|불|USD)?", inside[1] if inside else "")
    return _MONEY[match[1] or ""], "$" if match[2] and match[2] != "원" else match[2] or ""


def audit_sales_tables(roots: list[tuple[int, ET.Element]]) -> list[dict]:
    """Sales rows: quantity times price gives sales, and no market share without sales."""
    findings = []
    for section, root in roots:
        for table_number, grid in enumerate(_table_grids(root)):
            group: dict[str, tuple[str, list]] = {}
            for row in sorted(grid):
                label = next((_squash(text) for _, text in sorted(grid[row]) if re.search(r"점유율|판매량|판매단가|매출액", _squash(text))), "")
                kind = next((k for k in ("점유율", "판매량", "판매단가", "매출액") if k in label), None)
                if kind is None:
                    continue
                if kind == "점유율":
                    group = {}
                group[kind] = (label, _row_numbers(grid[row]))
                if {"판매량", "판매단가", "매출액"} <= set(group):
                    place = f"section {section} table {table_number} row {row}"
                    quantities, prices, sales = group["판매량"][1], group["판매단가"][1], group["매출액"][1]
                    shares = group.get("점유율", ("", []))[1]
                    for index, quantity in enumerate(quantities):
                        share = shares[index] if index < len(shares) else None
                        price = prices[index] if index < len(prices) else None
                        amount = sales[index] if index < len(sales) else None
                        if quantity == 0 and share:
                            findings.append(_finding("block", "share_without_sales", f"{place} column {index + 1}", f"Column {index + 1}: sales quantity 0 with market share {share}%."))
                        if quantity is None or price is None or amount is None:
                            continue
                        (price_scale, currency), (sales_scale, sales_currency) = _label_unit(group["판매단가"][0]), _label_unit(group["매출액"][0])
                        expected = quantity * _label_unit(group["판매량"][0])[0] * price * price_scale / sales_scale
                        # Amounts are printed rounded to their last digit: 12.4 as 12.
                        rounding = 0.5 * 10.0 ** -len("" if float(amount).is_integer() else repr(amount).partition(".")[2])
                        if abs(expected - amount) <= max(0.01, abs(expected) * 0.01, rounding):
                            continue
                        if currency != sales_currency or not currency:
                            # The labels do not name one currency for both rows, so only a mismatch no unit can explain is certain.
                            if currency and sales_currency or not expected or not amount or _unit_change(expected / amount):
                                continue
                        findings.append(_finding("block", "sales_mismatch", f"{place} column {index + 1}", f"Column {index + 1}: {quantity:g} x {price:g} gives {expected:g}, the table says {amount:g}. Units read from the row labels: {group['판매단가'][0][:20]}, {group['매출액'][0][:20]}."))
                    group = {}
    return findings


def _run_words(run: ET.Element) -> str:
    return "".join("".join(node.itertext()) for node in run.findall(HP + "t"))


def _colors(archive: zipfile.ZipFile) -> dict:
    if "Contents/header.xml" not in archive.namelist():
        return {}
    return {node.get("id"): (node.get("textColor") or "").upper() for node in _parse(archive.read("Contents/header.xml")).iter(HH + "charPr")}


def _example_color(color: str, blue_only: bool = False) -> bool:
    """Red or blue of any shade, the colours forms print example values and guidance in; not black, grey, green, navy or white."""
    if not re.fullmatch(r"#[0-9A-F]{6}", color or ""):
        return False
    red, green, blue = (int(color[place:place + 2], 16) for place in (1, 3, 5))
    return max(red, blue) - min(red, green, blue) >= 100 and max(red, blue) > green and (not blue_only or blue - red >= 60)


def _local_tag(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def _aligns(archive: zipfile.ZipFile) -> dict:
    """Horizontal alignment of every paragraph property."""
    if "Contents/header.xml" not in archive.namelist():
        return {}
    found = {}
    for node in _parse(archive.read("Contents/header.xml")).iter(HH + "paraPr"):
        align = node.find(HH + "align")
        found[node.get("id")] = (align.get("horizontal") if align is not None else "") or ""
    return found


def audit_cell_alignment(roots: list[tuple[int, ET.Element]], aligns: dict, form_text: set[str]) -> list[dict]:
    """Short values typed into table cells that inherited the blank cell's left or justified alignment, or sit at the top of the cell."""
    findings = []
    for section, root in roots:
        for index, table in enumerate(root.iter(HP + "tbl")):
            sideways_cells, top_cells, padded_cells, examples = [], [], [], []
            size = table.find(HP + "sz")
            table_width = int(size.get("width", "0") or 0) if size is not None else 0
            for cell in table.findall(HP + "tr/" + HP + "tc"):
                sublist, address = cell.find(HP + "subList"), cell.find(HP + "cellAddr")
                if sublist is None or address is None:
                    continue
                own = [(p, _paragraph_text(p)[0].strip()) for p in sublist.findall(HP + "p")]
                filled = [(p, text) for p, text in own if text]
                joined = _squash("".join(text for _, text in filled))
                # Checkboxes and long text stay as the form set them; so do form labels (each line as the form prints it), except for empty lines the form never had.
                if not filled or len(filled) > 2 or len(joined) > 40 or re.search(r"\[[^\]]*\]", joined):
                    continue
                label = all(_squash(text) in form_text for _, text in filled)
                cell_size = cell.find(HP + "cellSz")
                cell_width = int(cell_size.get("width", "0") or 0) if cell_size is not None else 0
                # A cell wider than half the table is a free-text box the form may set at the top; a phrase longer than a value reads as text and is only checked for its vertical position.
                wide = table_width > 0 and cell_width > table_width / 2
                position = [int(address.get("rowAddr")), int(address.get("colAddr"))]
                if not label and not wide and len(joined) <= 20 and any(aligns.get(p.get("paraPrIDRef"), "") in {"LEFT", "JUSTIFY"} for p, _ in filled):
                    sideways_cells.append(position)
                    if len(examples) < 4:
                        examples.append(" ".join(text for _, text in filled)[:16])
                if not label and not wide and sublist.get("vertAlign") in {"TOP", "BOTTOM"}:
                    top_cells.append(position)
                # An empty paragraph beside a short value pushes it off the middle of the cell. Hancom writes a lineseg into every line it saves; beside a form label such a line may be the form's own.
                layout = {"run", "t", "linesegarray"} if label else {"run", "t", "linesegarray", "lineseg"}
                if len(joined) <= 20 and any(not text and not any(_local_tag(node) not in layout for node in p.iter() if node is not p) for p, text in own):
                    padded_cells.append(position)
            if sideways_cells or top_cells or padded_cells:
                finding = _finding("block", "cell_alignment", f"section {section} table {index}",
                                   f"{len(sideways_cells)} values typed into this table sit at the left of their cells ({', '.join(examples)}), "
                                   f"{len(top_cells)} sit at the top and {len(padded_cells)} share the cell with an empty line. Use proposal_format_cells on table_index {index}: "
                                   "align CENTER for this finding's cells, vert_align CENTER for its top_cells, drop_blank_lines for its padded_cells; "
                                   "keep RIGHT where the form right-aligns an amount column.")
                finding["cells"], finding["top_cells"], finding["padded_cells"] = sideways_cells, top_cells, padded_cells
                findings.append(finding)
    return findings


def _font_heights(archive: zipfile.ZipFile) -> dict:
    """Character height (1/100 pt, the same scale as HWPUNIT per point) of every character property."""
    if "Contents/header.xml" not in archive.namelist():
        return {}
    return {node.get("id"): int(node.get("height") or 1000) for node in _parse(archive.read("Contents/header.xml")).iter(HH + "charPr")}


def audit_table_room(roots: list[tuple[int, ET.Element]], fonts: dict) -> list[dict]:
    """Pictures wider than the cell or page body that holds them, and table rows left far taller than their text."""
    findings = []
    body = None
    for section, root in roots:
        body = body_width(root) or body
        parents = {child: parent for parent in root.iter() for child in parent}
        for picture in root.iter(HP + "pic"):
            size = picture.find(HP + "sz")
            width = int(size.get("width", "0") or 0) if size is not None else 0
            node, room, where = picture, body, "page body"
            while node in parents:
                node = parents[node]
                if node.tag == HP + "tc":
                    room, where = cell_room(node, parents), "table cell"
                    break
            if room and width > room + 150:
                findings.append(_finding("block", "figure_wider_than_room", f"section {section}",
                                         f"A picture {width * 25.4 / 7200:.0f} mm wide sits in a {where} {room * 25.4 / 7200:.0f} mm wide and is cut off. "
                                         "Insert it again at that width or less (proposal_insert_figures checks this), scaling the height the same way."))
        for index, table in enumerate(root.iter(HP + "tbl")):
            rows: dict[int, list[ET.Element]] = {}
            for cell in table.findall(HP + "tr/" + HP + "tc"):
                address, span = cell.find(HP + "cellAddr"), cell.find(HP + "cellSpan")
                if address is not None and (span is None or span.get("rowSpan", "1") == "1"):
                    rows.setdefault(int(address.get("rowAddr", "0")), []).append(cell)
            for row, cells in rows.items():
                if any(cell.find(".//" + HP + "tbl") is not None or cell.find(".//" + HP + "pic") is not None or cell.find(HP + "subList") is None for cell in cells):
                    continue
                stored, need, text = 0, 0.0, ""
                for cell in cells:
                    size, margins = cell.find(HP + "cellSz"), cell_margins(cell, table)
                    stored = max(stored, int(size.get("height", "0")) if size is not None else 0)
                    inner = max(500, cell_room(cell, parents) or 0)
                    estimate = float(margins["top"] + margins["bottom"])
                    for paragraph in cell.find(HP + "subList").findall(HP + "p"):
                        line = _paragraph_text(paragraph)[0]
                        text += line
                        run = paragraph.find(HP + "run")
                        font = fonts.get(run.get("charPrIDRef") if run is not None else None, 1000)
                        # Every character counted as a full-width Hangul glyph, lines at 170 %: an estimate on the tall side.
                        estimate += max(1, -(-len(line) // max(1, int(inner / (font * 0.95))))) * font * 1.7
                    need = max(need, estimate)
                if text.strip() and stored - need > 12000 and stored > 2.5 * need:
                    findings.append(_finding("block", "table_row_left_tall", f"section {section} table {index} row {row}",
                                             f"Row {row} is stored {stored * 25.4 / 7200:.0f} mm tall for about {need * 25.4 / 7200:.0f} mm of text ({text.strip()[:30]}); "
                                             "the height is left over from a picture, nested table or example taken out of it. "
                                             f"Use proposal_format_table on table_index {index} with fit_rows [{row}]."))
    return findings


_PARTICLE_TAIL = re.compile(r"(?:으로|에서|에게|까지|부터|이며|하고|하여|해서|을|를|이|가|은|는|의|와|과|로|에|도|만)$")


def duplicated_words(text: str) -> list[str]:
    """Words left doubled by an edit: "판정 판정의" (a bare word then the same word), or "열변위 모델 열변위 보정 모델" (A B A C B, a phrase pasted over its old form).
    Words with a particle before the repeat ("오차를 오차 예산"), words touching brackets and numbered labels are normal Korean and are skipped."""
    # Split on spaces only: "교정(교정 주기 1년)" repeats a word on purpose inside brackets.
    tokens = text.split()
    words = [token if _WORD.fullmatch(token) or _WORD.fullmatch(_PARTICLE_TAIL.sub("", token)) else "" for token in tokens]
    stems = [_PARTICLE_TAIL.sub("", word) if len(word) > 2 else word for word in words]
    found = []
    for k in range(len(words) - 1):
        if words[k] and words[k] == stems[k] and stems[k + 1] == words[k]:
            found.append(f"{tokens[k]} {tokens[k + 1]}")
    for k in range(len(words) - 4):
        if words[k] and words[k + 1] and words[k] == words[k + 2] and words[k + 1] == stems[k + 4] and words[k] != words[k + 1]:
            found.append(" ".join(tokens[k:k + 5]))
    return found


def _table_cells(table: ET.Element) -> tuple[str, ...]:
    """Squashed text of every cell in reading order; a nested table counts inside its cell."""
    return tuple(_squash("".join(_paragraph_text(p)[0] for p in cell.iter(HP + "p"))) for cell in table.iter(HP + "tc"))


def _row_texts(table: ET.Element) -> list[tuple[str, ...]]:
    """The same, row by row."""
    return [tuple(_squash("".join(_paragraph_text(p)[0] for p in cell.iter(HP + "p"))) for cell in row.findall(HP + "tc")) for row in table.findall(HP + "tr")]


def _guide_box(table: ET.Element) -> str:
    """The word that heads a box of writing instructions (작성요령), "" for any other table. An empty cell above it may have been filled with 해당 없음."""
    texts = (_squash(_paragraph_text(paragraph)[0]) for paragraph in table.iter(HP + "p"))
    title = _GUIDE_TITLE.fullmatch(next((text for text in texts if text and text != "해당없음"), ""))
    return title[1] if title else ""


def _form_guidance(roots: list[tuple[int, ET.Element]], colors: dict) -> dict[str, dict[str, str]]:
    """Template guidance that must not reach the submission, keyed by squashed text.

    orders: sentences such as "작성 요령 표는 삭제" (the box they sit in goes with them).
    notes: blue "※" notes, only when the form says blue notes are deleted before submission.
    boxes: tables holding nothing but coloured text that open with "※" (notice boxes such as AI guidance).
    """
    orders, notes, boxes, blue_order = {}, {}, {}, False
    for _, root in roots:
        for paragraph in root.iter(HP + "p"):
            text = _paragraph_text(paragraph)[0].strip()
            if _DELETE_ORDER.search(text) and len(text) <= 120:
                orders[_squash(text)] = text
            blue_order = blue_order or bool(_DELETE_BLUE.search(text))
            pieces, current = [], ""
            for run in paragraph.findall(HP + "run"):
                words = _run_words(run)
                if _example_color(colors.get(run.get("charPrIDRef")), blue_only=True):
                    current += words
                elif words.strip():
                    pieces.append(current)
                    current = ""
            pieces.append(current)
            for piece in pieces:
                for note in re.findall(r"※[^※]+", piece):
                    if len(_squash(note)) >= 8:
                        notes.setdefault(_squash(note), note.strip())
        for table in root.iter(HP + "tbl"):
            shades, first = set(), ""
            for paragraph in table.iter(HP + "p"):
                for run in paragraph.findall(HP + "run"):
                    if _run_words(run).strip():
                        shades.add(colors.get(run.get("charPrIDRef"), ""))
                first = first or _paragraph_text(paragraph)[0].strip()
            if shades and not shades & {"", "#000000"} and first.startswith("※") and len(_squash(first)) >= 20:
                boxes[_squash(first)] = first
    return {"orders": orders, "notes": notes if blue_order else {}, "boxes": boxes}


def audit_form_guidance(roots: list[tuple[int, ET.Element]], guidance: dict[str, dict[str, str]]) -> list[dict]:
    """Guidance the form orders deleted that is still printed."""
    findings = []
    for section, root in roots:
        boxed = set()
        for number, table in enumerate(root.iter(HP + "tbl")):
            if not (title := _guide_box(table)):
                continue
            boxed.update(id(paragraph) for paragraph in table.iter(HP + "p"))
            words = " | ".join(text for paragraph in table.iter(HP + "p") if (text := _paragraph_text(paragraph)[0].strip()))
            place, delete = f"section {section} table {number}: {words[:60]}", f"proposal_delete_blocks with table_index {number}"
            if any(title in order or order in _squash(words) for order in guidance["orders"]):
                findings.append(_finding("block", "form_guidance_left", place, f"The form orders its {title} boxes deleted before submission, and this one is still printed. Delete it: {delete}."))
            else:
                findings.append(_finding("check", "form_notice_left", place, f"A box of the form's writing instructions is still printed. Delete it unless the form keeps it in the submission: {delete}."))
        for paragraph in root.iter(HP + "p"):
            text = _paragraph_text(paragraph)[0].strip()
            squeezed = _squash(text)
            if not squeezed or id(paragraph) in boxed:
                continue
            if squeezed in guidance["orders"]:
                findings.append(_finding("block", "form_guidance_left", f"section {section}: {text[:40]}", f"The form orders this guidance (and the box it sits in) deleted before submission: {text[:70]}. {_GUIDANCE_FIX}"))
            elif squeezed in guidance["boxes"]:
                findings.append(_finding("check", "form_notice_left", f"section {section}: {text[:40]}", f"A notice box of the form's coloured guidance is still printed: {text[:70]}. Delete it unless the form keeps it in the submission."))
            else:
                for key, note in guidance["notes"].items():
                    if key in squeezed:
                        findings.append(_finding("block", "form_guidance_left", f"section {section}: {note[:40]}", f"The form says its blue notes are deleted before submission: {note[:70]}. {_GUIDANCE_FIX}"))
    return findings


def audit_fields(source: Path, mode: str, template: Path | None = None, project: Path | None = None) -> tuple[list[dict], list[tuple[int, ET.Element]], set[str]]:
    """Left-over placeholders and form guidance, colon-only labels, lone bullets, form-coloured input and the fictional label."""
    findings = []
    own_files = {path.name for path in project.rglob("*") if path.is_file()} if project else set()
    with zipfile.ZipFile(source) as archive:
        roots = _document_paragraphs(archive)
        colors = _colors(archive)
        aligns = _aligns(archive)
        fonts = _font_heights(archive)
    template_text: set[str] = set()
    template_all = ""
    # Coloured runs of the form: short coloured input ("해당 없음") passes only as a whole run the form already prints in colour.
    coloured_runs: set[str] = set()
    coloured_texts: set[str] = set()
    coloured_all = ""
    blank_tables: set[tuple[str, ...]] = set()
    example_rows: set[tuple[str, ...]] = set()
    if template is not None:
        with zipfile.ZipFile(template) as archive:
            template_roots, template_colors = _document_paragraphs(archive), _colors(archive)
        for _, root in template_roots:
            for paragraph in root.iter(HP + "p"):
                text = _paragraph_text(paragraph)[0].strip()
                template_text.add(text)
                template_all += _squash(text)
                for run in paragraph.findall(HP + "run"):
                    if _example_color(template_colors.get(run.get("charPrIDRef"))) and (words := _squash(_run_words(run))):
                        coloured_runs.add(words)
                        coloured_texts.add(text)
                        coloured_all += words
            for table in root.iter(HP + "tbl"):
                if _guide_box(table):
                    continue
                cells = _table_cells(table)
                # The signature block (date, seal) is completed at submission, not in the draft.
                signature = len(cells) <= 12 and any(cell in {"(인)", "(직인)", "(서명)", "(서명또는인)"} for cell in cells)
                if sum(not cell for cell in cells) >= 4 and any(cells) and not signature:
                    blank_tables.add(cells)
                example_rows.update(row for row in _row_texts(table) if sum(map(bool, row)) >= 3 and any(_AMOUNT_OR_DATE.search(cell) or cell.startswith("예시)") for cell in row))
        findings.extend(audit_form_guidance(roots, _form_guidance(template_roots, template_colors)))
    advice = (". N stands for a number the form leaves open. Write the real number and name, or delete the part when the project has no such organisation or year "
              "(proposal_delete_blocks; proposal_restructure_table for a table row). 해당 없음 under it does not settle it.")
    for section, root in roots:
        for number, table in enumerate(root.iter(HP + "tbl")):
            cells = _table_cells(table)
            examples = [[cell for cell in row if cell] for row in _row_texts(table) if row in example_rows] if example_rows else []
            if examples:
                shown = "; ".join(" | ".join(cell[:14] for cell in row[:5]) for row in examples[:4])
                # Three cells such as 연구지원비 | 연구실 안전관리비 | 1,000 can be true of this project as well.
                findings.append(_finding("block" if max(map(len, examples)) >= 4 else "check", "form_example_left", f"section {section} table {number}: {' | '.join(examples[0])[:40]}",
                                         f"{len(examples)} rows are still the form's own example ({shown}). Replace them with this project's values, clear the rows that are not needed, and write 해당 없음 in the first input cell when the table does not apply."))
            if cells in blank_tables:
                labels = ", ".join(cell for cell in cells if cell)[:60]
                findings.append(_finding("block", "form_table_blank", f"section {section}: {labels[:40]}", f"A form table is still as blank as the form left it (table_index {number}: {labels}). "
                                         "Fill it from the data; if it does not apply, clear any example values the form printed in it and write 해당 없음 in its first input cell (proposal_edit_hwpx), "
                                         "or delete it when the form says to drop it in that case."))
        parents = {child: parent for parent in root.iter() for child in parent}
        tables = {table: index for index, table in enumerate(root.iter(HP + "tbl"))}
        coloured: dict[str, list[tuple[int, str, str, str]]] = {}
        for paragraph in root.iter(HP + "p"):
            text = _paragraph_text(paragraph)[0].strip()
            if not text:
                continue
            # The text is part of the target, so a waiver covers this item and not every later one in the section.
            place = f"section {section}: {text[:40]}"
            for name, pattern in _PLACEHOLDER.items():
                if re.search(pattern, text):
                    fixed = text in template_text
                    if fixed and name not in _EXAMPLE_VALUES:
                        findings.append(_finding("check", "form_text_placeholder", place, f"{name} in fixed form text: {text[:60]}"))
                    elif mode == "fictional" or name in _EXAMPLE_VALUES:
                        findings.append(_finding("block", "placeholder_left", place, f"{name}: {text[:60]} (para_index {paragraph.get('para_index')}){advice if name == '기관N' else ''}"))
                        advice = "" if name == "기관N" else advice
                    elif not (name == "확인필요" and _tagged_only(text)):
                        # A mark that names its request row is tracked by audit_data_request instead.
                        findings.append(_finding("check", "unknown_value_open", place, f"{name}: {text[:60]}"))
            parent = parents.get(paragraph)
            in_cell = parent is not None and parent.tag == HP + "subList"
            if text in _LONE_SYMBOL and not in_cell:
                findings.append(_finding("block", "lone_symbol", place, f"A bullet with no text: {text}"))
            if text not in template_text:
                for doubled in duplicated_words(text):
                    findings.append(_finding("block", "duplicated_words", place, f"Words left doubled by an edit: “{doubled}” in {text[:60]}"))
            printed_files = _WORK_FILE.findall(text) if text not in template_text else []
            if printed_files:
                # A name of this project, or a figure number such as F03_, is ours; "log.csv" may be what the research handles.
                ours = any(name in own_files or re.match(r"F\d{1,2}[_.]", name) for name in printed_files)
                findings.append(_finding("block" if ours else "check", "work_file_in_document", place, f"A working file name is printed; keep it in the project files, not in the plan: {text[:70]}"))
            if re.fullmatch(r".{1,30}[:：]", text):
                siblings = [node for node in list(parent) if node.tag == HP + "p"] if parent is not None else []
                following = siblings[siblings.index(paragraph) + 1:] if paragraph in siblings else []
                next_text = next((t for t in (_paragraph_text(node)[0].strip() for node in following) if t), "")
                has_children = bool(re.match(r"[o○◦ㅇ□■\-–·⋅]", next_text))
                beside = False
                if in_cell:
                    cell = parents.get(parent)
                    row = parents.get(cell) if cell is not None else None
                    if row is not None:
                        cells = list(row)
                        position = cells.index(cell)
                        if position + 1 < len(cells):
                            beside = any(_paragraph_text(p)[0].strip() for p in cells[position + 1].iter(HP + "p"))
                # "시험 조건은 다음과 같음:" introduces what follows, a table included; a form label such as "성명 :" does not.
                introduces = text not in template_text and following and re.search(r"(?:다음|아래|같음|같다|같이)\s*[:：]$", text)
                if not has_children and not beside and not introduces:
                    findings.append(_finding("block", "colon_blank", place, f"Label with nothing after it: {text}"))
            elif not in_cell and re.search(r"[:：]\s*\)", text):
                # "가. 기관명:    (역할:    )" - a label line whose blanks sit inside brackets.
                findings.append(_finding("block", "colon_blank", place, f"Label with nothing after it: {text[:60]}"))
            for run in paragraph.findall(HP + "run"):
                color = colors.get(run.get("charPrIDRef"), "")
                words = _run_words(run).strip()
                if not words or not _example_color(color):
                    continue
                squashed = _squash(words)
                fixed = text in coloured_texts or squashed in coloured_runs or len(squashed) >= 8 and squashed in coloured_all
                # The form's own coloured words may stay; a coloured amount or percentage is an example value, or one entered in its colour.
                if not fixed or _SHORT_VALUE.match(words):
                    holder = paragraph
                    while holder is not None and holder not in tables:
                        holder = parents.get(holder)
                    coloured.setdefault("body" if holder is None else f"table {tables[holder]}", []).append((int(paragraph.get("para_index")), text[:24], words, color))
        for where, runs in coloured.items():
            named = "; ".join(dict.fromkeys(words[:40] for _, _, words, _ in runs[:4])) + ("; …" if len(runs) > 4 else "")
            more = f", and {len(runs) - 1} more" if len(runs) > 1 else ""
            finding = _finding("block" if template is not None else "check", "colored_input", f"section {section} {where}: {runs[0][2][:40]}{more}",
                               f"Text still has the form's example colour ({named}). Replace what is the form's own example, and set it to black with proposal_format_paragraphs, one target per row of paragraphs: "
                               '{para_index, text_prefix, char: {text_color: "#000000"}, only_colors: ' + json.dumps(sorted({color for *_, color in runs})) + "}.")
            rows = list(dict.fromkeys((index, prefix) for index, prefix, *_ in runs))
            finding["paragraphs"] = [list(row) for row in rows[:200]]
            if len(rows) > 200:
                finding["paragraphs_not_shown"] = len(rows) - 200
            findings.append(finding)
    if mode == "fictional":
        labelled = sum(1 for _, root in roots if any(LABEL in "".join(node.itertext()) for node in root.iter(HP + "header")))
        if labelled < len(roots):
            findings.append(_finding("block", "fictional_label_missing", "header", f"{labelled} of {len(roots)} sections carry a running header with “{LABEL}”. Use proposal_set_header."))
    memos = sum(node.get("type") == "MEMO" for _, root in roots for node in root.iter(HP + "fieldBegin"))
    tracked = sum(_has_tracked_changes(paragraph) for _, root in roots for paragraph in root.iter(HP + "p"))
    if memos or tracked:
        findings.append(_finding("check", "review_marks_left", "document", f"{memos} memos and {tracked} paragraphs with tracked changes are still in the file, and whoever opens it in Hancom sees them. "
                                 "Before submission remove the memos and accept or reject the changes there."))
    findings.extend(audit_sales_tables(roots))
    findings.extend(audit_table_room(roots, fonts))
    if template is not None:
        findings.extend(audit_cell_alignment(roots, aligns, {_squash(text) for text in template_text}))
    return findings, roots, template_text


def paragraphs_of(roots: list[tuple[int, ET.Element]]) -> list[str]:
    return [text for _, root in roots for text in (_paragraph_text(p)[0].strip() for p in root.iter(HP + "p")) if text]


def _heading_test(heading: str, roots: list[tuple[int, ET.Element]]):
    """Whether a line starts with a heading typed the way the form prints it ("1) 연구개발 내용 (10쪽 이내)"), or matches it as a regular expression when the form prints no such heading: "2.2" as an expression would also match "2026년"."""
    printed = re.compile(r"\s*".join(map(re.escape, _squash(heading))))
    if any(printed.match(line) for line in paragraphs_of(roots)):
        return printed.match
    try:
        return re.compile(heading).match
    except re.error:
        return printed.match


def _shown(heading: str) -> str:
    """A heading as a reader writes it: 2-3. for the default expression."""
    return re.sub(r"\\s\*|\\", "", heading)


def _starts_part(line: str) -> bool:
    """A heading line, not its entry in the table of contents."""
    return len(line) <= 150 and not re.search(r"(?:…|\.{3,}|·{3,})|\s\d+$", line)


def outline(roots: list[tuple[int, ET.Element]]) -> str:
    """Numbered headings of the document, for a message that asks which one opens the research content."""
    found = dict.fromkeys(text[:40] for text in paragraphs_of(roots) if len(text) <= 80 and _starts_part(text)
                          and re.match(r"(?:제\s*\d+\s*[장절]|\d+\s*[-.]\s*\d+|\d+\s*\.|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|[IVX]+\s*\.)[\s.)]*[가-힣A-Za-z]", text))
    return "; ".join(list(found)[:20])


def _holds_tasks(document: Path, cards: list[dict]) -> bool:
    """Whether a file given as the blank form already carries most of this project's task titles."""
    titles = {title for card in cards if isinstance(card, dict) and len(title := _squash(str(card.get("title") or ""))) >= 8}
    with zipfile.ZipFile(document) as archive:
        text = _squash("\n".join(paragraphs_of(_document_paragraphs(archive))))
    return 2 * sum(title in text for title in titles) > len(titles)


def _flat(paragraphs: list[ET.Element]) -> list[tuple[str, bool]]:
    """Text of every paragraph in reading order and whether it holds a picture. A table row is one line, "| 시험 | 조건 | 표본"; a row of one cell is a frame around text, so its paragraphs stay apart."""
    lines = []
    for paragraph in paragraphs:
        tables = [table for run in paragraph.findall(HP + "run") for table in run.findall(HP + "tbl")]
        pictures = sum(1 for _ in paragraph.iter(HP + "pic")) - sum(1 for table in tables for _ in table.iter(HP + "pic"))
        lines.append((_paragraph_text(paragraph)[0].strip(), pictures > 0))
        for row in (row for table in tables for row in table.findall(HP + "tr")):
            cells = row.findall(HP + "tc")
            if len(cells) == 1:
                lines += _flat([inside for held in cells[0].findall(HP + "subList") for inside in held.findall(HP + "p")])
                continue
            texts = [" ".join(filter(None, (_paragraph_text(inside)[0].strip() for inside in cell.iter(HP + "p")))) for cell in cells]
            lines.append(("| " + " | ".join(texts) if any(texts) else "", row.find(".//" + HP + "pic") is not None))
    return lines


def plan_part(roots: list[tuple[int, ET.Element]], start_heading: str, end_heading: str, in_tables: bool = False, form: set[str] | tuple = ()) -> tuple[list[tuple[str, bool]], bool]:
    """The named part of the plan as lines with a mark for a picture, and whether its end was found; the longest match skips the table of contents.

    `form` holds the blank form's texts, which tell its headings from items of a task that carry the same number. `in_tables` takes every paragraph inside tables as a line of its own."""
    starts_here, ends_here = _heading_test(start_heading, roots), _heading_test(end_heading, roots)
    nodes = [node for _, root in roots for node in ([(_paragraph_text(p)[0].strip(), p.find(".//" + HP + "pic") is not None) for p in root.iter(HP + "p")] if in_tables else _flat(root.findall(HP + "p")))]
    nodes = [(text, picture) for text, picture in nodes if text or picture]
    printed = [_squash(text) for text in form if starts_here(text) or ends_here(text)]

    def likely(found: list[int]) -> list[int]:
        """The form's own headings, else those that read as a heading, else all."""
        texts = {index: _squash(nodes[index][0]) for index in found}
        return ([index for index in found if any(head.startswith(texts[index]) or texts[index].startswith(head) for head in printed)]
                or [index for index in found if len(texts[index]) <= 60 and not _SENTENCE_END.search(texts[index])] or found)

    best, ended = [], False
    ends = [index for index, (text, _) in enumerate(nodes) if end_heading and ends_here(text)]
    for start in likely([index for index, (text, _) in enumerate(nodes) if starts_here(text) and _starts_part(text)]):
        end = next(iter(likely([index for index in ends if index > start])), None)
        part = nodes[start:end]
        if len(part) > len(best):
            best, ended = part, end is not None or not end_heading
    return best, ended


# "(1) 2차년도", "2차년도 (2027.01~2027.12)", "□ 2차년도 연구개발 내용", "1단계 2년차"; not a sentence such as "2차년도에 정한 구조를 …" or a part such as "2차년도 진입 관문".
_PLAN_YEAR = r"(?:(\d+)\s*단계\s*[-–·,(]?\s*)?(?:제\s*)?(\d+)\s*(?:차\s*[년연]\s*도|년\s*차)"
_YEAR_HEADING = re.compile(rf"^(?:\(?\s*\d+\s*\)?\s*{_PLAN_YEAR}|[\s□■◆◇○●◦ㅇ▶►▷\[<(]*(?:\(?(?:\d{{1,2}}|[가-하])[.)]\s*|[①-⑳]\s*)?{_PLAN_YEAR}\s*(?:$|[\])>(:：~–-]|(?:연구|개발|목표|내용|계획|주요|세부|추진|수행|과업)[^.]{{0,25}}$))")
_ORG_HEADING = re.compile(r"^\W{0,2}\[\s*((?:주관|공동|위탁|참여)\s*(?:연구\s*(?:개발)?\s*)?기관\s*(?:\d+|N)?|국외기관|수요기업)(?=[\s(:：\]])\s*[(:：]?\s*(.*)\]")
_NOT_APPLICABLE = re.compile(r"^[\s\-·•*oOㅇ○◦※]*해당\s*(?:사항)?\s*없음")


def _institution(text: str) -> tuple[str, str] | None:
    """Role and name in a bracketed institution heading: [주관연구개발기관(이름)], [공동연구개발기관1 : 이름], [주관연구개발기관([확인필요: 기관명])]."""
    match = _ORG_HEADING.match(text) if len(text) <= 90 else None
    if not match:
        return None
    name = match[2].strip()
    return _squash(match[1]), name[:-1].strip() if name.endswith(")") and name.count(")") > name.count("(") else name


def audit_section_figures(part: list[tuple[str, bool]]) -> list[dict]:
    """Every year-and-institution block of the plan part (2-2) carries at least one picture that explains its work.

    A block that only says 해당 없음, such as the third year of a two-year plan, has no work to explain."""
    pictures: dict[tuple[str, str], bool] = {}
    lines: dict[tuple[str, str], list[str]] = {}
    year, org, unnamed = "", None, set()
    for text, picture in part:
        row = text.startswith("|")
        found_year, institution = (None, None) if row else (_YEAR_HEADING.match(text), _institution(text))
        if found_year:
            stage, number = found_year[1] or found_year[3], found_year[2] or found_year[4]
            year, org = (f"{stage}단계 " if stage else "") + f"{number}차년도", None
        elif institution:
            org = institution[0] + (f"({institution[1]})" if institution[1] else "")
            pictures.setdefault((year, org), False)
            if re.fullmatch(r"기관명\s*\d*\s*(?:기입)?", institution[1]):
                unnamed.add((year, org))
        elif org is not None:
            pictures[(year, org)] |= picture
            if not row:
                lines.setdefault((year, org), []).append(text)
    # A block that keeps the form's example name counts only once someone has written into it.
    blocks = {block: picture for block, picture in pictures.items() if block not in unnamed or sum(len(_squash(text)) >= 12 for text in lines.get(block, [])) >= 3}
    if part and not blocks:
        return [_finding("check", "section22_blocks_not_found", "document", "No institution heading such as [주관연구개발기관(이름)] stands in this part, so nobody checked that each year and institution has its own figure. "
                         "Compare the blocks with docs/FIGURE_GUIDE.md by eye.")]
    empty = {block for block, texts in lines.items() if all(map(_NOT_APPLICABLE.match, texts)) or re.search(r"\(\s*해당\s*없음\s*\)$", block[1])}
    return [_finding("block", "section22_block_without_figure", f"{year} {name}" if year else name,
                     "This institution's block in the plan part has no figure. Add at least one picture that explains this block's own work "
                     "(what it receives, what it does and decides, what it hands on) inside the block, with its caption; see docs/FIGURE_GUIDE.md.")
            for (year, name), has_picture in blocks.items() if not has_picture and (year, name) not in empty]


def audit_pdf_match(paragraphs: list[str], pdf: Path) -> list[dict]:
    """The review PDF must be an export of this very document: its pages print the document's long paragraphs."""
    from .pdf_output import printed_text

    letters = lambda text: re.sub(r"[^0-9A-Za-z가-힣]+", "", unicodedata.normalize("NFKC", text))
    openings = {}
    for text in paragraphs:
        plain = letters(text)
        # Contents lines are left out: Hancom rebuilds their leaders and page numbers on export.
        if len(plain) >= 20 and not re.search(r"…|\.{3,}|·{3,}", text):
            openings.setdefault(plain[:20], text)
    printed = letters(printed_text(pdf)) if openings else ""
    missing = [text for opening, text in openings.items() if opening not in printed]
    if not missing:
        return []
    detail = f"{len(missing)} of {len(openings)} long paragraphs of the document are not in {pdf.name}, such as: {missing[0][:60]}. Export the PDF again from this document."
    return [_finding("block" if len(missing) > len(openings) * 0.1 else "check", "pdf_of_another_version", "pdf", detail)]


# A line of the contents list: a title, a leader, and the page or the mark a form prints until someone writes it, "(페이지 표기)".
_PAGE_OR_MARK = r"(?:(\d{1,3})|\(?\s*(?:페이지|쪽)\s*(?:표기|표시|기재|번호|미확정)\s*\)?)\s*$"
_CONTENTS_LINE = re.compile(r"^(.*?)\s*(?:\t|[.·⋯…․]{3,}+)[\s.·⋯…․]*+" + _PAGE_OR_MARK, re.S)
_CONTENTS_REST = re.compile(r"^()" + _PAGE_OR_MARK)
_NUMBERED_TITLE = re.compile(r"\s*(\d{1,2}(?:\s*-\s*\d{1,2})*)\s*\.\s*(\D.*)", re.S)
_SMALL_TITLE = re.compile(r"\s*(?:\(?\d{1,2}\)|\(?[가-하][.)]|[①-⑳])\s*\D")
_ANNEX_TITLE = re.compile(r"\s*+\[?+\s*+별첨\s*+\d++\s*+\]?+\s*+(?:\[[^\[\]]*+\]\s*+)?(\S.*)", re.S)


def _title_letters(text: str) -> str:
    """The letters of a heading without a note in brackets behind it, such as (협약 시 작성 및 제출)."""
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", unicodedata.normalize("NFKC", re.sub(r"\([^()]*\)\s*$", "", text.strip())))


def audit_two_up(roots: list[tuple[int, ET.Element]], sideways: int, pages: int) -> list[dict]:
    """A PDF with two pages of the document on every sheet, as forms stored with that print setting come out."""
    letters = {True: 0, False: 0}
    for _, root in roots:
        paper = next(root.iter(HP + "pagePr"), None)
        if paper is None:
            return []
        turned = paper.get("landscape") == "NARROWLY" or int(paper.get("width", 0)) > int(paper.get("height", 0))
        letters[turned] += sum(len(_paragraph_text(paragraph)[0]) for paragraph in root.iter(HP + "p"))
    if sideways * 2 <= pages or letters[True] >= letters[False]:
        return []
    return [_finding("block", "pdf_two_up", "pdf", f"{sideways} of {pages} PDF pages are sideways while the document is upright, so this PDF prints two pages on a sheet. Hancom leaves out right-hand columns of wide tables in such a print, and "
                     "page numbers, page ends and the contents list cannot be checked in it. Make the PDF from a copy by proposal_prepare_print_copy with method 0 and audit again.")]


def _letters(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", unicodedata.normalize("NFKC", text))


def _pieces(line: str) -> list[str]:
    return [line[start:start + 6] for start in range(len(line) - 5)]


class _Paper:
    """Finds the pages of the PDF that a part of the document is on, and the lines of that part which they lack.

    Forms repeat their lines from page to page, so a line is looked for on those pages alone, where it must be as often as the part has it up to there. The PDF tears lines in narrow cells and may drop a letter there: any six letters in a row are enough."""

    def __init__(self, roots: list[tuple[int, ET.Element]], pdf: Path):
        from .pdf_output import printed_pages

        self.pdf, self.reach = pdf, {}
        self.pages = [tuple(text if text is None else _letters(text) for text in page) for page in printed_pages(pdf)]
        self.counts = [tuple(Counter(_pieces(text)) for text in page[:2]) for page in self.pages]
        self.lines = {paragraph: _letters(_paragraph_text(paragraph)[0]) for _, root in roots for paragraph in root.iter(HP + "p")}
        # Notes, memos and headers are on the paper elsewhere than their place in the document says, or not at all.
        self.apart = {paragraph for _, root in roots for control in root.iter(HP + "ctrl") for paragraph in control.iter(HP + "p")}
        # A floating table without room on its page moves on, and the text that follows it is printed before it.
        self.loose = {paragraph for _, root in roots for table in root.iter(HP + "tbl") for place in table.findall(HP + "pos") if place.get("treatAsChar") == "0" for paragraph in table.iter(HP + "p")}
        # The page has its lines one after another, so pieces that run from one line into the next count as well.
        written, drawn = Counter(_pieces("".join(self.lines.values()))), sum((whole for whole, _ in self.counts), Counter())
        self.once = {piece for piece, times in written.items() if times == 1}
        # Every piece the PDF holds, and those of them that are on the paper.
        self.drawn, self.seen = drawn.keys(), set().union(*(seen for _, seen in self.counts))
        # The page of every piece that the document and the PDF both hold once.
        self.home = {piece: page for page, (whole, _) in enumerate(self.counts) for piece in whole if piece in self.once and drawn[piece] == 1}
        known = {paragraph: Counter() if paragraph in self.apart else self._known([paragraph]) for paragraph in self.lines}
        # What the lines that are certainly on a page take of it.
        self.taken = {page: Counter() for page in range(len(self.pages))}
        for paragraph, pages in known.items():
            if len(pages) == 1:
                self.taken[next(iter(pages))].update(set(_pieces(self.lines[paragraph])))
        self.before, self.after, latest, earliest = {}, {}, 0, len(self.pages) - 1
        for paragraph, pages in known.items():
            self.before[paragraph], latest = latest, max(pages, default=latest)
        for paragraph, pages in reversed(known.items()):
            self.after[paragraph], earliest = earliest, min(pages, default=earliest)

    def _known(self, part: list[ET.Element]) -> Counter:
        return Counter(self.home[piece] for paragraph in part for piece in _pieces(self.lines[paragraph]) if piece in self.home)

    def pages_of(self, part: list[ET.Element]) -> list[int]:
        """The page this part of the document is on, or the pages in a row. Without words of its own it is the one between its neighbours that holds most of its lines one after another."""
        if not part:
            return []
        known = self._known(part)
        if known:
            pages = known.most_common(1)[0][:1]
            while more := [page for page in known if min(pages) - 2 <= page <= max(pages) + 2 and page not in pages]:
                pages += tuple(more)
            return list(range(min(pages), max(pages) + 1))
        # Tables of one form have the same labels, but not the same line after each.
        lines = [line for paragraph in part if (line := self.lines[paragraph])]
        last = min(self.after[part[-1]] + 2 * (part[-1] in self.loose), len(self.pages) - 1)
        pairs = {page: [line + after in self.pages[page][0] for line, after in pairwise(lines)] for page in range(self.before[part[0]], last + 1)}
        held = {page: sum(not state for state in self.states(part, [page]).values()) for page in pairs}
        best = max(pairs, key=lambda page: (sum(pairs[page]), held[page]), default=None)
        if best is None:
            return []
        # It holds most of them, or the first quarter where the rest is lost. The first row alone does not tell it, for other tables have the same.
        start = pairs[best][:max(10, len(lines) // 4)]
        return [best] if held[best] * 2 > sum(len(line) > 1 for line in lines) or sum(start) > 0.7 * len(start) else []

    def _ending_at(self, page: int, edges: set[float]) -> float:
        """The height of a page, in points, whose lines end at one of these edges. Hancom's PDF pages lie up to 5 mm further to the left than the document says."""
        from .pdf_output import printed_reach

        if page not in self.reach:
            self.reach[page] = printed_reach(self.pdf, page)
        return sum(any(-20 < reach - edge < 5 for edge in edges) for reach in self.reach[page]) / 2

    def lacks_columns(self, section: ET.Element, table: ET.Element, aside: dict[ET.Element, tuple[float, float]], lined: set[str]) -> list[int]:
        """The sideways pages of a table when its cells far to the right are not on them: their rows end where the first of the cells begins, or what the cells say is missing.

        The rows tell it for photos, marks and empty cells too, as long as the cells have a line at the right."""
        part, whole = ([paragraph for paragraph in place.iter(HP + "p") if paragraph not in self.apart] for place in (table, section))
        part = part or list(table.iter(HP + "p"))  # A table of a header or a note.
        sideways = lambda first, last: [page for page in range(first, last + 1) if self.pages[page][2] is not None]
        wide = sideways(min(self.pages_of(part), default=self.before[part[0]]), self.after[part[-1]])
        row_of = lambda cell: int(cell.find(HP + "cellAddr").get("rowAddr", "0"))
        begin, end = {}, {}
        for cell, (left, edge) in aside.items():
            for row in range(row_of(cell), row_of(cell) + int(cell.find(HP + "cellSpan").get("rowSpan", "1"))):
                begin[row] = min(left, begin.get(row, left))
                if cell.get("borderFillIDRef") in lined:
                    end[row] = max(edge, end.get(row, edge))
        height = sum(height for row, height in row_heights(table).items() if row in end) / 100 * 0.9
        cut = {page: self._ending_at(page, {begin[row] for row in end}) for page in wide} if end else {}
        if end and sum(self._ending_at(page, set(end.values())) for page in wide) < height <= sum(cut.values()):
            return [page for page in wide if cut[page] > 5]
        # A line that a cell at the left has as well is its line first. Rows of which nothing is printed do not count.
        right = {paragraph for cell in aside for paragraph in cell.iter(HP + "p")}
        states = self.states(sorted(part, key=right.__contains__), wide)
        printed = {row_of(cell) for cell in table.iterfind(f"{HP}tr/{HP}tc") if "" in map(states.get, cell.iter(HP + "p"))}
        right = [paragraph for cell in aside if row_of(cell) in printed for paragraph in cell.iter(HP + "p")]
        letters = lambda paragraphs: Counter(letter for paragraph in paragraphs for letter in self.lines[paragraph])
        there = lambda pages, kind: Counter(letter for page in pages for letter in self.pages[page][kind])
        wanted, found = letters(right), [not states[paragraph] for paragraph in right if paragraph in states]
        # A smaller print has them further to the left and torn lines are not found, so the page as a whole has to lack their letters too. The digits of another table on it can stand in for theirs, but not for those of all tables of the section.
        lacking = max((letters(lot) - there(pages, 0)).total() for lot, pages in ((part, wide), (whole, sideways(self.before[whole[0]], self.after[whole[-1]]))))
        return wide if (sum(found) * 2 < len(found) or (wanted & there(wide, 2)).total() * 2 < wanted.total()) and wanted.total() < lacking * 3 else []

    def once_written(self, part: list[ET.Element]) -> dict[ET.Element, str]:
        """The states of the lines with words that the document has only once, looked for in the whole PDF. Nothing when a page this part may be on has no text to read, or the PDF nothing of this document."""
        span = self.pages[self.before[part[0]]:self.after[part[-1]] + 1] if part and self.home else []
        if not span or any(len(whole) < 2 for whole, _, _ in span):
            return {}
        states = {}
        for paragraph in part:
            if own := self.once.intersection(_pieces(self.lines[paragraph])):
                states[paragraph] = "" if own & self.seen else "below" if own & self.drawn else "missing"
        return states

    def states(self, part: list[ET.Element], pages: list[int]) -> dict[ET.Element, str]:
        """"" for a line on the paper of these pages, "below" for one drawn under it, "missing" for one they lack. Lines of one letter are left out."""
        texts = ["\n".join(self.pages[page][kind] for page in pages) for kind in (0, 1)]
        counts = [sum((self.counts[page][kind] for page in pages), Counter()) for kind in (0, 1)]
        states, needed, written = {}, sum((self.taken[page] for page in pages), Counter()), ""
        for paragraph in part:
            if len(known := self._known([paragraph])) == 1 and next(iter(known)) in pages:
                needed.subtract(set(_pieces(self.lines[paragraph])))
        for paragraph in part:
            line = self.lines[paragraph]
            if len(line) < 2:
                continue
            own, written = set(_pieces(line)), written + line + "\n"
            needed.update(own)
            held = [any(count[piece] >= needed[piece] for piece in own) if own else text.count(line) >= written.count(line) for count, text in zip(counts, texts)]
            states[paragraph] = "" if held[1] else "below" if held[0] else "missing"
        return states


def _lined_fills(archive: zipfile.ZipFile) -> set[str]:
    """The border fills that draw a line at the right of a cell. A white or nearly white one does not show."""
    header = _parse(archive.read("Contents/header.xml")) if "Contents/header.xml" in archive.namelist() else ET.Element("none")
    return {fill.get("id") for fill in header.iter(HH + "borderFill") for line in fill.iter(HH + "rightBorder")
            if line.get("type", "NONE") != "NONE" and not re.fullmatch(r"#(?:[EF].){3}", line.get("color", ""), re.IGNORECASE)}


def audit_unprinted(roots: list[tuple[int, ET.Element]], pdf: Path | None, lined: set[str], aligns: dict[str, str]) -> list[dict]:
    """Tables whose end or right-hand columns are not on the paper.

    Hancom keeps some rows on one page (unsplit_rows), and what goes past the end of the paper is left out of the print or drawn below it. Stored row heights are the least a row takes, so they show it only when they alone pass the paper; otherwise the last lines are looked for on the page. On a sideways page it draws no cell that starts too far to the right (far_right_cells); lined holds the border fills with a line at the right, aligns the alignment of every paragraph property."""
    from .pdf_output import _PAGE_NUMBER, text_near_the_end

    paper = _Paper(roots, pdf) if pdf else None

    def cut_off(parts: list[list[ET.Element]], states: dict[ET.Element, str]) -> list[list[ET.Element]]:
        """The parts at the end that are behind the end of the paper: those that hold the most missing lines against the printed ones, for a short line or an amount may be on the page for another reason."""
        most = total = count = 0
        for number, lines in enumerate(reversed(parts), 1):
            total += sum(1 if states[paragraph] else -1 for paragraph in lines)
            if total > most:
                most, count = total, number
        return parts[len(parts) - count:]

    def lines_lost(cells_of: dict[int, list[list[ET.Element]]], states: dict[ET.Element, str], alone: bool = False) -> list[ET.Element]:
        """The lines at the end of these rows that are not on the paper; alone when the states are not of all lines but of those that tell it by themselves."""
        rows = [[[paragraph for paragraph in cell if paragraph in states] for cell in cells] for cells in cells_of.values()]
        gone = cut_off([list(chain.from_iterable(cells)) for cells in rows], states)
        # The paper may end inside the row before: the last lines of one of its cells are gone.
        row = next((cells for cells in reversed(rows[:len(rows) - len(gone)]) if any(cells)), [])
        behind = list(chain(*max((cut_off([[paragraph] for paragraph in cell], states) for cell in row), key=len, default=[]), *gone))
        lost = {paragraph: None for paragraph in behind if states[paragraph]}
        # When the lines before them are not there either, this is another page, or its text cannot be read.
        before = [state for paragraph, state in states.items() if paragraph not in lost]
        return list(lost) if (len(lost) >= 0.8 * len(behind) if alone else sum(not state for state in before) >= max(1, 0.8 * len(before))) else []

    quote = lambda paragraph: f"“{_paragraph_text(paragraph)[0].strip()[:40]}”"
    millimetres = lambda units: f"{units * 25.4 / 7200:.0f} mm"
    findings, named = [], set()
    for section, root in roots:
        room, far = page_heights(root), far_right_cells(root, aligns)
        for index, table in enumerate(root.iter(HP + "tbl")) if room else []:
            if table in named:
                continue
            target, aside, stored = f"section {section} table {index}", far.get(table), table.findall(HP + "tr")
            if paper and aside and (lacking := paper.lacks_columns(root, table, aside, lined)):
                words = next((f", with {quote(paragraph)}," for cell in aside for paragraph in cell.iter(HP + "p") if paper.lines[paragraph]), "")
                findings.append({**_finding("block", "columns_not_printed", target, f"The columns at the right of this sideways page{words} are not in this PDF: Hancom's PDF output draws no table cell that starts more than about 20 cm from the left edge of the paper. "
                                            "proposal_convert_document puts such columns back; make the PDF with it, on another PC when this one has no Hancom. When its result already has a wide_pages_note for this page, do what the note says (docs/PDF_OUTPUT_REPAIR.md)."),
                                 "pages": [page + 1 for page in lacking]})
            frame, found = table.find(HP + "sz"), None
            elsewhere = {paragraph for inner in table.iter(HP + "tbl") for cell in far.get(inner, ()) for paragraph in cell.iter(HP + "p")} | (paper.apart if paper else set())
            tall = row_heights(table)
            for rows in unsplit_rows(table):
                cells_of = {row: [[paragraph for paragraph in cell.iter(HP + "p") if paragraph not in elsewhere] for cell in stored[row].findall(HP + "tc")] for row in rows}
                part = [paragraph for cells in cells_of.values() for cell in cells for paragraph in cell] if paper else []
                pages = paper.pages_of(part) if paper else []
                states = paper.states(part, pages) if pages else {}
                lost = lines_lost(cells_of, states)
                if len(lost) < 2 and paper and len(sure := lines_lost(cells_of, paper.once_written(part), alone=True)) > 1:
                    lost = sure
                height = sum(map(tall.__getitem__, rows))
                high = max(height, int(frame.get("height", "0")) if frame is not None and len(rows) == len(stored) else 0) > room[0]
                # Lines of the table in the bottom margin show that it runs on to the end of the paper, there also over the page number.
                margin = text_near_the_end(pdf, pages[-1], (room[1] - room[0]) / 100).splitlines() if pages and (len(lost) == 1 or high and not lost) else []
                own = {paper.lines[paragraph] for paragraph, state in states.items() if not state} if margin else set()
                low = any(len(line) > 2 and not line.isdigit() and line in _letters("".join(margin)) for line in own)
                numbered = any(_PAGE_NUMBER.match(line) and _letters(line) not in own for line in margin)
                here = f"page{'s' if len(pages) > 1 else ''} {'–'.join(str(page + 1) for page in (pages[:1] + pages[1:][-1:]))} of this PDF" if pages else "this PDF"
                if lost:
                    severity = "block" if len(lost) > 1 or high or low or "below" in map(states.get, lost) else "check"
                    what = f"and its end is not on the paper of {here}: {len(lost)} line{'s' if len(lost) > 1 else ''} from {quote(lost[0])} on"
                elif height > room[1]:
                    severity, what = "block", f"but it takes at least {millimetres(height)} and the paper ends {millimetres(room[1])} below the top margin, so its end is not printed"
                elif height > room[0] * 1.01:
                    severity, what = "check", f"but it takes at least {millimetres(height)} and the page body has {millimetres(room[0])}, so its end is printed over the bottom margin and the page number"
                elif low and numbered:
                    severity, what = "check", f"and its end is printed over the bottom margin and the page number on {here}"
                else:
                    continue
                # A hint about some rows does not hide what is wrong with later ones.
                if severity == "block" or not found:
                    found = {**_finding(severity, "table_cut_at_page_end", target, f"{kept_together(table, rows)}, {what}. Either {GO_ON_OVERLEAF}, "
                                        "or make it lower with fit_rows, height_scale or shorter text. Then export the PDF again."), "pages": [page + 1 for page in pages]}
                if severity == "block":
                    break
            if found:
                findings.append(found)
                named.update(table.iter(HP + "tbl"))
    return findings


def _with_page_marks(roots: list[tuple[int, ET.Element]]) -> list[str]:
    """Text of every paragraph for the check of the contents list. Some forms print nothing behind the dotted tab of a line; such a line gets the mark others print there."""
    lines = []
    for _, root in roots:
        for paragraph in root.iter(HP + "p"):
            text, tabs = _paragraph_text(paragraph)[0], paragraph.findall(f"{HP}run/{HP}t/{HP}tab")
            waiting = tabs and tabs[-1].get("leader", "0") not in {"0", "NONE"} and text.rstrip(" ").endswith("\t")
            if text.strip():
                lines.append(text.strip() + "\t(페이지 표기)" * bool(waiting))
    return lines


def _contents_lines(paragraphs: list[str]) -> list[tuple[str, str | None]]:
    """Title and page of every line of the contents list. A long title may stand in the paragraph before its page."""
    lines, before, last = [], "", None
    for index, text in enumerate(paragraphs):
        match = _CONTENTS_LINE.match(text) or (_CONTENTS_REST.match(text) if before and last is not None and index - last <= 3 else None)
        titled = _NUMBERED_TITLE.match(match[1] if match else text) or _ANNEX_TITLE.match(match[1] if match else text)
        if match:
            lines.append((match[1].strip() if titled else f"{before} {match[1]}".strip(), match[2]))
            last = index
        before = text if titled and not match else ""
    return lines


def _heading_pages(pages: list[dict], lines: list[tuple[str, str | None]]) -> tuple[dict, dict, list]:
    """Printed pages behind the contents list: by heading number, with the name, by the letters of a whole row or of an annex's name, and the annexes alone."""
    names = {_title_letters(title) for title, _ in lines}

    def holds_list(rows: list[str]) -> bool:
        # Without its page numbers a line of the list prints like the heading itself, but a page of the list holds hardly anything else.
        titles = sum(_title_letters(text) in names for text in rows)
        return sum(bool(_CONTENTS_LINE.match(text)) for text in rows) >= 3 or titles >= 3 and titles * 2 > len(rows)

    listed = [holds_list([row["text"] for row in page["rows"]]) for page in pages]
    body = listed.index(True) if True in listed else 0
    while body < len(pages) and listed[body]:
        body += 1
    headings, titles, annexes = {}, {}, []
    for page in pages[body:]:
        for row in page["rows"] if page["printed_page"] else []:
            # A row that ends in a small number is a line of a list; a PDF often gives back one dot of its leader, or none.
            if re.search(r"\D\d{1,3}\s*$", row["text"]):
                continue
            if heading := _NUMBERED_TITLE.match(row["text"]):
                headings.setdefault(_squash(heading[1]), []).append((_title_letters(heading[2]), int(page["printed_page"])))
            annex = _ANNEX_TITLE.match(row["text"])
            name = _title_letters(annex[1] if annex else row["text"])
            titles.setdefault(name, []).append(int(page["printed_page"]))
            if annex:
                annexes.append((name, int(page["printed_page"])))
    return headings, titles, annexes


def audit_contents(paragraphs: list[str], pages: list[dict]) -> list[dict]:
    """The contents list must give the printed page of every heading; a figure or table added later moves them.

    A heading is looked up by its number and a similar name, an annex by its name alone, because forms number their annexes differently in the list.
    "(1) 개발대상기술" is numbered anew under every heading, so there the whole row has to say the same.
    A page is called wrong only when no such heading stands on it; a line whose heading is not found is named for the reader once another line is wrong."""
    lines = _contents_lines(paragraphs)
    if sum(bool(_NUMBERED_TITLE.match(title) or _ANNEX_TITLE.match(title)) for title, _ in lines) < 3:
        return []
    headings, titles, annexes = _heading_pages(pages, lines)

    def share(name: str, other: str) -> float:
        return difflib.SequenceMatcher(None, name, other, autojunk=False).ratio()

    def alike(name: str, other: str) -> bool:
        short, long = sorted((name, other), key=len)
        return len(short) >= 6 and long.startswith(short) or share(name, other) >= 0.6

    left, wrong, unknown = [], [], []
    for title, given in lines:
        found = []
        if entry := _NUMBERED_TITLE.match(title):
            found = [page for other, page in headings.get(_squash(entry[1]), []) if alike(_title_letters(entry[2]), other)]
        elif entry := _ANNEX_TITLE.match(title):
            # A form may write 영리기관의 신규 in the list and 영리기관 신규 over the annex itself.
            name = _title_letters(entry[1])
            found = titles.get(name) or [page for other, page in annexes if share(name, other) >= 0.85]
        else:
            entry, found = _SMALL_TITLE.match(title), titles.get(_title_letters(title), [])
        printed = " or ".join(map(str, sorted(set(found))[:3])) or "not found"
        if given is None:
            left.append(f"{title[:40]}: {printed}")
        elif found and int(given) not in found:
            wrong.append(f"{title[:40]}: {given}, printed on {printed}")
        elif entry and not found:
            unknown.append(f"{title[:40]}: {given}")
    findings = []
    if left:
        findings.append(_finding("block", "contents_page_left", "contents list", f"{len(left)} lines have no page number yet. Once the layout is settled, write the page each heading is printed on "
                                 "and export the PDF again. In this PDF: " + "; ".join(left[:60])))
    if wrong:
        findings.append(_finding("block", "contents_page_wrong", "contents list", f"{len(wrong)} lines give another page than the PDF prints. Correct the numbers and export the PDF again. " + "; ".join(wrong[:60])
                                 + (f". Headings not found in the PDF, so check these lines by eye: {'; '.join(unknown[:20])}" if unknown else "")))
    return findings


def file_hashes(project: Path, names: list[str]) -> dict:
    """Hash of each file, None for one that is not there, so that a file added later counts as a change."""
    return {name: sha256((project / name).read_bytes()).hexdigest() if (project / name).is_file() else None for name in names}


def read_state(project: Path) -> dict:
    return load_json(project / "PROJECT_STATE.json", "PROJECT_STATE")


def audit_project_cards(project: Path) -> dict:
    """Audit the cards, the manuscript and the budget together; a pass opens the input gate."""
    state = read_state(project)
    mode = state.get("mode", "real")
    data = _normalized(load_work_file(project / CARDS_FILE, "Task cards", _CARD_SHAPE))
    cards = data.get("cards") if isinstance(data.get("cards"), list) else []
    findings = audit_cards(data, mode)
    summary = []
    plan = project / "PLAN.md"
    if plan.is_file():
        plan_lines = _work_text(plan).splitlines()
        plan_findings, summary = audit_text_against_cards(plan_lines, cards, "plan", mode)
        findings += plan_findings
        findings += audit_arithmetic(plan_lines, "PLAN.md")
        findings += audit_manuscript_style(plan_lines, "plan")
        findings += audit_stage_gates(data, plan_lines, "plan")
        findings += audit_supply_in_text(data, plan_lines, "plan")
    else:
        findings.append(_finding("block", "plan_missing", "PLAN.md", "Save the full manuscript in PLAN.md."))
    findings += _ledger(project, cards, mode)[1]
    findings += audit_depth_review(project, cards)
    if mode != "fictional" and (project / RESEARCH_FILE).is_file():
        findings += audit_research(project)
    data_requests = {}
    if mode != "fictional" and plan.is_file():
        request_findings, data_requests = audit_data_request(project, plan_lines, "plan")
        findings += request_findings
    seeds = state.get("seed_sha256") or {}
    required = list(REQUIRED_BEFORE_INPUT) + (["FIELD_MAP.md"] if mode == "fictional" else [RESEARCH_FILE])
    current = file_hashes(project, required)
    for name in required:
        if current[name] is None:
            findings.append(_finding("block", "work_file_missing", name, "Save it before entering the plan into the form."))
        elif seeds.get(name) == current[name]:
            findings.append(_finding("block", "work_file_unwritten", name, "Still the empty template; write it before entering the plan into the form."))
    if HANDOFF_START in _handoff(project):
        findings.append(_finding("block", "work_file_unwritten", HANDOFF_FILE, "Still says that no source has been read. Write the stage reached, the newest files, the decisions and the next step: a new or summarized conversation resumes from it. Editing it later does not close the gate."))
    blocking = [f for f in findings if f["severity"] == "block"]
    result = {"passed": not blocking, "mode": mode, "cards": len(cards), "blocking": blocking, "checks": [f for f in findings if f["severity"] == "check"], "tasks": summary, "data_request": data_requests,
              "scope": "Structure, numbers and links only. Technical soundness needs prompts/DEPTH_REVIEW_PROMPT.md and an expert."}
    if not blocking:
        names = [CARDS_FILE, BUDGET_FILE, "PLAN.md", *required, *([] if mode == "fictional" else [DATA_REQUEST_FILE])]
        stamp = {"passed": True, "at": datetime.now(timezone.utc).isoformat(), "sha256": file_hashes(project, names)}
        (project / STAMP_FILE).write_text(json.dumps(stamp, ensure_ascii=False, indent=1), encoding="utf-8")
        result["next_step"] = "The body-input tools are open. Read docs/MCP_TOOLS.md with proposal_guide before entering text into the form."
    elif (project / STAMP_FILE).exists():
        (project / STAMP_FILE).unlink()
    return result


def _handoff(project: Path) -> str:
    path = project / HANDOFF_FILE
    return unicodedata.normalize("NFC", path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else ""


def find_project(path: Path, root: Path) -> Path | None:
    node = path.parent
    while node != root and root in node.parents:
        if (node / "PROJECT_STATE.json").is_file():
            return node
        node = node.parent
    return None


def _pilot_paragraphs(project: Path) -> int:
    """Paragraphs entered so far as a form test; a damaged line of the log is skipped."""
    path, total = project / GATE_LOG, 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("paragraphs"), int):
            total += entry["paragraphs"]
    return total


def input_gate(document: Path, root: Path, count: int, pilot_reason: str = "") -> dict | None:
    """Check and, for a pilot, log one entry of body text into a document of a project."""
    with gated_input(document, document, root, count, pilot_reason) as gate:
        return gate


@contextmanager
def gated_input(source: Path, output: Path, root: Path, count: int, pilot_reason: str = ""):
    """Body text enters the form only after the cards pass; a small logged pilot may test the form first.

    The project is the one the output or the source lies in, so a blank form kept elsewhere in the workspace does not pass by. A pilot is logged once the edit has succeeded.
    """
    projects = list(dict.fromkeys(project for project in (find_project(output, root), find_project(source, root)) if project))
    gates = [(project, gate) for project in projects if (gate := _check_gate(project, count, pilot_reason))]
    yield gates[0][1] if gates else None
    for project, gate in gates:
        if gate["gate"] == "pilot":
            with (project / GATE_LOG).open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "document": source.name, "paragraphs": count, "reason": pilot_reason}, ensure_ascii=False) + "\n")


def _check_gate(project: Path, count: int, pilot_reason: str) -> dict | None:
    state = read_state(project)
    if not state.get("gate"):
        return None
    problem = None
    stamp_path = project / STAMP_FILE
    if not stamp_path.is_file():
        problem = "the task cards have not passed proposal_audit_task_cards"
    else:
        stamp = load_json(stamp_path, "Audit stamp")
        hashes = stamp.get("sha256") if isinstance(stamp.get("sha256"), dict) else {}
        changed = [name for name, value in hashes.items() if file_hashes(project, [name]).get(name) != value]
        if stamp.get("passed") is not True or not {CARDS_FILE, "PLAN.md"} <= set(hashes):
            problem = f"{STAMP_FILE} was not written by proposal_audit_task_cards; run that audit"
        elif changed:
            problem = f"{', '.join(changed)} changed after the audit; run proposal_audit_task_cards again"
    if problem is None:
        return {"gate": "open"}
    used = _pilot_paragraphs(project)
    if not isinstance(pilot_reason, str) or not pilot_reason.strip():
        raise ValueError(f"Input gate: {problem}. Write TASK_CARDS.json, PLAN.md and the other work files first (docs/TASK_CARDS.md). To test how the form takes text, pass pilot_reason; pilot text is limited to {PILOT_LIMIT} paragraphs.")
    if used + count > PILOT_LIMIT:
        raise ValueError(f"Input gate: {count} more paragraphs would pass the pilot limit of {PILOT_LIMIT} ({used} used). {problem}.")
    return {"gate": "pilot", "pilot_paragraphs_used": used + count, "pilot_limit": PILOT_LIMIT}


def audit_final(project: Path, document: Path, pdf: Path | None = None, template: Path | None = None, waivers: list[dict] | None = None,
                start_heading: str = r"2\s*-\s*2\s*\.", end_heading: str = r"2\s*-\s*3\s*\.") -> dict:
    """Run every audit against the final document; completion is reported only from this result."""
    from .pdf_output import layout_candidates, read_pages, sideways_pages

    if document.suffix.lower() != ".hwpx":
        raise ValueError("The final audit reads the final .hwpx; convert the HWP first.")
    for number, item in enumerate(waivers or []):
        if not isinstance(item, dict) or set(item) != {"rule", "target", "reason"} or not all(isinstance(value, str) for value in item.values()):
            given = ", ".join(map(str, item)) if isinstance(item, dict) else repr(item)[:80]
            raise ValueError(f"waivers[{number}] takes rule, target and reason, each as text; it has {given}. Copy rule and target from the last result of this audit.")
    if pdf is not None and pdf.suffix.lower() != ".pdf":
        raise ValueError("pdf is the review PDF exported from this document; give a .pdf file.")
    if template is not None and template.suffix.lower() != ".hwpx":
        raise ValueError("template is the blank form as .hwpx; convert the HWP form first (proposal_convert_document).")
    for argument, given in (("document", document), ("pdf", pdf), ("template", template)):
        if given is not None and not given.is_file():
            raise ValueError(f"{argument}: there is no file {given.name}; check the path inside the workspace.")
    state = read_state(project)
    mode = state.get("mode", "real")
    data = _normalized(load_work_file(project / CARDS_FILE, "Task cards", _CARD_SHAPE))
    cards = data.get("cards") if isinstance(data.get("cards"), list) else []
    findings = audit_cards(data, mode)
    unfit = ""
    if template is not None and _holds_tasks(template, cards):
        # With a filled document as the form, left-over guidance and examples would count as the form's own.
        template, unfit = None, f"{template.name} already holds this project's tasks, so it was not used as the blank form. "
    field_findings, roots, template_text = audit_fields(document, mode, template, project)
    findings += field_findings
    part, ended = plan_part(roots, start_heading, end_heading, form=template_text)
    lines = [text for text, _ in part if text]
    if not _task_blocks(lines, cards, ended):
        # A form may keep the title of a task in one cell and its text in the next.
        boxed, boxed_end = plan_part(roots, start_heading, end_heading, True, template_text)
        if not lines or _task_blocks([text for text, _ in boxed if text], cards, boxed_end):
            part, ended, lines = boxed, boxed_end, [text for text, _ in boxed if text]
    summary = []
    if not lines:
        findings.append(_finding("block", "plan_part_not_found", "document", f"No paragraph starts with “{_shown(start_heading)}”. Pass the heading of the research content as start_heading and the next heading as end_heading, "
                                 f"typed as this form prints them. Numbered headings found: {outline(roots) or 'none'}."))
    else:
        depth, summary = audit_text_against_cards(lines, cards, "document", mode, ended)
        if cards and not summary:
            depth = [_finding("block", "plan_part_without_tasks", "document", f"No task title of {CARDS_FILE} starts a line between “{lines[0][:40]}” and the next heading ({len(lines)} lines). If this form keeps the research content under "
                              f"another heading, pass it as start_heading and the one after it as end_heading, typed as printed; otherwise start each task with its card's title. Numbered headings found: {outline(roots) or 'none'}.")]
        findings += depth
        if not ended:
            findings.append(_finding("block", "plan_part_end_not_found", "document", f"No heading after “{lines[0][:40]}” starts with “{_shown(end_heading)}”, so the rest of the document counted as text of the last task. Pass the heading that follows the research content "
                                     f"as end_heading, typed as printed, or \"\" when nothing follows it. Numbered headings found: {outline(roots) or 'none'}."))
        findings += audit_manuscript_style([line for line in lines if not line.startswith("|")], "document")
        findings += audit_stage_gates(data, paragraphs_of(roots), "document")
        findings += audit_supply_in_text(data, lines, "document")
        findings += audit_section_figures(part)
    paragraphs = [text for _, root in roots for text in (_paragraph_text(p)[0].strip() for p in root.iter(HP + "p")) if text]
    findings += audit_arithmetic([text for text in paragraphs if text not in template_text], "document")
    findings += audit_depth_review(project, cards)
    data_requests = {}
    if mode != "fictional":
        findings += audit_research(project, paragraphs)
        request_findings, data_requests = audit_data_request(project, [text for text in paragraphs if text not in template_text], "document")
        findings += request_findings
        findings += audit_conditional_parts(project, template_text, paragraphs)
    # Card ids and the ledger's KPI ids (K1 …) are working labels; the plan names the task or target instead.
    kpis = data.get("kpis") if isinstance(data.get("kpis"), list) else []
    for card in cards + kpis:
        identifier = str(card.get("id") or "") if isinstance(card, dict) else ""
        if len(identifier) >= 2:
            pattern = re.compile(r"(?<![A-Za-z0-9\-])" + re.escape(identifier) + r"(?![A-Za-z0-9\-])")
            leaked = [text for text in paragraphs if pattern.search(text) and text not in template_text]
            if leaked:
                findings.append(_finding("block", "internal_id_in_document", identifier, f"A working card or KPI id is printed; write the task's or target's name instead: {leaked[0][:70]}. If the word itself belongs in the plan, as MTBF or CO2 may, "
                                                                                              "rename the id in TASK_CARDS.json to a label such as K1 or T01 and audit the cards again."))
    budget, money = _ledger(project, cards, mode)
    findings += money
    findings += audit_budget_in_document(budget, paragraphs, template_text, mode)
    findings += audit_indirect_rate(budget, template_text, paragraphs)
    findings += audit_figures(project, document)
    if pdf is None:
        findings.append(_finding("block", "pdf_not_audited", "pdf", "Pass the review PDF so the layout can be checked."))
    else:
        findings += audit_pdf_match(paragraphs, pdf)
        pages = read_pages(pdf)
        two_up = audit_two_up(roots, *sideways_pages(pdf))
        findings += two_up
        findings += [layout_finding(item) for item in layout_candidates(pages)]
        # Two pages on a sheet leave out columns and give no page number of their own.
        findings += [] if two_up else audit_contents(_with_page_marks(roots), pages)
    comparable = pdf is not None and not two_up and not any(f["rule"] == "pdf_of_another_version" and f["severity"] == "block" for f in findings)
    with zipfile.ZipFile(document) as archive:
        unprinted = audit_unprinted(roots, pdf if comparable else None, _lined_fills(archive), _aligns(archive))
    # A table named there needs no second finding for the page it is on.
    told = {f"page {page}" for f in unprinted if f["rule"] == "table_cut_at_page_end" and f["severity"] == "block" for page in f["pages"]}
    findings = [f for f in findings if f["rule"] != "table_cut_at_page_end" or f["target"] not in told] + unprinted
    if template is None:
        findings.append(_finding("block", "template_not_given", "template", f"{unfit}Pass the blank form (.hwpx) as template. Without it leftover guidance, form tables left blank, example colours, cell alignment, "
                                 "conditional deletions and the indirect-cost cap are not checked. Waive it only when no blank form exists."))
    ledgers = [project / name for name in (CARDS_FILE, BUDGET_FILE) if (project / name).is_file()]
    newest = max((path.stat().st_mtime for path in ledgers), default=0)
    for name in ("REQUIREMENTS.md", "SECTION_PLAN.md", "FIELD_MAP.md", "REVIEW_REPORT.md"):
        path = project / name
        if path.is_file() and path.stat().st_mtime + 1 < newest:
            findings.append(_finding("check", "work_file_older_than_ledger", name, "Older than the latest ledger change; confirm its numbers still match, then save it again with the date of that check."))
    if unicodedata.normalize("NFC", document.name) not in _handoff(project):
        findings.append(_finding("check", "handoff_outdated", HANDOFF_FILE, f"Does not name {document.name}. Before reporting, write the newest HWPX and PDF, what is left and the next step; a later conversation resumes from it."))
    waived, remaining, requests, ignored = [], [], {}, []
    for item in waivers or []:
        rule, target, reason = item["rule"], item["target"], item["reason"]
        if not _filled(reason):
            ignored.append({"rule": rule, "target": target, "why": "write the reason"})
        elif rule not in WAIVABLE:
            ignored.append({"rule": rule, "target": target, "why": "this rule cannot be waived; correct the item"})
        else:
            requests[(rule, target)] = reason
    for finding in findings:
        reason = requests.get((finding["rule"], finding["target"]))
        if reason:
            waived.append({**finding, "reason": reason})
        else:
            remaining.append({**finding, "waivable": True} if finding["severity"] == "block" and finding["rule"] in WAIVABLE else finding)
    found = {(finding["rule"], finding["target"]) for finding in findings}
    ignored += [{"rule": rule, "target": target, "why": "no finding has this rule and target; copy both from the report"} for rule, target in requests if (rule, target) not in found]
    blocking = [f for f in remaining if f["severity"] == "block"]
    pilot = _pilot_paragraphs(project)
    unfilled = "a value from the fictional ledger" if mode == "fictional" else "[확인필요: D번호] pointing at a row of DATA_REQUEST.md"
    next_step = None if not blocking else ("Not finished. Fix each blocking item in a new version and run this audit again before reporting. "
                                           f"A cell without data still needs {unfilled} in place of the form's example text (YYYY, OO, ○○○, 기업명), a schedule table needs the proposed schedule, "
                                           "and a blank page or stranded heading needs a layout fix. "
                                           "Only an item marked waivable that the form itself causes, or that is plainly not a defect, may go into waivers as {rule, target, reason}, copied from this report. "
                                           "Report only what stays blocked after that, with the reason.")
    report = {"passed": not blocking, "next_step": next_step, "mode": mode, "document": document.name, "document_sha256": sha256(document.read_bytes()).hexdigest(),
              "pdf": pdf.name if pdf else None, "pdf_sha256": sha256(pdf.read_bytes()).hexdigest() if pdf else None,
              "template": template.name if template else None, "template_sha256": sha256(template.read_bytes()).hexdigest() if template else None,
              "blocking": blocking, "checks": [f for f in remaining if f["severity"] == "check"], "waived": waived, "waivers_ignored": ignored, "tasks": summary, "data_request": data_requests, "pilot_paragraphs": pilot,
              "visual_review": "pending", "content_review": "pending",
              "scope": "Structure, numbers and links only. It does not show the pages were read or that the methods are technically sound; report both separately."}
    (project / FINAL_FILE).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report
