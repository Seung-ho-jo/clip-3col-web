"""홍보팀 'Daily News Clipping' 양식의 워드(.docx) 한 파일을 만든다.

  data = make_clipping([Article(...), ...], date="2026-11-06")

양식(사용자가 준 뉴스클리핑 워드·사람이 만든 PDF 기준)
- 모든 쪽: 오른쪽 위 'Daily News Clipping  2026. 11. 6 (금)', 분홍 띠, 아래 가운데 '홍 보 팀'
- 첫머리에 <목차>: '▶ 식품/유통업계 관련 뉴스' 아래 '1. 제목 (매체, 지면 구분, 쪽)'. 당일 기사가 아니면 날짜도. 번호는 1, 2, 3 … 순서대로
- 기사는 목차 순서대로 기사마다 새 쪽, 첫 기사 위에 '▶ … 관련 뉴스'

본문 글자 높이를 모두 TARGET_MM 로 똑같이 맞춘다. 한 쪽보다 큰 기사는 그 기사만 쪽에 맞게 줄이고 나머지는 그대로 둔다.
길어서 넘치는 1단짜리(온라인) 기사는 빈 줄에서 잘라 다음 쪽으로 잇는다. 기사는 쪽의 위아래 가운데에 놓는다.
쪽 배치는 plan() 이 정하고, 워드(make_clipping)와 화면 미리 보기(web.preview)가 같이 쓴다.
"""

from __future__ import annotations

import datetime
import io
import re
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape as _escape

import numpy as np
from PIL import Image, ImageOps

EMU_PER_MM = 36000
BODY_W, BODY_H = 186.0, 224.0  # 기사가 쓸 수 있는 자리 (띠 아래 ~ '홍 보 팀' 위, '▶' 줄 자리는 뺌)
SIDE = 454  # 기사는 글 여백(170mm)보다 양옆으로 8mm 씩 넓게 (twip)
TARGET_MM = 3.3  # 본문 글자 높이 (사람이 만든 클리핑 PDF 는 3.0)
GAP = 5.0  # 묶인 이미지 사이 (mm)
SQUEEZE = 0.85  # 묶은 기사는 이만큼까지 줄여서 한 쪽에 들어가면 줄인다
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
    """바깥 흰 여백을 잘라 낸다 (원본 그대로 넣는 기사)."""
    g = np.asarray(img.convert("L")).astype(np.int16)
    paper = int(np.median(g))
    m = np.abs(g - paper) > 40
    ys, xs = np.flatnonzero(m.sum(1) > 1), np.flatnonzero(m.sum(0) > 1)
    if not len(ys) or not len(xs):
        return img
    p = 4
    return img.crop((max(0, xs[0] - p), max(0, ys[0] - p), min(img.width, xs[-1] + 1 + p), min(img.height, ys[-1] + 1 + p)))


def split_rows(img: Image.Image, limit: int) -> list[Image.Image]:
    """세로가 limit px 를 넘으면 글줄·사진을 가르지 않는 빈 줄에서 자른다."""
    out, top = [], 0
    g = np.asarray(img.convert("L")).astype(np.int16)
    blank = (np.abs(g - int(np.median(g))) > 40).sum(1) <= 1
    while img.height - top > limit:
        lo = top + int(0.45 * limit)
        rows = np.flatnonzero(blank[lo : top + limit])
        cut = lo + int(rows[-1]) if len(rows) else top + limit
        out.append(img.crop((0, top, img.width, cut)))
        top = cut
        while top < img.height and blank[top]:
            top += 1
    if top < img.height:
        out.append(img.crop((0, top, img.width, img.height)))
    return out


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
        src = ", ".join(x for x in (a.press.strip(), a.place.strip(), "" if _same_day(a.date, day) else a.date.strip()) if x)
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
    no: int  # 기사 번호 (1부터)
    index: int  # articles 에서 이 쪽 첫 그림의 자리
    title: str
    items: list  # [Placed] 위에서 아래로

    @property
    def height(self) -> float:
        return sum(p.h for p in self.items) + GAP * (len(self.items) - 1)

    @property
    def top(self) -> float:
        """첫 그림 위에 비워 둘 높이(mm): 쪽 가운데로."""
        return max(0.0, (BODY_H - self.height) / 2)


def plan(articles: list[Article]) -> list[PagePlan]:
    """기사 그림들을 쪽에 나눠 놓는다. 기사마다 새 쪽, 묶인 이미지는 자리가 남으면 같은 쪽 아래에."""
    pages: list[PagePlan] = []
    no, i = 0, 0
    while i < len(articles):
        j = i + 1
        while j < len(articles) and articles[j].join:
            j += 1
        no += 1
        placed = []
        for k in range(i, j):
            a = articles[k]
            im = Image.open(io.BytesIO(a.data), formats=("JPEG", "PNG", "WEBP", "GIF", "BMP"))
            fmt = "JPEG" if im.format == "JPEG" else "PNG"
            im = ImageOps.exif_transpose(im).convert("RGB")
            if a.asis:
                im = _trim(im)
            split = a.asis and a.cols <= 1
            mm = min(TARGET_MM / max(1, a.char_h), BODY_W / im.width)  # 1px 이 몇 mm 인가
            if not split:
                mm = min(mm, BODY_H / im.height)
            for piece in split_rows(im, int(BODY_H / mm)) if split else [im]:
                placed.append((k, Placed(piece, fmt, piece.width * mm, piece.height * mm)))
        gaps, total = GAP * (j - i - 1), sum(p.h for _, p in placed)
        if len(placed) == j - i > 1 and total > BODY_H - gaps >= SQUEEZE * total:
            f = (BODY_H - gaps) / total
            for _, p in placed:
                p.w, p.h = p.w * f, p.h * f
        first = True
        for k, p in placed:
            if first or pages[-1].height + GAP + p.h > BODY_H + 0.01:
                pages.append(PagePlan(no, k, articles[i].title, []))
            pages[-1].items.append(p)
            first = False
        i = j
    return pages


def _toc(arts: list[Article], day: datetime.date) -> str:
    out = [_para(_run("<목차>", bold=True, color=PINK), EXACT), _para(ppr=EXACT), _heading()]
    ppr = ('<w:tabs><w:tab w:val="left" w:pos="440"/></w:tabs><w:spacing w:before="0" w:after="0" w:line="320" w:lineRule="exact"/>'
           '<w:ind w:left="440" w:hanging="440"/>')
    for no, text in enumerate(toc_lines(arts, day), 1):
        out.append(_para(_run(f"{no}.") + "<w:r><w:tab/></w:r>" + _run(text), ppr))
    return "".join(out)


def _drawing(rid: str, n: int, cx: int, cy: int, name: str) -> str:
    name = escape(name)
    return f"""<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="{name}"/>
<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>
<pic:nvPicPr><pic:cNvPr id="{n}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"""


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
    body, rels, media = [_toc(articles, day), _heading(brk=True) + _para(ppr=EXACT)], [], []

    def gap(mm: float, brk: bool = False) -> str:  # 높이가 정해진 빈 줄
        return _para(ppr=(BREAK if brk else "") + f'<w:spacing w:before="0" w:after="0" w:line="{max(20, int(mm * 1440 / 25.4))}" w:lineRule="exact"/>')

    for i, page in enumerate(plan(articles)):
        body.append(gap(page.top, brk=i > 0))
        for k, p in enumerate(page.items):
            if k:
                body.append(gap(GAP))
            buf = io.BytesIO()
            p.img.save(buf, p.fmt, **({"quality": 93, "subsampling": 0} if p.fmt == "JPEG" else {}))
            n = len(media) + 1
            ext = "jpeg" if p.fmt == "JPEG" else "png"
            media.append((f"word/media/image{n}.{ext}", buf.getvalue()))
            rels.append(f'<Relationship Id="img{n}" Type="{REL}/image" Target="media/image{n}.{ext}"/>')
            ppr = f'<w:spacing w:before="0" w:after="0"/><w:ind w:left="-{SIDE}" w:right="-{SIDE}"/><w:jc w:val="center"/>'
            body.append(_para(_drawing(f"img{n}", n, int(p.w * EMU_PER_MM), int(p.h * EMU_PER_MM), page.title or f"기사 {n}"), ppr))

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
