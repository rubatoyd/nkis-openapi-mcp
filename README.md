# nkis-openapi-mcp

NKIS(국가정책연구포털)의 오픈 API 를 Claude 에서 쓰는 MCP 서버와 CLI 입니다. 경제·인문사회연구회와 소관 국책연구기관(한국교육개발원·KDI·한국교육과정평가원 등)의 자료 11만여 건을 제목으로 찾고, 초록과 상세 서지를 읽습니다.

- **출처는 NKIS 국가정책연구포털(https://www.nkis.re.kr)입니다.** 모든 응답의 `source` 에 적혀 있습니다. 결과를 쓸 때 출처를 밝혀 주세요.
- **원문은 내려받지 않습니다.** NKIS 화면 주소(`ORG_LINK`)만 줍니다. 그 화면의 [원문 다운로드]는 NKIS 에 로그인하고 자료 활용에 동의해야 받을 수 있고, 일부 정책/연구자료에는 원문이 없습니다.
- API 의 칸 이름과 값은 그대로 둡니다(`record`). 인용 형식으로 바꾸는 일은 `nkis_citation` 하나만 합니다.

## 도구

| 도구 | 하는 일 | 조건 |
|---|---|---|
| `nkis_search_all` | 다섯 유형을 한 번에 찾아 유형별 건수와 목록 | 기관 · 분류 · 연도 |
| `nkis_reports` | 연구보고서 | 발행기관 · 분류 · 연도 |
| `nkis_research` | 정책/연구자료 | 연구책임자 · 발행기관 · 분류 · ISBN · 연도 |
| `nkis_periodicals` | 정기간행물(기사 · 권호 · 간행물) | 발행기관 · 분류 · ISBN · 연도 |
| `nkis_seminars` | 세미나자료 | 개최기관 · 장소 · 분류 · 개최일 |
| `nkis_videos` | 영상자료 | 키워드 · 발행기관 · 분류 |
| `nkis_detail` | 자료 하나의 상세(초록 · 연구참여자 · 간행물 이름과 저자 · 세미나 내용 · 영상 설명) | |
| `nkis_citation` | [부가] 자료 하나를 인용 칸으로 | |
| `nkis_guide` · `nkis_status` | 쓸 수 있는 조건과 분류표 · 키와 응답 확인 | |

## 설치와 등록

**1. 인증키.** [NKIS 오픈 API](https://www.nkis.re.kr/openSvcList.do)에서 활용 신청을 하고, 받은 키를 사용자 환경변수 `NKIS_openapi` 에 넣습니다. 윈도우에서는 서버가 사용자 환경변수를 직접 읽으므로 **등록 명령이나 설정 파일에 키를 적지 않습니다.**

**2. 등록.** [uv](https://docs.astral.sh/uv/)가 있으면 내려받을 것 없이 저장소 주소로 등록합니다. Claude Code:

```powershell
claude mcp add --scope user nkis -- uvx --from git+https://github.com/rubatoyd/nkis-openapi-mcp nkis-mcp
```

Claude Desktop 은 `claude_desktop_config.json` 의 `mcpServers` 에 더하고 다시 켭니다.

```json
{
  "mcpServers": {
    "nkis": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/rubatoyd/nkis-openapi-mcp", "nkis-mcp"]
    }
  }
}
```

macOS·Linux 에서는 키를 환경변수로 넘겨야 합니다(`env` 에 `NKIS_openapi`).

**3. 확인.** Claude 에게 "nkis_status 를 불러 줘"라고 하거나, 터미널에서 실행합니다.

```powershell
uvx --from git+https://github.com/rubatoyd/nkis-openapi-mcp nkis status
```

## 찾을 때 알아 둘 것

- **제목만 찾습니다.** 초록은 검색되지 않습니다. 사람 이름은 정책/연구자료의 연구책임자 조건으로만 찾습니다.
- **낱말을 띄어 쓰면** 띄어쓰기와 관계없이 모두 든 제목을 찾습니다. NKIS 에 `기초 학력` 을 그대로 물으면 0건이지만 이 서버는 `기초학력` 24건을 찾습니다. 반대로 붙여 쓴 긴 말은 나누지 않으니 띄어서 물으세요.
- **`total` 이 비어 있으면** 끝까지 훑지 못한 것입니다. 흔한 낱말끼리는 앞의 5,000건까지만 봅니다. 연도나 분류를 더하면 됩니다.
- **간행물 이름으로는 그 안의 기사가 나오지 않습니다.** 기사 제목으로 찾으세요.
- **목록의 사람은 연구책임자뿐입니다**(보고서·정책자료). 내부·외부 연구참여자는 API 에 없어 `nkis_detail`·`nkis_citation` 이 그 자료의 NKIS 화면을 한 번 읽어 `page` 에 따로 싣습니다. 소속기관·ISBN·쪽수·주제어·공공누리유형도 함께 옵니다.
- **정책/연구자료의 약 3분의 1은 발행기관이 비어 있어** 발행기관 조건을 주면 빠집니다.
- 초록이 `<이하 원문 확인>` 으로 끝나면 NKIS 에서 잘린 것입니다.

## CLI

```powershell
nkis search all 기초 학력 --rows 3
nkis search report 고교학점제 --publisher 한국교육과정평가원 --year-from 2020
nkis search seminar --host 한국교육개발원 --date-from 2024
nkis detail report OTP_0000000000018879
nkis cite periodical IPVOL000000000012872 --seq 1 --accessed 2026-12-28
```

## 개발

가상환경은 클라우드 동기화 폴더 밖에 만듭니다.

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$env:USERPROFILE\.venvs\nkis-openapi-mcp"
$env:UV_LINK_MODE = "copy"
uv sync
uv run pytest -q                          # 오프라인 — 망으로 나가지 않는다
uv run python scripts/mcp_smoke.py --live # 서버를 띄워 도구를 실제로 호출
uv run python scripts/probe_api.py        # 문서에 적은 API 사실을 다시 잰다
```

API 규격과 실측은 [docs/NKIS_API_GUIDE.md](docs/NKIS_API_GUIDE.md)에 있습니다.

## 라이선스

코드는 MIT 입니다. 자료의 저작권은 NKIS 와 각 연구기관에 있고, 이용 조건은 자료마다 다릅니다(공공누리유형 참고). NKIS 나 경제·인문사회연구회가 만든 공식 도구가 아닙니다.
