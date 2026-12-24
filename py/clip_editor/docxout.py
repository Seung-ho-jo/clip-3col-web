"""홍보팀 'Daily News Clipping' 양식의 워드(.docx) 한 파일을 만든다.

  data = make_clipping([Article(...), ...], date="2026-11-06")

양식(사용자가 준 뉴스클리핑 워드·사람이 만든 PDF 기준)
- 모든 쪽: 오른쪽 위 'Daily News Clipping  2026. 11. 6 (금)', 분홍 띠, 아래 가운데 '홍 보 팀'
- 첫머리에 <목차>: '▶ 식품/유통업계 관련 뉴스' 아래 '1. 제목 (매체, 지면 구분, 쪽)'. 당일 기사가 아니면 날짜도. 번호는 1, 2, 3 … 순서대로
- 기사는 목차 순서대로 기사마다 새 쪽, 첫 기사 위에 '▶ … 관련 뉴스'

기사 하나는 반드시 한 쪽에 넣는다(여러 장을 묶은 기사도). 본문 글자 높이는 모든 기사가 똑같다: 기사들이 모두 한 쪽에 들어가는
가장 큰 크기(최대 TARGET_MM). FLOOR_MM 보다 작아져야 들어가는 기사만 따로 줄이고 나머지는 거기에 끌려가지 않는다.
보통 기사는 정중앙보다 살짝 위(NORMAL_Y), 첫 기사는 '▶' 두 칸 아래(FIRST_Y)에, 큰 기사는 '홍 보 팀'을 가리더라도 띠 바로 아래부터 크게 넣는다.
그림은 끌어 옮기기 쉽게 '텍스트 앞'으로 놓는다.
쪽 배치는 plan() 이 정하고, 워드(make_clipping)와 화면 미리 보기(web.preview)가 같이 쓴다.
"""

from __future__ import annotations

import datetime
import io
import re
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape as _escape

import cv2
import numpy as np
from PIL import Image, ImageOps

EMU_PER_MM = 36000
PAGE_W = 210.0
BODY_W = 186.0  # 기사가 쓸 수 있는 너비 (mm)
TOP, HEAD, END = 27.0, 7.5, 288.0  # 띠 아래 첫 자리 / 첫 기사 쪽의 '▶' 줄 높이 / 기사가 내려갈 수 있는 끝
TEAM = 266.0  # '홍 보 팀' 위 끝. 넘지 않아도 되는 기사는 넘지 않게 올려 놓는다
NORMAL_Y, FIRST_Y = 64.0, 46.0  # 보통 기사(엔터 5칸쯤) / 첫 기사('▶' 다음 두 칸) 의 위 끝
TARGET_MM = 3.0  # 본문 글자 높이의 최대 (사람이 만든 12/10·12/21 워드는 2.6~3.2, 대개 2.9 안팎)
FLOOR_MM = 2.5  # 이보다 작아야 들어가는 기사에는 다른 기사를 맞추지 않는다
GAP = 5.0  # 묶인 이미지 사이 (mm)
PINK = "E21776"
SECTION = "식품/유통업계 관련 뉴스"


@dataclass
class Article:
    data: bytes  # 이미지 파일
    char_h: int  # 본문 글자 높이(px)
    title: str = ""
    press: str = ""
    place: str = ""  # '온라인뉴스' | '경제, 19면'
    date: str = ""  # '11월 5일'
    join: bool = False  # 앞 기사에 묶인 이미지: 번호 없이 바로 아래에 이어 붙인다
    asis: bool = False  # 원본 그대로 (바깥 여백만 잘라 냄)
    cols: int = 3


def escape(text: str) -> str:
    text = "".join(c for c in str(text) if c >= " ")
    return _escape(text, {'"': "&quot;"})


def _trim(img: Image.Image) -> Image.Image:
    """바깥 흰 여백을 잘라 낸다."""
    g = np.asarray(img.convert("L")).astype(np.int16)
    paper = int(np.median(g))
    m = np.abs(g - paper) > 40
    ys, xs = np.flatnonzero(m.sum(1) > 1), np.flatnonzero(m.sum(0) > 1)
    if not len(ys) or not len(xs):
        return img
    p = 4
    return img.crop((max(0, xs[0] - p), max(0, ys[0] - p), min(img.width, xs[-1] + 1 + p), min(img.height, ys[-1] + 1 + p)))


def glyph_h(img: Image.Image, char_h: int) -> float:
    """본문 글자 높이를 px 소수점까지. char_h 는 정수라서 작은 지면끼리는 5% 넘게 어긋난다."""
    g = np.asarray(img.convert("L")).astype(np.int16)
    ink = (int(np.median(g)) - g > 60).astype(np.uint8)
    k = max(3, int(char_h * 0.7))
    lines = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((1, k), np.uint8))
    st = cv2.connectedComponentsWithStats(lines, connectivity=8)[2][1:]
    hs, ws = st[:, 3], st[:, 2]
    ok = (np.abs(hs - char_h) <= max(2, 0.12 * char_h)) & (ws >= 4 * hs)
    return float(np.average(hs[ok], weights=ws[ok])) if ok.sum() >= 8 else float(max(1, char_h))


FONT = '<w:rFonts w:ascii="맑은 고딕" w:eastAsia="맑은 고딕" w:hAnsi="맑은 고딕"/>'


def _run(text: str, size: int = 20, bold: bool = False, color: str = "000000") -> str:
    b = "<w:b/>" if bold else ""
    return (f'<w:r><w:rPr>{FONT}{b}<w:color w:val="{color}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>')


def _para(runs: str = "", ppr: str = "") -> str:
    return f'<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>'


EXACT = '<w:spacing w:before="0" w:after="0" w:line="300" w:lineRule="exact"/>'
BREAK = "<w:pageBreakBefore/>"


def _heading(brk: bool = False) -> str:
    return _para(_run("▶ " + SECTION, bold=True, color=PINK), (BREAK if brk else "") + EXACT)


def _same_day(text: str, day: datetime.date) -> bool:
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", text)
    return bool(m) and (int(m[1]), int(m[2])) == (day.month, day.day)


def toc_lines(arts: list[Article], day: datetime.date) -> list[str]:
    """'제목 (매체, 경제, 19면)'. 날짜는 클리핑 날짜(day)와 다른 기사에만 붙인다."""
    out = []
    for i, a in enumerate(arts):
        if i and a.join:
            continue
        place = re.sub(r"(?<![0-9A-Za-z])([A-Z]?)0*(\d{1,3})\s*면?$", r"\1\2면", a.place.strip())  # B01 → B1면
        src = ", ".join(x for x in (a.press.strip(), place, "" if _same_day(a.date, day) else a.date.strip()) if x)
        out.append(a.title.strip() + (f" ({src})" if src else ""))
    return out


@dataclass
class Placed:
    img: Image.Image
    fmt: str
    w: float  # mm
    h: float


@dataclass
class PagePlan:
    no: int  # 기사 번호 (1부터) = 쪽 순서
    index: int  # articles 에서 이 기사 첫 그림의 자리
    title: str
    items: list  # [Placed] 위에서 아래로
    char_mm: float  # 본문 글자 높이
    small: bool  # 다른 기사보다 글자가 작다 (너무 커서 따로 줄인 기사)

    @property
    def height(self) -> float:
        return sum(p.h for p in self.items) + GAP * (len(self.items) - 1)

    @property
    def top(self) -> float:
        """첫 그림의 위 끝 (종이 위 끝에서 mm)."""
        first = self.no == 1
        return max(TOP + (HEAD if first else 0), min(FIRST_Y if first else NORMAL_Y, TEAM - self.height))


def plan(articles: list[Article]) -> list[PagePlan]:
    """기사마다 한 쪽. 묶인 이미지는 같은 쪽 아래에 이어 붙이고, 글자 크기는 모든 기사가 똑같게."""
    groups: list[tuple[int, list]] = []
    for k, a in enumerate(articles):
        im = Image.open(io.BytesIO(a.data), formats=("JPEG", "PNG", "WEBP", "GIF", "BMP"))
        fmt = "JPEG" if im.format == "JPEG" else "PNG"
        im = ImageOps.exif_transpose(im).convert("RGB")
        c = glyph_h(im, a.char_h)  # 여백을 자르기 전에 잰다 (종이색을 알아보기 쉽게)
        if not (a.join and groups):
            groups.append((k, []))
        groups[-1][1].append((_trim(im), fmt, c))
    fits = []  # 기사마다 한 쪽에 들어가는 가장 큰 글자 높이
    for n, (_, ims) in enumerate(groups):
        room = END - TOP - (0 if n else HEAD) - GAP * (len(ims) - 1)
        fits.append(min(room / sum(im.height / c for im, _, c in ims), min(BODY_W * c / im.width for im, _, c in ims)))
    size = min(TARGET_MM, min((f for f in fits if f >= FLOOR_MM), default=max(fits)))
    pages = []
    for n, ((k, ims), fit) in enumerate(zip(groups, fits)):
        mm = min(size, fit)
        items = [Placed(im, fmt, im.width / c * mm, im.height / c * mm) for im, fmt, c in ims]
        pages.append(PagePlan(n + 1, k, articles[k].title, items, mm, mm < 0.95 * size))
    return pages


def _toc(arts: list[Article], day: datetime.date) -> str:
    out = [_para(_run("<목차>", bold=True, color=PINK), EXACT), _para(ppr=EXACT), _heading()]
    ppr = ('<w:tabs><w:tab w:val="left" w:pos="440"/></w:tabs><w:spacing w:before="0" w:after="0" w:line="320" w:lineRule="exact"/>'
           '<w:ind w:left="440" w:hanging="440"/>')
    for no, text in enumerate(toc_lines(arts, day), 1):
        out.append(_para(_run(f"{no}.") + "<w:r><w:tab/></w:r>" + _run(text), ppr))
    return "".join(out)


def _drawing(rid: str, n: int, p: "Placed", y: float, name: str) -> str:
    """'텍스트 앞' 그림. 자리는 종이 기준이라 글을 고쳐도 밀리지 않는다."""
    name = escape(name)
    cx, cy, px, py = (int(v * EMU_PER_MM) for v in (p.w, p.h, (PAGE_W - p.w) / 2, y))
    return f"""<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{251658240 + n}" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:posOffset>{px}</wp:posOffset></wp:positionH>
<wp:positionV relativeFrom="page"><wp:posOffset>{py}</wp:posOffset></wp:positionV>
<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/><wp:docPr id="{n}" name="{name}"/>
<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>
<pic:nvPicPr><pic:cNvPr id="{n}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
</pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>"""


NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def header_text(day: datetime.date) -> str:
    return f"Daily News Clipping   {day.year}. {day.month}. {day.day} ({'월화수목금토일'[day.weekday()]})"


def _header(day: datetime.date) -> str:
    text = header_text(day)
    zero = '<w:spacing w:before="0" w:after="0"/>'
    return (f'{XML}<w:hdr {NS}>' + _para(_run(text, 28, True), zero + '<w:jc w:val="right"/>')
            + _para(ppr=zero + '<w:rPr><w:sz w:val="10"/></w:rPr>')
            + '<w:tbl><w:tblPr><w:tblW w:w="11610" w:type="dxa"/><w:tblInd w:w="-981" w:type="dxa"/><w:tblLayout w:type="fixed"/></w:tblPr>'
              '<w:tblGrid><w:gridCol w:w="11610"/></w:tblGrid><w:tr><w:trPr><w:trHeight w:val="139"/></w:trPr>'
              f'<w:tc><w:tcPr><w:tcW w:w="11610" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="{PINK}"/></w:tcPr>'
            + _para(ppr=zero + '<w:rPr><w:sz w:val="8"/></w:rPr>') + "</w:tc></w:tr></w:tbl>"
            + _para(ppr=zero + '<w:rPr><w:sz w:val="16"/></w:rPr>') + "</w:hdr>")


def make_clipping(articles: list[Article], date: str) -> bytes:
    """articles 는 넣을 순서대로. date 는 'YYYY-MM-DD' (머리 날짜)."""
    if not articles:
        raise ValueError("넣을 기사가 없습니다")
    day = datetime.date.fromisoformat(date)
    body, rels, media = [_toc(articles, day), _heading(brk=True)], [], []

    for i, page in enumerate(plan(articles)):
        y, runs = page.top, []
        for p in page.items:
            buf = io.BytesIO()
            p.img.save(buf, p.fmt, **({"quality": 93, "subsampling": 0} if p.fmt == "JPEG" else {}))
            n = len(media) + 1
            ext = "jpeg" if p.fmt == "JPEG" else "png"
            media.append((f"word/media/image{n}.{ext}", buf.getvalue()))
            rels.append(f'<Relationship Id="img{n}" Type="{REL}/image" Target="media/image{n}.{ext}"/>')
            runs.append(_drawing(f"img{n}", n, p, y, page.title or f"기사 {n}"))
            y += p.h + GAP
        body.append(_para("".join(runs), (BREAK if i else "") + EXACT))  # 쪽마다 빈 줄 하나에 그림을 건다

    doc = (f"{XML}<w:document {NS}><w:body>{''.join(body)}<w:sectPr>"
           '<w:headerReference w:type="default" r:id="hdr"/><w:footerReference w:type="default" r:id="ftr"/>'
           '<w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="1134" w:bottom="851" w:left="1134" w:header="540" w:footer="992" w:gutter="0"/>'
           "</w:sectPr></w:body></w:document>")
    footer = f'{XML}<w:ftr {NS}>' + _para(_run("홍   보   팀", 26, True, PINK), '<w:spacing w:before="0" w:after="0"/><w:jc w:val="center"/>') + "</w:ftr>"
    wml = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    pkg = "http://schemas.openxmlformats.org/package/2006"
    parts = {
        "[Content_Types].xml": f'{XML}<Types xmlns="{pkg}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Default Extension="jpeg" ContentType="image/jpeg"/>'
        f'<Override PartName="/word/document.xml" ContentType="{wml}.document.main+xml"/>'
        f'<Override PartName="/word/header1.xml" ContentType="{wml}.header+xml"/><Override PartName="/word/footer1.xml" ContentType="{wml}.footer+xml"/></Types>',
        "_rels/.rels": f'{XML}<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": doc,
        "word/header1.xml": _header(day),
        "word/footer1.xml": footer,
        "word/_rels/document.xml.rels": f'{XML}<Relationships xmlns="{pkg}/relationships"><Relationship Id="hdr" Type="{REL}/header" Target="header1.xml"/>'
        f'<Relationship Id="ftr" Type="{REL}/footer" Target="footer1.xml"/>{"".join(rels)}</Relationships>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in parts.items():
            z.writestr(path, text)
        for path, data in media:
            z.writestr(path, data, compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()
