"""편집한 기사 여러 개를 워드(.docx) 한 파일로 모은다 — 기사끼리 본문 글자 크기를 똑같이 맞춘다.

  from clip_editor.docxout import make_docx
  data = make_docx([(png_bytes, char_h_px), ...])   # 넣을 순서대로

각 편집본은 원본 글자를 그대로 오려 붙인 것이라 기사마다 본문 글자 높이(px)가 다르다.
글자 높이 1px 을 종이 위 몇 mm 로 놓을지(s)를 모든 기사에 똑같이 써서, 워드에서 본문 글자 크기가 같아지게 한다.
s 는 목표 글자 높이(기본 2.6mm ≈ 10pt 본문)와, 가장 넓은·가장 긴 기사도 한 쪽 안에 들어가는 값 중 작은 것.
표준 라이브러리(zipfile)만 쓴다 (브라우저 Pyodide 에서도 돈다).
"""

from __future__ import annotations

import io
import struct
import zipfile
from xml.sax.saxutils import escape as _escape

EMU_PER_MM = 36000
A4 = (210.0, 297.0)


def escape(text: str) -> str:
    """속성값 안에 넣을 이름 (따옴표까지 바꾼다)."""
    return _escape(text, {'"': "&quot;"})


def _png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG 이미지만 넣을 수 있습니다")
    return struct.unpack(">II", data[16:24])


def scale_mm_per_px(sizes: list[tuple[int, int, int]], body_w: float, body_h: float, target_char_mm: float) -> float:
    """sizes: (가로px, 세로px, 본문 글자 높이px). 모든 기사에 공통으로 쓸 '글자높이 1px 당 mm' 를 돌려준다."""
    s = target_char_mm  # 글자 높이를 target_char_mm 로 (char_h px → target mm)
    for w, h, ch in sizes:
        ch = max(1, ch)
        s = min(s, body_w * ch / w, body_h * ch / h)
    return s  # 글자 높이(mm). 기사 i 의 1px = s / ch_i mm


def _drawing(rid: str, n: int, cx: int, cy: int, name: str) -> str:
    return f"""<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">
<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="{escape(name)}"/>
<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>
<pic:nvPicPr><pic:cNvPr id="{n}" name="{escape(name)}"/><pic:cNvPicPr/></pic:nvPicPr>
<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"""


def make_docx(articles: list, margin_mm: float = 15.0, target_char_mm: float = 2.6, new_page: bool = False) -> bytes:
    """articles: [(png 바이트, 본문 글자 높이 px[, 이름])] — 이 순서대로 넣는다."""
    arts = []
    for a in articles:
        png, ch = bytes(a[0]), int(a[1])
        name = str(a[2]) if len(a) > 2 else f"기사{len(arts) + 1}"
        w, h = _png_size(png)
        arts.append((png, ch, name, w, h))
    if not arts:
        raise ValueError("넣을 기사가 없습니다")
    body_w, body_h = A4[0] - 2 * margin_mm, A4[1] - 2 * margin_mm - 8  # 문단 줄 높이 여유
    s = scale_mm_per_px([(w, h, ch) for _, ch, _, w, h in arts], body_w, body_h, target_char_mm)

    paras, rels, media = [], [], []
    for i, (png, ch, name, w, h) in enumerate(arts, 1):
        mm = s / max(1, ch)
        cx, cy = int(w * mm * EMU_PER_MM), int(h * mm * EMU_PER_MM)
        rid = f"rIdImg{i}"
        rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image{i}.png"/>')
        media.append((f"word/media/image{i}.png", png))
        brk = '<w:r><w:br w:type="page"/></w:r>' if (new_page and i > 1) else ""
        paras.append(f'<w:p><w:pPr><w:jc w:val="center"/><w:spacing w:before="0" w:after="160"/></w:pPr>{brk}{_drawing(rid, i, cx, cy, name)}</w:p>')

    tw = lambda mm: int(mm / 25.4 * 1440)  # noqa: E731  twip
    doc = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body>
{''.join(paras)}
<w:sectPr><w:pgSz w:w="{tw(A4[0])}" w:h="{tw(A4[1])}"/>
<w:pgMar w:top="{tw(margin_mm)}" w:right="{tw(margin_mm)}" w:bottom="{tw(margin_mm)}" w:left="{tw(margin_mm)}" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>
</w:body></w:document>"""
    ct = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(rels) + "</Relationships>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        for path, data in media:
            z.writestr(path, data, compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()
