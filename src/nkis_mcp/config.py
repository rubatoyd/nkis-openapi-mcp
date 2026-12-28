"""서비스 표·인증키·비밀 가리기.

값의 근거는 명세(https://www.nkis.re.kr/openSvcList.do)와 2026-12-28 실측이다 — docs/NKIS_API_GUIDE.md.
재현: `scripts/probe_api.py`.
"""
from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass, field
from urllib.parse import quote, quote_plus

BASE = "https://nkis.re.kr/nkisApi/search/"
KEY_ENV = "NKIS_openapi"
SOURCE = "NKIS 국가정책연구포털 (https://www.nkis.re.kr)"

MAX_ROWS = 1000        # rowCnt 상한 — 3,000 을 줘도 1,000건만 온다(통합검색은 유형마다 1,000건)
MAX_WORDS = 3          # 여러 낱말 — 긴 것부터 이만큼만 서버에 묻고 나머지는 받은 제목에서 거른다
MAX_POOL_PAGES = 5     # 가장 드문 낱말도 1,000건을 넘으면 이 쪽수까지만 훑는다(5,000건)
TIMEOUT = 30.0


@dataclass(frozen=True)
class Service:
    """`filters` 는 도구의 조건 이름 → NKIS 요청 변수.

    🔴 여기 없는 조건은 보내지 않고 거절한다 — NKIS 는 모르는 변수를 **오류 없이 무시하고 전체 목록**을 준다
       (세미나에 pubagc 를 주면 3,563건 전부, 연구보고서에 inchargeNm 을 주면 40,845건 전부).
    """
    code: str
    label: str
    list_op: str
    detail_op: str
    title_param: str
    title_field: str
    filters: dict[str, str] = field(default_factory=dict)


_YEARS = {"year_from": "pblYyBegin", "year_to": "pblYyEnd"}
_COMMON = {"publisher": "pubagc", "category": "lclaScsId"}

SERVICES: dict[str, Service] = {
    "report": Service("R", "연구보고서", "ReportList", "ReportDetail", "otpHanNm", "OTP_HAN_NM",
                      {**_COMMON, **_YEARS}),
    "research": Service("M", "정책/연구자료", "ResearchList", "ResearchDetail", "otpHanNm", "OTP_HAN_NM",
                        {**_COMMON, **_YEARS, "researcher": "inchargeNm", "isbn": "isbn"}),
    "periodical": Service("J", "정기간행물", "PeriodList", "PeriodDetail", "otpListNm", "OTP_LIST_NM",
                          {**_COMMON, **_YEARS, "isbn": "isbn"}),
    "seminar": Service("S", "세미나자료", "SeminarList", "SeminarDetail", "otpHanNm", "OTP_HAN_NM",
                       {"host": "hostNm", "place": "openLocation", "category": "lclaScsId",
                        "date_from": "openDateBegin", "date_to": "openDateEnd"}),
    "video": Service("V", "영상자료", "VideoList", "VideoDetail", "vdoNm", "VDO_NM",
                     {**_COMMON, "keyword": "vdoKeywdNm"}),
    # 통합검색 — 상세(TongDetail)는 유형별 상세와 같은 응답이라 쓰지 않는다
    "all": Service("", "통합검색", "TongList", "", "otpHanNm", "OTP_HAN_NM", {**_COMMON, **_YEARS}),
}
DETAIL_KINDS = tuple(k for k in SERVICES if k != "all")

# 표준분류(대분류). 이름으로 물으면 부분 일치라('교' → 교육·수송·교통·국제통상 및 외교안보) 코드로 바꿔 보낸다.
CATEGORIES = {
    "A": "종합일반", "B": "경제", "C": "산업", "D": "노동", "E": "에너지·자원", "F": "국토개발",
    "G": "수송·교통", "H": "방송·통신·정보", "I": "사회문제", "J": "보건·사회복지",
    "K": "국제통상 및 외교안보", "L": "일반공공행정 및 공공안전", "M": "교육", "N": "과학기술",
    "O": "농림·해양·수산", "P": "환경",
}

ERRORS = {
    "100": "NKIS 에 등록되지 않은 인증키입니다 — 환경변수 NKIS_openapi 의 값을 확인하세요.",
    "200": "NKIS 가 입력값을 받지 않았습니다(필수값 누락 또는 형식 오류).",
    "300": "NKIS 서비스 처리 중 오류가 났습니다 — 잠시 후 다시 시도하세요.",
    "400": "해당 자료가 없습니다.",
}

NO_KEY = (f"NKIS 인증키가 없습니다 — https://www.nkis.re.kr/openSvcList.do 에서 활용 신청 후 "
          f"사용자 환경변수 {KEY_ENV} 에 넣으세요.")


def resolve_kind(kind: str, *, detail: bool = False) -> str:
    """'report'·'R'·'연구보고서' 를 모두 받는다(통합검색 결과의 OTP_CD·OTP_CD_NM 을 그대로 넘길 수 있게)."""
    s = (kind or "").strip()
    for name, svc in SERVICES.items():
        if s.lower() == name or (svc.code and s.upper() == svc.code) or s == svc.label:
            if detail and name == "all":
                break
            return name
    allowed = ", ".join(f"{k}({SERVICES[k].code} {SERVICES[k].label})" for k in DETAIL_KINDS)
    raise ValueError(f"kind 를 알 수 없습니다: {s!r} — {allowed} 가운데 하나여야 합니다.")


def resolve_category(value: str) -> str:
    s = (value or "").strip()
    if s.upper() in CATEGORIES:
        return s.upper()
    squash = re.sub(r"\s+", "", s)
    for code, name in CATEGORIES.items():
        if squash == re.sub(r"\s+", "", name):
            return code
    raise ValueError(f"표준분류를 알 수 없습니다: {s!r} — "
                     + ", ".join(f"{c} {n}" for c, n in CATEGORIES.items()))


def get_api_key() -> str | None:
    """환경변수 → (윈도우) 사용자 환경변수 레지스트리.

    방금 넣은 값은 이미 떠 있던 프로그램의 환경에 없다 — Claude 를 다시 켜지 않아도 되도록 레지스트리도 본다.
    """
    v = (os.environ.get(KEY_ENV) or "").strip()
    if v:
        return v
    return _registry_key()


def _registry_key() -> str | None:
    if sys.platform != "win32":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, KEY_ENV)[0]).strip() or None
    except OSError:
        return None


_KEY_PARAM = re.compile(r"(?i)(serviceKey)=[^&\s\"'<>]+")


def scrub(text: object) -> str:
    """문구에서 인증키를 지운다 — URL 로 인코딩된 꼴까지."""
    s = _KEY_PARAM.sub(r"\1=***", str(text or ""))
    if key := get_api_key():
        for form in {key, quote(key, safe=""), quote_plus(key)}:
            s = s.replace(form, "***")
    return s


class _ScrubFilter(logging.Filter):
    """⚠️ 문자열 인자만 건드린다 — 전부 str() 로 바꾸면 `%d` 포맷이 터진다(자매 저장소에서 겪은 결함)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = scrub(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(scrub(a) if isinstance(a, str) else a for a in record.args)
        return True


_ready = False


def prepare_network() -> None:
    """OS 신뢰 저장소를 쓴다(SSL 검사 장비가 있는 망 — 검증은 그대로 한다) + urllib3 DEBUG 로그의 키를 가린다."""
    global _ready
    if _ready:
        return
    import truststore
    truststore.inject_into_ssl()
    for name in ("urllib3", "urllib3.connectionpool", "requests"):
        logging.getLogger(name).addFilter(_ScrubFilter())
    _ready = True
