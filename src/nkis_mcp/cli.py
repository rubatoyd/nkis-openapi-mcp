"""CLI — `nkis status` · `nkis search report 기초 학력` · `nkis detail report <id>` · `nkis cite …`. 출력은 JSON."""
from __future__ import annotations

import argparse
import json
import sys

from . import server
from .client import NkisClient
from .config import DETAIL_KINDS, SERVICES, scrub

FILTERS = sorted({f for s in SERVICES.values() for f in s.filters})


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):       # Windows 콘솔은 cp949 라 '·' 하나에도 죽는다
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="nkis", description="NKIS 국가정책연구포털 검색")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="인증키·응답 확인")
    sub.add_parser("guide", help="유형별 조건과 표준분류")
    s = sub.add_parser("search", help="제목 검색")
    s.add_argument("kind", choices=list(SERVICES))
    s.add_argument("query", nargs="*")
    s.add_argument("--rows", type=int, default=20)
    s.add_argument("--page", type=int, default=1)
    for f in FILTERS:
        s.add_argument("--" + f.replace("_", "-"), default="")
    for name in ("detail", "cite"):
        d = sub.add_parser(name, help="상세" if name == "detail" else "인용 칸")
        d.add_argument("kind", choices=list(DETAIL_KINDS))
        d.add_argument("id")
        d.add_argument("--seq", default="0")
        if name == "cite":
            d.add_argument("--accessed", default="")
    a = ap.parse_args(argv)
    if a.cmd == "search":
        try:
            out = NkisClient().search(a.kind, " ".join(a.query), rows=a.rows, page=a.page,
                                      **{f: getattr(a, f) for f in FILTERS})
        except (ValueError, RuntimeError) as e:
            out = {"error": scrub(e)}
    elif a.cmd == "detail":
        out = server.nkis_detail(a.kind, a.id, a.seq)
    elif a.cmd == "cite":
        out = server.nkis_citation(a.kind, a.id, a.seq, a.accessed)
    else:
        out = server.nkis_status() if a.cmd == "status" else server.nkis_guide()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if "error" in out or out.get("ok") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
