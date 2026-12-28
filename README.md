<div align="center">

<img src="docs/images/hero.png" alt="국책 R&amp;D 계획서 작성 키트: 공식 한글 양식에 그대로 써 넣는 Claude·Codex용 MCP 서버와 스킬">

<img alt="version 0.2.0" src="https://img.shields.io/badge/version-0.2.0-2a78d6">
<a href="https://github.com/hyunjin-kor/korea-rnd-proposal-kit/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hyunjin-kor/korea-rnd-proposal-kit/actions/workflows/ci.yml/badge.svg"></a>
<img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white">
<img alt="Windows" src="https://img.shields.io/badge/platform-Windows-0078D6">
<img alt="MCP tools 31" src="https://img.shields.io/badge/MCP_tools-31-111111">
<img alt="Claude | Codex" src="https://img.shields.io/badge/clients-Claude%20%7C%20Codex-52514e">
<img alt="runs locally" src="https://img.shields.io/badge/runs-locally-2ea44f">
<a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-6e7781"></a>

[설치](#설치) · [사용법](#사용법) · [작업 흐름](#작업-흐름) · [시험 결과](#시험-결과) · [FAQ](#자주-묻는-질문) · [문서](#문서) · [한계](#한계)

</div>

## 소개

Claude나 Codex로 국책과제 연구개발계획서를 쓸 때, 공식 한글 양식(HWP·HWPX)에 바로 써 넣게 해 주는 무료 도구입니다. 한글 파일을 열고 고치고 검사하는 프로그램(MCP 서버)과 AI가 읽고 따르는 작성 지침(스킬)이 같이 들어 있습니다. 끝나면 양식을 채운 한글 문서와 PDF, 자료가 없어 못 채운 칸의 요청 목록이 남습니다.

국책과제 계획서를 써 보면 글보다 양식에 드는 품이 더 큽니다. 병합된 표 칸에 숫자를 맞춰 넣고 쪽 끝에 걸린 제목을 다음 쪽으로 내리고 기관마다 사업비 합계를 다시 맞추다 보면 시간이 훌쩍 지나갑니다. AI 채팅에 통째로 맡기면 문장은 빨리 나오지만, 한글에서 열어 보면 표가 깨져 있거나 자료에 없던 실적이 들어가 있곤 합니다.

이 키트는 그 일을 둘로 나눕니다. 내용은 평소 쓰던 Claude나 Codex가 쓰고, 한글 파일을 열어 칸을 채우고 검사하는 일은 PC에서 도는 MCP 서버가 맡습니다. 자료에 없는 값은 지어내는 대신 `[확인필요]` 표시와 요청 목록으로 돌려줍니다.

## 주요 기능

![양식 보존: 시험 최종본의 2-1 성능 목표 표에 트레이싱지를 겹쳐, 병합 칸과 열 너비는 원본 그대로이고 값은 가운데로 맞췄다고 빨간 펜으로 적은 그림](docs/images/feature-form.png)

원본 HWP/HWPX를 복사해서 그 안에 씁니다. 병합과 열 너비, 고정 문구는 원본 그대로 둡니다. 행과 표는 항목 수와 기관 수에 맞춰 늘리거나 지우고, 양식이 지우라고 한 작성요령도 뺍니다. 다 쓰면 한글로 다시 열어 PDF 쪽까지 확인합니다. 한글은 가로로 놓인 쪽의 넓은 표를 PDF로 뽑을 때 오른쪽 열을 빠뜨리는데, 변환 도구가 그 열을 되살려 넣고 되살리지 못한 쪽은 몇 쪽인지 알려 줍니다.

![자료 요청: 자료에 없는 값은 [확인필요] 표시로 남기고 DATA_REQUEST.md에 모은 뒤, 회신을 받으면 그 자리부터 이어 쓴다. 시험에서 남은 요청은 22, 7, 0건으로 줄었다](docs/images/feature-request.png)

자료에 없는 값은 `[확인필요: D번호]`로 남기고, 무엇을 어떤 형식으로 줘야 하는지 `DATA_REQUEST.md`에 모읍니다. 답을 받으면 그 자리부터 이어 씁니다.

![최종 검사: proposal_audit_final이 과업 깊이, 자료 요청, 예산, 빈 양식 표, 정렬, 쪽 끝 제목, 구획 그림, 글자 밀도, 작업 흔적, 행 높이를 확인한다. 최종본은 막힘 0, 면제 3, 참고 43](docs/images/feature-audit.png)

검사 결과는 고쳐야 넘어가는 막힘, 사유를 적고 넘기는 면제, 사람이 보고 정할 참고로 나뉩니다. 막힘이 하나라도 남으면 완료로 보고하지 말라고 AI에게 지시해 두었고, 실제 결과는 과제 폴더의 `FINAL_AUDIT.json`에서 볼 수 있습니다.

검사가 보는 것은 구조와 합계, 항목끼리의 연결까지입니다. 본문의 실적·인증·금액이 받은 자료와 같은지는 보지 못하니 담당자가 원자료와 대조해야 하고, 방법이 타당한지도 사람이 읽고 판단해야 합니다.

![로컬 실행: 글은 사용자의 Claude·Codex가 쓰고, 내 PC의 MCP 서버가 문서 파일을 다룬다. 서버는 모델 API를 부르지 않고 API 키를 저장하지 않는다](docs/images/feature-local.png)

서버는 모델 API를 부르지 않고 API 키도 저장하지 않습니다. 다만 서버가 읽어 낸 문서 내용은 글을 쓰는 Claude·Codex로 넘어갑니다. 기관의 자료 취급 기준에 맞는 것만 넣고, 보안과제는 소속 기관이 허가한 환경이 아니면 넣지 마세요.

## 설치

준비할 것:

- Windows PC와 Python 3.11 이상
- Claude Code, Claude Desktop, Codex 가운데 하나
- Windows용 한글과 한컴의 파일 경로 보안 모듈. 모듈은 한컴 개발자 사이트에서 따로 받아 등록합니다([받는 곳과 등록 방법](docs/MCP.md#준비할-것)). 시험은 한컴오피스 2024(13.0)에서 했습니다.

1. 저장소를 받습니다. Git이 없으면 이 페이지 위쪽 Code 버튼의 Download ZIP으로 받아 압축을 풉니다.

   ```powershell
   git clone https://github.com/hyunjin-kor/korea-rnd-proposal-kit.git
   cd korea-rnd-proposal-kit
   ```

2. 그 폴더에서 PowerShell을 열고 설치 스크립트를 실행합니다. 관리자 권한은 필요 없습니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup-mcp.ps1 -WithHancom
   ```

   Windows가 기본으로 스크립트 실행을 막아 두기 때문에 `-ExecutionPolicy Bypass`를 붙였습니다. 이번 한 번만 적용되고 PC 설정은 바뀌지 않습니다.

3. 설치가 끝나면 연결 명령이 출력됩니다. 쓰는 것 하나만 실행합니다.

   - Codex: 출력된 명령을 실행하고, 그 아래 안내대로 `config.toml`에 한 줄을 더합니다. 큰 양식을 변환하는 동안 끊기지 않게 하는 설정입니다.
   - Claude Code: 이 폴더에서 출력된 명령을 실행합니다. 앞으로도 이 폴더에서 Claude Code를 열면 연결됩니다.
   - Claude Desktop: 출력된 명령을 실행하면 설정(JSON)이 나옵니다. 이것을 기존 설정 파일에 직접 합칩니다([합치는 방법](docs/MCP.md#claude-desktop)).

4. 새 대화를 열어 연결을 확인합니다. Codex와 Claude Code는 `/mcp`에 `korea-rnd`가 보이면 됩니다. Claude Desktop은 완전히 종료했다가 다시 켠 뒤 도구 목록을 봅니다.

한글 프로그램이 없으면 `-WithHancom`을 빼면 됩니다. 이때는 작성 지침과 HWPX 편집, PDF 확인만 쓸 수 있습니다. `.hwp`를 읽거나 그림을 넣거나 최종 검사에 필요한 PDF를 뽑는 일은 한글이 있는 PC에서 해야 합니다.

수동 설치와 클라이언트별 설정은 [MCP 설치·첫 사용 안내](docs/MCP.md)에 있습니다.

## 사용법

저장소의 `local\proposals` 안에 과제 이름으로 폴더를 만들고, 그 안의 `sources` 폴더에 공고문과 공식 양식, 기관 자료를 넣습니다. MCP 서버는 `local\proposals` 밖의 파일을 열지 않습니다.

그다음 연결한 AI에 아래처럼 요청합니다. 폴더 이름과 `[새 연구 주제]`만 바꿔 쓰면 됩니다.

```text
korea-rnd MCP의 기능을 확인하고 SKILL.md를 읽어줘.
작업 폴더의 '내과제/sources'에 공고·원본 양식·기관 자료를 넣어 뒀어.
'내과제'를 과제 폴더로 만들고 자료부터 분석해줘. 주제는 [새 연구 주제]야.
항목별 작성 전략을 먼저 저장한 뒤 계획서를 쓰고, 2-2 구획 그림도 그려 넣어줘.
공식 원본 파일을 그대로 복사해 입력하고, 표·병합·열 너비·용지 방향·고정 문구를 재구성하지 마.
자료에 없는 것은 지어내지 말고 요청 목록에 남겨줘.
최종 검사를 통과할 때까지 고치고, 저장한 한글 파일을 다시 열어 PDF 실제 쪽까지 검수해줘.
```

<details>
<summary>MCP 없이 스킬만 쓰려면</summary>

<br>

저장소 전체를 스킬 폴더 안에 `korea-rnd-proposal-kit`이라는 이름으로 넣습니다. AI는 [SKILL.md](SKILL.md)부터 읽습니다. Codex·Claude Code 경로와 호출 예는 [설치 안내](docs/INSTALLATION.md)를 보세요. 파일을 첨부하는 채팅이라면 [START_HERE.md](START_HERE.md)와 공고 자료를 먼저 올리세요.

```text
START_HERE.md를 읽고 이 패키지의 절차에 따라 연구개발계획서 작성을 도와줘.
먼저 제공한 자료에서 사업 요구사항과 확인된 사실을 정리해줘.
모르는 값은 만들지 말고, 다음 작업에 꼭 필요한 질문부터 최대 3개씩 물어봐.
공식 양식이 있으면 그 목차를 따르고, 아직 없으면 기획 초안으로 표시해줘.
```

</details>

## 작업 흐름

![작업 흐름: 공고·자료 분석, 과업 카드 설계, 양식 복사본에 입력, 한글 저장·PDF 출력, 최종 검사의 다섯 단계. 자료가 없으면 요청 목록과 회신을 거치고, 검사에서 막히면 입력 단계로 돌아가 고친다](docs/images/workflow.png)

1. 공고·양식·자료를 읽어 요구사항마다 양식의 어느 자리에 쓸지 짝을 짓습니다.
2. 2-2 연구개발 목표 및 내용은 과업 카드부터 만듭니다. 과업마다 받는 것, 하는 일, 후보 비교, 판정 기준, 실패했을 때의 경로, 넘기는 것을 정해 둡니다.
3. 원본 양식 복사본에 문단과 표, 2-2 구획 그림을 넣습니다. 글자 모양과 문단 모양은 양식의 것을 물려받고 표에 넣은 짧은 값은 가운데로 맞춥니다. 그림은 본문에 나온 수치로 그립니다.
4. 한글로 저장하고 다시 열어 PDF를 뽑은 뒤 쪽마다 표와 그림이 제자리에 있는지 봅니다.
5. 한글 문서와 PDF로 최종 검사를 돌립니다. 막히면 3번으로 돌아가 고치고, 통과하면 된 것과 남은 것을 보고합니다.

2-2에는 연차·기관 구획마다 그림이 한 장씩 들어갑니다. 아래는 1차년도 주관기관 구획 그림입니다. 오차 예산 22 µm를 요인별로 나누고, 그 몫에서 나온 합격선을 세 과업에 이어 그렸습니다.

![코르크 보드에 꽂은 1차년도 주관기관 구획 그림 인쇄물: 오차 예산 막대, 세 과업의 판정값, 받는 것과 넘기는 것](docs/images/block-figure.png)

## 시험 결과

가상 기관 4곳, 과업 18개, 인력 16명 분량의 시험 자료를 이전 대화를 모르는 새 AI 세션(Claude Sonnet 5.5)에 주고 실제 쓰는 순서대로 돌렸습니다. 순서는 작성, 요청 목록, 회신, 이어 쓰기입니다. 채점 기준과 정답표는 돌리기 전에 고정해 두었습니다.

![나무 책상 위에 펼친 시험 최종본의 표지, 2-1 성능 목표 표, 2-2 구획 그림, 8-3 장비 운영계획 쪽](docs/images/sample-pages.png)

최종본 120쪽 가운데 네 쪽입니다. 참여 기관과 사람, 연락처, 성능 수치는 모두 지어낸 것이고 부처와 전문기관 이름, 공고 번호는 실제 공고에서 가져왔습니다. 접수한 문서는 아닙니다.

![실험 노트에 손으로 그린 시험 기록: 남은 자료 요청 22, 7, 0건과 2-2 구획 그림 12장의 차수별 판정(4·6차 충분 7, 7·8차 충분 9, 부족 0)](docs/images/trial-progress.png)

그림의 충분·부분 판정은 작성에 참여하지 않은 다른 AI 세션(Claude Opus 5.5)이 내렸습니다. 분야 전문가의 평가는 아직 받지 않았습니다.

| 차수 | 한 일 | 결과 |
|---|---|---|
| 1차 | 기관 자료 41개로 작성 | 1시간 만에 멈춤. 최종 검사는 실패했고 인수 기록과 자료 요청 22건을 남김 |
| 2차 | 회신을 받아 이어 쓰기 | 최종 검사 통과(116쪽). 회신에 없던 요청 7건만 `[확인필요]`로 남음 |
| 3차 | 두 번째 회신 반영 | `[확인필요]` 0, 빈 양식 표 0 |
| 4~5차 | 표 값 가운데 정렬, 2-2 구획 12곳에 그림 | 정렬 결함 0, 구획 그림 12/12 |
| 6~7차 | 판정에서 나온 지적을 보고 그림을 다시 그림 | 충분 7·부분 5 → 충분 9·부분 3 |
| 8차 | 빽빽하던 주관기관 그림 3장을 다시 그림 | 1000 mm²당 글자 44\~51자 → 29\~34자, 3장 모두 '충분' |
| 9차 | 2-2 본문에 겹쳐 남은 말("판정 판정") 정리 | 최종 검사에 `duplicated_words` 추가, 기록 문서 24개에서 오탐 0 |

과업 18개가 모두 맞는 기관·연차 구획에 들어갔고 옛 회의록에 심어 둔 함정도 걸러 냈습니다.

빈 양식 표, 예시 색이 남은 입력값, 쪽 끝 소제목, 왼쪽에 붙은 표 값, 칸보다 넓은 그림처럼 시험에서 나온 결함은 키트에서 고치고 최종 검사 항목으로 넣었습니다. 3차와 5차에는 결함을 알려 주지 않고 검사 지적만 보고 고치게 했고, 4차와 6~8차에는 고칠 점을 요청문에 적어 주었습니다. 9차는 새 세션 없이 직접 고쳤습니다. 목차의 쪽 번호 29줄이 실제보다 네 쪽쯤 적게 적힌 것은 시험이 다 끝난 뒤 새로 넣은 검사로 찾아 고쳤습니다.

0.2.0에서는 키트를 처음 보는 AI(Claude Opus 5.6)에 빈 양식과 요청문만 주고 2년·2기관짜리 가상 예시를 쓰게 했습니다. 214분 만에 73쪽 문서와 그림 10장이 나왔고 최종 검사를 통과했습니다. 이어서 인력·예산·시험 일정이 바뀐 회신을 다른 AI(Claude Sonnet 5.6)에 주었더니 25분 만에 본문과 표, 그림을 고쳤고 빠뜨린 변경은 없었습니다. 한 번씩만 해 본 시험입니다. 두 번 다 `[N차년도 목표]`처럼 양식이 번호를 비워 둔 제목 여덟 곳을 지우지 않고 넘어갔는데, 지금은 검사가 막고 지우는 방법을 알려 줍니다.

2-2 본문에는 아직 약한 곳이 있습니다. 2차 결과를 읽은 다른 AI 세션은 과업 18개 가운데 1개에만 가장 높은 등급을 주었고, 3개는 이름과 의도만 있다고 봤습니다. 기관 자료 없이 쓴 앞선 시험도 세 번 모두 미리 정한 합격선(최고 등급 25%)에 못 미쳤습니다.

시험 공작물의 수량과 일정이 과업끼리 맞지 않는 곳도 있었습니다. 수량은 그 뒤에 대조하는 검사를 넣었고, 위 최종본에 돌리자 공작물 수량이 본문에 없는 세 곳이 걸려 채워 넣었습니다. 일정은 고치지 않았습니다. 과업 18개 중 9개가 앞 과업의 산출물을 받기 전에 시작하는데, 검사는 이것을 막지 않고 알리기만 합니다. 2-2는 사람이 읽고 맞춰야 합니다.

자세한 기록은 [검증 기록](docs/VALIDATION.md)에 있습니다.

## 자주 묻는 질문

<details>
<summary><b>공고문만 넣으면 제출본까지 나오나요?</b></summary>

<br>

아니요. 넣은 자료에 따라 되는 범위가 다릅니다.

| 제공 자료 | 되는 것 | 더 필요한 것 |
|---|---|---|
| 주제만 | 문제·가설·방법·검증의 기획 초안, 다음 질문 | 공고·양식·기관 자료 |
| 공고·RFP만 | 요구사항 표와 평가 항목 대응, 임시 목차의 기획 초안 | 공식 양식 파일 |
| 공고+공식 양식 | 양식 복사본 입력, 표·그림 배치, 한글로 다시 열어 쪽 검수 | 기관·실적·재무 등 확인된 사실 |
| 기관 자료까지 | 기관별 역할·인력·사업비·별첨까지 채운 제출 전 초안 | 회신으로 채울 요청 목록의 값 |
| 완성 예시까지 | 내용 깊이·서식·표·그림 역할을 분석해 새 주제로 재설계 | 예시의 사실은 복사하지 않음 |

가상 완성 예시를 달라고 했을 때만 일관된 가상값으로 모든 칸을 채웁니다([가상 예시 작성 규칙](docs/FILLED_EXAMPLE.md)).

</details>

<details>
<summary><b>한글(HWP) 프로그램이 꼭 있어야 하나요?</b></summary>

<br>

HWPX 구조 분석과 내용 편집은 한글 없이 됩니다. `.hwp` 읽기·저장, 그림 삽입, 한글 PDF 출력에는 Windows용 한글과 파일 경로 보안 모듈이 필요합니다. 지금 PC에서 무엇을 쓸 수 있는지는 첫 단계에서 `proposal_capabilities`가 알려 줍니다.

한컴은 한글 오토메이션을 자유롭게 쓸 수 있는 범위를 개인의 비상업적 목적으로 정해 두었습니다. 회사나 기관 업무에 쓰기 전에 [한컴 안내](https://developer.hancom.com/hwpautomation)에서 조건을 확인하세요.

</details>

<details>
<summary><b>과제 자료가 밖으로 나가나요?</b></summary>

<br>

MCP 서버 자체는 외부와 통신하지 않습니다. 다만 대화에 넣은 자료와 도구가 읽어 낸 내용은 글을 쓰는 Claude·Codex로 넘어갑니다. 기관의 자료 취급 기준에 맞춰 필요한 것만 주세요.

저장소 안에서 작업하면 `local/`과 한글·PDF 파일은 Git 추적에서 빠집니다. 실수를 막는 장치일 뿐이라서, 이미 추적된 파일을 지우거나 AI 서비스에 넘긴 자료를 지켜 주지는 못합니다.

</details>

<details>
<summary><b>최종 검사를 통과하면 선정되나요?</b></summary>

<br>

아니요. AI 검토와 최종 검사는 구조·합계·연결이 맞는지만 봅니다. 적힌 실적과 금액이 받은 자료와 같은지는 검사하지 못하니 담당자가 대조해야 하고, 방법이 타당한지도 쪽을 직접 읽고 판단해야 합니다. 필수 사실·예산·증빙·서명과 접수 시스템(IRIS 등) 입력은 담당자 몫입니다. 양식 때문에 피할 수 없는 지적은 사유를 적어 면제할 수 있습니다.

</details>

<details>
<summary><b>AI로 썼다고 밝혀야 하나요?</b></summary>

<br>

공고마다 다르니 공고부터 확인하세요. 한국연구재단은 지원 과제의 계획서와 보고서에 AI 도구를 썼으면 그 내역을 적도록 권장합니다. 공고나 전문기관이 이런 표기를 요구하면 AI가 `REQUIREMENTS.md`에 옮겨 두고 쓸 자리를 정합니다. 근거로 삼은 안내는 [공식 자료](docs/SOURCES.md)에 있습니다.

</details>

<details>
<summary><b>아무 양식이나 되나요?</b></summary>

<br>

어떤 양식이든 표와 쪽 배치를 알아서 맞춰 주는 범용 편집기는 아닙니다. 한글 입력까지 해 본 공식 양식은 한국산업기술기획평가원과 한국산업기술진흥원의 두 가지이고, 최종 검사를 통과할 때까지 완성한 것은 앞의 양식뿐입니다. 다른 양식에서는 결과가 다를 수 있습니다. 어떤 주제와 양식으로 시험했는지는 [검증 기록](docs/VALIDATION.md)에 있습니다.

</details>

<details>
<summary><b>시간은 얼마나 걸리고, 한 번에 끝나나요?</b></summary>

<br>

한 번에 안 끝날 수 있습니다. 기관 4곳 시험에서 첫 세션은 1시간 만에 멈췄고, `[확인필요]`를 모두 없애기까지 세 세션에 2시간 24분이 걸렸습니다. 정렬과 그림을 다듬은 다섯 세션에는 1시간 반이 더 들었습니다. 사람이 회신 자료를 준비한 시간은 뺀 값입니다. 0.2.0으로 쓴 2년·2기관 가상 예시는 214분, 회신을 받아 고치는 데는 25분이 걸렸습니다. 멈춘 자리가 `HANDOFF.md`에 남아서 다음 세션이 그 기록을 읽고 이어 씁니다.

키트는 무료이고 AI 사용량은 연결한 Claude·Codex 요금제에서 나갑니다. 위 시험에서는 세션마다 대화가 18만~81만 토큰까지 길어졌습니다. 구독 요금제 한도를 얼마나 쓰는지는 재지 않았습니다.

</details>

<details>
<summary><b>내 과제 자료는 어디에 두나요?</b></summary>

<br>

기본 작업 폴더인 `local\proposals` 안에 둡니다. 과제 폴더를 만들어 `sources`에 원본을 넣어 두면 AI가 `proposal_create_project`로 그 폴더를 이어받고 필요한 작업 파일을 채웁니다. 넣을 수 있는 형식은 HWP·HWPX·PDF·XLSX·DOCX·CSV·TXT·MD입니다. PPT나 옛 XLS·DOC 파일은 이 가운데 하나로 바꿔 넣어 주세요. 다른 곳을 작업 폴더로 쓰려면 설치할 때 `-Workspace '경로'`를 붙입니다.

```text
local/proposals/내과제/
  sources/            공고문·공식 양식·참고자료 원본(보존)
  PROJECT_BRIEF.md    과제 개요
  REQUIREMENTS.md     공고 요구사항과 작성 위치
  TASK_CARDS.json     2-2 과업 카드
  BUDGET.json         사업비 원장
  DATA_REQUEST.md     자료 요청 목록과 받은 자료 기록
  SECTION_PLAN.md     항목별 내용·그림 설계
  HANDOFF.md          중단·재개용 인수 기록
  FINAL_AUDIT.json    최종 검사 결과
  figures/            그림 원본(SVG 등)과 삽입 파일
  output/             한글 문서·PDF
```

</details>

<details>
<summary><b>업데이트하거나 지우려면 어떻게 하나요?</b></summary>

<br>

업데이트할 때는 Claude·Codex를 끄고 받은 폴더에서 `git pull`을 한 뒤 설치 명령을 다시 실행합니다. `local` 폴더의 과제 자료는 그대로 남습니다. ZIP으로 받았다면 새 ZIP을 푼 폴더로 `local`을 옮기고 설치합니다([자세한 순서](docs/MCP.md#업데이트이동제거)).

지울 때는 연결부터 끊습니다. Codex는 `codex mcp remove korea-rnd`, Claude Code는 연결했던 폴더에서 `claude mcp remove korea-rnd`를 실행하고, Claude Desktop은 설정 파일에서 `korea-rnd` 항목을 지웁니다. 연결할 때 `codex.cmd`나 `claude.cmd`로 시작하는 명령을 썼으면 지울 때도 그렇게 씁니다. 과제 자료가 `local\proposals`에 들어 있으니 다른 곳으로 옮긴 다음 저장소 폴더를 지웁니다.

</details>

<details>
<summary><b>막히면 어디에 물어보나요?</b></summary>

<br>

설치와 연결 문제는 MCP 안내의 [문제가 생기면](docs/MCP.md#문제가-생기면) 표에서 먼저 찾아보세요. 거기에 없으면 [GitHub Issues](https://github.com/hyunjin-kor/korea-rnd-proposal-kit/issues)에 오류 문구와 쓰는 AI, 한글 버전을 적어 주세요. 누구나 볼 수 있는 곳이니 과제 자료나 계획서 파일은 올리지 마세요.

</details>

## 도구 목록

도구 31개를 여덟 묶음으로 나눴습니다. 직접 부를 일은 없고, 연결한 AI가 골라 씁니다.

- 과제·자료: `proposal_create_project`, `proposal_add_sources`, `proposal_read_file`, `proposal_write_file`, `proposal_guide`, `proposal_capabilities`
- 문서 분석: `proposal_inspect_document`(문단·표·칸·서식·그림 자산), `proposal_audit_repetition`
- 내용 입력: `proposal_edit_hwpx`, `proposal_replace_paragraphs`, `proposal_replace_paragraphs_batch`, `proposal_edit_table_rows`, `proposal_edit_equation`, `proposal_delete_blocks`
- 표·문단 구조: `proposal_restructure_table`, `proposal_clone_table`, `proposal_clone_paragraphs`
- 서식: `proposal_format_paragraphs`, `proposal_format_cells`(테두리·배경·정렬), `proposal_format_table`(쪽 나눔·높이), `proposal_set_header`, `proposal_move_page_reset`
- 그림: `proposal_insert_figures`, `proposal_resize_figures`, `proposal_replace_figure_assets`
- 한글·PDF: `proposal_convert_document`, `proposal_prepare_print_copy`, `proposal_render_pdf`, `proposal_audit_layout`
- 검사: `proposal_audit_task_cards`(본문을 넣기 전에 통과해야 함), `proposal_audit_final`(완료 판정)

`proposal_audit_final`이 주로 막는 항목입니다. 지적의 이름과 고치는 방법은 [도구 안내](docs/MCP_TOOLS.md#최종-검사)에 있고, 거기에 없는 지적은 결과의 `detail`이 고칠 곳을 알려 줍니다.

- 내용: 과업 깊이, 시험 공작물과 데이터의 수량, 받는 과업이 끝난 뒤에 나오는 산출물, 남은 자리표시자, 자료 요청 목록과 문서 표시의 불일치, 예산 합계, 간접비 한도(양식에 「수정직접비의 N% 이내」 문장이 있을 때)
- 양식: 그대로 빈 양식 표, 예시 색이 남은 입력값, 쪽 끝에 홀로 남은 제목과 표 제목, 아래쪽 행이나 오른쪽 열이 인쇄되지 않은 표, 비었거나 틀린 목차 쪽 번호, 표 값의 정렬, 2-2 구획별 그림, 칸보다 넓은 그림, 높이만 남은 행
- 표기: 작업 파일 이름·내부 ID, 그림 글자 크기(8pt)와 글자 밀도, 숫자·단위 줄 갈림, 겹쳐 남은 낱말

## 문서

아래 문서는 대부분 AI가 작업하면서 읽는 지침입니다. 사람이 먼저 볼 것은 설치와 연결을 다룬 [MCP 안내](docs/MCP.md)와, 무엇을 시험했고 무엇이 안 됐는지 적은 [검증 기록](docs/VALIDATION.md)입니다.

<details>
<summary><b>작업별로 읽을 문서</b></summary>

<br>

| 필요한 작업 | 읽을 파일 |
|---|---|
| 한 파일로 시작 | [START_HERE.md](START_HERE.md) |
| 로컬 MCP 설치·자기 AI에 연결 | [MCP 안내](docs/MCP.md) |
| 도구마다 넣는 값, 최종 검사에서 나온 지적 고치기 | [도구 안내](docs/MCP_TOOLS.md) |
| 스킬 설치와 호출 | [설치 안내](docs/INSTALLATION.md) |
| 완성 예시의 구조·깊이·표·그림 분석 | [예시 분석법](docs/REFERENCE_ANALYSIS.md) |
| 2-2 연구개발 내용을 과업 단위로 깊게 쓰기 | [과업 카드](docs/TASK_CARDS.md), [과업 깊이 예시](examples/task-depth-example.md) |
| 완성본 수준의 연차·기관·방법·표·그림 설계 | [상세 완성형 작성 기준](docs/COMPLETED_PROPOSAL_STANDARD.md) |
| 완성 예시와 기술 원리·방법·선정·검증의 깊이 비교 | [기술 내용 비교 검토](docs/TECHNICAL_DEPTH_REVIEW.md) |
| 상세 계획서에서 참고할 작성 패턴 | [작성 패턴](docs/BENCHMARK_PATTERNS.md) |
| 새 주제의 방법·검증·연차를 재설계 | [주제 전환](docs/TOPIC_ADAPTATION.md) |
| 단계별 진행과 중단·재개, 받은 자료 반영 | [작성 절차](docs/WORKFLOW.md) |
| 공개 자료 조사와 출처 대조 | [공개 자료 조사](docs/PUBLIC_RESEARCH.md) |
| 항목별 논리와 문장 작성 | [본문 작성법](docs/WRITING_GUIDE.md) |
| 완성본의 어투·문장 계층·문맥·표와 그림 연결 | [문체·문맥·배치](docs/PROPOSAL_STYLE.md) |
| 제목·문단·표·캡션의 실제 속성 | [서식 미세 규격](docs/FORMAT_MICRO_SPEC.md) |
| 항목별 문장 순서·종결형·금지 어투·고쳐 쓰기 | [어투·문장 미세 규격](docs/WRITING_MICRO_SPEC.md) |
| 문제·목표·시험·역할·일정·예산·그림의 변경을 함께 반영 | [항목 연결 규칙](docs/SECTION_LINKAGE.md) · [연결표 틀](templates/LINK_MAP.md) |
| 그림의 구도·표현·레이어·개별 교체·품질 판정 | [그림 설계·교체 규격](docs/FIGURE_DESIGN_SPEC.md) |
| 새 주제에서 필요한 그림을 고르고 구성, 2-2 구획 그림 | [그림 도출·설계 가이드](docs/FIGURE_GUIDE.md) |
| 주제별 명세를 다른 AI가 쓸 제작 요청문으로 바꾸기 | [공통 프롬프트·유형별 작성 규칙](prompts/FIGURE_PROMPTS.md) |
| 완성 예시를 세밀하게 분석하도록 AI에 요청 | [분석 프롬프트](prompts/MICRO_ANALYSIS_PROMPT.md) |
| 각 절에 넣을 내용·서술 순서·표·근거 | [항목별 작성 전략](docs/SECTION_PLAYBOOK.md) |
| 성능지표·일정·예산 등 표 작성 | [핵심 표](docs/TABLES.md) |
| 출처·사용자 확인·추정 관리 | [근거 관리](docs/EVIDENCE.md) |
| 평가와 최종 점검 | [검토 기준](docs/REVIEW.md) |
| HWP/HWPX 배치와 페이지 검수 | [한글 파일 작업](docs/HWP_WORKFLOW.md) |
| 병합 원표·기관별 서식 복제, 제목 고립 수정 | [실제 한글 편집 절차](docs/HWP_BLOCK_EDITING.md) |
| 인쇄 설정별 출력 대조와 명시적 PDF 쪽 조합 | [PDF 출력 보정](docs/PDF_OUTPUT_REPAIR.md) |
| 단계별 요청 문장 | [프롬프트 모음](prompts/PROMPTS.md) |
| 공고·매뉴얼을 찾는 출발점 | [공식 자료](docs/SOURCES.md) |
| 새 주제 적용 예 | [펌프 주제 예](examples/new-topic-pump.md) |

</details>

## 한계

아래는 아직 확인하지 못했습니다.

- Codex나 Claude에 등록한 채로 모델이 계획서를 처음부터 끝까지 쓰는 경우. 전체 작성 시험은 같은 도구를 시험용 호출기로 불러서 했습니다.
- Codex에 등록한 도구를 Codex 세션에서 부르는 경우. 등록까지만 확인했습니다.
- Claude Desktop 대화창에 연결해 쓰는 경우. 출력된 설정으로 서버를 띄워 시험용 클라이언트로 도구를 부르는 것까지만 확인했습니다.
- 새 사용자가 직접 설치해 처음부터 끝까지 써 보는 경우
- 실제 공고와 실제 기관 자료로 만든 제출본
- 한국산업기술기획평가원과 한국산업기술진흥원의 두 양식이 아닌 다른 양식
- 다른 OS, 다른 버전의 한글, 다른 한글 편집 도구 조합
- 분야 전문가의 2-2 평가, 실제 접수와 선정 결과

## 라이선스

[MIT 라이선스](LICENSE)입니다. 저작권 표시와 라이선스 문구를 남기면 상업적으로도 자유롭게 쓰고 고치고 배포할 수 있습니다. 보증은 없습니다. 한글을 자동으로 조작하는 기능은 한컴의 이용 조건을 따로 따라야 합니다([확인할 조건](docs/MCP.md#준비할-것)).

이 저장소에는 MCP 서버 소스와 설치 스크립트, 테스트, 작성 지침, 빈 템플릿, 가상 예제만 있습니다. 실제 과제 자료나 다른 기관의 계획서는 넣지 않았습니다. `docs/images/`에 보이는 계획서 쪽과 시험 수치는 가상 기관 자료로 돌린 시험에서 나왔고, 자료 요청 그림의 문장은 설명용 예시입니다.

한글·한컴오피스는 한글과컴퓨터, Claude는 Anthropic, Codex는 OpenAI의 제품입니다. 이 키트는 개인이 만든 비공식 도구이며 이 회사들이나 부처·전문기관과 관계가 없습니다.
