"""NKIS 호출 — 조건 검사 · 낱말별 검색 · 상세."""
from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests

from . import __version__
from .config import (
    BASE, MAX_POOL_PAGES, MAX_ROWS, MAX_WORDS, NO_KEY, SERVICES, SOURCE, TIMEOUT, Service,
    get_api_key, prepare_network, resolve_category, resolve_kind,
)
from .parser import Block, NkisError, parse_detail, parse_list, parse_page

PAGE_PREFIX = "https://www.nkis.re.kr/"
PAGE_GAP = 1.0                         # robots.txt 의 Crawl-delay
_page_lock = threading.Lock()
_page_last = 0.0

CUT_MARK = "<이하 원문 확인>"          # NKIS 가 초록을 자른 자리에 붙이는 말


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def _clean(value: str) -> str:
    """`%`·`_` 는 서버가 와일드카드로 읽는다('_' = 전체). 앞뒤 공백도 글자로 비교하므로 걷는다."""
    return " ".join(re.sub(r"[%_]", " ", str(value)).split())


def _year(name: str, value: object) -> str:
    s = str(value).strip()
    if not re.fullmatch(r"\d{4}", s):
        raise ValueError(f"{name} 는 연도 네 자리여야 합니다: {s!r}")
    return s


def _date(name: str, value: object) -> str:
    """YYYY-MM-DD · YYYYMMDD · YYYY(그해 처음/끝)."""
    s = re.sub(r"[-./\s]", "", str(value))
    if re.fullmatch(r"\d{4}", s):
        return s + ("0101" if name == "date_from" else "1231")
    if not re.fullmatch(r"\d{8}", s):
        raise ValueError(f"{name} 는 YYYY-MM-DD 여야 합니다: {value!r}")
    return s


def build_filters(svc: Service, given: dict[str, Any]) -> dict[str, str]:
    """조건 → NKIS 요청 변수. 이 서비스에 없는 조건은 거절한다(보내면 전체 목록이 온다)."""
    out: dict[str, str] = {}
    for name, value in given.items():
        if value is None or not str(value).strip():
            continue
        param = svc.filters.get(name)
        if not param:
            raise ValueError(f"{svc.label} 검색에는 '{name}' 조건이 없습니다 — "
                             f"쓸 수 있는 조건: {', '.join(svc.filters)}")
        if name in ("year_from", "year_to"):
            v = _year(name, value)
        elif name in ("date_from", "date_to"):
            v = _date(name, value)
        elif name == "category":
            v = resolve_category(value)
        else:
            v = _clean(value)
            if name == "publisher":
                v = v.replace(" ", "")          # 발행기관 이름에는 띄어쓰기가 없다('한국 교육개발원' = 0건)
            if not v:
                raise ValueError(f"'{name}' 조건이 비었습니다(%·_ 는 쓸 수 없습니다).")
        out[param] = v
    for lo, hi in (("pblYyBegin", "pblYyEnd"), ("openDateBegin", "openDateEnd")):
        if lo in out and hi in out and out[lo] > out[hi]:
            raise ValueError("시작이 끝보다 늦습니다 — NKIS 는 이때 오류 없이 0건을 줍니다.")
    return out


class NkisClient:
    def __init__(self, *, timeout: float = TIMEOUT, retries: int = 2, pause: float = 1.0):
        prepare_network()
        self.timeout, self.retries, self.pause = timeout, max(1, retries), pause
        self._session = requests.Session()
        self._session.headers["User-Agent"] = f"nkis-openapi-mcp/{__version__}"

    # ── 호출 ────────────────────────────────────────────────────────────────
    def _get(self, op: str, params: dict[str, Any]) -> bytes:
        """⚠️ 예외 문구에 주소를 싣지 않는다 — requests 예외와 raise_for_status 는 serviceKey 를 드러낸다."""
        key = get_api_key()
        if not key:
            raise NkisError(NO_KEY, "no_key")
        try:
            r = self._session.get(f"{BASE}{op}.do", params={"serviceKey": key, **params},
                                  timeout=self.timeout, allow_redirects=False)
        except requests.exceptions.SSLError:
            raise NkisError("NKIS 인증서를 확인하지 못했습니다 — 보안 장비의 인증서가 "
                            "운영체제에 등록돼 있는지 보세요.") from None
        except requests.Timeout:
            raise NkisError(f"NKIS 응답 시간 초과({self.timeout:g}초) — 잠시 후 다시 시도하세요.",
                            retryable=True) from None
        except requests.RequestException as e:
            raise NkisError(f"NKIS 서버에 연결하지 못했습니다({type(e).__name__}).",
                            retryable=True) from None
        if r.status_code != 200:
            raise NkisError(f"NKIS 서버 오류(HTTP {r.status_code}) — 잠시 후 다시 시도하세요.",
                            retryable=r.status_code >= 500)
        return r.content

    def _call(self, op: str, params: dict[str, Any], parse):
        for attempt in range(1, self.retries + 1):
            try:
                return parse(self._get(op, params))
            except NkisError as e:
                if not e.retryable or attempt == self.retries:
                    raise
                time.sleep(self.pause * attempt)

    def _list(self, svc: Service, title: str, params: dict[str, str], page: int, rows: int) -> list[Block]:
        p: dict[str, Any] = {"pageNo": page, "rowCnt": rows, **params}
        if title:
            p[svc.title_param] = title
        return self._call(svc.list_op, p, parse_list)

    # ── 검색 ────────────────────────────────────────────────────────────────
    def search(self, kind: str, query: str = "", *, rows: int = 20, page: int = 1, **filters: Any) -> dict:
        """제목 검색. 반환은 {"meta", "records"} — 통합검색은 records 대신 유형별 "groups"."""
        kind = resolve_kind(kind)
        svc = SERVICES[kind]
        params = build_filters(svc, filters)
        rows, page = max(1, min(MAX_ROWS, int(rows))), max(1, int(page))
        words = list(dict.fromkeys(_clean(query).split()))
        notes: list[str] = []
        if (query or "").strip() and not words:
            raise ValueError("검색어가 비었습니다(%·_ 는 NKIS 가 '전체'로 읽어 쓸 수 없습니다).")

        if len(words) > 1:
            blocks, pools = self._search_words(svc, words, params, rows, page, notes)
        else:
            blocks = self._list(svc, words[0] if words else "", params, page, rows)
            pools = {}
        if not words and not params:
            notes.append("조건이 없어 전체 목록의 앞부분입니다.")
        if kind == "research" and "pubagc" in params:
            notes.append("정책/연구자료의 약 3분의 1(2007~2014년 자료 중심)은 NKIS 에 발행기관이 비어 있어 "
                         "이 조건에서 빠집니다 — 제목이나 연구책임자로도 찾아보세요.")

        meta: dict[str, Any] = {"source": SOURCE, "service": svc.label, "query": _clean(query),
                                "filters": params, "page": page, "rows": rows}
        if len(words) > 1:
            meta["matching"] = "낱말마다 물은 뒤 띄어쓰기를 뺀 제목에 모든 낱말이 든 것만 남김"
        groups = [self._group(b, pools.get(b.code), page, rows) for b in blocks]
        if kind != "all":
            g = groups[0]
            records = g.pop("records")
            meta.update(g)
            self._zero_hint(meta["total"], words, notes)
            return {"meta": {**meta, "notes": notes}, "records": records}
        by_code = {s.code: (k, s.label) for k, s in SERVICES.items() if s.code}
        out = []
        for b, g in zip(blocks, groups):
            k, label = by_code.get(b.code, (b.code, b.code))
            out.append({"kind": k, "service": label, **g})
        totals = [g["total"] for g in groups]
        meta["total"] = None if None in totals else sum(totals)
        meta["rows_note"] = "rows 는 유형마다 따로 적용된다"
        self._zero_hint(meta["total"], words, notes)
        return {"meta": {**meta, "notes": notes}, "groups": out}

    @staticmethod
    def _group(b: Block, pool: dict | None, page: int, rows: int) -> dict:
        """total 이 None 이면 끝까지 훑지 못한 것이다 — 조용히 자르지 않는다."""
        if pool and not pool["complete"]:
            return {"total": None, "matched_so_far": pool["matched"], "scanned": pool["scanned"],
                    "scan_total": pool["scan_total"], "returned": len(b.records),
                    "has_more": True, "records": b.records}
        return {"total": b.total, "returned": len(b.records),
                "has_more": page * rows < b.total, "records": b.records}

    @staticmethod
    def _zero_hint(total: int | None, words: list[str], notes: list[str]) -> None:
        if total == 0 and words:
            notes.append("NKIS 는 제목에 글자 그대로 든 것만 찾습니다 — 붙여 쓴 말은 낱말로 띄우거나"
                         "('교육불평등' → '교육 불평등') 더 짧은 말로 다시 찾아보세요.")

    def _search_words(self, svc: Service, words: list[str], params: dict[str, str], rows: int, page: int,
                      notes: list[str]) -> tuple[list[Block], dict[str, dict]]:
        """🔴 '기초 학력' 을 그대로 보내면 0건이다(제목은 '기초학력') — 낱말마다 묻고 가장 드문 쪽을 나머지로 거른다."""
        ask = sorted(words, key=len, reverse=True)[:MAX_WORDS]
        with ThreadPoolExecutor(len(ask)) as ex:
            got = list(ex.map(lambda w: self._list(svc, w, params, 1, MAX_ROWS), ask))
        i = min(range(len(ask)), key=lambda j: sum(b.total for b in got[j]))
        pool = got[i]
        last = min(MAX_POOL_PAGES, -(-max(b.total for b in pool) // MAX_ROWS))
        if last > 1:
            with ThreadPoolExecutor(3) as ex:
                for more in ex.map(lambda p: self._list(svc, ask[i], params, p, MAX_ROWS), range(2, last + 1)):
                    by_code = {b.code: b.records for b in more}
                    for b in pool:
                        b.records += by_code.get(b.code, [])
        need = [squash(w) for w in words]
        out, info = [], {}
        for b in pool:
            hits = [r for r in b.records if all(w in squash(r.get(svc.title_field, "")) for w in need)]
            complete = len(b.records) >= b.total
            info[b.code] = {"complete": complete, "matched": len(hits), "scanned": len(b.records),
                            "scan_total": b.total}
            if not complete:
                notes.append(f"'{ask[i]}' {b.total:,}건 가운데 NKIS 순서로 앞의 {len(b.records):,}건만 "
                             f"훑었습니다 — 연도·분류 조건을 더하면 끝까지 찾습니다.")
            out.append(Block(b.code, len(hits), hits[(page - 1) * rows: page * rows]))
        return out, info

    # ── 화면 ──────────────────────────────────────────────────────────────────
    def page_fields(self, url: str) -> dict[str, str]:
        """자료 화면에서 API 가 주지 않는 칸(참여자 등)을 읽는다. 실패하면 빈 dict — 상세 자체를 막지 않는다.

        인증키는 보내지 않는다. 자료 하나를 볼 때만 부르고, 화면끼리 1초를 띄운다.
        """
        global _page_last
        if not url.startswith(PAGE_PREFIX):
            return {}
        with _page_lock:
            time.sleep(max(0.0, PAGE_GAP - (time.monotonic() - _page_last)))
            _page_last = time.monotonic()
        try:
            r = self._session.get(url, timeout=self.timeout, allow_redirects=False)
        except requests.RequestException:
            return {}
        return parse_page(r.content.decode("utf-8", "replace")) if r.status_code == 200 else {}

    # ── 상세 ────────────────────────────────────────────────────────────────
    def detail(self, kind: str, id: str, seq: str = "0") -> dict:
        kind = resolve_kind(kind, detail=True)
        svc = SERVICES[kind]
        rid = str(id or "").strip()
        if not rid:
            raise ValueError("id 가 비었습니다 — 검색 결과의 OTP_ID(영상은 VDO_ID)를 넣으세요.")
        params = {"vdoId": rid} if kind == "video" else {"otpId": rid, "otpSeq": str(seq).strip() or "0"}
        meta: dict[str, Any] = {"source": SOURCE, "service": svc.label}
        try:
            rec = self._call(svc.detail_op, params, parse_detail)
        except NkisError as e:
            if e.code != "400":
                raise
            return {"found": False, "meta": meta,
                    "hint": f"{svc.label}에 이 id·seq 의 자료가 없습니다 — 연구보고서와 정책/연구자료는 id 모양이 "
                            f"같으니 kind 를, 정기간행물은 seq(OTP_SEQ)를 확인하세요."}
        notes = []
        if CUT_MARK in rec.get("HAN_ABS", ""):
            notes.append("초록이 NKIS 에서 잘려 있습니다('<이하 원문 확인>') — 나머지는 ORG_LINK 의 NKIS 화면에 있습니다.")
        if "HAN_ABS" in rec and not rec["HAN_ABS"]:
            notes.append("NKIS 에 초록이 없는 자료입니다.")
        out = {"found": True, "kind": kind, "meta": {**meta, "notes": notes}, "record": rec}
        if kind in ("report", "research"):
            out["page"] = self.page_fields(rec.get("ORG_LINK", ""))
            notes.append("page 는 API 가 주지 않아 NKIS 화면에서 읽은 칸입니다." if out["page"] else
                         "NKIS 화면에서 참여자를 읽지 못했습니다 — 참여자가 없다는 뜻이 아닙니다. ORG_LINK 에서 확인하세요.")
        return out
