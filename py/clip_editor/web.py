"""Entry points for the in-browser (Pyodide) web page.

  import clip_editor.web as w
  out = w.process(image_bytes, "page.jpg")   # detect + build
  out = w.rebuild({"R6L8": True})             # build again with join overrides
  (key 로 기사마다 따로 기억한다: process(bytes, name, key="a1"), rebuild(joins, key="a1"))

Every image comes back as bytes so the page can show it and offer it as a file.
"""

from __future__ import annotations

import io
import json
import os
import tempfile

from PIL import Image

from .compose import Options, build
from .detect import detect, estimate_char_h
from .imageops import Page
from .layout import count_columns
from .readinfo import reading
from .report import to_markdown

_state: dict = {}
FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "BMP")  # 쓰지 않는 드문 형식의 해독기는 열지 않는다 (보안)


def _jpg(img: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _joins(res, layout) -> list[dict]:
    """One entry per line join inside re-packed paragraphs, with the two crops to compare."""
    from .imageops import Rect

    out = []
    page = res.page
    for p in res.paras or []:
        if not p.repack:
            continue
        by_id = {l.id: l for l in p.lines}
        for a, b, space in p.joins:
            la, lb = by_id[a], by_id[b]
            if not la.atoms or not lb.atoms:
                continue
            ta, tb = la.atoms[-6:], lb.atoms[:6]
            left = page.crop_rgb(Rect(ta[0].x0, la.band.y0, ta[-1].x1, la.band.y1))
            right = page.crop_rgb(Rect(tb[0].x0, lb.band.y0, tb[-1].x1, lb.band.y1))
            out.append(
                {
                    "line": a,
                    "next": b,
                    "space": bool(space),
                    "manual": a in layout.joins,
                    "left": _png(Image.fromarray(left)),
                    "right": _png(Image.fromarray(right)),
                }
            )
    return out


def _run(key: str, layout, preview: Image.Image | None) -> dict:
    res = build(layout, Options())
    rep = res.report
    joins = _joins(res, layout)
    md = to_markdown(rep, _state[key]["stem"] + "_3col.jpg")
    out = {
        "result": _jpg(res.image, 95),
        "result_png": _png(res.image),  # 화질 손실 없는 저장용
        "annotated": _jpg(res.annotated, 85),
        "report_md": md,
        "report_json": json.dumps(rep, ensure_ascii=False, indent=2),
        "layout_json": json.dumps(layout.to_json(), ensure_ascii=False, indent=2),
        "ok": bool(rep["verification"]["ok"]),
        "char_h": int(rep.get("char_h", 0)),
        "cols": count_columns(layout),
        "size": [res.image.width, res.image.height],
        "joins": joins,
        "summary": {
            "removed": len(rep["removed"]),
            "repacked": len(rep["repacked"]),
            "lines": rep["verification"]["source_lines"],
            "missing": len(rep["verification"]["missing"]),
            "duplicated": len(rep["verification"]["duplicated"]),
        },
    }
    if preview is not None:
        out["detect"] = _jpg(preview, 85)
    return out


def _load(image_bytes) -> str:
    if hasattr(image_bytes, "to_py"):  # Pyodide: JS Uint8Array → memoryview
        image_bytes = image_bytes.to_py()
    path = os.path.join(tempfile.mkdtemp(), "page.png")
    Image.open(io.BytesIO(bytes(image_bytes)), formats=FORMATS).convert("RGB").save(path)
    return path


# 한 페이지에서 기사를 여러 개 다루므로, 기사마다(key) 레이아웃을 따로 기억한다.
def _wide(page: Page, layout) -> bool:
    ws = sorted(f.rect.w for f in layout.flow if f.type == "text")
    return bool(ws) and page.w > 3.8 * 1.06 * ws[len(ws) // 2]


MIN_LINES = 24  # 본문이 이보다 짧은 두 단 기사는 세 단으로 나누면 한 단에 몇 줄뿐이라 원본이 낫다


def _why_asis(page: Page, layout, cols: int) -> str:
    """2~3단 지면을 다시 짤 필요가 없는 까닭. 짜는 게 나으면 ''."""
    if cols >= 3 and not _wide(page, layout):
        return "이미 3단"
    return ""


def process(image_bytes: bytes, filename: str = "page.jpg", key: str = "0", mode: str = "edit") -> dict:
    """mode "auto": 다시 짤 필요가 없는 기사(이미 3단·짧은 기사·온라인)는 원본 그대로 쓴다고 알린다 (asis). "edit": 무조건 3단으로 짠다."""
    stem = os.path.splitext(os.path.basename(str(filename)))[0] or "page"
    from .photobg import detect_any

    path = _load(image_bytes)
    if str(mode) != "auto":
        layout, preview = detect_any(path)
    else:
        try:
            layout, preview = detect_any(path)
            cols = count_columns(layout)
        except Exception:  # 온라인 기사처럼 지면이 아니면 감지가 실패할 수 있다 → 원본 그대로
            layout, cols = None, 0
        # 두 단짜리와, 본문은 3단이어도 도표·사진까지 치면 네 단 넘게 넓은 지면은 3단으로 짠다
        why = _why_asis(Page(layout.image), layout, cols) if 2 <= cols <= 3 else ""
        if 2 <= cols <= 3 and not why:
            _state[str(key)] = {"layout": layout, "stem": stem}
            try:
                out = _run(str(key), layout, preview)
            except Exception:
                out = {"ok": False}
            if out["ok"] and out["summary"]["lines"] < MIN_LINES and not _wide(Page(layout.image), layout):
                why = "짧은 기사"
            elif out["ok"]:
                out["read"] = reading(Page(layout.image), layout, out["char_h"], max(4, cols))
                return out
        if cols <= 3:
            page = Page(layout.image if layout else path)
            char_h = estimate_char_h(page)
            # 가로로 넓은 지면인데 본문 단을 못 찾았으면 감지가 틀렸을 수 있다
            return {"asis": True, "cols": cols, "char_h": char_h, "unsure": cols <= 1 and page.w > page.h, "why": why if cols > 1 else "",
                    "read": reading(page, layout, char_h, cols)}
    _state[str(key)] = {"layout": layout, "stem": stem}
    out = _run(str(key), layout, preview)
    out["read"] = reading(Page(layout.image), layout, out["char_h"], out["cols"])  # 목차용 제목·매체·날짜를 읽을 그림
    return out


def rebuild(joins: dict, key: str = "0") -> dict:
    if hasattr(joins, "to_py"):
        joins = joins.to_py()
    layout = _state[str(key)]["layout"]
    layout.joins = {str(k): bool(v) for k, v in (joins or {}).items()}
    return _run(str(key), layout, None)


def rebuild_layout(layout_json: str, key: str = "0") -> dict:
    """화면에서 상자를 고친 레이아웃(JSON 문자열)으로 다시 짠다."""
    from .layout import Layout

    d = json.loads(str(layout_json))
    d["image"] = _state[str(key)]["layout"].image
    layout = Layout.from_json(d)
    _state[str(key)]["layout"] = layout
    return _run(str(key), layout, None)


def restore(image_bytes, filename: str, key: str, layout_json: str) -> None:
    """새로고침 뒤: 저장해 둔 원본과 레이아웃으로 기사를 다시 기억한다 (감지는 다시 하지 않음)."""
    from .layout import Layout

    d = json.loads(str(layout_json))
    d["image"] = _load(image_bytes)
    if d.get("flat"):
        from .photobg import flatten_file

        d["image"] = flatten_file(d["image"]) or d["image"]
    stem = os.path.splitext(os.path.basename(str(filename)))[0] or "page"
    _state[str(key)] = {"layout": Layout.from_json(d), "stem": stem}


def _articles(articles) -> list:
    from .docxout import Article

    if hasattr(articles, "to_py"):
        articles = articles.to_py()
    out = []
    for d in articles:
        data = d["data"]
        out.append(Article(**{**d, "data": bytes(data.to_py() if hasattr(data, "to_py") else data)}))
    return out


def word(articles, date: str) -> bytes:
    """기사 정보(dict) 목록을 넣을 순서대로 받아 'Daily News Clipping' 양식 워드로. 필드는 docxout.Article."""
    from .docxout import make_clipping

    return make_clipping(_articles(articles), str(date))


def preview(articles, date: str) -> dict:
    """워드에 들어갈 모습: 목차 줄과 쪽마다 놓일 그림(작게 줄인 것)·자리(종이 위 끝에서 mm). 배치는 워드와 같은 plan() 을 쓴다."""
    import datetime

    from .docxout import GAP, PINK, SECTION, header_text, plan, toc_lines

    arts = _articles(articles)
    pages = []
    for p in plan(arts):
        y, items = p.top, []
        for it in p.items:
            w = min(it.img.width, max(1, int(it.w * 3.4)))  # 화면에 보일 크기의 두 배쯤
            small = it.img.resize((w, max(1, round(it.img.height * w / it.img.width))), Image.LANCZOS)
            items.append({"img": _jpg(small, 82), "w": it.w, "h": it.h, "y": y})
            y += it.h + GAP
        pages.append({"no": p.no, "index": p.index, "items": items, "small": p.small})
    day = datetime.date.fromisoformat(str(date))
    return {"head": header_text(day), "section": SECTION, "pink": "#" + PINK, "toc": toc_lines(arts, day), "pages": pages}


def forget(key: str) -> None:
    """목록에서 지운 기사의 기억을 비운다."""
    _state.pop(str(key), None)
