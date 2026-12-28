"""상세 레코드 → 인용 칸(부가 기능). 검색·상세의 출력은 NKIS 칸 그대로고, 해석은 여기서만 한다."""
from __future__ import annotations

import re

_NO = re.compile(r"\s*\(\s*([A-Z][A-Z ]{0,11}\s?\d{1,4}(?:-\d+)*)\s*\)\s*$")      # (RR91-17) · (ORM 2026-42-29)
_SERIES = re.compile(r"\s*\[([^\[\]]*이슈\s?페이퍼[^\[\]]*)\]\s*$")                # [2026 KICE 이슈페이퍼]
_NAME = re.compile(r"[가-힣]{2,4}|[一-鿿]{2,4}")
_VOL = re.compile(r"제?\s*(\d+)\s*권(?:\s*제?\s*(\d+(?:\s*[/·~-]\s*\d+)?)\s*호)?")
_VOL_EN = re.compile(r"Vol\.?\s*(\d+)(?:\W+No\.?\s*(\d+(?:[/-]\d+)?))?", re.I)
_ISSUE = re.compile(r"(?:통권\s*)?제?\s*(\d+(?:-\d+)?)\s*호")
_VOL_ONLY = re.compile(r"[\d\s.,/()·~\-]|통권|합병|제|권|호|년|월|분기|반기|상|하|봄|여름|가을|겨울|No|Vol", re.I)

_ET_AL = re.compile(r"(?<=\S)\s+(?:외|등)(?:\s*\d+\s*[인명])?\s*$")                 # '공경은 외' · '홍길동 등 3인'

TYPES = {"report": "report", "research": "report", "periodical": "article-journal",
         "seminar": "event", "video": "motion_picture"}


def split_title(raw: str) -> tuple[str, str, str]:
    """(제목, 시리즈, 보고서 번호) — '(Ⅰ)'·'(3차년도)' 는 제목의 일부라 둔다."""
    t, series, no = " ".join((raw or "").split()), "", ""
    full = t
    if m := _NO.search(t):
        no, t = " ".join(m.group(1).split()), t[:m.start()]
    if m := _SERIES.search(t):
        series, t = " ".join(m.group(1).split()), t[:m.start()]
    return (t.strip(), series, no) if t.strip() else (full, "", "")


def split_people(raw: str) -> list[str]:
    """'이도석, 김연준'·'서혜정･오윤경' 은 나누고 'Chung, Sung-Yoon'·'경제·인문사회연구회' 는 하나로 둔다."""
    s = _ET_AL.sub("", " ".join((raw or "").split()))     # '공경은 외'
    if not s:
        return []
    if len(parts := s.split(" ")) > 1 and all(re.fullmatch(r"[가-힣]{3}", p) for p in parts):
        return parts                       # '고제이 최은철' — 띄어쓰기로만 나눈 이름
    parts = [p.strip() for p in re.split(r"[,;·･ㆍ・]", s) if p.strip()]
    if len(parts) > 1 and all(_NAME.fullmatch(p) for p in parts):
        return parts
    parts = [p.strip() for p in re.split(r"[,;]", s) if p.strip()]
    if len(parts) > 1 and all(_NAME.fullmatch(p) or re.search(r"[A-Za-z]\S*\s+\S", p) for p in parts):
        return parts                       # 'Alleen J. Scott, 서연미' — 성·이름이 다 든 영문 이름
    return [s]


def split_participants(raw: str) -> list[str]:
    """화면의 참여자 칸('서미,이자영'). 국문 이름이 하나라도 있으면 쉼표가 구분자다."""
    parts = [_ET_AL.sub("", p).strip() for p in re.split(r"[,;]", raw or "") if p.strip()]
    return parts if any(_NAME.fullmatch(p) for p in parts) else split_people(raw)


def _date(raw: str) -> str:
    return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}" if re.fullmatch(r"\d{8}", raw or "") else ""


def to_citation(kind: str, rec: dict[str, str], accessed: str = "",
                page: dict[str, str] | None = None) -> dict:
    """인용 칸은 CSL 이름을 따른다. NKIS 가 주지 않는 것은 비우고 `missing`·`notes` 에 적는다."""
    g = lambda k: rec.get(k, "").strip()  # noqa: E731
    c: dict = {"type": TYPES[kind], "title": "", "author": [], "issued": "", "publisher": ""}
    notes: list[str] = []
    if kind in ("report", "research"):
        title, series, no = split_title(g("OTP_HAN_NM"))
        c.update(title=title, author=split_people(g("INCHARGE_NM")), publisher=g("PUBAGC"),
                 issued=_date(g("PBL_DATE")) or g("PBL_YY"), number=no, collection_title=series,
                 genre=g("OTC_NM_STR") or g("OTC_CD_NM"), ISBN=g("ISBN"))
        if page:
            inner, outer = (split_participants(page.get(k, "")) for k in ("내부연구참여자", "외부연구참여자"))
            lead = c["author"]
            c["author"] = list(dict.fromkeys(lead + inner + outer))
            c["roles"] = {k: v for k, v in (("책임자", lead), ("내부연구참여자", inner), ("외부연구참여자", outer)) if v}
            c["ISBN"] = c["ISBN"] or page.get("ISBN", "")
            if page.get("페이지", "").isdigit() and int(page["페이지"]):
                c["number_of_pages"] = page["페이지"]
            c["keyword"] = page.get("주제어", "")
            if not c["publisher"] and page.get("소속기관"):
                c["publisher"] = page["소속기관"]
                notes.append("NKIS 에 발행기관이 비어 있어 연구책임자의 소속기관을 넣었습니다.")
            if inner or outer:
                notes.append("author 는 책임자 → 내부 → 외부 참여자 순서입니다(roles 참고). "
                             "표지의 저자 표기와 순서는 다를 수 있습니다.")
        else:
            notes.append("NKIS 화면에서 참여자를 읽지 못해 연구책임자만 실었습니다 — ORG_LINK 에서 확인하세요.")
    elif kind == "periodical":
        vol_name, article = g("VOL_HAN_NM"), g("ARTICLE_HAN_NM")
        journal = re.sub(r"^\[폐간\]\s*", "", g("OTP_TITLE_NM"))
        whole = not article or (article == vol_name and not _VOL_ONLY.sub("", article).strip())
        v = _VOL.search(vol_name) or _VOL_EN.search(vol_name)
        i = None if v else _ISSUE.search(vol_name)
        date = g("PBL_YYYYMMDD")
        c.update(title=(vol_name or journal) if whole else article, author=split_people(g("INCHARGE_NM")),
                 publisher=g("AGC_NM"), container_title=journal, issued=_date(date) or g("PBL_YY"),
                 volume=v.group(1) if v else "", issue=(v.group(2) or "") if v else (i.group(1) if i else ""),
                 volume_label=vol_name, ISBN=g("ISBN"))
        if whole:
            c["type"] = "periodical"
            notes.append("기사 하나가 아니라 권호(또는 간행물) 단위의 자료입니다.")
        if date.endswith("1231"):
            c["issued"] = date[:4]
            notes.append("NKIS 발행일이 12월 31일입니다 — 날짜를 모르는 자료에 일괄로 넣은 값일 수 있어 연도만 실었습니다.")
        if g("PAGE_CNT"):
            notes.append(f"NKIS 의 '페이지'({g('PAGE_CNT')})는 쪽수인지 시작 쪽인지 자료마다 달라 옮기지 않았습니다.")
    elif kind == "seminar":
        c.update(title=g("OTP_HAN_NM"), publisher=g("HOST_NM"), issued=_date(g("OPEN_DATE")),
                 event_place=g("OPEN_LOCATION"))
        notes.append("행사 전체의 자료입니다 — 발표자·발표 제목은 상세의 CONTENT·SCHEDULE 에 글로만 있습니다.")
    else:
        c.update(title=" ".join(g("VDO_NM").split()), publisher=g("PUBAGC"), medium="동영상")
        notes.append("NKIS 영상자료는 게시 연도를 주지 않습니다 — 영상 화면에서 확인하세요.")
    if _ET_AL.search(g("INCHARGE_NM")):
        notes.append(f"NKIS 의 이름 칸이 '{g('INCHARGE_NM')}' 입니다 — 나머지 저자는 원문에서 확인하세요.")
    if not re.search(r"\d", c.get("ISBN", "")):       # '-' 만 적힌 자료가 있다
        c.pop("ISBN", None)
    c.update(URL=g("ORG_LINK"), accessed=accessed.strip(), source="NKIS 국가정책연구포털")
    need = ["title", "issued", "publisher"] + (["author"] if kind in ("report", "research") else [])
    missing = [k for k in need if not c.get(k)]
    return {"citation": {k: v for k, v in c.items() if v}, "missing": missing, "notes": notes}
