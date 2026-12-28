# 도구 안내

`korea-rnd` MCP 서버의 도구를 언제, 어떤 입력으로 부르는지 정리했다. 설치와 연결은 [MCP 설치와 첫 사용](MCP.md)에 있다.

한꺼번에 외우지 않고 그 작업에 들어갈 때 해당 절을 읽는다. 본문을 양식에 넣기 전에는 [읽기](#읽기)부터 [표 행과 칸](#표-행과-칸)까지, 그림을 넣기 전에는 [그림](#그림), PDF를 뽑은 뒤에는 [저장과 쪽 확인](#저장과-쪽-확인)과 [최종 검사](#최종-검사)를 본다.

- [도구 표](#도구-표)
- [읽기](#읽기)
- [본문과 짧은 칸 채우기](#본문과-짧은-칸-채우기)
- [작성요령 지우기](#작성요령-지우기)
- [표 행과 칸](#표-행과-칸)
- [그림](#그림)
- [저장과 쪽 확인](#저장과-쪽-확인)
- [최종 검사](#최종-검사)
- [반복 문장 찾기](#반복-문장-찾기)
- [한글을 쓰는 작업](#한글을-쓰는-작업)

## 도구 표

모든 편집 도구는 원본을 그대로 두고 새 파일을 만든다. `output`에는 아직 없는 파일 이름을 준다. 편집 뒤에는 문단·표 번호가 달라지므로 새 파일을 다시 읽는다.

| 하는 일 | 도구 | 알아둘 것 |
|---|---|---|
| 기능 확인 | `proposal_capabilities` | 작업 폴더와 쓸 수 있는 기능을 알려 준다. 한글을 실제로 띄워 보지는 않는다 |
| 지침 읽기 | `proposal_guide` | `document` 없이 부르면 목록과 읽는 순서, `document="docs/TASK_CARDS.md"`처럼 주면 그 문서. 긴 문서는 `next_line`을 `start_line`에 넣어 이어 읽는다 |
| 과제 만들기 | `proposal_create_project` | 작업 문서 틀을 복사한다. 원본은 `source_paths`로 받거나, 사용자가 미리 만들어 둔 폴더의 `sources/`를 이어받는다 |
| 받은 자료 추가 | `proposal_add_sources` | HWP·HWPX·PDF·XLSX·DOCX·CSV·TXT·MD를 `sources/`에 복사하고 해시를 기록한다. 이미 `sources/`에 넣어 둔 파일은 그 경로를 주면 기록만 한다. 이름이 겹치는 새 파일은 거절한다 |
| 작업 문서 읽기·쓰기 | `proposal_read_file`, `proposal_write_file` | 긴 파일은 `next_line`부터 이어 읽는다. 몇 곳만 고칠 때는 `edits=[{old_text, new_text}]`만 주고, 전체를 바꿀 때는 읽을 때 받은 SHA256을 함께 준다 |
| 문서 읽기 | `proposal_inspect_document` | HWP·HWPX·PDF·XLSX·DOCX. HWP는 한글로 변환해 읽는다 |
| 짧은 칸 | `proposal_edit_hwpx` | 이전 글자를 대조한 뒤 바꾼다. 줄·행·문단을 늘리지 않는다 |
| 긴 본문 | `proposal_replace_paragraphs`, `proposal_replace_paragraphs_batch` | [과업 카드](TASK_CARDS.md) 검사를 통과해야 열린다. 같은 파일에 있는 문단의 서식을 복사한다 |
| 작성요령·안 쓰는 부분 삭제 | `proposal_delete_blocks` | 양식이 지우라고 한 문단과 표만. 항목마다 근거 문구를 `reason`에 적는다 |
| 단순 행 추가·삭제 | `proposal_edit_table_rows` | 병합이 없는 데이터 행 |
| 병합이 걸린 행 | `proposal_restructure_table` | 세로 병합 안의 행을 복제하거나 지운다. 병합 칸 안의 행은 그 칸 안에, 묶음 전체는 다른 병합 칸 밖 어디에나 넣는다. 열과 가로 병합은 바꾸지 않는다 |
| 표·문단 묶음 복제 | `proposal_clone_table`, `proposal_clone_paragraphs` | 건별 별첨, 연차 구획, 일정표, 칸 안의 표 |
| 글자·문단 서식 | `proposal_format_paragraphs` | 색·굵기·크기, 정렬, 여백, `다음 문단과 함께`, 쪽 나눔 |
| 칸 서식 | `proposal_format_cells` | 테두리·배경, 가로·세로 정렬, 값 옆의 빈 문단 지우기 |
| 표 전체 | `proposal_format_table` | 쪽 나눔, 머리글 반복, 행 높이 |
| 수식 | `proposal_edit_equation` | 읽은 문단에 붙은 `equation 3: …`에서 번호와 지금 식을 가져온다. `{TP} over {N}` 같은 한글 수식 문법을 쓰고 역슬래시는 쓰지 않는다 |
| 머리말 | `proposal_set_header` | 절의 모든 쪽에 한 줄. 새로 넣으면 절 첫머리에 문단이 하나 생겨 뒤쪽 번호가 1씩 밀린다 |
| 쪽번호 시작 옮기기 | `proposal_move_page_reset` | 이미 있는 시작 제어를 확인한 문단으로 옮긴다 |
| 그림 넣기 | `proposal_insert_figures` | 한글이 필요하다. 삽입 표시를 찾아 그림으로 바꾼다 |
| 그림 폭·교체 | `proposal_resize_figures`, `proposal_replace_figure_assets` | 이미 넣은 그림의 인쇄 폭이나 PNG를 바꾼다 |
| 저장·변환 | `proposal_convert_document` | 한글로 HWP·HWPX·PDF를 만든다 |
| 단쪽 출력 복사본 | `proposal_prepare_print_copy` | 2쪽 모아찍기로 저장된 양식의 인쇄 설정만 바꾼 새 파일 |
| 쪽 보기 | `proposal_render_pdf` | PDF를 쪽 이미지로. 한 번에 3쪽까지, dpi 72\~180. 폴더에는 원래 색으로 저장하고 채팅에는 256색 사본을 보낸다. 다 담지 못하면 `next_page`에 다음 쪽 번호가 온다 |
| 쪽 배치 후보 | `proposal_audit_layout` | 쪽 끝 제목, 갈린 숫자·이름, 빈 쪽 후보 |
| 반복 문장 후보 | `proposal_audit_repetition` | 같은 양식 표끼리 복사한 문장을 찾는다 |
| 입력 전 검사 | `proposal_audit_task_cards` | 통과해야 본문 입력 도구가 열린다. 파일별 조건은 [입력 게이트가 보는 것](TASK_CARDS.md#입력-게이트가-보는-것) |
| 최종 검사 | `proposal_audit_final` | 완료 보고의 근거. `FINAL_AUDIT.json`을 남긴다 |

작업 폴더 밖의 경로는 읽지도 쓰지도 않는다. 열 추가·삭제와 가로 병합 변경은 도구가 없으므로 한글에서 직접 하고, 무엇을 왜 바꿨는지 적어 둔다.

## 읽기

HWP 원본은 `proposal_convert_document`로 새 HWPX 작업본을 만든 뒤 **그 작업본**을 `proposal_inspect_document`로 읽는다.

문단은 `[para_index, 글자, 칸, 특이사항]` 한 줄로 온다. `[42,"단위: mm","t2 r0 c1 p1"]`은 2번 표(`table_index`)의 0행 1열 칸에 든 둘째 문단이다. 특이사항 자리에는 `mixed_styles`(글자 서식이 둘 이상이라 문단 교체 도구가 거절한다), `tracked_changes`(변경 내용 추적이 남아 편집 도구가 거절한다. 한글에서 적용하거나 취소한 뒤 다시 읽는다), `page_break`(앞에서 쪽을 나눈다), `in memo`·`in footNote`·`in caption`·`in drawText`(메모·각주·그림 설명·글상자에 든 글이라 본문이 아니다), 수식(`equation 3: {TP} over {N}`), 체크 상자(`[v] 혁신제품형`은 표시한 것, `[ ] 원천기술형`은 빈 것), 문단에 든 개체 이름(`tbl`, `pic`, `newNum` 등)이 온다. 한 표에서 빈 칸이 다섯 개 넘게 이어지면 `[2,"","t0 r0 c1",["empty to 8"]]`처럼 한 줄로 묶이고, 2번부터 8번까지가 모두 빈 문단이라는 뜻이다. 번호는 그 파일의 그 절에서만 맞다.

- **이어 읽기.** 채팅 클라이언트는 긴 도구 결과를 자르거나 파일로 옮긴다(Codex는 약 4만 바이트가 넘으면 가운데를 잘라 낸다). 그래서 결과 하나를 3만 2천 바이트 안에 담고, 남은 문단이 있으면 `next_start`를 준다. 그 값을 `start`에 넣어 `null`이 나올 때까지 읽는다.
- **찾기.** 위치만 알면 될 때는 다 읽지 않는다. `find="연구개발 내용"`은 띄어쓰기를 무시하고 그 말이 글자나 특이사항에 든 문단만 준다. 여러 말은 `|`로 나눈다. 회신으로 바뀐 이름·날짜·금액은 `find="홍길동|2027.06.01|32,400"`처럼 옛 값을 한 번에 찾아 고칠 자리를 모은다. `section`을 주지 않으면 문서 전체를 찾아 `sections`에 절마다 나누어 준다. 개수는 `found_in_sections`와 `found_by_phrase`에 있다. `limit`은 훑을 범위가 아니라 돌려받을 문단 수다. 공고문에서 표시된 체크 상자는 `find="[v]"`, 그림이 놓인 문단은 `find="pic"`으로 모은다. PDF·엑셀·워드에서도 쓸 수 있고, PDF는 그 말이 든 쪽과 앞뒤 글을 준다.
- **표 하나.** `start=0` 결과의 `section_info.tables`에 표마다 번호·행·열·칸 수·첫 글자가 있다. 읽을 표를 골라 `table_index`에 준다. 칸이 나오는 순서가 아니라 실제 `row`·`col`·`colSpan`·`rowSpan`과 항목명으로 넣을 자리를 정한다. 점선이나 이중선이 있으면 `lines_not_solid`에 자리가 나온다. `{"under_row": 2, "cols": [2, 15]}`는 2행 아래 2\~15열이다.
- **실제 서식.** `include_styles=true`는 문단마다 서식 번호를 붙이고 그 값을 `para_styles`·`char_styles`에 준다. 이름과 단위가 `proposal_format_paragraphs`와 같아서(`font_size_pt`, `bold`, `text_color`, `align`, `first_line_indent_mm`, `left_margin_mm`, `keep_with_next`, `break_inside_words`) 읽은 값을 그대로 넣을 수 있다. 검은 글자, 장평 100%, 자간 0, 여백 0 같은 기본값은 적지 않는다. `table_index`와 함께 쓰면 칸마다 `width_mm`·`height_mm`·`vert_align`과 테두리 번호 `border_fill`이 붙고, 번호마다 네 변의 선과 배경이 `border_fills`에 있다. `margin_mm`는 여백을 따로 정한 칸에만 있다. 나머지 칸은 표의 `inMargin`을 쓴다.
- **용지와 표 크기.** `section_info.section_properties`에 용지·방향·여백, `selected_table.geometry`에 표 크기·위치·여백, `selected_table.attributes`에 쪽 나눔과 높이 자동조정이 있다. 단위는 원본 그대로 HWPUNIT(1 mm는 약 283)이다. 원본과 작업본을 비교할 때 쓰고, 끝 열과 마지막 행이 실제로 보이는지는 출력한 쪽에서 확인한다.

- **그림.** 문단과 같은 쪽에 `picture_assets`가 온다. 그림마다 놓인 문단(`para_index`), `member`, 해시, 틀 크기가 있다.

PDF는 쪽 글자, 엑셀은 시트별 행(셀 값은 저장된 계산 결과), 워드는 문단과 표 행을 같은 방법으로 이어 읽는다. 워드 표에서 합쳐진 칸은 빈 칸을 채워 열을 맞춘다. 워드의 머리말·바닥글·각주·메모는 읽지 않는다.

## 본문과 짧은 칸 채우기

**전체를 넣기 전에 시험 입력을 한다.** 넓은 다단표, 복합 행정표, 기관·연차 반복표에서 대표 작성란을 골라 값을 먼저 넣고 저장·재개방·출력한다. 시험 입력은 `pilot_reason`을 적으면 검사 통과 전에도 40문단까지 열린다. 확인할 것은 다음과 같다.

- 고정 항목명과 넣은 값·단위가 맞는가. 첫 열과 끝 열, 소계, 각주, 서명란이 실제로 보이는가.
- 짧은 제목, 두 줄이 넘는 방법 문단, 캡션을 함께 넣어 역할별 크기·굵기·이어지는 줄의 위치가 맞는가. 입력 경로나 서식을 가져온 곳이 다른 본문 구간은 따로 본다.
- 표의 수치 정의·분모·단계가 삭제할 작성요령 안에만 적혀 있지 않은가. 있으면 지우기 전에 옮겨 적는다.

실패한 방법으로 전체 원고를 한꺼번에 넣지 않는다.

**짧은 칸**은 `proposal_edit_hwpx`의 `edits=[{section, para_index, old_text, new_text}]`로 넣는다. `old_text`는 그 문단에 한 번만 나와야 하고, 빈 문단을 채울 때만 빈 문자열이다. 새 글자는 바뀐 자리의 첫 글자 서식을 따른다. 탭(`\t`)이나 줄바꿈이 낀 글은 `new_text`에도 같은 순서로 둔다.

**긴 본문**은 `proposal_replace_paragraphs`에 `section`, `para_index`, 읽을 때 받은 `source_sha256`(`expected_sha256`으로), `paragraphs=[{text, reference_para_index}, ...]`를 준다. 채울 칸이 많으면 `proposal_replace_paragraphs_batch`로 한 번에 넣어 중간 파일을 줄인다. 이때 번호는 모두 `source` 기준이다.

- `reference_para_index`는 서식을 가져올 문단이다(`-1`은 바꿀 문단 자신). 같은 절의 일반 문단이어야 하고 글자 서식이 한 가지여야 한다. 탭·필드·그림이 든 문단은 쓸 수 없다.
- 장 제목·기관 제목·과업·방법을 구분해 역할이 맞는 문단을 고른다. `start=0` 결과의 `plain_paragraph_styles`가 표 밖 일반 문단의 서식마다 개수·첫 위치·예문·크기·굵기·들여쓰기를 보여 주므로, 거기서 보통 굵기의 본문 문단을 찾는다. 작성란의 굵은 `o`·`-` 문단만 참조하면 본문 전체가 굵게 나온다.
- 양식에 알맞은 문단이 없을 때만 block에 `style={"bold": false, "first_line_indent_mm": -4.2, "left_margin_mm": 8.5, "keep_with_next": true, "keep_lines": true}` 가운데 필요한 것을 넣는다. 참조한 속성을 복제해 그 항목만 바꾸므로 다른 문단에는 영향이 없다. 음수 `first_line_indent_mm`는 내어쓰기다. 한글은 첫 줄을 `left_margin_mm` 자리에서 시작하고 둘째 줄부터 내어쓰기 값만큼 더 들여 쓴다. 12pt 돋움체의 `- `는 너비가 4.2 mm이므로 위 값이면 둘째 줄이 기호 뒤 첫 글자에 맞는다.
- 바꿀 문단의 강제 쪽·단 나눔은 첫 문단에 남는다. 참조한 문단의 나눔을 가져오거나 뒤 문단마다 되풀이하지 않는다.
- 안내 문구나 제어가 든 문단은 덮어쓰지 않는다.

넣은 값이 양식 예시의 붉은 글자로 남으면 `proposal_format_paragraphs`로 검은 글자로 바꾼다. `only_colors`를 주면 그 색 글자만 바뀐다.

## 작성요령 지우기

양식이 지우라고 한 작성요령 표·안내 문단·쓰지 않는 단계는 `proposal_delete_blocks`에 `section`, `expected_sha256`, `blocks`를 주어 한 번에 지운다. 문단은 `{para_index, old_text, reason}`, 표는 `{table_index, first_text, reason}`이고 `first_text`는 표에서 글자가 있는 첫 문단의 앞부분이다. 빠뜨린 상자는 최종 검사가 `form_guidance_left`로 막고 표 번호를 알려 준다. 표 칸 안의 안내 문단도 이렇게 지우되, 칸에 그 문단 하나뿐이면 `text_only`로 글자만 지운다. `reason`에는 `연구개발계획서 작성 후 작성 요령 표는 삭제`처럼 양식 문구를 적는다.

- 하나라도 거절되면 아무것도 지우지 않고 `Block n`으로 실패한 항목을 알린다. 쪽번호·구역 제어가 든 문단은 `text_only`로 글자만, 양식 예시 그림이 든 문단은 `pictures`, 표 안의 표는 `nested`를 준다.
- `파란글씨는 삭제 후 제출`처럼 색으로 지시한 양식이면 제목 끝이나 표 칸에 붙은 파란 `※` 안내도 지운다. `proposal_edit_hwpx`에서 `old_text`에 그 안내를, `new_text`에 `""`를 준다.
- `공동연구개발기관이 없을 경우 삭제` 같은 조건부 삭제는 그 조건이 정해졌을 때만 한다. `DATA_REQUEST.md`에 참여 여부를 묻는 `요청` 행이 있으면 그 항목을 남기고 `[확인필요: D번호]`를 단다. 이때 삭제 도구는 거절하고 최종 검사는 `conditional_part_removed`로 막는다.
- `공동연구개발기관N`처럼 N이 붙은 구획이 남으면 `reason`에 실제 기관 수나 기간을 적고 지운다. 양식에 인쇄된 연차가 과제 기간보다 많을 때는 [원본 양식 입력](HWP_WORKFLOW.md)의 규칙을 따른다.
- 삭제 지시가 없는 참고자료와 주의문은 남긴다.
- 표지 앞의 안내 쪽을 지워도 구역 설정을 가진 빈 문단 하나가 남아 표지가 한 줄 밀린다. 지울 수 없는 문단이니 `proposal_format_paragraphs`로 글자 크기를 4pt로 줄인다.
- `pictures_left_in_file`에 나온 그림 파일은 한글로 다시 저장해야 HWPX 안에서 빠진다. 다른 과제의 예시 그림을 지웠으면 다시 저장한 파일을 넘긴다.
- 결과의 `page_breaks_removed`가 0이 아니면 쪽 나눔도 함께 사라진 것이니 출력에서 그 자리부터 본다.

## 표 행과 칸

XML을 직접 고치기 전에 아래 도구로 되는지 먼저 확인한다.

**행이 모자라거나 남을 때.** `proposal_edit_table_rows`에 `section`, `table_index`, `start_row`, `delete_count`, `rows`, `reference_row`, `expected_sha256`을 준다. `start_row`부터 `delete_count`행을 지우고 그 자리에 `rows=[[첫째 칸, 둘째 칸, ...], ...]`를 넣는다. 넣기만 하면 `delete_count=0`, 지우기만 하면 `rows=[]`와 `reference_row=-1`이다. 넣을 때는 같은 표에서 뜻과 서식을 확인한 데이터 행을 `reference_row`로 준다. 공식 제목이나 합계 행도 구조만 보면 단순한 행이므로, 지워도 되는 행인지는 양식을 읽고 정한다.

이 도구는 `글자처럼 취급`인 표에서 한 칸에 문단 하나, 글자 서식 하나인 병합 없는 행만 다룬다. 병합 데이터 행, 중첩표, 필드·그림이 든 행, 셀 영역이 지정된 표는 거절한다. 세로 병합이 걸린 행은 `proposal_restructure_table`, 건별 별첨이나 연차 구획처럼 표가 통째로 더 필요하면 `proposal_clone_table`·`proposal_clone_paragraphs`를 쓴다. 도구가 거절하면 [한글에서 원표를 복제하는 절차](HWP_BLOCK_EDITING.md)를 따른다.

**값의 자리.** 양식의 빈 칸은 대개 양쪽 정렬이라 숫자·단위·이름·날짜·코드·○ 같은 짧은 값을 넣으면 왼쪽에 붙는다. 표를 채운 뒤 `proposal_format_cells`로 값 칸을 `align: CENTER`, `vert_align: CENTER`로 맞추고, 값 옆에 남은 빈 문단은 `drop_blank_lines`로 지운다. 칸은 `{row, col}`, 행은 `{row}`, 열은 `{col}`, 표 전체는 `{all: true}`로 고른다. 양식이 오른쪽 정렬한 금액 열은 그대로 둔다.

**일정표의 막대.** 월별 일정표는 기간을 칸 아래의 점선으로 그린 양식이 많다. 표를 읽어 `lines_not_solid`로 예시 막대의 자리를 찾고, 그 칸들을 골라 `proposal_format_cells`에 `border={"type": "NONE", "sides": ["bottom"]}`을 주어 지운다. 새 기간에는 같은 종류와 굵기로 긋는다. 한글은 이름과 반대로 `DASH`를 점선, `DOT`을 파선, `CIRCLE`을 둥근 점선으로 인쇄한다. 맞닿은 두 칸은 선을 따로 갖고 한글은 둘 다 인쇄한다. 도구가 이웃 칸의 같은 변도 함께 바꾸므로 위 칸이나 아래 칸 한쪽만 고르면 된다. 양식의 표에는 여러 칸을 묶어 바깥 선을 따로 준 `셀 영역`이 있기도 하다. 한글은 이 선을 칸의 선 위에 덧그린다. 바꾸는 선에 셀 영역이 걸리면 도구가 그 선을 칸에 옮겨 적고 영역을 푼다.

**쪽을 넘는 표.** 표가 쪽을 넘거나 표 앞뒤로 큰 공백이 생기면 `proposal_format_table`로 나눈다. `page_break`를 `TABLE`로 주면 행 사이에서만, `CELL`로 주면 한 행의 글 중간에서도 쪽을 넘긴다. 첫 열처럼 여러 행을 묶은 병합 칸이 있으면 `TABLE`로는 그 행들이 나뉘지 않으므로 `CELL`을 준다. `repeat_header`는 쪽마다 머리글을 되풀이한다. `글자처럼 취급`인 표는 한글이 나누지 않고 쪽 아래로 넘친 행을 인쇄하지 않으므로 `as_character: false`를 함께 준다. `(단위 : 천원)`처럼 표와 한 문단에 있던 글은 그대로 두면 표 아래에 인쇄되므로 도구가 표 앞의 문단으로 떼어 놓는다. 그때는 뒤쪽 문단 번호가 1씩 밀린다. 이렇게 바꾼 표는 `proposal_edit_table_rows`가 받지 않으니 행을 다 고친 다음에 한다. 표를 고친 결과에 `page_note`가 있으면 한 쪽에 묶인 행들이 본문보다 높다는 뜻이다. 양식의 예시 표·그림을 빼고 글만 넣은 행이 예전 높이로 크게 남으면 `fit_rows`로 내용 높이에 맞춘다.

**칸에서 갈린 낱말.** 양식에는 글자 단위로 줄을 나누는 칸이 섞여 있어 `서 / 리율`처럼 낱말이 갈린다. `include_styles`에 `break_inside_words`가 나오는 문단이 그렇다. 거슬리는 칸의 문단에 `proposal_format_paragraphs`로 `break_inside_words: false`를 주면 낱말 사이에서만 줄을 바꾼다. 한 낱말이 칸보다 길면 그래도 갈린다.

**쪽 끝에 남은 제목.** `<연구개발성과 성능 목표>`처럼 표 위의 제목이 쪽 끝에 남고 표가 다음 쪽에서 시작하면 그 문단에 `proposal_format_paragraphs`로 `keep_with_next`를 켠다.

## 그림

그림은 쓰고 있는 AI의 이미지·도식 도구로 만든다. 이 서버는 그림을 그리지 않고 넣기만 한다. 만들 도구가 없으면 그렇다고 보고하고, 프롬프트만 쓴 상태를 제작 완료로 적지 않는다.

**만들기**

- 글자 크기는 **최종 삽입 폭에서** 주 라벨 9\~10pt, 작은 주석도 8pt 이상이다. 160 mm 폭에 넣을 그림이면 원본도 160 mm 기준으로 글자 크기를 정한다.
- 문장 대신 짧은 라벨과 눈으로 비교되는 도식을 둔다. 인쇄 면적 1000 mm²당 35자를 넘기지 않는다.
- 편집 원본(SVG 등)은 삽입 파일과 같은 이름으로 과제 폴더에 둔다(`F01_구성도.png`, `F01_구성도.svg`). 최종 검사가 SVG의 글자를 삽입 폭으로 환산해 크기와 밀도를 잰다.
- 폭은 그림이 들어갈 표 칸이나 본문 폭 이하로 정한다.
- 2-2는 연차·기관 구획마다 그 구획의 일을 설명하는 그림을 하나 이상 넣는다. 본문 문장을 상자에 옮기지 말고, 그 구획만의 어려움이나 판정 하나를 본문의 수치로 가운데에 그린다(막대·분할·시간축 등). 받는 것과 넘기는 것은 다른 기관과 날짜·대상이 맞는지 모든 구획을 맞대어 본 뒤 작게 붙인다. 자세한 기준은 [그림 가이드](FIGURE_GUIDE.md)에 있다.
- 캡션과 본문에 작업 파일 이름(`F03_추진체계.svg`)이나 과업·지표 ID(`T04`, `K4`)를 쓰지 않는다.

**넣기.** 본문에 고유한 삽입 표시 문단을 두고 `proposal_insert_figures`로 바꾼다. 표시 문단은 `style.keep_with_next`를 켜서 만들어야 그림이 캡션과 같은 쪽에 남는다. 넣은 뒤 출력에서 그림과 캡션이 갈라지지 않았는지 본다.

**바꾸기.** `proposal_inspect_document`에 `find="<그림 7"`처럼 캡션을 주면 그 그림이 `picture_assets`에 함께 온다. 대상 그림의 `member`와 해시를 확인한다. 그림을 모두 보려면 `find="pic"`을 준다.

- 폭만 줄이려면 `proposal_resize_figures`에 `{member, width_mm}`. 종횡비는 그대로다. 줄여서 글자가 8pt 아래로 가면 원본을 다시 그린다.
- 그림을 갈아 끼우려면 `proposal_replace_figure_assets`에 `source`, 새 `output`, `expected_sha256`, `replacements=[{member, path, expected_asset_sha256}, ...]`. 기본은 종횡비 차이 0.5% 이내의 PNG만 받고 XML·틀·캡션을 그대로 둔다. 내용이 늘어 그림이 길어졌으면 같은 틀에 욱여넣지 말고 `reframe: true`로 폭은 두고 틀 높이를 새 비율에 맞춘다.
- 여러 자리에서 함께 쓰는 이미지, 외부 연결, PNG가 아닌 형식, 위치 변경은 받지 않는다. 이런 그림은 [그림 교체 규격](FIGURE_DESIGN_SPEC.md)을 따른다.

## 저장과 쪽 확인

1. 읽기 결과의 `print_method`가 4이면 양식이 2쪽 모아찍기로 저장된 것이다. 이대로 PDF를 만들면 표지와 넓은 표의 오른쪽 값 칸이 빠질 수 있으므로 `proposal_prepare_print_copy`로 0을 적용한 복사본에서 검수·제출용 PDF를 만든다.
2. `proposal_convert_document`로 HWP와 PDF를 새 버전으로 저장한다. 한글은 가로로 놓인 쪽에서 왼쪽 끝부터 약 20 cm를 넘은 자리에서 시작하는 표 칸을 PDF에 그리지 않는다. 그런 쪽이 있으면 도구가 작은 배율로 한 번 더 인쇄해 원래 크기로 되돌린 쪽을 끼우고 `restored_pages`로 알려 준다. 그 쪽부터 본다. `wide_pages_note`가 오면 되살리지 못한 쪽이 있는 것이다. 한 번 더 변환하라고 하면 새 파일로 다시 변환한다. 그래도 남으면 오른쪽 열이 있는지 원고와 대조하고, 없으면 [PDF 출력 보정](PDF_OUTPUT_REPAIR.md)대로 그 쪽을 다른 출력에서 가져온다.
3. `proposal_audit_layout`으로 쪽 끝 제목, 갈린 숫자·이름, 작은 글자, 빈 쪽 후보를 찾아 그 쪽부터 본다. 후보가 없다는 결과가 쪽을 봤다는 뜻은 아니다.
4. `proposal_render_pdf`로 모든 쪽을 이미지로 보고 원본과 비교한다. 병합 머리글과 데이터가 겹치지 않는지, 표의 마지막 행까지 보이는지, 그림과 캡션이 함께 있는지 확인한다.
5. 본문이 늘어 쪽번호가 앞부분과 이어지거나 늦게 1로 돌아가면 `start=0` 결과의 `page_resets`에서 쪽번호를 새로 시작하는 문단을 찾아 `proposal_move_page_reset`으로 본문 첫 문단에 옮긴다. 절마다 번호를 새로 만들지 않는다.

출력 쪽을 골라내거나 조합해야 하면 [PDF 출력 보정](PDF_OUTPUT_REPAIR.md)의 명령행 도구를 쓴다. PDF를 다듬은 것과 한글 문서를 고친 것은 구분해 적는다. 도구 결과의 `rendered_verified: false`는 아직 쪽을 보지 않았다는 뜻이다.

## 최종 검사

완료를 보고하기 전에 `proposal_audit_final`에 최종 HWPX, 검수용 PDF, 입력 전 양식(`template`)을 준다. 양식을 빼거나 이미 채운 문서를 양식으로 주면 작성요령·빈 표·정렬·조건부 삭제·간접비 한도를 볼 수 없어 `template_not_given`으로, PDF를 빼면 `pdf_not_audited`로 막힌다. PDF는 검사할 HWPX에서 바로 뽑은 것이어야 한다. 다른 판이면 `pdf_of_another_version`이 나온다. 서명하거나 스캔한 쪽은 검사가 끝난 뒤에 끼운다. 글자를 읽을 수 없는 쪽은 비교할 수 없어 멀쩡한 표가 잘렸다고 나올 수 있다. 한 장에 두 쪽씩 찍힌 PDF는 쪽 번호와 목차를 볼 수 없어 `pdf_two_up`으로 막는다([저장과 쪽 확인](#저장과-쪽-확인) 1번). 결과는 과제 폴더의 `FINAL_AUDIT.json`에 남는다.

`blocking`이 남으면 끝내지 않는다. 새 판에서 고치고 다시 검사한다. 주로 막히는 항목은 다음과 같다.

| 보는 것 | 규칙 | 고치는 방법 |
|---|---|---|
| 본문 위치 | `plan_part_not_found`, `plan_part_end_not_found`, `plan_part_without_tasks`, `duplicate_title` | 연구개발 내용 절의 제목과 그다음 제목을 양식에 인쇄된 대로 `start_heading`, `end_heading`에 준다. 뒤에 다른 절이 없으면 `end_heading`에 빈 값을 준다. 과업 단락은 카드의 `title`로 시작하고 제목은 카드마다 다르게 한다 |
| 과업 깊이 | `document_missing_*`, `document_thin_task` | 원고와 문서에 빠진 판정값·조건·실패 경로·연차 진입 조건을 쓴다 |
| 공급 수량 | `document_supply_not_written`, `supply_short` | 시편·데이터를 누가 몇 개 언제 주는지 쓴다 |
| 남은 자리표시자 | `placeholder_left`, `colon_blank`, `lone_symbol` | `YYYY`, `OO`, `기관명 기입`, `N차년도`, `0000원` 같은 양식 예시는 값이나 `[확인필요: D번호]`로 바꾼다. 해당이 없는 자리는 `해당 없음`으로 고치고, 쓰지 않는 구획은 지운다. 일정표는 제안 일정으로 채운다 |
| 자료 요청 | `data_request_untagged`, `data_request_unknown_id`, `data_request_still_open` | 표시마다 `DATA_REQUEST.md`의 행 번호를 단다 |
| 사업비 | `category_without_rows`, `category_not_in_document`, `detail_not_in_document`, `claimed_cost_missing`, `indirect_over_cap` | 상세 행과 합계, 본문 금액을 맞춘다. 표와 원장의 단위가 달라도(천원, 백만원, 원) 환산해 견준다. 실제 과제에서 원장이 비어 있으면 `budget_not_checked`로 알린다. 간접비 한도는 기관마다 연구기간 전체의 합계로 본다. 한 해만 넘으면 `indirect_over_cap_in_a_year`로, 양식에 `수정직접비의 N% 이내` 문장이 없어 대조하지 못하면 `indirect_cap_not_checked`로 알린다 |
| 계산과 판매표 | `arithmetic_mismatch`, `sales_mismatch`, `share_without_sales` | 본문의 곱셈과 판매량 × 단가 = 매출액을 다시 계산한다. 판매표의 단위는 행 이름의 괄호에서 읽는다. `5 V × 2 A = 12 W`처럼 다른 물리 단위로 넘어가는 식은 상수가 빠졌을 수 있어 막지 않고 알리기만 한다 |
| 작성요령 | `form_guidance_left`, `conditional_part_removed` | [작성요령 지우기](#작성요령-지우기) |
| 빈 표와 예시 | `form_table_blank`, `form_example_left`, `colored_input` | 해당이 없는 표는 양식의 예시 값을 지우고 첫 입력칸에 `해당 없음`을 쓴다. 양식이 보기로 채워 둔 행은 실제 내용으로 바꾸거나 지운다. 넣은 값은 검은 글자. 고칠 문단의 번호와 첫 글자가 표마다 `paragraphs`로 온다 |
| 표 값의 자리 | `cell_alignment`, `table_row_left_tall` | [표 행과 칸](#표-행과-칸). 고칠 칸 번호가 `cells`·`top_cells`·`padded_cells`로 온다 |
| 그림 | `section22_block_without_figure`, `figure_wider_than_room`, `figure_text_small`, `figure_text_dense`, `figure_number_unit_split` | [그림](#그림) |
| 쪽 배치 | `page_end_heading`, `split_number`, `split_token`, `tiny_text`, `blank_page` | 제목에는 `keep_with_next`, 갈린 숫자는 줄바꿈 자리를 바꾼다 |
| 잘린 표 | `table_cut_at_page_end`, `columns_not_printed` | 종이 아래로 넘친 행은 인쇄되지 않는다. [표 행과 칸](#표-행과-칸)의 '쪽을 넘는 표'대로 나누거나 높이를 줄인다. PDF의 몇 쪽인지는 `pages`로 온다. 어느 쪽에도 없으면 `pages`가 비어 있다. 가로 쪽의 오른쪽 열이 없으면 `proposal_convert_document`로 PDF를 다시 뽑는다. 이 PC에 한글이 없으면 한글과 이 키트가 있는 PC에서 뽑는다. 이미 그 도구로 뽑았고 결과에 `wide_pages_note`가 있었으면 [PDF 출력 보정](PDF_OUTPUT_REPAIR.md)을 따른다. 글자도 테두리도 없는 칸이 빠진 것은 검사가 모르므로, 테두리 없이 사진을 늘어놓은 가로 쪽은 눈으로 본다 |
| 목차 쪽 번호 | `contents_page_left`, `contents_page_wrong` | 쪽 배치가 정해지면 목차 줄마다 인쇄된 쪽 번호를 쓰고 PDF를 다시 뽑는다. 제목이 인쇄된 쪽이 지적에 줄마다 함께 온다. `not found`인 줄은 PDF에서 제목을 찾아 쓴다. 양식이 점선 뒤를 비워 두었으면 `old_text`에 `"제목\t"`, `new_text`에 `"제목\t12"`를 준다 |
| 작업 흔적 | `internal_id_in_document`, `work_file_in_document`, `duplicated_words` | 과업·지표 ID와 파일 이름을 빼고, 고치다 겹친 말("판정 판정의")을 지운다 |
| 가상 예시 | `fictional_label_missing` | 가상 완성 예시면 `proposal_set_header`로 모든 쪽에 표시한다 |

`checks`는 막지 않는 참고 항목이다. 하나씩 읽고 고칠지 정한다. 다음은 검사가 확신하지 못해 쪽이나 본문을 직접 보라고 남기는 것이다.

- `document_stage_gate_number`: 연차 진입 조건의 수치가 그 조건을 쓴 문단 근처에 없다.
- `document_value_in_longer_number`: 판정값이 `60` 속의 `6`처럼 더 긴 숫자 안에만 있다.
- `document_no_paragraph_for`: 어려운 점·한계·실패 뒤 경로·연차 진입 조건·목표 상승 수단의 낱말이 흩어져 있을 뿐 한 문단에 모인 곳이 없다.
- `period_not_read`: 카드의 `period`에서 달을 읽지 못해 넘겨받을 것이 제때 오는지 견주지 못했다.
- `section22_blocks_not_found`: `[주관연구개발기관(이름)]` 같은 제목이 없어 구획별 그림을 세지 못했다.
- `figure_labels_not_measured`: 그림 원본이 SVG가 아니어서 인쇄 글자 크기를 재지 못했다.
- `review_marks_left`: 메모나 변경 내용 추적이 파일에 남아 있다. 한글에서 메모를 지우고 변경 내용을 적용하거나 취소한 뒤 제출한다.
- `handoff_outdated`: `HANDOFF.md`에 검사한 파일 이름이 없다. 최신 HWPX·PDF, 남은 일, 다음 작업을 적은 뒤 보고한다. 다음 대화가 이 기록에서 이어진다.

고칠 수 없는 항목은 `waivers=[{rule, target, reason}]`으로 넘기고 보고에도 그대로 적는다. 결과에 `waivable: true`로 표시된 항목만 넘길 수 있다. `rule`과 `target`은 결과에서 그대로 옮긴다. `target`에 그 글이나 표 번호가 들어 있어 면제는 그 항목이나 그 표에만 미친다. 쪽 배치 항목에는 쪽 번호와 갈린 글자가 함께 들어 있어 같은 쪽의 다른 지적은 남는다. 적용되지 않은 면제는 이유와 함께 `waivers_ignored`에 남는다. 표시가 있어도 넘기는 것은 다음 경우뿐이다.

- 양식의 칸 때문에 고칠 수 없는 배치·표시 항목
- 규칙이 잘못 짚은 것이 분명한 표시·수치 항목(예: 제품 이름에 든 `OO`)
- 사용자가 그림을 설계만 하기로 정한 2-2 구획(`section22_block_without_figure`)
- 공고나 협약에 근거가 있는 `claimed_cost_missing`, `indirect_over_cap`
- 한글이 없는 PC라 만들지 못한 PDF와 그림(`pdf_not_audited`, `section22_block_without_figure`). 이때는 쪽을 확인하지 못했다고 적는다.

과업 카드, 시편·데이터 수량, 사업비 합계는 넘길 수 없다.

`passed`는 적힌 사실이 자료와 같다는 뜻도, 쪽을 모두 읽었다는 뜻도, 기술이 맞다는 뜻도 아니다. 실적·인증·금액은 `sources/`의 원자료와 따로 대조한다.

## 반복 문장 찾기

건별 별첨을 채운 뒤 `proposal_audit_repetition`으로 복사한 문장 후보를 본다. 행·열·병합 구조가 같은 표끼리 묶어 비교한다. `template`에 입력 전 양식을 주면 양식의 고정 문구를 뺀다.

| 결과 | 뜻 | 확인할 것 |
|---|---|---|
| `repeat_ratio` | 25자 이상 문장 가운데 두 개 이상의 표에 다시 나온 비율 | 합격 기준이 아니다. 묶음끼리, 또는 고치기 전후를 비교한다 |
| `copied_cell_ratio` | 같은 자리의 칸과 `similarity`(기본 0.8) 이상 비슷한 칸의 비율 | 같은 품목의 연차별 이름처럼 남아도 되는 칸이 들어 있다 |
| `repeated` | 반복 문장과 위치. 수치가 든 문장(`has_number`)이 앞에 온다 | 그 시험과 수량이 정말 그 연차의 일인지 본문과 대조한다 |
| `near_duplicates` | 같은 칸에서 이름만 조금 다른 문구 | 건별로 필요성과 용도를 다시 쓸지 정한다 |
| `review_notes` | `대조 완료`처럼 작성자 메모로 보이는 문장 | 계획 내용이 아니면 지운다 |

목록은 묶음마다 `max_items`개까지이고 전체 수는 `repeated_total`, `near_duplicates_total`, `review_notes_total`에 있다. 위치의 `para_index`는 `proposal_edit_hwpx`에 그대로 쓸 수 있다. 터미널에서는 저장소 폴더에서 이렇게 돌린다.

```powershell
.\.venv-mcp\Scripts\python.exe -m korea_rnd_mcp audit-repetition 'local\proposals\내과제\output\work.hwpx' --template 'local\proposals\내과제\sources\blank.hwpx'
```

## 한글을 쓰는 작업

`.hwp` 읽기, `proposal_insert_figures`, `proposal_convert_document`는 Windows의 한글을 자동으로 띄운다.

- 서버는 작업마다 별도 프로세스에서 한글을 열고 닫는다. 손으로 열어 둔 한글 창은 건드리지 않는다.
- 한글 작업은 이 PC에서 한 번에 하나씩 돈다. 다른 대화의 작업이 돌고 있으면 끝나기를 기다리고, 시간 한도의 절반(기본 300초)이 지나면 `Another session on this PC is using Hancom`이라고 알린다. 그 작업이 끝난 뒤 같은 호출을 다시 한다. 키트가 아닌 프로그램으로 한글을 자동화하는 작업과는 함께 돌리지 않는다. 한글은 자동화를 요청한 프로그램들에 같은 한글을 내주므로 문서가 서로 바뀔 수 있다.
- 작업 하나의 시간 한도는 기본 600초이고 차례를 기다린 시간도 든다. 한도를 넘기면 그 작업이 띄운 한글을 끝내고 `timed out`이라고 알린다. 클라이언트를 닫은 뒤에 남은 작업도 이 시간 안에 끝난다.
- 한 과제는 한 번에 한 대화에서만 다룬다. 두 대화가 같은 과제에 자료를 넣으면 `PROJECT_STATE.json`의 기록이 빠질 수 있다.
- 처음에는 작은 복사본으로 확인한다. 보안 확인 창이나 설치 환경 때문에 멈출 수 있다.
- `Hancom closed or crashed`로 끝나면 한글이 작업 도중 꺼진 것이다. 저장된 파일은 없으니 같은 호출을 다시 한다.
- 결과에 `warning`이 있으면 파일은 저장됐지만 한글이 늦게 닫혔거나 중간에 멈춘 것이다. 남은 `Hwp.exe`를 끝내고 파일을 다시 열어 확인한다. 작업 폴더(`korea-rnd-convert-…`)가 남았다고 하면 한글을 끝낸 뒤 지운다.
