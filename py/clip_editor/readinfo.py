"""목차에 쓸 제목·매체·날짜·면을 읽기 위한 준비.

글자 인식(OCR)은 웹페이지의 tesseract 가 한다. 여기서는 읽기 좋게 자른 그림을 주고,
글자가 아니라 로고인 매체명은 저장해 둔 로고 모양(logos.json)과 견줘 알아낸다.
"""

from __future__ import annotations

import io
import json
import os

import cv2
import numpy as np
from PIL import Image

from .imageops import Page
from .layout import Layout

SIG_W, SIG_H = 48, 12
_LOGOS = os.path.join(os.path.dirname(__file__), "logos.json")


def _png(a: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "PNG")
    return buf.getvalue()


def _crop(page: Page, box, scale: float) -> bytes:
    """box 를 흰 테두리를 두르고 scale 배로 키운 회색 그림으로."""
    x0, y0, x1, y1 = box
    a = page.gray[max(0, y0) : y1, max(0, x0) : x1]
    a = cv2.resize(a, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    return _png(np.pad(a, 16, constant_values=page.paper))


def signature(gray: np.ndarray) -> list[int]:
    """로고 모양을 48×12 칸의 진하기(0~9)로."""
    d = np.abs(gray.astype(np.float32) - float(np.median(np.r_[gray[0], gray[-1]])))
    s = cv2.resize(d, (SIG_W, SIG_H), interpolation=cv2.INTER_AREA)
    return np.round(9 * s / max(1.0, float(s.max()))).astype(int).ravel().tolist()


def match_logo(gray: np.ndarray, logos: list[dict] | None = None) -> str:
    if gray.shape[0] < 6 or gray.shape[1] < 12:
        return ""
    if logos is None:
        with open(_LOGOS, encoding="utf-8") as f:
            logos = json.load(f)
    sig, aspect = np.array(signature(gray), float), gray.shape[1] / gray.shape[0]
    best, name = 0.0, ""
    for g in logos:
        if not 0.8 < aspect / g["aspect"] < 1.25:
            continue
        t = np.array([int(c) for c in g["sig"]], float)
        c = float(np.corrcoef(sig, t)[0, 1])
        if c > best:
            best, name = c, g["name"]
    return name if best > 0.72 else ""


def header_parts(page: Page, layout: Layout) -> tuple[tuple | None, tuple | None]:
    """머리 줄에서 (왼쪽 매체 로고, 오른쪽 날짜·면) 상자."""
    h = layout.header
    if h is None:
        return None, None
    y1 = min(h.y1, layout.title.y0) if layout.title and layout.title.y0 > h.y0 + 8 else h.y1
    d = np.abs(page.gray[h.y0 : y1, h.x0 : h.x1].astype(np.int16) - page.paper) > 50
    d[d.mean(1) > 0.5] = False  # 괘선
    ys = np.flatnonzero(d.any(1))
    if not len(ys):
        return None, None
    gap = max(24, int(1.2 * (ys[-1] - ys[0])))
    xs = np.flatnonzero(d.any(0))
    cuts = np.flatnonzero(np.diff(xs) > gap)
    blobs = [(int(a[0]), int(a[-1]) + 1) for a in np.split(xs, cuts + 1)]
    boxes = []
    for a, b in blobs:
        r = np.flatnonzero(d[:, a:b].any(1))
        if b - a >= 12 and r[-1] - r[0] >= 6:
            boxes.append((h.x0 + a, h.y0 + int(r[0]), h.x0 + b, h.y0 + int(r[-1]) + 1))
    if not boxes:
        return None, None
    left = boxes[0] if boxes[0][0] < 0.35 * page.w else None
    right = boxes[-1] if boxes[-1] is not left else None
    if left and right is None:  # 좁은 지면: 로고 아래에 날짜·제목이 이어져 한 덩어리로 잡힌다 → 맨 윗줄만 로고
        x0, y0, x1, y1 = left
        sub = d[y0 - h.y0 : y1 - h.y0, x0 - h.x0 : x1 - h.x0]
        rows = np.flatnonzero(sub.any(1))
        cuts = np.flatnonzero(np.diff(rows) > 1)
        if len(cuts):
            r = np.split(rows, cuts + 1)[0]
            c = np.flatnonzero(sub[r[0] : r[-1] + 1].any(0))
            left = (x0 + int(c[0]), y0 + int(r[0]), x0 + int(c[-1]) + 1, y0 + int(r[-1]) + 1)
    return left, right


def reading(page: Page, layout: Layout | None, char_h: int, cols: int) -> dict:
    """{'logo': 매체명, 'title'·'press'·'date'·'page': OCR 할 PNG}. 온라인 기사(1단)는 쪽 전체를 읽는다."""
    out: dict = {"logo": "", "char_h": char_h}
    if layout is not None:
        left, right = header_parts(page, layout)
        if left:
            out["logo"] = match_logo(page.gray[left[1] : left[3], left[0] : left[2]])
            if not out["logo"]:
                out["press"] = _crop(page, (left[0] - 4, left[1] - 4, left[2] + 4, left[3] + 4), 48 / max(8, left[3] - left[1]))
        if right:
            out["date"] = _crop(page, (right[0] - 6, right[1] - 4, right[2] + 6, right[3] + 4), min(4.0, 90 / max(8, right[3] - right[1])))
        t = layout.title
        if t is not None and cols > 1:
            lines = max(1, round(t.h / max(1, 2.6 * char_h)))
            out["title"] = _crop(page, (t.x0 - 8, t.y0 - 8, t.x1 + 8, t.y1 + 8), min(1.0, 56 * lines / max(1, t.h)))
    if cols <= 1 or "title" not in out:
        s = min(1.6, max(0.5, 24 / max(1, char_h)))
        g = page.gray if abs(s - 1) < 0.15 else cv2.resize(page.gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
        out["page"], out["page_h"], out["page_scale"] = _png(g), int(g.shape[0]), (1.0 if g is page.gray else s)
    return out
