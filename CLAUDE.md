# nkis-openapi-mcp — 프로젝트 지침

NKIS(국가정책연구포털) 오픈 API 의 MCP 서버 + CLI. 자매 저장소 `../KOSIS openAPI` · `../NA openAPI` 와 같은 구조.
API 규격과 실측은 [docs/NKIS_API_GUIDE.md](docs/NKIS_API_GUIDE.md)가 정본이다.

## 지킬 것
- **원문을 내려받는 기능과 목록을 통째로 모아 내보내는 기능을 넣지 않는다** — 인증키 신청 때의 약속이다(모으거나 재배포하지 않고 NKIS 화면으로 연결, 출처는 NKIS 로 표시).
- **출력은 NKIS 칸 그대로.** 앞뒤 공백만 걷는다. 인용 해석은 `citation.py`(도구 `nkis_citation`) 한 곳에만 둔다.
- **화면에서 읽은 칸은 `page` 에 따로 둔다**(참여자 등 — `client.page_fields`). API 의 `record` 와 섞지 않고, 못 읽은 것을 '없음'으로 적지 않는다. 자료 하나를 볼 때만 읽는다.
- **조건은 `config.SERVICES` 의 표에 있는 것만 보낸다** — NKIS 는 모르는 변수를 무시하고 전체 목록을 준다.
- **조용히 자르지 않는다** — 끝까지 훑지 못했으면 `total` 을 비우고 `notes` 에 적는다. 오류를 0건으로 읽지 않는다.
- **키**: 환경변수 `NKIS_openapi`(없으면 윈도우 레지스트리의 사용자 환경변수). 출력·파일·문서에 적지 않는다. 오류 문구에 요청 주소를 싣지 않는다(`raise_for_status` 와 requests 예외 문구 금지).
- SSL 검증을 끄지 않는다 — `truststore` 로 OS 인증서를 쓴다.
- `mcp<2` 상한을 풀지 않는다(`mcp.server.fastmcp` 가 2.0 에서 없어졌다).

## 환경
- uv. 가상환경은 `%USERPROFILE%\.venvs\nkis-openapi-mcp`(동기화 폴더 안에 만들지 않는다). `UV_PROJECT_ENVIRONMENT` 는 `.claude/settings.local.json` 에 있다.

## 배포
- 공개 저장소 `rubatoyd/nkis-openapi-mcp`. **main 이 곧 배포다** — 등록이 `uvx --from git+…` 라 푸시하면 다음 기동에 반영된다.
- 커밋 메시지는 한국어, Claude 서명 없음(자매 저장소 공통).

## 고친 뒤 확인
1. `uv run pytest -q` — 오프라인. 픽스처는 2026-12-28 의 진짜 응답이다.
2. `uv run python scripts/mcp_smoke.py --live` — 실제 서버·실제 호출.
3. API 사실을 고쳤으면 `uv run python scripts/probe_api.py` 와 규격 문서.
