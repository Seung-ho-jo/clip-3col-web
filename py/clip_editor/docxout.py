"""홍보팀 'Daily News Clipping' 양식의 워드(.docx) 한 파일을 만든다.

  data = make_clipping([Article(...), ...], date="2026-11-06")

양식(사용자가 준 뉴스클리핑 워드·사람이 만든 PDF 기준)
- 모든 쪽: 오른쪽 위 'Daily News Clipping  2026. 11. 6 (금)', 분홍 띠, 아래 가운데 '홍 보 팀'
- 첫머리에 <목차>: 구분(▶)별로 '1. 제목 (매체, 면, 날짜) 外 N건', 관련 기사는 '1-1'
- 기사는 목차 순서대로 기사마다 새 쪽, 구분의 첫 기사 위에 '▶ … 관련 뉴스'

기사끼리 본문 글자 크기를 똑같이 맞춘다: 본문 글자 높이를 모두 s mm 로 놓는다.
s 는 TARGET_MM 에서 시작해 가장 넓은·긴 기사가 한 쪽에 들어갈 만큼 줄이되 FLOOR_MM 밑으로는 내리지 않는다.
그래도 넘치면 1단짜리(온라인) 기사는 빈 줄에서 잘라 다음 쪽으로 잇고, 그 밖의 기사는 그 기사만 줄인다.
"""

from __future__ import annotations

import datetime
import io
import zipfile
from dataclasses import dataclass
from xml.sax.saxutils import escape as _escape

import numpy as np
from PIL import Image, ImageOps

EMU_PER_MM = 36000
BODY_W, BODY_H = 170.0, 224.0  # 양식 여백 안쪽 (띠 아래 ~ '홍 보 팀' 위, '▶' 줄 자리는 뺌)
TARGET_MM = 3.0  # 사람이 만든 클리핑 PDF 의 본문 글자 높이
FLOOR_MM = 2.3
PINK = "E21776"


@dataclass
class Article:
    data: bytes  # 이미지 파일
    char_h: int  # 본문 글자 높이(px)
    title: str = ""
    section: str = ""  # '크라운-해태제과 관련 뉴스'
    no: str = ""  # '1' | '1-1' | '' (앞 기사에 이어 붙임 — 목차에 없음)
    press: str = ""
    place: str = ""  # '온라인뉴스' | '경제, 19면'
    date: str = ""  # '11월 5일'
    extra: int = 0  # 外 N건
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


def common_size(arts: list[tuple[int, int, int, bool]]) -> float:
    """(가로px, 세로px, 글자높이px, 잘라 이을 수 있나) 들에 공통으로 쓸 글자 높이(mm)."""
    s = TARGET_MM
    for w, h, ch, can_split in arts:
        s = min(s, BODY_W * ch / w)
        if not can_split:
            s = min(s, BODY_H * ch / h)
    return max(FLOOR_MM, s)


FONT = '<w:rFonts w:ascii="맑은 고딕" w:eastAsia="맑은 고딕" w:hAnsi="맑은 고딕"/>'


def _run(text: str, size: int = 20, bold: bool = False, color: str = "000000") -> str:
    b = "<w:b/>" if bold else ""
    return (f'<w:r><w:rPr>{FONT}{b}<w:color w:val="{color}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>')


def _para(runs: str = "", ppr: str = "") -> str:
    return f'<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>'


EXACT = '<w:spacing w:before="0" w:after="0" w:line="300" w:lineRule="exact"/>'
BREAK = "<w:pageBreakBefore/>"


def _heading(section: str, brk: bool = False) -> str:
    return _para(_run("▶ " + section, bold=True, color=PINK), (BREAK if brk else "") + EXACT)


def _toc_line(a: Article) -> str:
    src = ", ".join(x for x in (a.press.strip(), a.place.strip(), a.date.strip()) if x)
    text = a.title.strip() + (f" ({src})" if src else "") + (f" 外 {a.extra}건" if a.extra else "")
    sub = "-" in a.no
    left, hang = (760, 580) if sub else (400, 400)
    ppr = (f'<w:tabs><w:tab w:val="left" w:pos="{left}"/></w:tabs><w:spacing w:before="0" w:after="0" w:line="320" w:lineRule="exact"/>'
           f'<w:ind w:left="{left}" w:hanging="{hang}"/>')
    tab = "<w:r><w:tab/></w:r>"
    return _para(_run(a.no if sub else a.no + ".") + tab + _run(text), ppr)


def _toc(arts: list[Article]) -> str:
    out = [_para(_run("<목차>", bold=True, color=PINK), EXACT), _para(ppr=EXACT)]
    section, prev = None, None
    rows = [a for a in arts if a.no]
    for i, a in enumerate(rows):
        if a.section != section:
            if section is not None:
                out += [_para(ppr=EXACT)] * 2
            out.append(_heading(a.section))
            section, prev = a.section, None
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        has_sub = nxt is not None and nxt.section == a.section and "-" in nxt.no
        if "-" not in a.no and prev is not None and ("-" in prev.no or has_sub):
            out.append(_para(ppr=EXACT))  # 관련 기사 묶음은 위아래를 한 줄 띄운다
        out.append(_toc_line(a))
        prev = a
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


def _header(day: datetime.date) -> str:
    text = f"Daily News Clipping   {day.year}. {day.month}. {day.day} ({'월화수목금토일'[day.weekday()]})"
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
    imgs = []
    for a in articles:
        im = Image.open(io.BytesIO(a.data))
        fmt = "JPEG" if im.format == "JPEG" else "PNG"
        im = ImageOps.exif_transpose(im).convert("RGB")
        imgs.append((_trim(im) if a.asis else im, fmt))
    can_split = [a.asis and a.cols <= 1 for a in articles]
    s = common_size([(im.width, im.height, max(1, a.char_h), c) for a, (im, _), c in zip(articles, imgs, can_split)])

    body, rels, media = [_toc(articles)], [], []
    section = None
    for a, (im, fmt), split in zip(articles, imgs, can_split):
        mm = min(s / max(1, a.char_h), BODY_W / im.width)  # 1px 이 몇 mm 인가
        if not split:
            mm = min(mm, BODY_H / im.height)
        pieces = split_rows(im, int(BODY_H / mm)) if split else [im]
        new = bool(a.no) or section is None  # 이어 붙이는 기사는 앞 기사 바로 아래
        if a.section != section:
            body.append(_heading(a.section, brk=True) + _para(ppr=EXACT))
            section, new = a.section, False
        for k, piece in enumerate(pieces):
            buf = io.BytesIO()
            piece.save(buf, fmt, **({"quality": 93, "subsampling": 0} if fmt == "JPEG" else {}))
            n = len(media) + 1
            ext = "jpeg" if fmt == "JPEG" else "png"
            media.append((f"word/media/image{n}.{ext}", buf.getvalue()))
            rels.append(f'<Relationship Id="img{n}" Type="{REL}/image" Target="media/image{n}.{ext}"/>')
            cx, cy = int(piece.width * mm * EMU_PER_MM), int(piece.height * mm * EMU_PER_MM)
            ppr = (BREAK if new and k == 0 else "") + '<w:spacing w:before="0" w:after="0"/><w:jc w:val="center"/>'
            body.append(_para(_drawing(f"img{n}", n, cx, cy, a.title or f"기사 {n}"), ppr))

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
