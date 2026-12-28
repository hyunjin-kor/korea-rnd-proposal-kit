<div align="center">

<img src="docs/images/hero.png" alt="국책 R&amp;D 계획서 작성 키트: 공식 한글 양식에 그대로 써 넣는 Claude·Codex용 MCP 서버와 스킬">

<img alt="version 0.2.0" src="https://img.shields.io/badge/version-0.2.0-2a78d6">
<a href="https://github.com/hyunjin-kor/korea-rnd-proposal-kit/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/hyunjin-kor/korea-rnd-proposal-kit/actions/workflows/ci.yml/badge.svg"></a>
<img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white">
<img alt="Windows" src="https://img.shields.io/badge/platform-Windows-0078D6">
<img alt="MCP tools 31" src="https://img.shields.io/badge/MCP_tools-31-111111">
<a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-6e7781"></a>

[설치](#설치) · [사용법](#사용법) · [시험 결과](#시험-결과) · [FAQ](#자주-묻는-질문) · [문서](#문서)

</div>

국책과제 연구개발계획서를 공식 한글 양식(HWP·HWPX)에 바로 써 넣는 무료 도구입니다. 글은 평소 쓰던 Claude나 Codex가 쓰고, 한글 파일을 열어 칸을 채우고 검사하는 일은 내 PC의 MCP 서버가 합니다.

계획서는 글보다 양식에 손이 더 갑니다. 병합된 칸에 숫자를 맞추고, 쪽 끝에 걸린 제목을 내리고, 기관마다 사업비 합계를 다시 맞춰야 합니다. 그 일을 줄이려고 만들었습니다.

## 주요 기능

![양식 보존: 시험 최종본의 2-1 성능 목표 표에 트레이싱지를 겹쳐, 병합 칸과 열 너비는 원본 그대로이고 값은 가운데로 맞췄다고 빨간 펜으로 적은 그림](docs/images/feature-form.png)

원본 양식을 복사해 그 안에 씁니다. 병합과 열 너비, 고정 문구는 그대로 두고, 행과 표만 항목 수에 맞춰 늘리거나 줄입니다.

![자료 요청: 자료에 없는 값은 [확인필요] 표시로 남기고 DATA_REQUEST.md에 모은 뒤, 회신을 받으면 그 자리부터 이어 쓴다. 시험에서 남은 요청은 22, 7, 0건으로 줄었다](docs/images/feature-request.png)

자료에 없는 값은 지어내지 말고 `[확인필요]`로 남기게 합니다. 무엇이 필요한지는 `DATA_REQUEST.md`에 모으고, 답을 받으면 그 자리부터 이어 씁니다.

![최종 검사: proposal_audit_final이 과업 깊이, 자료 요청, 예산, 빈 양식 표, 정렬, 쪽 끝 제목, 구획 그림, 글자 밀도, 작업 흔적, 행 높이를 확인한다. 최종본은 막힘 0, 면제 3, 참고 43](docs/images/feature-audit.png)

다 쓰면 한글로 다시 열어 PDF를 뽑고 빈 표, 안 맞는 합계, 잘린 표를 찾습니다. 본문의 실적과 금액이 원자료와 같은지, 방법이 타당한지는 사람이 확인해야 합니다.

![로컬 실행: 글은 사용자의 Claude·Codex가 쓰고, 내 PC의 MCP 서버가 문서 파일을 다룬다. 서버는 모델 API를 부르지 않고 API 키를 저장하지 않는다](docs/images/feature-local.png)

서버는 외부와 통신하지 않고 API 키도 쓰지 않습니다. 다만 읽어 낸 문서 내용은 연결한 Claude나 Codex로 넘어갑니다. 보안과제는 소속 기관이 허가한 환경에서만 쓰세요.

## 설치

Windows, Python 3.11 이상, 그리고 Claude Code·Claude Desktop·Codex 중 하나가 필요합니다. `.hwp`를 읽거나 그림을 넣거나 PDF를 뽑으려면 한글과 한컴의 [파일 경로 보안 모듈](docs/MCP.md#준비할-것)도 있어야 합니다. 한컴오피스 2024에서 시험했습니다.

1. 저장소를 받습니다. Git이 없으면 위쪽 Code 버튼의 Download ZIP으로 받아 압축을 풉니다.

   ```powershell
   git clone https://github.com/hyunjin-kor/korea-rnd-proposal-kit.git
   cd korea-rnd-proposal-kit
   ```

2. 설치 스크립트를 실행합니다. 한글이 없으면 `-WithHancom`을 뺍니다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup-mcp.ps1 -WithHancom
   ```

3. 끝나면 나오는 연결 명령 중 쓰는 것 하나를 이 폴더에서 실행합니다. Codex는 `config.toml`에 한 줄, Claude Desktop은 설정 파일에 JSON을 더 넣어야 합니다. 넣을 내용도 같이 나옵니다.

4. 새 대화를 열고 `/mcp`에 `korea-rnd`가 보이는지 확인합니다. Claude Desktop은 완전히 껐다 켠 뒤 도구 목록에서 봅니다.

클라이언트별 설정, 업데이트와 제거, 오류 해결은 [MCP 안내](docs/MCP.md)에 있습니다. MCP 없이 작성 지침만 쓰려면 [스킬 설치](docs/INSTALLATION.md)를 보세요.

## 사용법

`local\proposals\내과제\sources` 폴더를 만들고 공고문과 공식 양식, 기관 자료를 넣습니다. HWP, HWPX, PDF, XLSX, DOCX, CSV, TXT, MD를 읽습니다. 그다음 AI에 이렇게 요청합니다.

```text
korea-rnd MCP의 기능을 확인하고 SKILL.md를 읽어줘.
작업 폴더의 '내과제/sources'에 공고·원본 양식·기관 자료를 넣어 뒀어.
'내과제'를 과제 폴더로 만들고 자료부터 분석해줘. 주제는 [새 연구 주제]야.
항목별 작성 전략을 먼저 저장한 뒤 계획서를 쓰고, 2-2 구획 그림도 그려 넣어줘.
공식 원본 파일을 그대로 복사해 입력하고, 표·병합·열 너비·용지 방향·고정 문구를 재구성하지 마.
자료에 없는 것은 지어내지 말고 요청 목록에 남겨줘.
최종 검사를 통과할 때까지 고치고, 저장한 한글 파일을 다시 열어 PDF 실제 쪽까지 검수해줘.
```

한글 문서와 PDF는 과제 폴더의 `output`에 생깁니다. 중간에 멈추면 `HANDOFF.md`가 남으니 새 대화에서 그 파일부터 읽게 하면 됩니다.

![작업 흐름: 공고·자료 분석, 과업 카드 설계, 양식 복사본에 입력, 한글 저장·PDF 출력, 최종 검사의 다섯 단계. 자료가 없으면 요청 목록과 회신을 거치고, 검사에서 막히면 입력 단계로 돌아가 고친다](docs/images/workflow.png)

2-2 연구개발 목표 및 내용에는 연차와 기관마다 그림이 한 장씩 들어갑니다. 본문에 나온 수치로 그립니다.

![코르크 보드에 꽂은 1차년도 주관기관 구획 그림 인쇄물: 오차 예산 막대, 세 과업의 판정값, 받는 것과 넘기는 것](docs/images/block-figure.png)

## 시험 결과

![나무 책상 위에 펼친 시험 최종본의 표지, 2-1 성능 목표 표, 2-2 구획 그림, 8-3 장비 운영계획 쪽](docs/images/sample-pages.png)

가상 기관 4곳, 과업 18개짜리 과제로 작성부터 회신 반영까지 돌려 120쪽 계획서를 만들었습니다. 위 그림은 그중 네 쪽입니다. 기관과 사람, 수치는 모두 지어낸 것이고 접수한 문서는 아닙니다.

- 두 번의 회신을 반영한 뒤 `[확인필요]`와 빈 양식 표가 모두 없어졌고 최종 검사도 통과했습니다.
- 2-2의 깊이는 아직 부족합니다. 다른 AI가 채점했을 때 과업 18개 중 1개만 최고 등급을 받았습니다.
- 과업 9개는 앞 과업의 결과를 받기 전에 시작하는 일정으로 남았습니다. 검사는 이것을 막지 않고 알리기만 합니다.

실제 공고에 접수해 본 적은 없고, 분야 전문가의 평가도 받지 않았습니다. 작성 시험은 시험용 호출기로 도구를 불러서 했습니다. Claude나 Codex에 등록한 채로 처음부터 끝까지 쓰는 것은 아직 확인하지 못했습니다. 나머지는 [검증 기록](docs/VALIDATION.md)에 적었습니다.

## 자주 묻는 질문

<details>
<summary>공고문만 넣어도 되나요?</summary>

<br>

기획 초안까지는 됩니다. 양식에 채워 넣으려면 공식 양식 파일이, 기관별 인력과 사업비까지 쓰려면 기관 자료가 있어야 합니다.

</details>

<details>
<summary>얼마나 걸리나요?</summary>

<br>

기관 2곳짜리 가상 예시는 3시간 반쯤 걸렸습니다. 기관 4곳짜리는 세 번에 나눠 2시간 24분, 표와 그림을 다듬는 데 1시간 반이 더 들었습니다. 키트는 무료지만 AI 사용량은 쓰는 Claude·Codex 요금제에서 나갑니다.

</details>

<details>
<summary>아무 양식이나 되나요?</summary>

<br>

한국산업기술기획평가원과 한국산업기술진흥원 양식으로만 시험했습니다. 최종 검사까지 통과한 것은 앞의 양식뿐입니다. 다른 양식에서는 결과가 다를 수 있습니다.

</details>

<details>
<summary>회사에서 써도 되나요?</summary>

<br>

키트는 MIT라 괜찮습니다. 다만 한컴은 한글 자동화를 개인의 비상업적 용도로만 자유롭게 쓰게 합니다. 회사나 기관 업무라면 [한컴 안내](https://developer.hancom.com/hwpautomation)를 먼저 확인하세요.

</details>

<details>
<summary>AI로 썼다고 밝혀야 하나요?</summary>

<br>

공고마다 다릅니다. 한국연구재단은 AI 도구를 썼으면 그 내역을 적도록 권장합니다. 근거로 삼은 안내는 [공식 자료](docs/SOURCES.md)에 있습니다.

</details>

막히는 점은 [Issues](https://github.com/hyunjin-kor/korea-rnd-proposal-kit/issues)에 남겨 주세요. 누구나 볼 수 있으니 과제 자료나 계획서 파일은 올리지 마세요.

## 문서

- [MCP 안내](docs/MCP.md): 설치, 연결, 업데이트, 문제 해결
- [도구 안내](docs/MCP_TOOLS.md): 도구 31개와 최종 검사 항목
- [작성 절차](docs/WORKFLOW.md): 자료 분석부터 제출 전 검수까지
- [과업 카드](docs/TASK_CARDS.md), [깊이 예시](examples/task-depth-example.md): 2-2를 자세히 쓰는 방법
- [프롬프트 모음](prompts/PROMPTS.md): 단계별 요청 문장
- [검증 기록](docs/VALIDATION.md): 시험한 것과 못 한 것
- [변경 기록](CHANGELOG.md)

나머지 `docs/` 문서는 AI가 작업하면서 읽는 지침입니다. 언제 무엇을 읽을지는 [SKILL.md](SKILL.md)에 있습니다.

## 라이선스

[MIT](LICENSE)입니다. 실제 과제 자료나 다른 기관의 계획서는 넣지 않았습니다.

개인이 만든 비공식 도구이고 한글과컴퓨터, Anthropic, OpenAI, 부처나 전문기관과 관계가 없습니다.
