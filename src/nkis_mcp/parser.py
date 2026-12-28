"""NKIS XML → dict. 칸 이름과 값은 NKIS 그대로 두고 앞뒤 공백만 걷는다('2026  ' → '2026')."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .config import ERRORS


class NkisError(RuntimeError):
    """사용자에게 보일 오류. 요청 주소는 절대 싣지 않는다(serviceKey 가 드러난다)."""

    def __init__(self, message: str, code: str = "", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class Block:
    """유형 하나의 목록. 통합검색 응답은 다섯 개, 나머지는 하나다."""
    code: str
    total: int
    records: list[dict[str, str]] = field(default_factory=list)


def _root(body: bytes) -> ET.Element:
    try:
        root = ET.fromstring((body or b"").strip())
    except ET.ParseError:
        raise NkisError("NKIS 응답을 읽지 못했습니다(XML 이 아닙니다) — 잠시 후 다시 시도하세요.",
                        retryable=True) from None
    code = (root.findtext("error") or "").strip()
    if code:                                   # 🔴 오류도 HTTP 200 으로 온다
        said = " ".join((root.findtext("message") or "").split())
        text = ERRORS.get(code, "NKIS 오류입니다.")
        raise NkisError(f"{text} [NKIS {code}{': ' + said if said else ''}]", code, retryable=code == "300")
    return root


def _record(el: ET.Element) -> dict[str, str]:
    return {c.tag: (c.text or "").strip() for c in el}


def _total(el: ET.Element, tag: str) -> int:
    raw = (el.findtext(tag) or "").strip()
    if not raw.isdigit():                      # 0건으로 읽으면 '자료 없음'으로 둔갑한다
        raise NkisError("NKIS 응답에 검색 건수가 없습니다 — 응답 모양이 바뀌었을 수 있습니다.")
    return int(raw)


def parse_list(body: bytes) -> list[Block]:
    root = _root(body)
    groups = [el for el in root if el.tag.startswith("RESULT_")]
    if groups:
        return [Block(g.tag[-1], _total(g, f"TOTAL_COUNT_{g.tag[-1]}"),
                      [_record(r) for r in g.iter("result")]) for g in groups]
    return [Block("", _total(root, "TOTAL_COUNT"), [_record(r) for r in root.iter("result")])]


# API 에는 없고 NKIS 화면에만 있는 칸(연구보고서·정책/연구자료). 이름은 화면에 적힌 그대로다.
PAGE_LABELS = ("책임자", "소속기관", "내부연구참여자", "외부연구참여자", "ISBN", "페이지", "주제어", "공공누리유형")


def parse_page(text: str) -> dict[str, str]:
    """자료 화면(HTML)의 서지 표 → {칸: 값}. 참여자 칸이 없으면 화면이 바뀐 것이라 빈 dict 를 준다."""
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    start = text.find('class="result_info"')
    if start < 0:
        return {}
    out: dict[str, str] = {}
    for label, body in re.findall(r"<li[^>]*>\s*<em>\s*([^<]+?)\s*</em>(.*?)</li>", text[start:], re.S):
        if label in PAGE_LABELS and label not in out:
            out[label] = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())
    return out if "내부연구참여자" in out and "외부연구참여자" in out else {}


def parse_detail(body: bytes) -> dict[str, str]:
    el = _root(body).find("result")
    if el is None:
        raise NkisError("NKIS 상세 응답에 자료가 없습니다 — 응답 모양이 바뀌었을 수 있습니다.")
    return _record(el)
