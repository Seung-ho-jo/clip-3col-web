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


# 날짜 도장('2026년 12월 24일 / 05면 (종합)')은 글꼴·간격이 늘 같다. 작은 숫자는 OCR 이 자주 틀려(03→09) 모양으로 직접 견준다
STAMP_W = 117  # 날짜 줄의 글자 폭(px)
_STAMPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stamp.json")  # {'면'·'0'…'9': 줄마다 0~9 농도}


def stamp_line(gray: np.ndarray) -> np.ndarray | None:
    """날짜 도장의 둘째 줄(면)을 원래 크기로. 두 줄이 아니면 None."""
    d = np.clip(float(np.median(gray)) - gray.astype(np.float32), 0, None)
    ys = np.flatnonzero((d > 60).any(1))
    if not len(ys):
        return None
    rows = np.split(ys, np.flatnonzero(np.diff(ys) > 1) + 1)
    rows = [r for r in rows if len(r) >= 6]
    if len(rows) != 2:
        return None
    xs = np.flatnonzero((d[rows[0][0] : rows[0][-1] + 1] > 60).any(0))
    s = STAMP_W / (xs[-1] - xs[0] + 1)
    if not 0.4 < s < 2.5:
        return None
    line = np.pad(d[rows[1][0] : rows[1][-1] + 1], 4)
    line = cv2.resize(line, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    return cv2.GaussianBlur(np.pad(line, ((3, 3), (22, 3))), (0, 0), 0.7).astype(np.float32)


def _match(img: np.ndarray, glyph: np.ndarray) -> np.ndarray:
    r = cv2.matchTemplate(img, glyph, cv2.TM_CCOEFF_NORMED)
    r[cv2.matchTemplate(img, np.ones_like(glyph), cv2.TM_CCORR) < 5 * glyph.size] = 0  # 빈자리는 1.0 으로 나온다
    return r


def stamp_page(gray: np.ndarray, glyphs: dict | None = None) -> str:
    """도장의 면 번호: '5', 'B1'. 숫자를 모르면 '', 앞에 붙은 글자만 모르면 '?'."""
    line = stamp_line(gray)
    if line is None:
        return ""
    if glyphs is None:
        with open(_STAMPS, encoding="utf-8") as f:
            glyphs = json.load(f)
    t = {k: np.array([[int(c) for c in r] for r in v], np.float32) for k, v in glyphs.items()}
    if any(line.shape[0] < g.shape[0] or line.shape[1] < g.shape[1] for g in t.values()):
        return ""
    _, best, _, (mx, my) = cv2.minMaxLoc(_match(line, t["면"]))
    if best < 0.75 or mx < 26:
        return ""

    def best_of(a: int, b: int, names: str, margin: float) -> str:
        w = line[max(0, my - 1) : my + 18, max(0, mx + a) : mx + b]
        got = sorted(((float(_match(w, t[k]).max()), k) for k in names if w.shape[0] >= t[k].shape[0] and w.shape[1] >= t[k].shape[1]), reverse=True)
        return got[0][1] if len(got) > 1 and got[0][0] > 0.72 and got[0][0] - got[1][0] > margin else ""

    a, b = best_of(-18, -6, "0123456789", 0.07), best_of(-11, 1, "0123456789", 0.07)
    if not a or not b or not int(a + b):
        return ""
    if line[:, : mx - 18].max() > 60:  # 앞에 글자가 더 있다: 016면의 0, B01·C03면의 지면 묶음 글자
        c = best_of(-30, -14, "0ABCD", 0.07)
        return ("" if c == "0" else c) + str(int(a + b)) if c else "?"
    return str(int(a + b))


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
            # 로고 아래 오른쪽 끝에 두 줄짜리 날짜·면이 따로 있으면 그것이 오른쪽 상자 (chosun_march)
            rest = sub[r[-1] + 1 :]
            ry, rx = np.flatnonzero(rest.any(1)), np.flatnonzero(rest.any(0))
            if len(ry) and ry[-1] - ry[0] < 1.6 * len(r) and x0 + rx[-1] > 0.93 * page.w and x0 + rx[0] > 0.35 * page.w:
                y2 = y0 + int(r[-1]) + 1
                right = (x0 + int(rx[0]), y2 + int(ry[0]), x0 + int(rx[-1]) + 1, y2 + int(ry[-1]) + 1)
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
            no = stamp_page(page.gray[max(0, right[1] - 1) : right[3] + 1, max(0, right[0] - 1) : right[2] + 1])
            if no:
                out["page_no"] = no
        t = layout.title
        if t is not None and cols > 1:
            lines = max(1, round(t.h / max(1, 2.6 * char_h)))
            out["title"] = _crop(page, (t.x0 - 8, t.y0 - 8, t.x1 + 8, t.y1 + 8), min(1.0, 56 * lines / max(1, t.h)))
    if cols <= 1 or "title" not in out:
        s = min(1.6, max(0.5, 24 / max(1, char_h)))
        g = page.gray if abs(s - 1) < 0.15 else cv2.resize(page.gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
        out["page"], out["page_h"], out["page_scale"] = _png(g), int(g.shape[0]), (1.0 if g is page.gray else s)
    return out
