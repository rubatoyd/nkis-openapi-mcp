from __future__ import annotations

import asyncio
import json
import logging
import re

import pytest
import requests

from nkis_mcp import cli, config, server
from nkis_mcp.citation import split_participants, split_people, split_title, to_citation
from nkis_mcp.client import NkisClient, build_filters
from nkis_mcp.config import SERVICES, resolve_category, resolve_kind
from nkis_mcp.parser import NkisError, parse_detail, parse_list, parse_page

from .conftest import FAKE_KEY


def listing(titles, total=None, field="OTP_HAN_NM"):
    rows = "".join(f"<result><OTP_ID>{t}</OTP_ID><{field}>{t}</{field}></result>" for t in titles)
    n = len(titles) if total is None else total
    return f"<root><TOTAL_COUNT>{n}</TOTAL_COUNT><results>{rows}</results></root>".encode()


def error(code, message="사유"):
    return f"<root><error>{code}</error><message>{message}</message></root>".encode()


@pytest.fixture
def client(monkeypatch):
    """망 대신 `reply(op, params)` 로 답하는 클라이언트. 보낸 요청은 `c.sent` 에 남는다."""
    c = NkisClient(pause=0)
    c.sent = []

    def install(reply):
        def fake(op, params):
            c.sent.append((op, dict(params)))
            return reply(op, params)
        monkeypatch.setattr(c, "_get", fake)
        return c
    c.install = install
    return c


class Resp:
    def __init__(self, status=200, content=b""):
        self.status_code, self.content = status, content


# ── 파서 ────────────────────────────────────────────────────────────────────
def test_list_keeps_nkis_fields(fx):
    (b,) = parse_list(fx("list_report.xml"))
    assert b.total == 40845 and len(b.records) == 3
    r = b.records[0]
    assert list(r) == ["OTP_ID", "OTP_SEQ", "LCLA_SCS_ID", "LCLA_SCS_NM", "MCLA_SCS_ID", "MCLA_SCS_NM",
                       "OTP_HAN_NM", "INCHARGE_NM", "PUBAGC", "PBL_YY", "PBL_DATE", "ORG_LINK"]
    assert r["PBL_YY"] == "2026"                                  # 원문은 '2026  '
    assert r["ORG_LINK"].endswith("&otpSeq=0")


def test_combined_list_has_five_blocks(fx):
    blocks = parse_list(fx("list_all.xml"))
    assert [b.code for b in blocks] == ["R", "M", "J", "S", "V"]
    assert sum(b.total for b in blocks) == 112848
    assert all(len(b.records) == 3 and b.records[0]["OTP_CD"] == b.code for b in blocks)


@pytest.mark.parametrize("name,field", [
    ("detail_report.xml", "HAN_ABS"), ("detail_research.xml", "HAN_ABS"), ("detail_seminar.xml", "CONTENT"),
    ("detail_video.xml", "VDO_DESC"), ("detail_periodical_article.xml", "OTP_TITLE_NM")])
def test_detail(fx, name, field):
    assert parse_detail(fx(name))[field]


def test_error_in_http_200(fx):
    with pytest.raises(NkisError) as e:
        parse_detail(fx("error_400.xml"))
    assert e.value.code == "400" and not e.value.retryable


@pytest.mark.parametrize("body", [b"", b"<html>", b"<root><results/></root>"])
def test_odd_body_is_not_zero_results(body):
    with pytest.raises(NkisError):
        parse_list(body)


# ── 조건 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind,name", [("report", "researcher"), ("seminar", "publisher"), ("seminar", "year_from"),
                                       ("video", "year_from"), ("periodical", "host"), ("all", "isbn")])
def test_unsupported_filter_is_refused(client, kind, name):
    c = client.install(lambda *_: listing(["x"]))
    with pytest.raises(ValueError, match="조건이 없습니다"):
        c.search(kind, "x", **{name: "2020"})
    assert c.sent == []


def test_filters_are_mapped():
    f = build_filters(SERVICES["seminar"], {"host": " 한국교육개발원 ", "date_from": "2020-03-01", "date_to": "2021",
                                            "category": "교육", "place": ""})
    assert f == {"hostNm": "한국교육개발원", "openDateBegin": "20200301", "openDateEnd": "20211231", "lclaScsId": "M"}
    assert build_filters(SERVICES["report"], {"publisher": "한국 교육개발원"}) == {"pubagc": "한국교육개발원"}


@pytest.mark.parametrize("given", [{"year_from": "20"}, {"year_from": 2021, "year_to": 2020}, {"category": "교"},
                                   {"publisher": "%"}])
def test_bad_filter_values(given):
    with pytest.raises(ValueError):
        build_filters(SERVICES["report"], given)


def test_kind_and_category_names():
    assert [resolve_kind(k) for k in ("R", "연구보고서", "report", "정책/연구자료", "v")] == \
        ["report", "report", "report", "research", "video"]
    assert resolve_category("m") == resolve_category("교육") == "M"
    assert resolve_category("국제통상및외교안보") == "K"
    with pytest.raises(ValueError):
        resolve_kind("all", detail=True)


# ── 검색 ────────────────────────────────────────────────────────────────────
def test_single_word_is_one_call(client, fx):
    c = client.install(lambda *_: fx("list_report.xml"))
    out = c.search("report", " 고용 ", rows=3, page=2)
    assert c.sent == [("ReportList", {"pageNo": 2, "rowCnt": 3, "otpHanNm": "고용"})]
    assert out["meta"]["total"] == 40845 and out["meta"]["has_more"] and len(out["records"]) == 3
    assert "NKIS" in out["meta"]["source"]


def test_words_ignore_spacing(client):
    data = {"기초": ["기초학력 연구", "기초연금 연구", "학력과 기초"], "학력": ["기초학력 연구", "학력과 기초"]}
    c = client.install(lambda op, p: listing(data[p["otpHanNm"]]))
    out = c.search("report", "기초 학력", rows=1)
    assert out["meta"]["total"] == 2 and out["meta"]["has_more"]
    assert [r["OTP_HAN_NM"] for r in out["records"]] == ["기초학력 연구"]
    assert [r["OTP_HAN_NM"] for r in c.search("report", "기초 학력", rows=1, page=2)["records"]] == ["학력과 기초"]


def test_fourth_word_is_filtered_locally(client):
    c = client.install(lambda op, p: listing(["가나다 나라 다마 라", "가나다 나라 다마"]))
    out = c.search("report", "가나다 나라 다마 라", rows=9)
    assert len(c.sent) == 3 and out["meta"]["total"] == 2      # '라' 는 '나라' 에도 들어 있다
    assert c.search("report", "가나다 나라 다마 바", rows=9)["meta"]["total"] == 0


def test_unfinished_scan_is_reported(client):
    c = client.install(lambda op, p: listing([f"교육 정책 {p['pageNo']}"], total=9000))
    out = c.search("report", "교육 정책")
    assert out["meta"]["total"] is None and out["meta"]["scanned"] == 5 and out["meta"]["scan_total"] == 9000
    assert any("훑었습니다" in n for n in out["meta"]["notes"])


def test_scan_reads_only_needed_pages(client):
    c = client.install(lambda op, p: listing([f"교육 정책 {p['pageNo']}-{i}" for i in range(1000)], total=2000))
    out = c.search("report", "교육 정책")
    assert out["meta"]["total"] == 2000 and [p["pageNo"] for _, p in c.sent] == [1, 1, 2]


def test_combined_search_filters_each_block(client):
    def reply(op, p):
        def block(code, titles):
            inner = listing(titles).decode().replace("TOTAL_COUNT", f"TOTAL_COUNT_{code}")
            return re.sub("</?root>", "", inner).join([f"<RESULT_{code}>", f"</RESULT_{code}>"])
        body = block("R", ["기초학력", "기초"]) + block("V", ["학력 기초"])
        return f"<root><TOTAL_COUNT>3</TOTAL_COUNT>{body}</root>".encode()
    out = client.install(reply).search("all", "기초 학력")
    assert out["meta"]["total"] == 2
    assert [(g["kind"], g["total"]) for g in out["groups"]] == [("report", 1), ("video", 1)]


def test_wildcards(client):
    c = client.install(lambda *_: listing([]))
    with pytest.raises(ValueError):
        c.search("report", "%")
    c.search("report", "100%_달성")
    assert {p["otpHanNm"] for _, p in c.sent} == {"100", "달성"}


def test_notes(client):
    c = client.install(lambda *_: listing([]))
    assert any("글자 그대로" in n for n in c.search("report", "교육불평등")["meta"]["notes"])
    assert any("발행기관이 비어" in n for n in c.search("research", publisher="가")["meta"]["notes"])
    assert any("전체 목록" in n for n in c.search("report")["meta"]["notes"])


# ── 상세 ────────────────────────────────────────────────────────────────────
def test_detail_params(client, fx):
    c = client.install(lambda op, p: fx("detail_video.xml" if op == "VideoDetail" else "detail_periodical_issue.xml"))
    c.detail("V", "V0000033662")
    c.detail("periodical", "IPVOL000000000012874", "-1")
    assert c.sent == [("VideoDetail", {"vdoId": "V0000033662"}),
                      ("PeriodDetail", {"otpId": "IPVOL000000000012874", "otpSeq": "-1"})]


def test_detail_missing_and_cut_abstract(client, fx, monkeypatch):
    out = client.install(lambda *_: fx("error_400.xml")).detail("report", "NOPE")
    assert out["found"] is False and "kind" in out["hint"]
    monkeypatch.setattr(client, "page_fields", lambda url: {})
    body = "<root><result><HAN_ABS>앞부분&lt;이하 원문 확인&gt;</HAN_ABS></result></root>".encode()
    out = client.install(lambda *_: body).detail("report", "X")
    assert out["record"]["HAN_ABS"].endswith("<이하 원문 확인>") and "잘려" in out["meta"]["notes"][0]


# ── 화면에서 읽는 칸 ──────────────────────────────────────────────────────────
def test_page_fields(fx):
    p = parse_page(fx("page_report.html").decode())
    assert p["책임자"] == "유민상" and p["소속기관"] == "한국청소년정책연구원"
    assert p["내부연구참여자"] == "" and p["외부연구참여자"] == "서미,이자영"
    assert p["페이지"] == "98" and p["주제어"].startswith("고립·은둔") and p["공공누리유형"].startswith("4유형")
    assert parse_page("<html>점검 중</html>") == {}


def test_detail_adds_page_without_the_key(client, fx, monkeypatch):
    seen = []

    def get(self, url, **kw):
        seen.append((url, kw))
        return Resp(200, fx("page_report.html"))
    monkeypatch.setattr(requests.Session, "get", get)
    out = client.install(lambda *_: fx("detail_report.xml")).detail("report", "OTP_0000000000018879")
    assert out["page"]["외부연구참여자"] == "서미,이자영" and "외부연구참여자" not in out["record"]
    assert len(seen) == 1 and seen[0][0].startswith("https://www.nkis.re.kr/") and "fake" not in str(seen)


def test_unreadable_page_is_not_reported_as_no_participants(client, fx, monkeypatch):
    monkeypatch.setattr("nkis_mcp.client.PAGE_GAP", 0)

    def boom(*_a, **_k):
        raise requests.ConnectionError("x")
    monkeypatch.setattr(requests.Session, "get", boom)
    out = client.install(lambda *_: fx("detail_report.xml")).detail("report", "X")
    assert out["found"] and out["page"] == {} and any("없다는 뜻이 아닙니다" in n for n in out["meta"]["notes"])
    assert client.page_fields("https://evil.example/") == {}


def test_citation_with_participants(fx):
    rec, page = parse_detail(fx("detail_report.xml")), parse_page(fx("page_report.html").decode())
    c = to_citation("report", rec, page=page)["citation"]
    assert c["author"] == ["유민상", "서미", "이자영"] and c["ISBN"] == "979-11-5654-474-6" and c["number_of_pages"] == "98"
    assert c["roles"] == {"책임자": ["유민상"], "외부연구참여자": ["서미", "이자영"]}
    out = to_citation("research", {"OTP_HAN_NM": "가", "PBL_YY": "2009", "INCHARGE_NM": "김은경"},
                      page={"소속기관": "한국형사정책연구원", "페이지": "0"})
    assert out["citation"]["publisher"] == "한국형사정책연구원" and out["missing"] == []
    assert "number_of_pages" not in out["citation"]
    assert split_participants("이민정,한국리서치") == ["이민정", "한국리서치"]
    assert split_participants("") == []


# ── 재시도·비밀 ──────────────────────────────────────────────────────────────
def test_retry_only_when_useful(client):
    c = client.install(lambda *_: error(300))
    with pytest.raises(NkisError):
        c.search("report", "x")
    assert len(c.sent) == 2
    c.sent.clear()
    c.install(lambda *_: error(100))
    with pytest.raises(NkisError, match="인증키"):
        c.search("report", "x")
    assert len(c.sent) == 1


URL = f"https://nkis.re.kr/x.do?serviceKey={requests.utils.quote(FAKE_KEY, safe='')}&pageNo=1"


@pytest.mark.parametrize("exc", [requests.ConnectionError(URL), requests.Timeout(URL), requests.exceptions.SSLError(URL),
                                 requests.TooManyRedirects(URL)])
def test_errors_do_not_show_the_url(monkeypatch, exc):
    monkeypatch.setattr("nkis_mcp.client.time.sleep", lambda *_: None)

    def boom(*_a, **_k):
        raise exc
    monkeypatch.setattr(requests.Session, "get", boom)
    text = json.dumps(server.nkis_reports("x"), ensure_ascii=False)
    assert "error" in text and "http" not in text.lower().replace("https://www.nkis", "") and "fake" not in text


def test_http_error_and_no_redirects(monkeypatch):
    seen = {}

    def get(self, url, **kw):
        seen.update(kw)
        return Resp(302)
    monkeypatch.setattr(requests.Session, "get", get)
    assert "HTTP 302" in server.nkis_reports("x")["error"]
    assert seen["allow_redirects"] is False and seen["params"]["serviceKey"] == FAKE_KEY


def test_scrub_and_log_filter():
    assert "fake" not in config.scrub(f"a {URL} b {FAKE_KEY}")
    rec = logging.LogRecord("urllib3", 10, "", 0, '"%s" %d', (URL, 200), None)
    config._ScrubFilter().filter(rec)
    assert "fake" not in rec.getMessage() and rec.getMessage().endswith("200")


def test_no_key(monkeypatch):
    monkeypatch.delenv(config.KEY_ENV)
    assert server.nkis_status()["ok"] is False
    assert config.KEY_ENV in server.nkis_reports("x")["error"]


# ── 인용(부가) ───────────────────────────────────────────────────────────────
def test_split_title():
    assert split_title("기초학력 연구[2026 KICE 이슈페이퍼](ORM 2026-42-29)") == \
        ("기초학력 연구", "2026 KICE 이슈페이퍼", "ORM 2026-42-29")
    assert split_title("고교학점제 연구(Ⅰ)")[0] == "고교학점제 연구(Ⅰ)"


@pytest.mark.parametrize("raw,want", [
    ("이도석, 김연준", ["이도석", "김연준"]), ("서혜정･오윤경", ["서혜정", "오윤경"]),
    ("Chung, Sung-Yoon", ["Chung, Sung-Yoon"]), ("경제·인문사회연구회", ["경제·인문사회연구회"]),
    ("Alleen J. Scott, 서연미", ["Alleen J. Scott", "서연미"]), ("", []),
    ("공경은 외", ["공경은"]), ("고제이 최은철", ["고제이", "최은철"]), ("Park Yongok", ["Park Yongok"])])
def test_split_people(raw, want):
    assert split_people(raw) == want


def test_citation_from_real_details(fx):
    r = to_citation("report", parse_detail(fx("detail_report.xml")), "2026-12-28")
    assert r["missing"] == [] and r["citation"]["author"] == ["유민상"] and r["citation"]["issued"] == "2026-09-25"
    assert r["citation"]["accessed"] == "2026-12-28" and "nkis.re.kr" in r["citation"]["URL"]
    a = to_citation("periodical", parse_detail(fx("detail_periodical_article.xml")))["citation"]
    assert a["type"] == "article-journal" and a["container_title"] == "auri brief" and len(a["author"]) == 5
    i = to_citation("periodical", parse_detail(fx("detail_periodical_issue.xml")))["citation"]
    assert i["type"] == "periodical" and i["title"] == "2026년 3분기"
    assert to_citation("seminar", parse_detail(fx("detail_seminar.xml")))["citation"]["issued"] == "2026-12-16"
    assert to_citation("video", parse_detail(fx("detail_video.xml")))["missing"] == ["issued"]


def test_citation_volume_and_placeholder_date():
    rec = {"OTP_TITLE_NM": "형사정책연구", "VOL_HAN_NM": "제15권 제3호(통권 제59호, 2004·가을호)",
           "ARTICLE_HAN_NM": "경찰단계의 비범죄화", "PBL_YYYYMMDD": "20041231", "PAGE_CNT": "385", "INCHARGE_NM": "이호중"}
    out = to_citation("periodical", rec)
    c = out["citation"]
    assert (c["volume"], c["issue"], c["issued"]) == ("15", "3", "2004") and "page" not in c
    en = to_citation("periodical", {**rec, "VOL_HAN_NM": "Vol. 13, No. 1"})["citation"]
    assert (en["volume"], en["issue"]) == ("13", "1")
    assert "ISBN" not in to_citation("research", {"OTP_HAN_NM": "가", "ISBN": "-"})["citation"]
    many = to_citation("periodical", {**rec, "INCHARGE_NM": "공경은 외 2인"})
    assert many["citation"]["author"] == ["공경은"] and any("나머지 저자" in n for n in many["notes"])
    whole = to_citation("periodical", {**rec, "VOL_HAN_NM": "제149호", "ARTICLE_HAN_NM": "제149호",
                                       "OTP_TITLE_NM": "[폐간]산업경제정보"})["citation"]
    assert whole["type"] == "periodical" and whole["issue"] == "149" and whole["container_title"] == "산업경제정보"


# ── 도구·CLI ─────────────────────────────────────────────────────────────────
def test_tools_are_read_only_and_match_service_filters():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    assert len(tools) == 10 and all(t.annotations.readOnlyHint for t in tools.values())
    for name, kind in {"nkis_reports": "report", "nkis_research": "research", "nkis_periodicals": "periodical",
                       "nkis_seminars": "seminar", "nkis_videos": "video", "nkis_search_all": "all"}.items():
        assert set(tools[name].inputSchema["properties"]) == {"query", "rows", "page", *SERVICES[kind].filters}


def test_tool_caps_rows(monkeypatch, fx):
    seen = {}

    def get(self, url, **kw):
        seen.update(kw["params"])
        return Resp(200, fx("list_report.xml"))
    monkeypatch.setattr(requests.Session, "get", get)
    out = server.nkis_reports("x", rows=500)
    assert seen["rowCnt"] == 100 and any("100건" in n for n in out["meta"]["notes"])


def test_cli(monkeypatch, capsys, fx):
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: Resp(200, fx("list_report.xml")))
    assert cli.main(["search", "report", "고용", "평등", "--year-from", "2020"]) == 0
    assert json.loads(capsys.readouterr().out)["meta"]["total"] is None
    assert cli.main(["search", "video", "x", "--year-from", "2020"]) == 1
