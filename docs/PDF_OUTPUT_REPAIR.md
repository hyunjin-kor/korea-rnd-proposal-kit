# 원형을 유지한 PDF 출력·페이지 조합

차례: 1. 같은 원고에서 출력 복사본을 만든다 · 2. 물리 장과 논리 쪽을 대응한다 · 3. 명시적 대응표로 조합한다 · 4. 최종 출력과 한글 원고를 각각 검수한다

한글에서는 표가 온전한데 PDF의 마지막 열이나 계속쪽이 사라질 때 적용합니다. 먼저 [한글 작업](HWP_WORKFLOW.md)의 작은 입력 시험으로 문서 자체의 조판 문제인지 출력 경로의 문제인지 구분합니다. 정상적으로 한 번에 출력된다면 이 절차를 사용할 필요가 없습니다.

가로로 놓인 쪽에서 오른쪽 열이 빠지는 것은 원인이 알려져 있습니다. 한글(한컴오피스 2024, 13.0.0.564)은 PDF를 만들 때 종이 왼쪽 끝에서 약 20 cm를 넘은 자리에서 시작하는 표 칸을 테두리째 그리지 않습니다. 모아찍기뿐 아니라 단쪽 출력에서도 그렇습니다. `proposal_convert_document`는 단쪽 문서에 이런 쪽이 있으면 배율을 낮춰 한 번 더 인쇄하고, 빠진 칸이 나온 쪽을 원래 크기와 자리로 되돌려 끼웁니다. 두 출력을 겹쳐 봐서 첫 출력에 있던 것이 쪽 번호까지 모두 그대로일 때만 바꿉니다. 결과의 `restored_pages`에 든 쪽은 눈으로 확인하면 됩니다. 되살리지 못한 쪽은 `wide_pages_note`가 이유와 할 일을 알려 줍니다. 한글은 같은 문서도 매번 똑같이 인쇄하지는 않습니다. 한 번 더 변환하라고 하면(`Convert the document once more`) 새 파일로 다시 변환하고, 시간이 모자랐다고 하면 [시간 한도를 늘려](MCP.md#문제가-생기면) 다시 변환합니다. 아래 절차는 그래도 되살리지 못했거나 다른 곳이 잘렸을 때 씁니다.

이 도구는 **검수한 쪽을 명시적으로 선택해 모으는 보조 수단**입니다. 어느 출력이 정상인지, 모아찍기의 쪽 순서가 무엇인지, 어느 좌표를 잘라야 하는지는 자동 판단하지 않습니다. 표의 선·글자·수치를 PDF에 다시 그려 결함을 감추지 않습니다.

## 1. 같은 원고에서 출력 복사본을 만든다

1. 최종 원고를 HWP로 저장하고 다시 HWPX로 변환합니다. 이 재개방본의 파일명·SHA256·논리 쪽 수를 기록합니다. 최초 원본 양식과 완성 HWP는 그대로 둡니다.
2. 원본 인쇄 설정으로 PDF를 출력합니다. 표의 첫·계속·마지막 쪽과 모든 의미 열이 온전한지 확인합니다.
3. 출력 결함이 있으면 같은 재개방 HWPX에서 설정만 다른 복사본을 만듭니다. 폰트·표 너비·용지 방향을 함께 바꾸지 않습니다.

설치 때 만든 Python을 사용합니다. 아래 경로는 자신의 과제 폴더로 바꿉니다. 출력 파일은 새 이름이어야 합니다.

```powershell
$python = '.\.venv-mcp\Scripts\python.exe'
$source = 'local\proposals\내과제\output\reopened.hwpx'
$digest = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
& $python -m korea_rnd_mcp.pdf_output prepare-print-copy $source 'local\proposals\내과제\output\print0.hwpx' --method 0 --expected-sha256 $digest
& $python -m korea_rnd_mcp.pdf_output prepare-print-copy $source 'local\proposals\내과제\output\print4.hwpx' --method 4 --expected-sha256 $digest
```

`0`은 자동 인쇄, `4`는 2쪽 모아찍기입니다. 한컴의 공식 개발자 답변에 제시된 값이며, 같은 답변은 한글 버전에 따라 PDF 저장에 인쇄 옵션이 반영되는 차이도 설명합니다. 실제 설치본에서 이 설정이 어떤 출력으로 이어지는지 작은 파일로 확인합니다. ([한컴 인쇄 방식과 PDF 저장 안내](https://forum.developer.hancom.com/t/saveas-pdf/1670/2))

MCP가 연결되어 있으면 같은 동작을 `proposal_prepare_print_copy`(인수 `source`, `output`, `method`, `expected_sha256`)로 수행합니다. 셸 없이도 단쪽 복사본을 만들 수 있습니다. `prepare-print-copy`는 HWPX의 `settings.xml`에 이미 있는 하나의 `PrintMethod` 값만 변경합니다. 나머지 ZIP 항목의 내용은 보존하고 입력 해시·기존값·새 값·출력 해시를 반환합니다. 설정이 없거나 여러 개이거나 지원하지 않는 직렬화이면 거부합니다. 이때 설정을 임의로 새로 넣지 말고 한글에서 **파일 → 인쇄 → 기본 → 인쇄 방식**을 확인한 복사본으로 진행합니다. ([한컴 인쇄 설정](https://help.hancom.com/hoffice120/ko-KR/Hwp/file/print/print_general.htm))

각 복사본을 `proposal_convert_document`로 별도 PDF에 저장합니다. 예: `source="내과제/output/print0.hwpx", output="내과제/output/print0.pdf", format="pdf"`. 경로는 MCP 작업 폴더 기준입니다. 이 단계는 실제 한글을 사용하며, 복사본 제작 성공만으로 PDF 출력 성공을 보고하지 않습니다. 원본 설정 파일도 별도로 유지합니다.

## 2. 물리 장과 논리 쪽을 대응한다

`proposal_inspect_document`로 각 PDF의 해시·물리 장수·텍스트를 읽고 `proposal_render_pdf`로 실제 장을 확인합니다. 모아찍기 한 장 안의 좌/우·상/하 슬롯을 모두 확대합니다. 좌표·크기·회전은 아래 명령으로 읽습니다.

```powershell
& $python -m korea_rnd_mcp.pdf_output inspect-pages 'local\proposals\내과제\output\print4.pdf'
```

각 논리 쪽마다 다음을 기록합니다.

| 기록 | 확인 방법 |
|---|---|
| 논리 순번 | 표지부터 연속 번호. 인쇄된 쪽번호가 다시 시작되어도 순번은 계속 증가 |
| 쪽 식별 | 상위 절·표명·첫 문장·마지막 행·인쇄 쪽번호의 조합 |
| 출력 경로·물리 장·슬롯 | 실제 보이는 위치를 기록. `물리 장 × 2` 공식만으로 결정하지 않음 |
| 선택 이유 | 예: 자동 인쇄에서 소계 열이 잘렸고 모아찍기의 같은 쪽에서 전 열이 확인됨 |
| 선택 범위 | 전체 장 또는 확인한 사각형 좌표. 여백·쪽번호·각주도 포함 |
| 최종 크기 | 원고의 실제 논리 용지 크기. 모아찍기 PDF의 크기로 추정하지 않음 |

양쪽 출력의 쪽 순서·첫/끝 행이 다르면 페이지 조합을 진행하지 않습니다. 서로 다른 원고나 재조판 결과를 섞지 말고 원인부터 해결합니다. 쪽번호가 없거나 반복되는 곳은 제목·문장·행으로 식별합니다. 필요한 텍스트나 열이 어떤 출력에도 없으면 이 도구로 복구할 수 없습니다.

## 3. 명시적 대응표로 조합한다

과제의 `output/compose-plan.json`에 아래 형식으로 **최종 논리 쪽 전부**를 나열합니다. `sources.path`는 이 JSON 파일 기준 경로이며 각 파일의 실제 해시·장수를 적습니다. 예시의 값과 좌표는 설명용이며 다른 문서에 복사하지 않습니다.

```json
{
  "sources": {
    "automatic": {"path": "print0.pdf", "sha256": "실제 SHA256 64자리", "pages": 2},
    "paired": {"path": "print4.pdf", "sha256": "실제 SHA256 64자리", "pages": 1}
  },
  "expected_pages": 2,
  "pages": [
    {
      "logical_page": 1,
      "source": "automatic", "page": 1,
      "identity": "표지 / 과제명과 제출일",
      "reason": "자동 인쇄에서 표지 전 항목 확인",
      "expected_text": ["연구개발계획서"]
    },
    {
      "logical_page": 2,
      "source": "paired", "page": 1,
      "crop": [300, 0, 600, 400],
      "output_size": [600, 800],
      "identity": "평가방법 표 / 마지막 열 평가환경",
      "reason": "자동 인쇄의 마지막 열 누락, 모아찍기 오른쪽 슬롯의 전 열 확인",
      "expected_text": ["평가환경", "시료 수"]
    }
  ]
}
```

- `logical_page`는 1부터 빠짐없이 순서대로 적습니다. `page`는 **선택한 원본 PDF의 1부터 시작하는 물리 장 번호**입니다. `expected_pages`는 최종 전체 쪽 수입니다.
- `crop`은 PDF 좌표 `[왼쪽, 아래, 오른쪽, 위]`입니다. 원점은 **왼쪽 아래**, 단위는 포인트(72포인트=1인치)입니다. 화면의 왼쪽 위 기준 좌표와 섞지 않습니다. 화면 좌표의 위/아래가 `y0/y1`이고 PDF 높이가 `H`라면 아래=`H-y1`, 위=`H-y0`입니다. PDF의 실제 MediaBox/CropBox 원점도 확인합니다.
- `crop`을 생략하면 물리 장 전체를 가져옵니다. `output_size`를 지정하면 비율을 유지하여 가운데 배치합니다. 생략 시 잘라낸 영역의 크기를 사용하므로 모아찍기 슬롯을 원래 용지 크기로 복원하려면 실제 논리 용지 크기를 적습니다.
- 잘라내기·확대는 회전 속성이 0인 정적 출력 PDF에 한정합니다. 회전된 페이지나 주석이 있는 쪽은 거부하므로 정상 방향으로 다시 출력합니다. 문서 서명·책갈피·양식 필드 보존 도구로 사용하지 않습니다.
- `expected_text`에는 해당 영역에서 실제 추출되는 서로 구별되는 문구를 적습니다. 소스 영역과 저장 후 최종 페이지에서 확인합니다. 스캔처럼 텍스트가 없으면 `[]`를 쓰고 식별·검수 기록에 이미지 대조를 남깁니다. 이 문구가 나왔다는 것만으로 나머지 열이 온전하다고 판단하지 않습니다.

```powershell
& $python -m korea_rnd_mcp.pdf_output compose 'local\proposals\내과제\output\compose-plan.json' 'local\proposals\내과제\output\review-pages.pdf'
```

기존 `pypdfium2`를 사용하므로 추가 라이브러리는 필요 없습니다. 원본 페이지를 벡터로 복사·자르기·균등 확대하며 글자나 표를 재작성하지 않습니다. 입력 해시·장수·명시적 쪽 순서·범위·`expected_text`를 확인하고, 새 출력 PDF를 다시 열어 장수·크기·`expected_text`를 대조합니다. 원본은 덮어쓰지 않습니다. PDF 자르기는 화면의 가림이며 비밀정보 삭제 기능이 아닙니다. 잘라낸 반대 슬롯의 내용이 내부에 남을 수 있습니다.

출력 옆의 `review-pages.pdf.json`에는 입력/출력 해시와 실제 대응표가 남습니다. `visual_review`는 항상 `pending`으로 기록됩니다. 도구 실행이 시각검수 완료를 뜻하지 않기 때문입니다. API 동작 근거: [PDFium 페이지 변환·클리핑](https://pdfium.googlesource.com/pdfium/+/refs/heads/main/public/fpdf_transformpage.h), [pypdfium2 페이지 복사](https://pypdfium2.readthedocs.io/en/stable/python_api.html).

## 4. 최종 출력과 한글 원고를 각각 검수한다

전체 쪽을 보기 전에 다음 명령으로 후보를 찾아 먼저 확인합니다. PDF를 읽기만 하며 아무것도 고치지 않습니다. MCP에서는 `proposal_audit_layout(path, sparse_threshold)`이 같은 결과를 돌려줍니다.

```powershell
& $python -m korea_rnd_mcp.pdf_output audit-layout 'local\proposals\내과제\output\final.pdf' --sparse-threshold 0.6
```

| `kind` | 뜻 | 확인할 것 |
|---|---|---|
| `page_end_heading` | 쪽의 마지막 본문 줄이 제목처럼 보임. 다음 쪽 첫 줄을 함께 표시 | 제목과 첫 내용이 갈라졌는지. [제목 고립 수정](HWP_BLOCK_EDITING.md) 적용 |
| `table_cut_at_page_end` | 표가 종이 맨 끝까지 그려짐 | 그 아래 행이 인쇄되지 않고 사라졌는지. [쪽을 넘는 표](MCP_TOOLS.md#표-행과-칸)처럼 나누고 다시 출력 |
| `split_number` | 같은 칸에서 금액·연도·날짜가 숫자 중간에 갈라짐. 예: `400,00 / 0`, `201 / 2`, `202 / 8.0 / 6` | 표 구조를 유지한 채 입력 표현과 셀 안쪽 여백으로 해결되는지 |
| `split_token` | 번호·주소·이름이 중간에 갈라짐 | 줄바꿈 위치나 셀 안쪽 여백으로 해결되는지 |
| `tiny_text` | 6pt보다 작게 보이는 글자 | 글자 크기·장평이 잘못 적용된 칸인지 |
| `blank_page` | 본문이 거의 없는 쪽 | 불필요한 쪽 나눔이나 빈 문단인지 |
| `sparse_page` | 본문 영역 아래쪽의 빈 비율이 기준 이상. 표·그림도 그려진 표시로 계산 | 공식 양식의 강제 쪽 나눔인지, 고칠 수 있는 조각 쪽인지 |

후보는 글자 위치와 그려진 표시로 추정한 값입니다. 빈 쪽은 절의 끝이나 원본의 쪽 나눔일 수 있어 결함이 아닐 수 있습니다. 반대로 후보가 없어도 문장이 쪽을 넘어가며 생긴 어색함, 표 안의 긴 명칭 줄바꿈, 겹침, 잘림은 잡지 못합니다. 결과의 `visual_review`는 항상 `pending`입니다. 머리글이나 쪽번호 위치가 달라 잘못 읽으면 `--top-margin`, `--bottom-margin`을 쪽 높이 비율로 지정합니다.

최종 PDF **모든 쪽**을 렌더링해 잘림·빈 슬롯·중복·누락·회전·한글 글자·표의 마지막 의미 열·그림·각주를 확인합니다. 소스에서 선택한 슬롯과 최종 쪽을 실제 크기로 비교합니다. 제목·표 전환과 목차의 쪽도 다시 대조합니다. 검수 보고서에 확인한 쪽, 남은 결함, 수정 후 재출력 범위를 적습니다.

HWP/HWPX의 실제 재개방·조판 검수와 PDF 조합 검수를 별도로 기록합니다. 정상 PDF를 만들었다고 한글 원고의 표 고립이나 페이지 흐름까지 고쳐졌다고 보고하지 않습니다. 제출 형식이 PDF일 때도 공고의 용지·쪽수·파일 규정을 최종 파일에 적용합니다.
