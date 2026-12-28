# 로컬 MCP 설치와 사용

차례: 준비할 것 · 1. Windows에 설치 · 2. 의존성 확인 · 3. 사용하는 클라이언트 하나에 연결 · 4. 처음 요청하기 · 비용과 자료 처리 · 업데이트·이동·제거 · 문제가 생기면

이 저장소에는 선택적으로 설치하는 Python MCP 서버가 있다. Codex·Claude 같은 클라이언트가 사용자의 PC에서 이 서버를 실행해 작성 지침, 과제 작업 폴더, 문서 읽기·편집·변환 도구를 쓴다. 기본 연결은 **로컬 stdio**이며, 웹 서버·클라우드·SaaS 계정은 만들지 않는다.

스킬은 작성 절차를 알려 주고, MCP는 파일 작업 도구를 제공한다. [스킬만 설치](INSTALLATION.md)해도 계획서를 작성할 수 있다. MCP를 설치해도 스킬 지침은 함께 읽도록 요청한다.

## 준비할 것

- Python **3.11 이상**과 `pip`, `venv`. PowerShell에서 `python --version`이나 `py -3 --version`으로 확인한다.
- 이 저장소 전체를 내려받은 폴더. 아래 예의 `C:\work\korea-rnd-proposal-kit`을 실제 경로로 바꾼다.
- 로컬 stdio MCP를 지원하는 Codex, Claude Code 또는 Claude Desktop. 제품·버전·조직 정책에 따라 지원 범위가 달라진다.
- HWP 변환·그림 삽입을 쓸 때만 Windows에 정식 설치한 한글과 선택 의존성 `pywin32`. 한글만 설치해서는 자동화가 되지 않는다. 아래의 보안 모듈까지 등록해야 한다.

한글 자동화에는 **파일 경로 보안 모듈**도 필요하다. [한컴 공식 개발 안내](https://developer.hancom.com/hwpautomation)의 ‘보안 승인 모듈’에서 DLL을 받아 안내대로 레지스트리에 등록한다. 이 패키지는 DLL을 배포하거나 레지스트리를 고치지 않는다. 등록 이름은 `FilePathCheckerModule`이나 한컴 예제의 `FilePathCheckerModuleExample`이면 따로 설정할 것이 없다. 다른 이름으로 등록했으면 서버의 `KOREA_RND_HANCOM_MODULE` 환경변수에 그 이름을 넣는다. 설정을 출력하기 전에 PowerShell에서 `$env:KOREA_RND_HANCOM_MODULE='등록 이름'`을 실행하면 출력되는 명령에 함께 들어간다.

한컴은 한글 오토메이션의 자유로운 이용을 개인의 비상업적 목적으로 한정하고, 상업적 목적이면 한컴 승인을 거쳐 별도 라이선스를 받도록 안내한다(2026-12-25 확인). 회사·기관 업무에 쓰기 전에 그 조건을 확인한다.

기본 설치에는 PDF 처리를 위한 `pypdfium2`와 `Pillow`가 포함된다. 최초 설치 시 `pip`가 Python 패키지 저장소에서 의존성을 내려받을 수 있다. AI API 호출을 위한 다운로드나 키 설정은 없다. 이 안내는 저장소 소스의 로컬 설치이며, PyPI 배포를 전제로 하지 않는다.

## 1. Windows에 설치

저장소 폴더에서 PowerShell을 연다.

```powershell
Set-Location 'C:\work\korea-rnd-proposal-kit'
powershell -ExecutionPolicy Bypass -File .\scripts\setup-mcp.ps1
```

`-ExecutionPolicy Bypass`는 이번 실행에만 적용되며 PC의 실행 정책을 바꾸지 않는다. 이 부분이 없으면 Windows 기본값(Restricted)에서는 `이 시스템에서 스크립트를 실행할 수 없으므로`, RemoteSigned로 바꾼 PC에서도 ZIP으로 받은 파일이면 `디지털 서명되지 않았습니다` 오류로 막힌다.

스크립트는 작업 폴더와 저장소 안 `.venv-mcp` 가상환경을 만들고 `python -m pip install .`을 수행한다. 재실행하면 기존 가상환경을 재사용하여 현재 소스를 다시 설치한다. Codex·Claude 설정 파일은 바꾸지 않고, 설치된 Python과 작업 폴더의 절대경로를 넣은 연결 명령을 출력한다. 가상환경 활성화는 필요 없다.

다른 Python이나 작업 폴더를 쓰거나 한글 연동을 추가하려면 다음처럼 지정한다. 공백이 있는 경로도 따옴표로 묶는다.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-mcp.ps1 -Python 'C:\Python314\python.exe' -Workspace 'C:\내 과제\작업' -WithHancom
```

기본 작업 폴더는 `<저장소>\local\proposals`다. 원본 공고·공식 양식·참고 완성본은 작업 폴더 안 과제별 `sources/`에 복사하여 보존한다. 공개 템플릿에 실자료를 적지 않는다.

기관의 그룹 정책이 위 명령까지 막으면 실행 정책을 바꾸지 말고 아래 수동 명령을 쓴다. 관리자 권한은 필요하지 않다.

```powershell
Set-Location 'C:\work\korea-rnd-proposal-kit'
python -m venv .venv-mcp
& '.\.venv-mcp\Scripts\python.exe' -m pip install .
New-Item -ItemType Directory -Path '.\local\proposals' -Force
```

한글 연동을 추가할 때는 위의 pip 설치 명령을 다음으로 바꾸거나 추가 실행한다.

```powershell
& '.\.venv-mcp\Scripts\python.exe' -m pip install '.[hancom]'
```

macOS·Linux에서 한글 COM을 제외한 기능을 쓰려면 저장소에서 `python3 -m venv .venv-mcp`, `.venv-mcp/bin/python -m pip install .`, `mkdir -p local/proposals`를 실행하고, 아래 설정의 Python 경로를 해당 가상환경의 절대경로로 바꾼다. 한글 COM 기능은 Windows 전용이다.

## 2. 의존성 확인

```powershell
& 'C:\work\korea-rnd-proposal-kit\.venv-mcp\Scripts\python.exe' -P -m korea_rnd_mcp doctor
```

`doctor`는 환경·의존성을 확인하며 한글 COM 프로그램을 실행하지 않는다. 한글을 쓸 준비가 됐으면 `native_hancom`이 `true`다. 아니면 `native_next_step`이 빠진 것을 알려 준다. 실제 한글 열기·저장·PDF 변환 성공 여부는 작은 작업 복사본으로 따로 확인한다. 한글이 없어도 지침·텍스트 파일·HWPX 구조 읽기와 제한된 편집·PDF 렌더링을 사용할 수 있다.

## 3. 사용하는 클라이언트 하나에 연결

설치 스크립트에 출력된 절대경로 명령을 복사하는 것이 편하다. 아래 경로는 예시다. 작업 폴더는 서버가 접근할 파일의 기준 경로이므로 과제 자료가 있는 범위로 정한다. 서버의 파일 도구는 그 경로 안에서만 동작한다.

### Codex

Codex CLI가 설치된 PowerShell에서 실행한다.

```powershell
& 'C:\work\korea-rnd-proposal-kit\.venv-mcp\Scripts\python.exe' -P -m korea_rnd_mcp config --workspace 'C:\work\korea-rnd-proposal-kit\local\proposals' --client codex
# 출력된 codex mcp add 명령을 복사하여 실행한 뒤 확인한다.
codex mcp list
```

이 등록 명령을 직접 실행하면 Codex의 MCP 설정에 서버가 추가된다. 새 세션에서 `/mcp`로 연결을 확인한다. 앱·IDE에서 설정한다면 STDIO를 고르고 위 명령의 Python 실행 파일을 `command`, `-P`부터 작업 폴더까지를 각각의 `args`로 넣는다.

Codex는 도구 호출을 60초까지만 기다린다. 양식이 크면 한글 변환이 1분을 넘기므로 등록한 뒤 `%USERPROFILE%\.codex\config.toml`의 `[mcp_servers.korea-rnd]` 바로 아래에 한 줄을 넣는다. `codex mcp add`에는 이 값을 넣는 옵션이 없다.

```toml
[mcp_servers.korea-rnd]
tool_timeout_sec = 700
```

`proposal_write_file`을 처음 부를 때 Codex가 실행해도 되는지 묻는다. 이미 있는 작업 문서를 바꿀 수 있는 도구이기 때문이다. 한 번만 허용하거나 이 세션 동안 허용하도록 고른다.

명령과 지원 범위: [OpenAI 공식 MCP 안내](https://learn.chatgpt.com/docs/extend/mcp?surface=cli). 이 설정은 ChatGPT 웹 채팅에는 적용되지 않는다.

### Claude Code

서버를 사용할 프로젝트 폴더에서 실행한다. 다른 폴더에서 연 Claude Code에는 이 서버가 보이지 않는다. `--scope local`은 현재 프로젝트에서 나만 사용하는 등록 범위이며, 현재 프로젝트 경로에 연결된 설정을 사용자 홈의 `~/.claude.json`에 저장한다.

```powershell
& 'C:\work\korea-rnd-proposal-kit\.venv-mcp\Scripts\python.exe' -P -m korea_rnd_mcp config --workspace 'C:\work\korea-rnd-proposal-kit\local\proposals' --client claude-code
# 출력된 claude mcp add 명령을 이 프로젝트 폴더에서 실행한 뒤 확인한다.
claude mcp list
```

Windows에서 npm으로 설치한 Claude Code와 Codex는 출력된 명령이 `claude.cmd`, `codex.cmd`로 시작한다. PowerShell 5.1이 `claude.ps1`을 부를 때 `--`를 지워 `error: unknown option`이 나고 등록되지 않으며, 기본 실행 정책에서는 `.ps1` 자체가 막히기 때문이다. 명령을 `claude`나 `codex`로 바꿔 쓰지 않는다. `claude mcp list`나 `codex mcp list`가 막히면 이것도 `claude.cmd mcp list`, `codex.cmd mcp list`로 실행한다.

Claude Code에서 `/mcp`로 확인한다. 설정 예만 보려면 `config --workspace '절대경로' --client claude-code`를 실행한다. 등록 명령·범위의 근거: [Claude Code 공식 MCP 안내](https://code.claude.com/docs/en/mcp).

### Claude Desktop

이 서버는 **로컬 개발 서버 설정**을 쓴다. 웹 주소를 입력하는 원격 커넥터와 연결 방식이 다르다. 먼저 실제 경로가 들어간 JSON을 출력한다.

```powershell
& 'C:\work\korea-rnd-proposal-kit\.venv-mcp\Scripts\python.exe' -P -m korea_rnd_mcp config --workspace 'C:\work\korea-rnd-proposal-kit\local\proposals' --client claude-desktop
```

Claude Desktop의 설정 → Developer → Edit Config로 `claude_desktop_config.json`을 연다. Windows 배포본은 3.1623(2026-10)부터 이 파일을 `%LOCALAPPDATA%\Claude-Data\claude_pzs8sxrjxfjjc\`에 둔다. 예전 위치인 `%APPDATA%\Claude\`에 새로 만든 파일은 읽지 않으므로 직접 고칠 때는 실제로 있는 파일을 고친다. 기존 `mcpServers` 안에 방금 출력한 `korea-rnd` 항목을 `command`·`args`·`env`와 함께 합친다. 기존의 다른 서버를 덮어쓰지 않는다. 새 파일이면 **출력된 전체 JSON**을 그대로 저장한다. 경로와 Windows 실행 환경은 사용자의 PC에서 생성하므로 다른 사람의 설정을 복사하지 않는다.

JSON에서는 Windows 경로의 `\`를 `\\`로 쓴다. 저장 후 Claude Desktop을 완전히 종료하고 다시 연다. 서버 상태와 도구 목록은 Settings → Desktop app → Extensions 옆 Manage → Local MCP servers(예전 설정 화면은 Settings → Developer)에서 확인한다. 로그는 `%LOCALAPPDATA%\Claude\Logs`에 있다.

설정 방식: [MCP 공식 로컬 서버 연결 안내](https://modelcontextprotocol.io/docs/develop/connect-local-servers)(Windows 경로는 예전 위치로 적혀 있다). 서버 상태·로그 위치: [Claude 공식 로컬 MCP 안내](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop). 이 설정으로 연결한 서버는 `claude.ai` 웹과 클라우드에서 도는 Cowork에서는 쓸 수 없고, PC에서 도는 Cowork에서는 쓸 수 있다. [Claude 공식 연결 범위 안내](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp).

`config`는 세 클라이언트 모두 명령이나 설정을 **출력만** 한다. 클라이언트 설정을 자동으로 고치지 않는다. `serve --workspace '절대경로'`는 stdio 서버를 시작하며, 보통 호스트가 필요할 때 실행하므로 사용자가 별도 창에서 계속 켜 둘 필요가 없다.

Windows의 생성 설정에는 표준 OS 환경변수와 `PYTHONUTF8`을 함께 넣는다. MCP 클라이언트가 환경변수를 줄여 전달할 때 한글 자동화가 시작 중 멈추거나 저장 결과가 생기지 않는 현상이 실제 시험에서 나타났기 때문이다. **생성된 설정의 `env` 또는 `--env` 부분도 함께 적용**한다. API 키나 구독 토큰을 전달하는 설정은 생성하지 않는다.

## 4. 처음 요청하기

작업 폴더(기본 `<저장소>\local\proposals`) 안에 과제 이름으로 폴더를 만들고 그 안의 `sources` 폴더에 공고문·공식 양식·기관 자료·완성 예시를 넣는다. 서버는 작업 폴더 밖의 파일을 열지 않는다. 폴더를 만들기 번거로우면 작업 폴더 아무 곳에 파일을 두고 그 이름을 알려 줘도 된다.

그다음 연결한 Codex·Claude에 이렇게 요청한다.

```text
korea-rnd MCP의 기능을 확인하고 SKILL.md를 읽어줘.
작업 폴더의 '내과제/sources'에 공고·원본 양식·기관 자료를 넣어 뒀어.
'내과제'를 과제 폴더로 만들고 자료부터 분석해줘. 주제는 [새 연구 주제]야.
REFERENCE_PROFILE.md와 SECTION_PLAN.md부터 작성하고,
읽거나 렌더링하지 못한 범위는 구분해서 기록해줘.
```

AI는 `proposal_capabilities` → `proposal_guide` → `proposal_create_project` → `proposal_inspect_document` 순서로 부른다. `proposal_create_project`는 미리 만든 폴더를 이어받아 `sources/`와 그 하위 폴더에 있는 파일을 기록하고, 다른 곳에 있는 파일은 `source_paths`로 받아 `sources/`에 복사한다. XLS·DOC·PPTX·그림처럼 읽지 못하는 형식은 `not_registered`에 알려 준다.

작성 내용의 근거·예산·누락 검토는 [검토 기준](REVIEW.md), 한글 배치와 페이지 확인은 [한글 작업 절차](HWP_WORKFLOW.md)를 적용한다. 도구별 입력과 제한은 [도구 안내](MCP_TOOLS.md)에 있다.

## 비용과 자료 처리

이 MCP 서버는 모델을 호출하지 않으며 AI API 키를 받거나 읽지 않는다. 서버 실행 자체에는 모델 추론 요금이 없다. 따로 가입하거나 결제할 것도 없다. 한글 등 외부 소프트웨어의 이용 조건은 별도다.

실제 작성과 판단은 연결한 AI가 한다. 그 AI의 구독 이용 한도, MCP 지원 여부, 조직 정책이 적용된다. API 키로 쓰는 AI라면 그 요금이 따로 나온다. 이 서버에는 키를 넣지 않는다.

서버가 PC에서 돈다고 자료가 밖으로 나가지 않는 것은 아니다. 파일은 PC에서 처리하지만, 도구가 돌려준 문서 내용은 대화에 들어가 그 AI를 운영하는 회사로 전달될 수 있다. 기관의 자료 취급 기준에 따라 넣을 파일을 정한다. 보안과제는 소속 기관이 허가한 환경에서만 쓴다.

## 업데이트·이동·제거

과제 자료는 기본값으로 저장소 폴더 안의 `local\`에 있다. **저장소 폴더를 지우거나 새 ZIP으로 바꾸기 전에 `local\`을 먼저 다른 곳으로 옮긴다.**

- **업데이트**: `git clone`으로 받았으면 `git pull`을 실행한다. ZIP으로 받았으면 새 ZIP을 풀고 이전 폴더의 `local\`을 새 폴더로 옮긴다. 그다음 Codex·Claude를 닫고 설치 명령을 다시 실행한다. 폴더 경로가 그대로면 다시 등록하지 않아도 된다. 다시 등록해야 하는 판은 [변경 기록](../CHANGELOG.md)에 적는다.
- **이동·이름 변경**: 등록된 절대경로가 맞지 않게 된다. 새 위치에서 `.venv-mcp` 폴더를 지우고 설치 명령을 다시 실행한 뒤 새로 출력된 연결 명령을 실행한다. Claude Code를 저장소 폴더가 아닌 다른 폴더에서 등록했으면 그 폴더에서 먼저 등록을 해제한다. 해제하지 않으면 같은 이름이 있다며 거절한다.
- **등록 해제**: Claude Code는 등록했던 폴더에서 `claude mcp remove korea-rnd`, Codex는 `codex mcp remove korea-rnd`를 실행한다. Claude Desktop은 `claude_desktop_config.json`의 `mcpServers`에서 `korea-rnd` 항목을 지운다. 연결할 때 `claude.cmd`나 `codex.cmd`로 시작하는 명령을 썼으면 `claude.cmd mcp remove korea-rnd`, `codex.cmd mcp remove korea-rnd`로 실행한다.
- **제거**: 등록을 해제하고 `local\`을 옮긴 뒤 저장소 폴더를 지운다. 설치로 생기는 파일은 모두 그 폴더 안에 있고, 밖에는 pip 다운로드 캐시만 남는다.

## 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| `이 시스템에서 스크립트를 실행할 수 없으므로`, `디지털 서명되지 않았습니다` | 설치 명령의 앞부분 `powershell -ExecutionPolicy Bypass -File`까지 그대로 붙여 넣었는지 확인. 그래도 막히면 1절의 수동 명령 사용 |
| Python을 찾지 못함 | Python 3.11 이상 설치와 경로 확인. 스크립트의 `-Python '전체경로\python.exe'` 사용 |
| 설치 실패 | 터미널의 pip 오류 확인. 네트워크·패키지 다운로드 정책·지원 Python 버전 점검. 저장소 폴더의 경로가 140자를 넘으면 `C:\work`처럼 짧은 곳으로 옮겨 다시 실행 |
| `No module named korea_rnd_mcp` | 등록한 Python이 `.venv-mcp`의 실행 파일인지 확인하고 그 Python으로 `pip install .` 재실행 |
| 보안 모듈 로딩 실패, `native_hancom`이 `false` | `doctor` 결과의 `native_next_step`을 따른다. `native_security_module_registered`가 `false`면 모듈이 등록되지 않았거나 DLL 파일이 그 자리에 없는 것이다. 등록 이름이 다르면 `KOREA_RND_HANCOM_MODULE`에 넣고 서버를 재시작 |
| `MCP server korea-rnd already exists` | 이미 등록돼 있다. 위의 등록 해제 명령을 실행한 뒤 새 연결 명령을 실행 |
| 서버가 표시되지 않음 | 클라이언트의 MCP 목록·로그와 절대경로 확인. Desktop JSON 문법 확인 후 완전히 재시작 |
| 작업 폴더 밖 접근 거부 | 필요한 자료를 작업 폴더의 `sources/`로 복사하거나 올바른 작업 폴더로 다시 등록 |
| 한글 기능 사용 불가 | Windows·한글 설치·`.[hancom]` 설치를 확인. `doctor`만으로 COM 성공 판정하지 않음 |
| 한글 변환이 `timed out` | 기본 한도는 600초이고, 다른 대화의 작업이 끝나기를 기다린 시간도 여기에 든다. 그런 작업이 있었으면 같은 호출을 다시 한다. 없었으면 한글이 보이지 않는 창에서 답을 기다렸을 수 있으니 그 문서를 한글에서 직접 열어 본다. 문서가 길어 시간이 모자라면 PowerShell에서 `$env:KOREA_RND_HANCOM_TIMEOUT='1800'`(초)을 실행하고 연결 명령을 새로 출력해 등록을 해제한 뒤 다시 등록한다. Codex는 함께 출력되는 `tool_timeout_sec`도 바꾼다. 결과에 `warning`이 있으면 출력은 저장된 것이므로 숨은 `Hwp.exe`를 끝낸 뒤 재개방으로 확인한다 |
| 한글 작업이 `Hancom closed or crashed`로 끝남 | 한글이 작업 도중 닫힌 것이다. 저장된 파일은 없으니 같은 호출을 다시 한다. 같은 문서에서 되풀이되면 그 문서를 한글에서 직접 열어 확인한다 |
| 편집은 됐지만 배치가 이상함 | 원본 복사본으로 돌아가 수정 범위를 줄이고, 한글 재개방·PDF의 영향받은 전체 페이지 확인 |

공식 연결 안내 확인일: **2026-12-25**. 설치·환경 확인, 실제 문서 편집, 페이지 검수는 각각 결과를 기록한다. 실제로 등록해 본 클라이언트는 Claude Code와 Codex다. Claude Desktop 앱에서는 시험하지 않았다. 라이선스 상태는 [README](../README.md#라이선스)에 있다.
