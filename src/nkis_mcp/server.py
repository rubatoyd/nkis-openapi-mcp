"""NKIS MCP 서버 (FastMCP · stdio).

⚠️ `mcp.server.fastmcp` 를 조건부로 import 하지 않는다 — mcp 2.0 에서 없어진 모듈이라 pyproject 의 `<2` 가 방어선이다.
"""
from __future__ import annotations

import functools

from mcp.server.fastmcp import FastMCP

from .citation import to_citation
from .client import NkisClient
from .config import CATEGORIES, KEY_ENV, NO_KEY, SERVICES, SOURCE, get_api_key, scrub

TOOL_MAX_ROWS = 100       # 대화에 싣는 양의 상한(API 상한은 1,000)

mcp = FastMCP("nkis", instructions=(
    "NKIS(국가정책연구포털)의 국책연구기관 연구보고서·정책자료·정기간행물·세미나·영상을 찾는다. "
    "어느 유형인지 모르면 nkis_search_all 로 유형별 건수를 보고, 초록은 nkis_detail 로 읽는다. "
    "검색은 제목만 본다 — 짧은 낱말로 여러 번 찾을 것. 결과를 쓸 때 출처를 NKIS(국가정책연구포털)로 밝히고, "
    "원문은 내려받지 말고 ORG_LINK(NKIS 화면 주소)를 안내할 것."))
_READ = {"readOnlyHint": True, "openWorldHint": True}


def _safe(fn):
    """어떤 예외도 도구 밖으로 내보내지 않는다. 문구에서 인증키를 한 번 더 지운다."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ValueError, RuntimeError) as e:
            return {"error": scrub(e)}
        except Exception as e:  # noqa: BLE001
            return {"error": f"예상하지 못한 오류({type(e).__name__})"}
    return wrapper


def _search(kind: str, query: str, rows: int, page: int, **filters) -> dict:
    out = NkisClient().search(kind, query, rows=min(int(rows), TOOL_MAX_ROWS), page=page, **filters)
    if int(rows) > TOOL_MAX_ROWS:
        out["meta"]["notes"].append(f"한 번에 {TOOL_MAX_ROWS}건까지입니다 — 다음 건은 page 로 받으세요.")
    return out


@mcp.tool(annotations=_READ)
@_safe
def nkis_status() -> dict:
    """인증키가 있는지, NKIS 가 응답하는지 확인한다(가벼운 호출 1회)."""
    if not get_api_key():
        return {"ok": False, "has_key": False, "note": NO_KEY}
    try:
        r = NkisClient().search("video", rows=1)
    except RuntimeError as e:
        return {"ok": False, "has_key": True, "note": scrub(e)}
    return {"ok": True, "has_key": True, "source": SOURCE,
            "note": f"정상 응답 — 영상자료 {r['meta']['total']:,}건"}


@mcp.tool(annotations=_READ)
@_safe
def nkis_guide() -> dict:
    """유형별로 쓸 수 있는 조건, 표준분류 16개, 검색 요령을 돌려준다(호출 없음)."""
    return {
        "source": SOURCE,
        "유형": {k: {"코드": s.code or "-", "이름": s.label, "조건": list(s.filters)} for k, s in SERVICES.items()},
        "표준분류": CATEGORIES,
        "요령": [
            "검색은 제목만 본다. 초록·저자 이름은 걸리지 않는다(연구책임자 조건은 정책/연구자료에만 있다).",
            "낱말을 띄어 쓰면 모두 든 제목을 찾는다. 붙여 쓴 긴 말보다 짧은 낱말 여럿이 낫다.",
            "정기간행물은 간행물 이름으로 찾으면 간행물 자체만 나온다 — 그 안의 기사는 기사 제목으로 찾는다.",
            "목록에는 초록과 공동연구자가 없다. nkis_detail 이 준다.",
            "ORG_LINK 는 원문 파일이 아니라 NKIS 화면 주소다. 원문은 사용자가 그 화면에서 로그인하고 받는다.",
        ],
        "인증키": f"환경변수 {KEY_ENV}",
    }


@mcp.tool(annotations=_READ)
@_safe
def nkis_search_all(query: str = "", publisher: str = "", category: str = "", year_from: str = "",
                    year_to: str = "", rows: int = 5, page: int = 1) -> dict:
    """다섯 유형을 한 번에 찾아 유형별 건수와 목록(`groups`)을 준다. 어느 유형에 있는지 모를 때 먼저 쓴다.

    Args:
        query: 제목에 든 낱말. 띄어 쓰면 모두 든 것만.
        publisher: 기관 이름(부분 일치). 세미나는 개최기관, 영상은 발행기관이 걸린다.
        category: 표준분류 — '교육' 또는 코드 'M'(nkis_guide 참고).
        year_from, year_to: 연도 네 자리(한쪽만도 된다). 세미나는 개최 연도, 영상도 걸린다.
        rows: **유형마다** 이만큼(최대 100).
    """
    return _search("all", query, rows, page, publisher=publisher, category=category,
                   year_from=year_from, year_to=year_to)


@mcp.tool(annotations=_READ)
@_safe
def nkis_reports(query: str = "", publisher: str = "", category: str = "", year_from: str = "",
                 year_to: str = "", rows: int = 20, page: int = 1) -> dict:
    """연구보고서(국책연구기관의 기본·수시·협동 연구 등 4만여 건)를 제목으로 찾는다. 최신순.

    저자로는 찾을 수 없다. INCHARGE_NM 은 연구책임자뿐이다. 내부·외부 참여자와 초록은 nkis_detail 로.

    Args:
        query: 제목에 든 낱말. 띄어 쓰면 모두 든 것만.
        publisher: 발행기관(부분 일치, 예: 한국교육개발원).
        category: 표준분류 — '교육' 또는 코드 'M'.
        year_from, year_to: 발행연도 네 자리(한쪽만도 된다).
        rows, page: 쪽당 건수(최대 100)와 쪽.
    """
    return _search("report", query, rows, page, publisher=publisher, category=category,
                   year_from=year_from, year_to=year_to)


@mcp.tool(annotations=_READ)
@_safe
def nkis_research(query: str = "", researcher: str = "", publisher: str = "", category: str = "",
                  isbn: str = "", year_from: str = "", year_to: str = "", rows: int = 20, page: int = 1) -> dict:
    """정책/연구자료(연구보고서 밖의 정책자료·수탁연구 등 1만여 건)를 찾는다. 연도순이 아닌 구간이 있다.

    발행기관이 빈 자료가 약 3분의 1이라 publisher 조건을 주면 그만큼 빠진다.

    Args:
        query: 제목에 든 낱말. 띄어 쓰면 모두 든 것만.
        researcher: 연구책임자 이름(부분 일치).
        isbn: 붙임표까지 NKIS 표기 그대로(예: 979-11-6149-904-8).
        category: 표준분류 — '교육' 또는 코드 'M'.
        year_from, year_to: 출판연도 네 자리.
    """
    return _search("research", query, rows, page, researcher=researcher, publisher=publisher,
                   category=category, isbn=isbn, year_from=year_from, year_to=year_to)


@mcp.tool(annotations=_READ)
@_safe
def nkis_periodicals(query: str = "", publisher: str = "", category: str = "", isbn: str = "",
                     year_from: str = "", year_to: str = "", rows: int = 20, page: int = 1) -> dict:
    """정기간행물의 기사·권호·간행물(5만여 건)을 이름으로 찾는다. 최신순.

    한 목록에 세 층이 섞여 온다: 기사, 권호(OTP_SEQ=-1), 간행물 자체(OTP_ID 가 PER·IKP 로 시작).
    간행물 이름으로 찾으면 간행물 자체만 나오고 그 안의 기사는 나오지 않는다.
    기사의 간행물 이름·권호·저자는 목록에 없다 — nkis_detail 로 본다.

    Args:
        query: 기사·권호·간행물 이름에 든 낱말. 띄어 쓰면 모두 든 것만.
        publisher: 발행기관(부분 일치).
        category: 표준분류 — '교육' 또는 코드 'M'.
        year_from, year_to: 발행연도 네 자리.
    """
    return _search("periodical", query, rows, page, publisher=publisher, category=category, isbn=isbn,
                   year_from=year_from, year_to=year_to)


@mcp.tool(annotations=_READ)
@_safe
def nkis_seminars(query: str = "", host: str = "", place: str = "", category: str = "", date_from: str = "",
                  date_to: str = "", rows: int = 20, page: int = 1) -> dict:
    """세미나·토론회 자료(3천여 건)를 행사 이름으로 찾는다. 일정과 발표 내용은 nkis_detail 로 본다.

    Args:
        query: 행사 이름에 든 낱말. 띄어 쓰면 모두 든 것만.
        host: 개최기관(부분 일치).
        place: 개최장소(부분 일치).
        category: 표준분류 — '교육' 또는 코드 'M'.
        date_from, date_to: 개최일 YYYY-MM-DD(연도만 주면 그해 처음/끝).
    """
    return _search("seminar", query, rows, page, host=host, place=place, category=category,
                   date_from=date_from, date_to=date_to)


@mcp.tool(annotations=_READ)
@_safe
def nkis_videos(query: str = "", keyword: str = "", publisher: str = "", category: str = "",
                rows: int = 20, page: int = 1) -> dict:
    """영상자료(2천여 건)를 제목이나 키워드로 찾는다. 대부분 유튜브 영상이다(VDO_URL_ADDR).

    연도 조건이 없다 — 연도로 좁히려면 nkis_search_all 을 쓴다.

    Args:
        query: 제목에 든 낱말. 띄어 쓰면 모두 든 것만.
        keyword: 영상 키워드(부분 일치, 한 낱말).
        publisher: 발행기관(부분 일치).
        category: 표준분류 — '교육' 또는 코드 'M'.
    """
    return _search("video", query, rows, page, keyword=keyword, publisher=publisher, category=category)


@mcp.tool(annotations=_READ)
@_safe
def nkis_detail(kind: str, id: str, seq: str = "0") -> dict:
    """자료 하나의 상세 — 초록(HAN_ABS), 연구 참여자, 간행물 이름·권호·저자, 세미나 일정·내용, 영상 설명.

    연구보고서·정책/연구자료는 `page` 가 함께 온다 — API 에 없어 NKIS 화면에서 읽은 내부·외부 연구참여자,
    소속기관, ISBN, 쪽수, 주제어, 공공누리유형.

    Args:
        kind: report · research · periodical · seminar · video. 통합검색의 OTP_CD(R·M·J·S·V)도 된다.
        id: 검색 결과의 OTP_ID(영상은 VDO_ID).
        seq: 검색 결과의 OTP_SEQ. 정기간행물은 꼭 그대로 넣는다(기사 번호, 권호는 -1).
    """
    return NkisClient().detail(kind, id, seq)


@mcp.tool(annotations=_READ)
@_safe
def nkis_citation(kind: str, id: str, seq: str = "0", accessed: str = "") -> dict:
    """[부가] 자료 하나를 인용 칸(CSL 이름)으로 옮긴다. 참고문헌이 필요할 때만 쓴다.

    NKIS 가 주지 않는 칸은 지어내지 않고 `missing`·`notes` 로 알린다.

    Args:
        kind, id, seq: nkis_detail 과 같다.
        accessed: 조회일 YYYY-MM-DD.
    """
    d = NkisClient().detail(kind, id, seq)
    if not d["found"]:
        return d
    return {"found": True, "source": SOURCE, **to_citation(d["kind"], d["record"], accessed, d.get("page"))}


def main() -> None:
    mcp.run()          # stdio — 바꾸면 등록해 둔 클라이언트가 모두 끊긴다


if __name__ == "__main__":
    main()
