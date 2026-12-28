# 설치와 연결

작성 지침만 쓰려면 아래의 **스킬 설치**로 시작한다. Python이나 MCP 서버 없이도 사용할 수 있다. 로컬 파일 읽기·HWPX 편집·PDF 렌더링을 도구로 연결하려면 [로컬 MCP 설치 안내](MCP.md)를 따른다. MCP 설치는 스킬 설치와 별개이며, 이 저장소의 선택 기능이다.

## 스킬 설치

이 패키지의 스킬 이름은 `korea-rnd-proposal-kit`이다. `SKILL.md`만 복사하면 연결된 상세 지침·템플릿이 빠진다. **패키지 폴더 전체**를 설치한다. 실과제 자료는 설치 폴더 밖의 작업 폴더에 둔다.

## 폴더 구조

```text
korea-rnd-proposal-kit/
  SKILL.md             AI가 먼저 읽는 스킬 지침
  START_HERE.md        파일을 첨부하는 채팅용 한 파일 지침
  README.md
  AGENTS.md, CLAUDE.md 저장소를 고치는 AI용 안내
  CHANGELOG.md         판마다 달라진 점
  CONTRIBUTING.md, SECURITY.md   문제를 알리는 방법
  agents/openai.yaml   Codex에 보이는 스킬 이름
  docs/                단계별 상세 지침
  templates/           과제 폴더에 복사할 빈 작업 문서
  prompts/             복사해 쓰는 요청문
  examples/            가상 주제 예
  mcp_server/, scripts/, pyproject.toml, setup.py   로컬 MCP 서버와 설치 스크립트(선택)
  tests/               MCP 서버 시험
```

스킬 사용에는 실행 서버·API 키·특정 문서 플러그인이 필요하지 않다. 선택적으로 설치하는 로컬 MCP 서버는 `mcp_server/`에 있으며, HWP 작업은 사용할 수 있는 도구와 한글 설치 환경에 따라 달라진다.

## Codex

공식 로컬 스킬 경로 중 하나에 전체 폴더를 둔다.

- 개인: `~/.agents/skills/korea-rnd-proposal-kit/`
- 프로젝트: `<프로젝트>/.agents/skills/korea-rnd-proposal-kit/`

Windows에서 `~`는 사용자 홈 폴더다. 복사 후 스킬 목록에서 인식 여부를 확인하고 필요하면 새 세션을 연다. 호출 예:

```text
$korea-rnd-proposal-kit 제공한 완성 예시와 공식 양식을 분석해서 [새 주제] 연구개발계획서를 작성해줘. 먼저 예시 분석 기록과 항목·그림 작성 전략을 만들어줘.
```

경로·호출 방식의 근거: [OpenAI 공식 스킬 문서](https://learn.chatgpt.com/docs/build-skills). 확인일 2026-10-21. 제품별 배포 방식이 다르면 설치된 환경의 최신 안내를 따른다.

## Claude Code

전체 폴더를 다음 중 하나에 둔다.

- 개인: `~/.claude/skills/korea-rnd-proposal-kit/`
- 프로젝트: `<프로젝트>/.claude/skills/korea-rnd-proposal-kit/`

호출 예:

```text
/korea-rnd-proposal-kit 제공한 완성 예시와 공식 양식을 분석해서 [새 주제] 연구개발계획서를 작성해줘. 예시의 기술·기관·수치를 복사하지 말고 새 연구계획으로 설계해줘.
```

경로·호출 방식의 근거: [Claude Code 공식 Skills 문서](https://code.claude.com/docs/en/skills). 확인일 2026-10-21. 개인 로컬 경로에 둔 파일이 Claude의 모든 웹·Cowork·클라우드 환경에 자동 적용되는 것은 아니다.

## 스킬 설치 기능이 없는 채팅 환경

패키지 폴더를 읽을 수 있으면 `SKILL.md`를 읽고 진행하도록 요청한다. 파일 첨부만 가능하면 `START_HERE.md`와 대상 자료부터 제공하고 필요한 상세 문서를 추가한다. 이렇게 하면 스킬로 등록되지는 않으므로 새 대화마다 다시 요청해야 한다. 사용 가능한 제품의 스킬 업로드 기능이 있으면 그 제품의 현재 안내에 맞춰 패키지를 등록한다.

## 처음 사용할 때

1. 새 주제, 대상 공고·공식 양식, 참고 완성본을 제공한다. 자료가 없으면 없는 상태로 시작한다.
2. 작업할 폴더를 지정한다. 스킬 설치 폴더와 과제 산출물 폴더를 구분한다.
3. `REFERENCE_PROFILE.md`에서 선택한 양식과 예시, 읽은 범위를 확인한다.
4. `SECTION_PLAN.md`에서 각 절의 연구내용·표·세부 그림 계획을 확인한다.
5. 본문·표·그림 작성 후 실제 가능한 범위의 한글 배치·재개방·PDF 페이지 검수 결과를 받는다.

설치 성공과 문서 편집 성공은 별개다. 시험한 범위와 시험하지 않은 범위는 [검증 기록](VALIDATION.md)에 있다.
