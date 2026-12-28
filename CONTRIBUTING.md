# 참여 안내

## 문제 알리기

[이슈](https://github.com/hyunjin-kor/korea-rnd-proposal-kit/issues)로 받습니다. 누구나 볼 수 있는 곳이니 실제 계획서와 기관 자료, 개인정보는 올리지 마세요. 양식에서 생긴 문제라면 사업명과 공고 번호, 문제가 난 표의 위치를 적어 주세요. 공개된 양식은 직접 받아서 확인합니다.

보안 문제는 이슈 대신 [보안 안내](SECURITY.md)에 적은 방법으로 알려 주세요.

## 코드와 문서

큰 변경은 먼저 이슈로 의논해 주세요. 풀 리퀘스트를 보내면 그 내용을 이 저장소의 라이선스([MIT](LICENSE))로 배포하는 데 동의한 것으로 봅니다.

테스트는 저장소 폴더의 PowerShell에서 이렇게 돌립니다. 같은 테스트가 GitHub Actions에서도 돕니다.

```powershell
python -m venv .venv-mcp
.\.venv-mcp\Scripts\python.exe -m pip install -e .
.\.venv-mcp\Scripts\python.exe -m unittest discover -s tests
```

문서 안의 링크, 판 번호, README에 적은 도구 개수도 이때 함께 확인합니다. 테스트는 한글을 띄우지 않습니다. 한글 변환이나 그림 삽입을 고쳤다면 한글이 깔린 PC에서 작은 복사본으로 따로 확인하세요.

## 커밋과 새 판

- 커밋 제목은 `feat(mcp): …`, `fix: …`, `docs: …`처럼 [Conventional Commits](https://www.conventionalcommits.org/ko/v1.0.0/) 형식으로 씁니다.
- `.gitignore`는 허용할 파일을 적는 방식입니다. 새 파일은 거기에 적어야 커밋되고, `local/`에 둔 과제 자료는 커밋되지 않습니다.
- 새 판을 낼 때는 `pyproject.toml`, `mcp_server/korea_rnd_mcp/__init__.py`, README 배지, `CHANGELOG.md` 첫 항목의 번호를 함께 바꾸고 `v0.2.0` 같은 태그를 답니다.
