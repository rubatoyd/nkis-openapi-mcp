"""docs/NKIS_API_GUIDE.md 의 사실을 다시 잰다(실제 호출 약 30회 · 30초 안팎). 키 값은 출력하지 않는다.

    uv run python scripts/probe_api.py

건수는 날마다 늘므로 관계만 본다. 실패가 나오면 NKIS 가 바뀐 것이다 — 문서와 코드를 함께 고칠 것.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from nkis_mcp.client import NkisClient
from nkis_mcp.config import SERVICES
from nkis_mcp.parser import NkisError, parse_detail, parse_list

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
C = NkisClient()


def total(op, **p):
    return sum(b.total for b in C._call(op, {"pageNo": 1, "rowCnt": 1, **p}, parse_list))


def rows(op, **p):
    return [len(b.records) for b in C._call(op, p, parse_list)]


def code(op, **p):
    try:
        C._call(op, p, parse_detail if "Detail" in op else parse_list)
    except NkisError as e:
        return e.code
    return ""


def same_detail(cd, kind, id, seq="0"):
    a = C._call("TongDetail", {"otpId": id, "otpSeq": seq, "otpCd": cd}, parse_detail)
    return a == C.detail(kind, id, seq)["record"]


CHECKS = [
    ("여섯 목록이 모두 응답한다", lambda: all(total(s.list_op) > 1000 for s in SERVICES.values())),
    ("띄어쓰기가 다르면 0건", lambda: total("ReportList", otpHanNm="기초학력") > 0 == total("ReportList", otpHanNm="기초 학력")),
    ("앞뒤 공백도 글자로 본다", lambda: total("ReportList", otpHanNm=" 기초학력 ") < total("ReportList", otpHanNm="기초학력")),
    ("_ 는 전체로 읽힌다", lambda: total("VideoList", vdoNm="_") == total("VideoList")),
    ("rowCnt 상한 1,000", lambda: rows("SeminarList", pageNo=1, rowCnt=3000) == [1000]),
    ("통합검색은 유형마다 1,000건", lambda: rows("TongList", pageNo=1, rowCnt=3000) == [1000] * 5),
    ("세미나는 pubagc 를 무시하고 전체를 준다", lambda: total("SeminarList", pubagc="한국교육개발원") == total("SeminarList")),
    ("영상은 연도를 무시한다", lambda: total("VideoList", pblYyBegin=2020, pblYyEnd=2021) == total("VideoList")),
    ("연구보고서는 연구책임자를 무시한다", lambda: total("ReportList", inchargeNm="구미영") == total("ReportList")),
    ("분류 이름은 부분 일치", lambda: total("ReportList", lclaScsNm="교") > total("ReportList", lclaScsNm="교육")),
    ("분류 코드 M = 교육", lambda: total("ReportList", lclaScsId="M") == total("ReportList", lclaScsNm="교육")),
    ("거꾸로 된 연도는 오류 없이 0건", lambda: total("ResearchList", pblYyBegin=2021, pblYyEnd=2020) == 0),
    ("없는 자료 = 400", lambda: code("ReportDetail", otpId="NOPE", otpSeq="0") == "400"),
    ("필수값 누락 = 200", lambda: code("ReportDetail", otpId="NOPE") == "200"),
    ("형식 오류 = 200", lambda: code("SeminarList", openDateBegin="2020") == "200"),
    ("통합 상세 = 유형별 상세(R·J·S·V·M)", lambda: all((
        same_detail("R", "report", "OTP_0000000000018879"), same_detail("J", "periodical", "IPVOL000000000012872", "1"),
        same_detail("S", "seminar", "OTP_0000000000018895"), same_detail("V", "video", "V0000033662"),
        same_detail("M", "research", "OTP_0000000000018897")))),
]


def run(check):
    name, fn = check
    try:
        return name, bool(fn()), ""
    except Exception as e:  # noqa: BLE001
        return name, False, f"{type(e).__name__}: {e}"


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(run, CHECKS))
    for name, ok, why in res:
        print("OK  " if ok else "다름", name, why)
    raise SystemExit(0 if all(ok for _, ok, _ in res) else 1)
