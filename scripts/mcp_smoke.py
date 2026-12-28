"""서버를 진짜 MCP 클라이언트로 띄워 본다 — 핸드셰이크·도구 목록, `--live` 면 도구마다 실제 호출까지.

    uv run python scripts/mcp_smoke.py [--live]

클라이언트는 자식에게 환경변수를 일부만 넘긴다 — 등록할 때 키를 적지 않아도 되는지(레지스트리 읽기)도 여기서 확인된다.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = "OTP_0000000000018879"
CALLS = [
    ("nkis_status", {}, lambda d: d["ok"]),
    ("nkis_guide", {}, lambda d: len(d["표준분류"]) == 16),
    ("nkis_search_all", {"query": "기초 학력", "rows": 1}, lambda d: len(d["groups"]) == 5 and d["meta"]["total"] >= 54),
    ("nkis_reports", {"query": "기초 학력", "rows": 2}, lambda d: d["meta"]["total"] >= 24),
    ("nkis_reports", {"publisher": "한국교육개발원", "year_from": "2015", "year_to": "2016", "rows": 1},
     lambda d: 0 < d["meta"]["total"] < 1000),
    ("nkis_research", {"researcher": "강은진", "rows": 1}, lambda d: 9 <= d["meta"]["total"] < 1000),
    ("nkis_periodicals", {"query": "도시 재생", "category": "국토개발", "rows": 1}, lambda d: d["meta"]["total"] > 0),
    ("nkis_seminars", {"host": "한국교육개발원", "date_from": "2020", "date_to": "2021", "rows": 1},
     lambda d: 0 < d["meta"]["total"] < 1000),
    ("nkis_videos", {"keyword": "고립은둔청년", "rows": 1}, lambda d: 0 < d["meta"]["total"] < 100),
    ("nkis_detail", {"kind": "R", "id": R}, lambda d: d["record"]["HAN_ABS"] and "이자영" in d["page"]["외부연구참여자"]),
    ("nkis_detail", {"kind": "periodical", "id": "IPVOL000000000012872", "seq": "1"},
     lambda d: d["record"]["OTP_TITLE_NM"] == "auri brief"),
    ("nkis_detail", {"kind": "seminar", "id": "OTP_0000000000018895"}, lambda d: d["record"]["CONTENT"]),
    ("nkis_detail", {"kind": "V", "id": "V0000033662"}, lambda d: d["record"]["VDO_DESC"]),
    ("nkis_detail", {"kind": "report", "id": "NOPE"}, lambda d: d["found"] is False),
    ("nkis_citation", {"kind": "research", "id": "OTP_0000000000018897", "accessed": "2026-12-28"},
     lambda d: d["citation"]["ISBN"] and not d["missing"]),
    ("nkis_citation", {"kind": "research", "id": "OBJ_00000037406", "seq": "1"},        # API 에 발행기관이 빈 자료
     lambda d: d["citation"]["publisher"] and not d["missing"]),
]


async def run(live: bool) -> int:
    bad = 0
    exe = Path(sys.executable).with_name("nkis-mcp" + (".exe" if sys.platform == "win32" else ""))      # 등록에 쓰는 바로 그 실행 파일
    params = StdioServerParameters(command=str(exe))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        info = await s.initialize()
        tools = [t.name for t in (await s.list_tools()).tools]
        print(f"연결됨: {info.serverInfo.name} · 도구 {len(tools)}개: {', '.join(tools)}")
        for name, args, ok in CALLS if live else []:
            res = await s.call_tool(name, args)
            d = json.loads(res.content[0].text)
            try:
                good = not res.isError and "error" not in d and bool(ok(d))
            except (KeyError, TypeError):
                good = False
            bad += not good
            size = d.get("meta", {}).get("total", "")
            print("OK  " if good else "실패", name, args, size, "" if good else json.dumps(d, ensure_ascii=False)[:300])
    print("모두 통과" if not bad else f"{bad}건 실패")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run("--live" in sys.argv)))
