"""Best-effort automatic layout detection → draft layout JSON + preview image.

The draft is meant to be checked (and corrected by hand if needed) before ``build``.
"""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .imageops import Page, Rect, portrait_mask, rule_mask, runs, silhouette, tone_mask
from .layout import FlowItem, Layout
from .textflow import detect_line_runs


def _boxes(mask: np.ndarray) -> list[Rect]:
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    return [Rect(int(x), int(y), int(x + w), int(y + h)) for x, y, w, h, _ in stats[1:n]]


def _union(a: Rect, b: Rect) -> Rect:
    return Rect(min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))


def _near(a: Rect, b: Rect, d: int) -> bool:
    return not (a.x1 + d < b.x0 or b.x1 + d < a.x0 or a.y1 + d < b.y0 or b.y1 + d < a.y0)


def merge_boxes(boxes: list[Rect], d: int) -> list[Rect]:
    boxes = list(boxes)
    changed = True
    while changed:
        changed = False
        out: list[Rect] = []
        for b in boxes:
            for i, o in enumerate(out):
                if _near(o, b, d):
                    out[i] = _union(o, b)
                    changed = True
                    break
            else:
                out.append(b)
        boxes = out
    return boxes


def estimate_char_h(page: Page) -> int:
    k = max(3, page.w // 150)
    lines = cv2.morphologyEx(page.ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, k), np.uint8))
    hs = [b.h for b in _boxes(lines) if b.w >= 4 * b.h and 4 <= b.h <= page.h // 10]
    h = int(np.argmax(np.bincount(hs))) if hs else 0
    # 폭이 좁은 지면은 글자 사이가 이어지지 않아 자모 조각 높이를 세기도 한다 → 넉넉히 이어서 다시 잰다 (maeil_nb)
    if k < 9:
        lines = cv2.morphologyEx(page.ink.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 11), np.uint8))
        wide = [b.h for b in _boxes(lines) if b.w >= 6 * b.h and 4 <= b.h <= page.h // 10]
        if len(wide) >= 8 and h < 0.7 * int(np.median(wide)):
            return int(np.argmax(np.bincount(wide)))
    return h or max(8, page.h // 80)


def find_masthead(page: Page) -> Rect | None:
    """왼쪽 매체 로고와 오른쪽 두 줄짜리 날짜·면 도장이 있는 맨 윗줄. 바로 아래에 본문·제목이 붙어 있어도 도장으로 잘라 낸다."""
    x0 = max(int(0.55 * page.w), page.w - 230)
    strip = page.ink[:64, x0:]
    rows = [r for r in runs(strip[:, -140:].any(1)) if r[1] - r[0] >= 9][:2]
    if len(rows) < 2 or rows[0][0] > 8 or any(b - a > 18 for a, b in rows) or not 1 <= rows[1][0] - rows[0][1] <= 8:
        return None
    xs = np.flatnonzero(strip[rows[0][0] : rows[0][1]].any(0))
    if xs[-1] < strip.shape[1] - 8:
        return None
    seg = runs(strip[rows[0][0] : rows[0][1]].any(0), min_gap=14)[-1]
    if not 6.5 < (seg[1] - seg[0]) / (rows[0][1] - rows[0][0]) < 9.2:  # '2026년 12월 24일'
        return None
    y1 = rows[1][1]
    # 로고: 왼쪽 위에서 도장 높이쯤에 끝나는 덩어리
    n, _, st, _ = cv2.connectedComponentsWithStats(page.ink[: y1 + 30, : int(0.6 * page.w)].astype(np.uint8), connectivity=8)
    logo = [st[i] for i in range(1, n) if st[i, 1] < y1 - 6 and st[i, 1] + st[i, 3] <= y1 + 8 and st[i, 0] < 260]
    if not logo:
        return None
    return Rect(0, 0, page.w, max([y1] + [int(s[1] + s[3]) for s in logo]) + 1)


def _grow_to_edges(mask: np.ndarray, b: Rect, limit: int) -> Rect:
    """Push each side of a box outwards while the next row/column is still (mostly) filled."""
    x0, y0, x1, y1 = b.x0, b.y0, b.x1, b.y1
    H, W = mask.shape
    for _ in range(limit):
        moved = False
        if y0 > 0 and mask[y0 - 1, x0:x1].mean() > 0.8:
            y0 -= 1; moved = True
        if y1 < H and mask[y1, x0:x1].mean() > 0.8:
            y1 += 1; moved = True
        if x0 > 0 and mask[y0:y1, x0 - 1].mean() > 0.8:
            x0 -= 1; moved = True
        if x1 < W and mask[y0:y1, x1].mean() > 0.8:
            x1 += 1; moved = True
        if not moved:
            break
    return Rect(x0, y0, x1, y1)


def _glyph_count(g: np.ndarray, ch: int) -> int:
    """글자 크기만 한 진한 조각의 수 (도표의 수치·이름표)."""
    n, _, st, _ = cv2.connectedComponentsWithStats((g < 110).astype(np.uint8), connectivity=8)
    hs, ws = st[1:, 3], st[1:, 2]
    return int(((hs > ch // 3) & (hs < 2 * ch) & (ws < 2 * ch)).sum())


def flat_frames(g: np.ndarray, ch: int) -> list[Rect]:
    """Boxes with a flat light background: the background colour's connected region runs all
    around the box border (사진은 테두리가 한 가지 색으로 고르게 이어지지 않는다)."""
    hist = np.bincount(g.ravel(), minlength=256)
    out: list[Rect] = []
    paper = int(np.argmax(hist))  # 가장 흔한 색 = 종이 바탕 (상자 바탕이 아님)
    peaks = [v for v in range(215, 249)
             if abs(v - paper) > 4 and hist[v] > 0.003 * g.size and hist[v] == hist[max(0, v - 3) : v + 4].max()]
    for v in peaks:
        m = (np.abs(g.astype(np.int16) - v) <= 3).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        for k in range(1, n):
            x, y, w, h, area = st[k]
            if w < 8 * ch or h < 5 * ch or area < 0.15 * w * h or w * h > 0.6 * g.size:
                continue
            comp = lab[y : y + h, x : x + w] == k
            sides = [float(v.mean()) for v in (comp[:3], comp[-3:], comp[:, :3], comp[:, -3:])]
            if sum(sides) / 4 > 0.7 and min(sides) > 0.5:
                out.append(Rect(int(x), int(y), int(x + w), int(y + h)))
            elif sorted(sides)[1] > 0.9 and _glyph_count(g[y : y + h, x : x + w], ch) >= 30:
                # 세 변은 바탕색이고 한 변만 사진(인물 등)이 걸쳐 끊긴 상자 — 안에 글자가 많으면 그래픽 (dept)
                out.append(Rect(int(x), int(y), int(x + w), int(y + h)))
    return out


def find_images(page: Page, ch: int) -> list[tuple[Rect, str]]:
    g = page.gray
    mid = (g > 50) & (g < 195)
    tone = tone_mask(g, ch)
    cands: list[Rect] = [b for b in _boxes(tone) if b.w > 3 * ch and b.h > 3 * ch]
    # 연한 바탕색을 깐 그래픽 상자(회색·연분홍 박스 등): 거의 모든 화소가 흰 종이보다 어두운 넓은 면
    nonwhite = g < 245
    tint = cv2.boxFilter(nonwhite.astype(np.float32), -1, (2 * ch | 1, 2 * ch | 1)) > 0.9
    tint_boxes = []
    for b in _boxes(tint):
        if b.w > 6 * ch and b.h > 4 * ch and float(tint[b.y0 : b.y1, b.x0 : b.x1].mean()) > 0.5:
            b = _grow_to_edges(nonwhite, b, 2 * ch)
            # 바탕색 상자는 한 가지 연한 색이 넓게 깔려 있다 (사진에는 이런 평평한 색이 드물다)
            hist = np.bincount(g[b.y0 : b.y1, b.x0 : b.x1].ravel(), minlength=256)
            peak = int(np.argmax(hist[200:245])) + 200
            flat = hist[peak - 2 : peak + 3].sum() / max(1, b.w * b.h)
            if flat > 0.25:
                tint_boxes.append(b)
            cands.append(b)
    # 바탕색 상자 (2): 한 가지 연한 색이 상자 테두리를 빙 둘러 깔린 경우 (안에 사진·흰 칸이 많아도)
    for b in flat_frames(g, ch):
        tint_boxes.append(b)
        cands.append(b)
    # 아주 밝은 배경(흰 벽 등)이 많은 사진: 종이보다 조금이라도 어두운 화소가 꽉 찬 직사각형 (coupang)
    nearwhite = (g < 251).astype(np.uint8)
    n_, _, st_, _ = cv2.connectedComponentsWithStats(nearwhite, connectivity=4)
    filled_rects = []
    for k in range(1, n_):
        x, y, w, h, area = st_[k]
        if w > 10 * ch and h > 6 * ch and area > 0.97 * w * h and w * h < 0.6 * g.size:
            filled_rects.append(Rect(int(x), int(y), int(x + w), int(y + h)))
            cands.append(filled_rects[-1])
    # Big connected line work (chart frames, axes, boxes) without much tone.
    # (페이지 테두리·긴 괘선처럼 지면 대부분을 두르는 선은 제외)
    cands += [
        b for b in _boxes(page.ink)
        if b.w > 5 * ch and b.h > 3 * ch and b.w < 0.7 * page.w and b.h < 0.7 * page.h
    ]
    merged = merge_boxes(cands, ch // 2)
    gf = g.astype(np.float32)
    local_std = np.sqrt(np.maximum(cv2.blur(gf * gf, (5, 5)) - cv2.blur(gf, (5, 5)) ** 2, 0))
    out = []
    for m in merged:
        sl = (slice(m.y0, m.y1), slice(m.x0, m.x1))
        midmask = mid[sl]
        midfrac = float(midmask.mean())
        sd = local_std[sl][midmask]
        textured = float((sd > 2.5).mean()) if midmask.any() else 0.0
        strong = float((sd > 6).mean()) if midmask.any() else 0.0
        fill = float(silhouette(tone[sl], ch).mean())
        # 바탕색 상자가 이 그림 영역과 거의 같은 크기일 때만 그래픽 상자 (사진 안의 밝은 벽면 조각은 제외)
        tinted = any(
            t.overlaps_x(m) * t.overlaps_y(m) > 0.6 * max(m.w * m.h, t.w * t.h) for t in tint_boxes
        )
        if tinted:
            kind = "box-graphic"  # 바탕색 상자 안의 도표·그래픽 (안에 사진이 있어도 그래픽)
        elif midfrac > 0.2 and textured > 0.5 and fill < 0.8 and not (any(
            t.overlaps_x(m) * t.overlaps_y(m) > 0.9 * m.w * m.h for t in filled_rects
        ) and _glyph_count(g[sl], ch) < 30):
            kind = "portrait"  # 직사각형을 채우지 않는 연속 계조 = 윤곽(누끼) 인물사진
        elif midfrac > 0.2 and (strong > 0.75 or (textured > 0.5 and any(
            t.overlaps_x(m) * t.overlaps_y(m) > 0.9 * m.w * m.h for t in filled_rects
        ) and _glyph_count(g[sl], ch) < 30)):
            kind = "photo"  # 꽉 찬 직사각형의 연속 계조 = 밝은 배경(흰 벽)이 많은 사진도 사진 (coupang)
        else:
            kind = "graphic"  # 단색 면·글자가 많은 도표/그래픽 박스
        out.append((m, kind))
    return out


def attach_caption(ink: np.ndarray, r: Rect, ch: int) -> Rect:
    """Extend an image box over caption lines right below it (up to 5 short lines inside its x range:
    사진 출처 한 줄 + 설명 네 줄 — samyang2)."""
    y, gaps = r.y1, []
    for _ in range(5):
        probe = Rect(r.x0, y, r.x1, min(ink.shape[0], y + int(2.2 * ch)))
        sub = ink[probe.y0 : probe.y1, probe.x0 : probe.x1]
        rows = np.flatnonzero(sub.any(axis=1))
        if rows.size == 0 or rows[0] > 0.8 * ch:
            break
        end = rows[0]
        while end + 1 < sub.shape[0] and sub[end + 1].any():
            end += 1
        if end - rows[0] + 1 > 1.3 * ch:
            break
        y0, y1 = probe.y0 + rows[0], probe.y0 + end + 1
        # 설명 줄 사이보다 뚝 떨어진 줄은 아래 본문이다 (maeil_kimbap)
        if len(gaps) >= 2 and rows[0] > 0.6 * ch and rows[0] > max(1.4 * max(gaps[1:]), max(gaps[1:]) + 0.2 * ch):
            break
        gaps.append(int(rows[0]))
        # 사진 폭 바깥으로 이어지면 본문이므로 설명이 아니다.
        # (설명 글이 사진 가장자리보다 1~2px 삐져나온 정도는 괜찮다 — coupang)
        # (설명 글이 사진 가장자리보다 1~2px 삐져나온 정도는 괜찮다 — coupang)
        if ink[y0:y1, max(0, r.x0 - ch // 2) : max(0, r.x0 - 2)].any() or ink[y0:y1, r.x1 + 2 : r.x1 + ch // 2].any():
            break
        y = y1 + 1
    return Rect(r.x0, r.y0, r.x1, y + 1) if y > r.y1 else r


def _row_presence(sub: np.ndarray) -> np.ndarray:
    """For each column, which text rows (runs) touch it — counted per text line, not per pixel row."""
    rr = runs(sub.any(axis=1), min_gap=1)
    if not rr:
        return np.zeros((0, sub.shape[1]), dtype=bool)
    return np.stack([sub[a:b].any(axis=0) for a, b in rr])


def xycut(ink: np.ndarray, r: Rect, ch: int, depth: int = 0) -> list[Rect]:
    """Recursive XY-cut: split at the widest white band (row or column) wider than ~0.9 char."""
    sub = ink[r.y0 : r.y1, r.x0 : r.x1]
    ys = np.flatnonzero(sub.any(axis=1))
    xs = np.flatnonzero(sub.any(axis=0))
    if ys.size == 0 or xs.size == 0:
        return []
    r = Rect(r.x0 + int(xs[0]), r.y0 + int(ys[0]), r.x0 + int(xs[-1]) + 1, r.y0 + int(ys[-1]) + 1)
    sub = ink[r.y0 : r.y1, r.x0 : r.x1]
    best = None
    # 세로 자르기는 여러 단에 걸친 띠(시리즈 바·사진 설명 등)가 지나가도 되도록 일부 줄의 잉크를 허용한다.
    pres = _row_presence(sub)
    tol = int(0.1 * pres.shape[0]) if pres.shape[0] >= 6 else 0  # 글줄 10% 까지는 가로지르는 띠 허용
    xprof = np.count_nonzero(pres, axis=0) > tol
    min_gap = 0.9 * ch
    # 완전히 빈 띠를 먼저 쓰고, 없을 때만 띠가 가로지르는 단 사이(허용 자르기)를 쓴다.
    for cands in (((0, sub.any(axis=1)), (1, sub.any(axis=0))), ((1, xprof),)):
        for axis, prof in cands:
            for a, b in runs(~prof):
                if a == 0 or b >= prof.size:
                    continue
                gap = b - a
                if gap >= min_gap and (best is None or gap / min_gap > best[0]):
                    best = (gap / min_gap, axis, a, b)
        if best is not None:
            break
    if best is None or depth > 60:
        return [r]
    _, axis, a, b = best
    mid = (a + b) // 2  # 가운데에서 자른다 (허용한 띠의 잉크를 버리지 않게)
    if axis == 0:
        parts = [Rect(r.x0, r.y0, r.x1, r.y0 + mid), Rect(r.x0, r.y0 + mid, r.x1, r.y1)]
    else:
        parts = [Rect(r.x0, r.y0, r.x0 + mid, r.y1), Rect(r.x0 + mid, r.y0, r.x1, r.y1)]
    return [leaf for p in parts for leaf in xycut(ink, p, ch, depth + 1)]


def split_by_line_height(ink: np.ndarray, b: Rect, ch: int) -> list[Rect]:
    """Split a block whose text rows have very different heights (e.g. masthead line + title)."""
    sub = ink[b.y0 : b.y1, b.x0 : b.x1]
    rr = runs(sub.any(axis=1), min_gap=1)
    if len(rr) < 2:
        return [b]
    groups: list[list[tuple[int, int]]] = [[rr[0]]]
    for a, c in rr[1:]:
        ph = np.median([y1 - y0 for y0, y1 in groups[-1]])
        h = c - a
        if max(h, ph) > 1.6 * min(h, ph) and max(h, ph) > 1.3 * ch:
            groups.append([(a, c)])
        else:
            groups[-1].append((a, c))
    if len(groups) == 1:
        return [b]
    out = []
    for g in groups:
        y0, y1 = b.y0 + g[0][0], b.y0 + g[-1][1]
        cols = np.flatnonzero(ink[y0:y1, b.x0 : b.x1].any(axis=0))
        out.append(Rect(b.x0 + int(cols[0]), y0, b.x0 + int(cols[-1]) + 1, y1))
    return out


def _rows(boxes: list[Rect]) -> list[list[Rect]]:
    rows: list[list[Rect]] = []
    for b in sorted(boxes, key=lambda r: r.y0):
        for row in rows:
            if any(b.overlaps_y(o) > 0.5 * min(b.h, o.h) for o in row):
                row.append(b)
                break
        else:
            rows.append([b])
    return rows


def _unite(boxes: list[Rect]) -> Rect:
    r = boxes[0]
    for b in boxes[1:]:
        r = _union(r, b)
    return r


def _weighted_median(pairs) -> float | None:
    pairs = sorted((v, w) for v, w in pairs if v)
    if not pairs:
        return None
    total = sum(w for _, w in pairs)
    acc = 0
    for v, w in pairs:
        acc += w
        if acc >= total / 2:
            return float(v)
    return float(pairs[-1][0])


def block_info(tpage: Page, b: Rect) -> dict:
    lr = detect_line_runs(tpage, b)
    hs = [y1 - y0 for y0, y1 in lr]
    tops = [y0 for y0, _ in lr]
    pitch = float(np.median(np.diff(tops))) if len(tops) >= 2 else 0.0
    fill = float(tpage.ink[b.y0 : b.y1, b.x0 : b.x1].mean()) if b.w and b.h else 0.0
    return {"n": len(lr), "lh": float(np.median(hs)) if hs else float(b.h), "pitch": pitch, "fill": fill}


def long_rules(page: Page, ch: int) -> list[int]:
    """y of horizontal rules spanning most of the page width (page frame / masthead rule)."""
    rm = rule_mask(page.ink, ch)
    ys = np.flatnonzero(rm.sum(axis=1) > 0.7 * page.w)
    return [int((a + b) // 2) for a, b in runs(np.isin(np.arange(page.h), ys), min_gap=2)]


def is_rectangular(gray: np.ndarray, r: Rect) -> bool:
    """A normal photo fills its box: its edges are straight lines. A cut-out does not."""
    sub = gray[r.y0 : r.y1, r.x0 : r.x1] < 235
    if sub.size == 0:
        return False
    tol = 3
    rows_l = sub[:, :tol].any(axis=1).mean()
    rows_r = sub[:, -tol:].any(axis=1).mean()
    cols_t = sub[:tol, :].any(axis=0).mean()
    cols_b = sub[-tol:, :].any(axis=0).mean()
    return float(np.mean([rows_l, rows_r, cols_t, cols_b])) > 0.75


def is_photo_row(gray: np.ndarray, r: Rect, ch: int) -> bool:
    """높이가 다른 네모 사진 여러 장이 나란히 붙은 묶음 (통째로는 네모가 아니라서 누끼처럼 보인다 — donga_fiber)."""
    dark = (gray[r.y0 : r.y1, r.x0 : r.x1] < 245).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(dark, connectivity=4)
    parts = []
    for k in range(1, n):
        x, y, w, h, area = (int(v) for v in st[k])
        b = Rect(r.x0 + x, r.y0 + y, r.x0 + x + w, r.y0 + y + h)
        if w > 4 * ch and h > 4 * ch and area > 0.85 * w * h and is_rectangular(gray, b):
            parts.append((b, area))
    return len(parts) >= 2 and sum(a for _, a in parts) > 0.8 * int(dark.sum())


MID_SUMMARY = "본문 중간 요약글 — 가까운 단 끝에 둔다"


def split_photo_graphic(gray: np.ndarray, ink: np.ndarray, r: Rect, ch: int) -> int | None:
    """사진과 단색 바탕 도표가 한 상자로 붙어 있으면 그 경계 x 를 돌려준다 (outdoor).

    사진 쪽은 열마다 평평한 화소가 거의 없고, 도표 쪽은 바탕색 면이 넓으며 글자(수치·제목)가 있다.
    """
    import cv2

    if r.w < 30 * ch:
        return None
    g = gray[r.y0 : r.y1, r.x0 : r.x1].astype(np.float32)
    sd = np.sqrt(np.maximum(cv2.blur(g * g, (7, 7)) - cv2.blur(g, (7, 7)) ** 2, 0))
    flat = np.convolve((sd < 3).mean(axis=0), np.ones(15) / 15, mode="same")
    w = r.w
    best, bx = 0.0, None
    for x in range(int(0.25 * w), int(0.75 * w), max(1, ch // 4)):
        a, b = flat[:x].mean(), flat[x:].mean()
        if min(a, b) < 0.12 and max(a, b) > 0.5 and abs(a - b) > best:
            best, bx = abs(a - b), x
    if bx is None:
        return None
    # 경계를 평평함이 급히 바뀌는 자리로 맞춘다
    lo, hi = max(1, bx - 3 * ch), min(w - 1, bx + 3 * ch)
    bx = lo + int(np.argmax(np.abs(np.diff(flat[lo - 1 : hi]))))
    side = slice(bx, w) if flat[bx:].mean() > flat[:bx].mean() else slice(0, bx)
    if ink[r.y0 : r.y1, r.x0 : r.x1][:, side].mean() < 0.01:
        return None  # 글자 없는 평평한 면(하늘 등)은 도표가 아니다
    return r.x0 + bx


def _grow_tint(page: Page, flow: list[FlowItem]) -> None:
    """옅은 바탕 띠(뉴스 카페 ▷ 꼴)가 글자 폭에서 잘리지 않게, 바탕색이 이어지는 끝까지 부제 상자를 넓힌다."""
    paper = int(np.median(page.gray))
    tint = paper - page.gray.astype(int) > 8
    for f in flow:
        if f.type != "block":
            continue
        r = f.rect
        x0, x1 = r.x0, r.x1
        busy = lambda x: any(o is not f and o.rect.x0 <= x < o.rect.x1 and o.rect.overlaps_y(r) > 0 for o in flow)  # noqa: E731
        edge = lambda x: tint[r.y0 : r.y1, x].sum() >= max(10, 0.12 * r.h)  # noqa: E731
        while x1 < page.w and edge(x1) and not busy(x1):
            x1 += 1
        while x0 > 0 and edge(x0 - 1) and not busy(x0 - 1):
            x0 -= 1
        if x1 - x0 > r.w + 6:
            f.rect = Rect(x0, r.y0, x1, r.y1)


def detect(path: str) -> tuple[Layout, Image.Image]:
    page = Page(path)
    ch = estimate_char_h(page)

    # 1) 지면 틀: 맨 위 긴 괘선 위 = 매체명·날짜·면, 맨 아래 긴 괘선 아래 = 크기 표기
    rules = long_rules(page, ch)
    top = max([y for y in rules if y < 0.12 * page.h], default=None)
    mast = find_masthead(page) if top is None else None
    if mast is not None:
        top = mast.y1 + 1
    bottom = min([y for y in rules if y > 0.88 * page.h], default=None)
    zone = Rect(0, (top + (0 if mast else 3)) if top is not None else 0, page.w, (bottom - 2) if bottom is not None else page.h)

    def ink_box(r: Rect) -> Rect | None:
        if r.w <= 0 or r.h <= 2:  # 지면 테두리 선이 맨 위·맨 아래에 붙어 있으면 빈 영역 (chiikawa)
            return None
        sub = page.ink[r.y0 : r.y1, r.x0 : r.x1] & ~rule_mask(page.ink[r.y0 : r.y1, r.x0 : r.x1], ch)
        ys, xs = np.flatnonzero(sub.any(axis=1)), np.flatnonzero(sub.any(axis=0))
        if not ys.size:
            return None
        return Rect(r.x0 + int(xs[0]), r.y0 + int(ys[0]), r.x0 + int(xs[-1]) + 1, r.y0 + int(ys[-1]) + 1)

    header = ink_box(Rect(0, 0, page.w, top - 1)) if top is not None else None
    footer = ink_box(Rect(0, bottom + 2, page.w, page.h)) if bottom is not None else None

    # 2) 사진·도표
    images = []
    for r, kind in find_images(page, ch):
        if r.y1 <= zone.y0 or r.y0 >= zone.y1:
            continue
        r = Rect(r.x0, max(r.y0, zone.y0), r.x1, min(r.y1, zone.y1))
        if kind == "portrait" and is_rectangular(page.gray, r):
            kind = "photo"
        rc = attach_caption(page.ink, r, ch) if kind != "portrait" else r
        if kind == "graphic" and rc.y1 > r.y1:
            # 아래에 사진 설명이 붙은 연속 계조 그림은 사진이다 (도표는 출처를 상자 안에 둔다)
            g_ = page.gray[r.y0 : r.y1, r.x0 : r.x1]
            if float(((g_ > 50) & (g_ < 195)).mean()) > 0.3:
                kind = "photo"
        if kind == "box-graphic":
            kind = "graphic"
        sx = split_photo_graphic(page.gray, page.ink, rc, ch) if kind == "photo" else None
        if sx is not None:
            g_ = page.gray[rc.y0 : rc.y1, rc.x0 : rc.x1].astype(np.float32)
            left_flat = float((np.abs(np.diff(g_[:, : sx - rc.x0], axis=1)) < 2).mean())
            right_flat = float((np.abs(np.diff(g_[:, sx - rc.x0 :], axis=1)) < 2).mean())
            pr, gr = (Rect(rc.x0, rc.y0, sx, rc.y1), Rect(sx, rc.y0, rc.x1, rc.y1))
            if left_flat > right_flat:
                pr, gr = gr, pr
            images.append((pr, "photo"))
            images.append((gr, "graphic"))
            continue
        images.append((rc, kind))

    # 나란히 붙어 있는 그림 조각(누끼 제품 사진 여러 개 등)은 하나로 합친다 (jelly)
    merged_any = True
    while merged_any:
        merged_any = False
        for i in range(len(images)):
            for j in range(i + 1, len(images)):
                (a, ka), (b, kb) = images[i], images[j]
                gap = max(a.x0, b.x0) - min(a.x1, b.x1)
                if gap <= 2 * ch and a.overlaps_y(b) > 0.5 * min(a.h, b.h) and "portrait" in (ka, kb):
                    images[i] = (_union(a, b), "portrait")  # 감싸는 본문이 없으면 아래에서 사진으로
                    del images[j]
                    merged_any = True
                    break
            if merged_any:
                break
    # 윤곽 그림인데 옆에 본문이 감싸 돌지 않으면 누끼 제품 사진이다 → 보통 사진처럼 (jelly)
    for k, (r, ik) in enumerate(images):
        if ik != "portrait":
            continue
        if is_photo_row(page.gray, r, ch):
            images[k] = (r, "photo")
            continue
        side = 2 * ch
        lft = page.ink[r.y0 : r.y1, max(0, r.x0 - side) : max(0, r.x0 - ch // 3)]
        rgt = page.ink[r.y0 : r.y1, min(page.w, r.x1 + ch // 3) : min(page.w, r.x1 + side)]
        if lft.any(axis=1).mean() < 0.15 and rgt.any(axis=1).mean() < 0.15:
            # 사진 설명은 누끼 그림보다 넓게(단 폭으로) 깔리는 일이 많다 → 양옆 여백까지 넓혀서 붙인다
            wide = Rect(max(0, r.x0 - 3 * ch), r.y0, min(page.w, r.x1 + 3 * ch), r.y1)
            rc = attach_caption(page.ink, wide, ch)
            if rc.y1 > wide.y1:
                sub = page.ink[wide.y1 : rc.y1, wide.x0 : wide.x1]
                xs = np.flatnonzero(sub.any(axis=0))
                r = Rect(min(r.x0, wide.x0 + int(xs[0])), r.y0, max(r.x1, wide.x0 + int(xs[-1]) + 1), rc.y1)
            images[k] = (r, "photo")
    ink = page.ink & ~rule_mask(page.ink, ch)
    ink[: zone.y0] = False
    ink[zone.y1 :] = False
    tone = tone_mask(page.gray, ch)
    for r, kind in images:
        if kind == "portrait":
            ink[r.y0 : r.y1, r.x0 : r.x1] &= ~portrait_mask(page.ink, tone, r, ch)
        else:
            ink[r.y0 : r.y1, r.x0 : r.x1] = False
    # 사진 가장자리에 남은 잉크 덩어리(글자 크기보다 큰 것)도 지운다.
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    for r, kind in images:
        sl = lab[r.y0 : r.y1, r.x0 : r.x1]
        for k in np.unique(sl):
            if k and (st[k, 2] > 1.6 * ch or st[k, 3] > 1.6 * ch):
                x, y, w, h = st[k, :4]
                if x >= r.x0 - 2 and y >= r.y0 - 2 and x + w <= r.x1 + 2 and y + h <= r.y1 + 2:
                    ink[lab == k] = False

    # 3) 블록 나누기 (XY-cut)
    leaves = [b for b in xycut(ink, zone, ch) if b.h >= 0.5 * ch and b.w >= ch]
    leaves = [part for b in leaves for part in split_by_line_height(ink, b, ch)]
    tpage = page.masked_copy(page.ink & ~ink)  # 그림을 지운 '글자만' 페이지
    info = {b: block_info(tpage, b) for b in leaves}
    multi = [b for b in leaves if info[b]["n"] >= 3]
    body_lh = _weighted_median([(info[b]["lh"], info[b]["n"]) for b in multi]) or ch
    body_pitch = _weighted_median([(info[b]["pitch"], info[b]["n"]) for b in multi if info[b]["pitch"]]) or 1.6 * ch
    body_fill = _weighted_median([(info[b]["fill"], info[b]["n"]) for b in multi]) or 0.15

    # 4) 제목: 가장 큰 글자 줄
    title = None
    big = [b for b in leaves if info[b]["lh"] > 1.8 * body_lh]
    if big:
        rows = _rows(big)
        # 글자가 크고 폭이 넓은 줄 = 제목 (도표 숫자처럼 큰 글자 조각과 구별)
        trow = max(rows, key=lambda row: np.median([info[b]["lh"] for b in row]) * sum(b.w for b in row))
        title = _unite(trow)
        for b in leaves:
            # 같은 줄에 있는 글자 조각은 제목의 일부다. 색·크기가 다른 낱말('술술')이 제목보다 커서
            # 두 줄처럼 세어져도, 제목 높이를 거의 다 덮고 옆에 붙어 있으면 합친다 (zero)
            side = min(abs(b.x0 - title.x1), abs(title.x0 - b.x1)) if b.overlaps_x(title) <= 0 else 0
            covers = title.overlaps_y(b) > 0.8 * title.h and side < 3 * title.h and b.h < 2.2 * title.h
            if b not in trow and ((b.overlaps_y(title) > 0.5 * b.h and info[b]["n"] <= 1) or covers):
                title = _union(title, b)
                trow.append(b)
        # 제목 낱말 사이 빈칸에 들어 있는 조각(색이 달라 여러 쪽으로 잘린 '술술' 등)도 제목이다 (zero)
        for b in list(leaves):
            if b in trow or any(b.overlaps_x(t) > 0 for t in trow):
                continue
            if (title.x0 <= b.x0 and b.x1 <= title.x1 and b.y0 >= title.y0 - 0.6 * title.h
                    and b.y1 <= title.y1 + 0.6 * title.h):
                title = _union(title, b)
                trow.append(b)
        leaves = [b for b in leaves if b not in trow]
        # 원래 두세 줄인 제목: 바로 위아래에 같은 크기 글자 줄이 이어지면 모두 제목이다 (chosun_9jo, chosun_march)
        tlh = float(np.median([info[b]["lh"] for b in trow]))
        grown = title.h < 1.6 * tlh
        while grown:
            grown = False
            for row in _rows([b for b in leaves if info[b]["n"] <= 1 and 0.85 * tlh <= info[b]["lh"] <= 1.18 * tlh and b.h < 1.4 * tlh]):
                u = _unite(row)
                gap = max(u.y0 - title.y1, title.y0 - u.y1)
                grown_t = _union(title, u)
                if any(b not in row and info[b]["n"] >= 3 and b.overlaps_y(u) > 0.5 * u.h and b.overlaps_x(grown_t) > 0.5 * b.w for b in leaves):
                    continue  # 옆에 본문 단이 나란하면 제목 줄이 아니라 단 맨 위 꼭지다 ('이주의 PICK' — donga_fiber)
                if 0 <= gap < 1.0 * tlh and u.overlaps_x(title) > 0.6 * min(u.w, title.w) and abs(info[row[0]]["fill"] - info[trow[0]]["fill"]) < 0.12:
                    title = _union(title, u)
                    leaves = [b for b in leaves if b not in row]
                    grown = True
                    break

    # 제목 줄 안에 들어간 '그림'은 굵은 제목 글자를 그림으로 잘못 본 것이다 ('중동' — orion)
    if title is not None:
        images = [(r, k) for r, k in images
                  if not (r.overlaps_x(title) * r.overlaps_y(title) > 0.6 * r.w * r.h and r.h < 1.5 * title.h)]

    # 머리 괘선이 없어도 지면 맨 위에 왼쪽 매체명·오른쪽 날짜·면이 있으면 그 둘이 머리 줄이다 (lowsugar)
    if header is None and title is not None:
        # 날짜·면은 두 줄이라 제목 한 줄보다 별로 작지 않을 수 있다. 놓치면 왼쪽 로고가 제목 꼬리표가 된다 (chosun_9jo)
        top_row = [b for b in leaves if b.y1 <= title.y0 and b.y0 < 3 * ch and (b.h < 0.6 * title.h or (b.h < 1.8 * ch and info[b]["lh"] < 1.6 * ch))]
        if top_row:
            u = _unite(top_row)
            if u.x0 < 3 * ch and u.x1 > page.w - 3 * ch:
                header = u
                leaves = [b for b in leaves if b not in top_row]
    # 제목 바로 위에 붙은 작은 글씨(〈3·4호기〉 같은 꼬리표)는 매체명 줄이 아니다 → 제목 위 블록
    kickers: list[Rect] = []
    if title is not None:
        cand = [b for b in leaves
                if b.y1 <= title.y0 and title.y0 - b.y1 < 0.5 * title.h and info[b]["n"] <= 1 and b.h < 0.6 * title.h]
        for row in _rows(cand):
            u = _unite(row)
            # 지면 양끝에 닿는 줄(왼쪽 매체명 … 오른쪽 날짜)은 꼬리표가 아니라 머리 줄이다
            if u.x0 < 3 * ch and u.x1 > page.w - 3 * ch:
                continue
            for b in row:
                kickers.append(b)
                leaves.remove(b)
    # 머리 괘선이 없는 지면: 제목 위 첫 줄을 매체명 줄로 본다 (지면 맨 위에 있을 때만)
    if header is None and title is not None:
        above = sorted((b for b in leaves if b.y1 <= title.y0), key=lambda r: r.y0)
        if above and above[0].y0 < 3 * ch and not any(r.y0 < above[0].y1 for r, _ in images):
            hrow = [b for b in above if b.y0 < above[0].y1 + 0.5 * ch]
            header = _unite(hrow)
            leaves = [b for b in leaves if b not in hrow]

    flow: list[FlowItem] = []
    for row in _rows(kickers):
        flow.append(FlowItem("block", _unite(row), label="kicker", note="제목 위 꼬리표"))
    # 제목 위에 있는 것(시리즈 바, 그래픽 띠 등)은 제목 위에 그대로
    if title is not None:
        pre = [b for b in leaves if b.y1 <= title.y0]
        # 그림에 붙어 있는 조각(그림 밖으로 삐져나온 부분)은 그림에 합친다
        for b in list(pre):
            for k, (r, ik) in enumerate(images):
                if _near(r, b, 3) and r.x0 <= b.x0 and b.x1 <= r.x1:
                    images[k] = (_union(r, b), ik)
                    pre.remove(b)
                    leaves.remove(b)
                    break
        for row in _rows(pre):
            flow.append(FlowItem("block", _unite(row), label="series", note="제목 위 요소"))
        leaves = [b for b in leaves if b not in pre]
        for r, kind in list(images):
            if r.y1 <= title.y0:
                flow.append(FlowItem("image", r, kind="graphic" if kind != "portrait" else kind, note="제목 위 요소"))
                images.remove((r, kind))

    # 5) 본문 블록 / 그 밖의 블록
    def is_body(b) -> bool:
        i = info[b]
        if not (0.8 * body_lh <= i["lh"] <= 1.2 * body_lh) or i["fill"] > 1.5 * body_fill:
            return False
        if i["n"] >= 2:
            return abs(i["pitch"] - body_pitch) <= 0.15 * body_pitch
        return False

    body = [b for b in leaves if is_body(b)]
    # 나란한 본문 단 두 개 이상에 걸친 넓은 글 덩어리는 도표 안의 글자다. 단으로 치면 아래 두 단을 한 단으로 삼킨다 (gmo)
    typical = _weighted_median([(b.w, info[b]["n"]) for b in body]) or page.w
    for b in [b for b in body if b.w > 1.6 * typical]:
        under = sorted((o for o in body if o.w < 1.3 * typical and o.overlaps_x(b) > 0.8 * o.w), key=lambda o: o.x0)
        if any(q.x0 >= o.x1 for o in under for q in under):
            body.remove(b)
    other = [b for b in leaves if b not in body]
    if footer is None and body:
        bottom_y = max(b.y1 for b in body)
        tail = [b for b in other if b.y0 >= bottom_y and info[b]["n"] <= 1]
        if tail:
            footer = _unite(tail)
            other = [b for b in other if b not in tail]

    # 단: 여러 줄 본문 블록의 x 범위
    spans: list[list[int]] = []
    for b in sorted((b for b in body if info[b]["n"] >= 3), key=lambda t: t.x0):
        for sp in spans:
            if min(sp[1], b.x1) - max(sp[0], b.x0) > 0.5 * min(sp[1] - sp[0], b.w):
                sp[0], sp[1] = min(sp[0], b.x0), max(sp[1], b.x1)
                break
        else:
            spans.append([b.x0, b.x1])
    spans.sort()
    col_w = int(np.median([sp[1] - sp[0] for sp in spans])) if spans else page.w
    # 본문이 없는 단(도표·사이드바 단)도 단 격자로 채운다
    if len(spans) >= 2:
        step = int(np.median(np.diff([sp[0] for sp in spans])))
        step = min([d for d in np.diff([sp[0] for sp in spans]) if d > 0.5 * col_w] or [step])
        filled = [spans[0]]
        for sp in spans[1:]:
            while sp[0] - filled[-1][0] > 1.5 * step:
                x0 = filled[-1][0] + step
                filled.append([x0, x0 + col_w])
            filled.append(sp)
        while filled[-1][0] + step + 0.5 * col_w <= zone.x1 and any(
            b.x0 >= filled[-1][1] for b in other + [r for r, _ in images]
        ):
            x0 = filled[-1][0] + step
            filled.append([x0, min(page.w, x0 + col_w)])
        spans = filled

    # 단 폭보다 훨씬 좁은 짧은 '본문'(도표 제목·범례 등)은 본문이 아니다
    for b in list(body):
        if info[b]["n"] < 5 and b.w < 0.75 * col_w:
            body.remove(b)
            other.append(b)

    # 도표 제목처럼 '그 밖의' 블록 바로 위에 붙은 짧은 본문 조각(3줄 이하)은 그 블록의 일부다
    for b in sorted(list(body), key=lambda r: r.y0):
        if info[b]["n"] > 3:
            continue
        below = [
            o for o in other
            if o.overlaps_x(b) > 0.5 * min(o.w, b.w) and 0 <= o.y0 - b.y1 < 1.5 * ch and o.h > 4 * ch
        ]
        if below:
            o = below[0]
            u = _union(o, b)
            info[u] = block_info(tpage, u)
            other.remove(o)
            other.append(u)
            body.remove(b)

    # 같은 줄에 나란히 놓인 한 줄짜리 조각(단 사이에서 잘린 시리즈 바 등)은 다시 붙인다
    changed = True
    while changed:
        changed = False
        for a_ in list(other):
            for b_ in list(other):
                if a_ is b_ or a_ not in other or b_ not in other:
                    continue
                if (
                    info[a_]["n"] <= 1 and info[b_]["n"] <= 1
                    and a_.overlaps_y(b_) > 0.6 * min(a_.h, b_.h)
                    and 0 <= b_.x0 - a_.x1 < 1.6 * ch
                ):
                    u = _union(a_, b_)
                    info[u] = block_info(tpage, u)
                    other.remove(a_)
                    other.remove(b_)
                    other.append(u)
                    changed = True

    def column_of(b: Rect) -> int:
        if not spans:
            return 0
        # 여러 단에 걸친 것은 왼쪽 첫 단에 붙인다
        x = b.x0 + min(b.w, col_w) / 2
        best = min(range(len(spans)), key=lambda i: 0 if spans[i][0] - ch <= x <= spans[i][1] + ch else min(abs(x - spans[i][0]), abs(x - spans[i][1])))
        return best

    cols: list[list[tuple[str, Rect]]] = [[] for _ in range(max(1, len(spans)))]
    for b in body:
        cols[column_of(b)].append(("body", b))
    for b in other:
        cols[column_of(b)].append(("other", b))

    for ci, col in enumerate(cols):
        col.sort(key=lambda t: (t[1].y0, t[1].x0))
        # 같은 줄에 나란히 있는 조각, 이어진 '그 밖의' 조각은 하나의 블록으로 묶는다
        merged: list[list] = []
        for kind, b in col:
            if merged:
                pk, pb = merged[-1]
                same_row = b.overlaps_y(pb) > 0.5 * min(b.h, pb.h)
                if kind == "other" and pk == "other" and (same_row or b.y0 - pb.y1 < 2.5 * ch):
                    merged[-1][1] = _union(pb, b)
                    continue
                if kind == "body" and pk == "body" and b.y0 - pb.y1 < 0.9 * ch:
                    merged[-1][1] = _union(pb, b)
                    continue
            merged.append([kind, b])
        # 단 안 박스(용어 설명 등): '그 밖의' 블록 바로 밑에 붙은 짧은 본문은 그 박스의 일부로 본다
        out: list[list] = []
        for kind, b in merged:
            if (
                kind == "body"
                and out
                and out[-1][0] == "other"
                and b.y0 - out[-1][1].y1 < 1.2 * body_pitch
                and info.get(b, {"n": 99})["n"] < 10
                and not any(k == "body" for k, *_ in out)
                and not (ci == 0 and b is merged[-1][1])  # 1단이 여기서 끝나면 상자가 아니라 꼭지 제목 + 기사 첫머리 (etoday_santa)
            ):
                out[-1][1] = _union(out[-1][1], b)
                out[-1].append("box")
                continue
            out.append([kind, b])
        cols[ci] = out

    def label_of(b: Rect, flags) -> tuple[str, str]:
        lr = detect_line_runs(tpage, b)
        hs = [y1 - y0 for y0, y1 in lr] or [b.h]
        fill = float(tpage.ink[b.y0 : b.y1, b.x0 : b.x1].mean())
        if "box" in flags:
            return "box", "단 안의 박스(용어 설명 등) 추정 — 본문이면 type 을 text 로"
        if len(lr) <= 1 and fill > 0.45:
            return "series", ""
        if len(lr) <= 1 and b.w < 0.6 * col_w:
            return "byline", "한 줄짜리 독립 블록(기자명·안내 문구 추정)"
        if np.median(hs) > 1.15 * body_lh or fill > 1.5 * body_fill:
            return "subtitle", ""
        if len(lr) >= 2 and "box" not in flags and np.median(np.diff([y0 for y0, _ in lr])) > 1.3 * body_pitch:
            return "subtitle", "줄 간격이 본문보다 넓은 여러 줄 = 요약글 (kftc)"
        return "box", "그 밖의 블록(그대로 붙임)"

    placed: set[int] = set()
    body_start = len(flow)
    front: list[FlowItem] = []  # 단 맨 위(본문보다 위)에 있던 부제 → 본문 맨 앞으로
    for ci, col in enumerate(cols):
        cx0, cx1 = (spans[ci] if spans else (0, page.w))
        seen_body = False
        for item in col:
            kind, b = item[0], item[1]
            for k, (r, ik) in enumerate(images):
                if k not in placed and r.overlaps_x(Rect(cx0, 0, cx1, 1)) > 0 and r.y0 < b.y0:
                    flow.append(FlowItem("image", r, kind=ik))
                    placed.add(k)
            if kind == "body":
                seen_body = True
                lr = detect_line_runs(tpage, b)
                for seg, wrap in _split_wrap(ink, b, lr, images, ch):
                    flow.append(FlowItem("text", seg, wrap=wrap))
            else:
                label, note = label_of(b, item[2:])
                if label == "byline" and not seen_body and ci == 0 and item is col[0]:
                    lr_ = detect_line_runs(tpage, b)
                    if lr_:  # 1단 맨 위 한 줄은 기자명일 수 없다 ('트렌드 NOW' — jelly)
                        # 1단 맨 위의 큰 글씨 한 줄(예: '한경Aicel 분석')은 기자명이 아니라 문패 (outdoor)
                        label, note = "series", "1단 맨 위 문패"
                # 사이드바 단 맨 위의 부제 → 본문 맨 앞으로.
                # 본문 중간에 끼어 있던 여러 줄 요약글은 그 읽는 자리에 두고, 편집할 때 가까운 단 끝에 놓는다 (samyang2)
                multi_line = len(detect_line_runs(tpage, b)) >= 2
                if label == "subtitle" and not seen_body and ci > 0:
                    front.append(FlowItem("block", b, label=label, note="본문 앞으로 옮긴 부제"))
                    continue
                if label == "subtitle" and seen_body and multi_line:
                    flow.append(FlowItem("block", b, label=label, note=MID_SUMMARY))
                    continue
                flow.append(FlowItem("block", b, label=label, note=note))
        for k, (r, ik) in enumerate(images):
            if k not in placed and r.overlaps_x(Rect(cx0, 0, cx1, 1)) > 0:
                flow.append(FlowItem("image", r, kind=ik))
                placed.add(k)
    for k, (r, ik) in enumerate(images):
        if k not in placed:
            flow.append(FlowItem("image", r, kind=ik))

    if front:
        at = body_start
        # 1단 맨 위에 있던 문패·꼭지 제목 뒤, 첫 본문 앞에 넣는다 (dept)
        def _text_lines(r):  # 얇은 괘선(꼭지 제목 위 회색 띠 등)은 줄로 세지 않는다 (samyang2)
            return sum(1 for y0, y1 in detect_line_runs(tpage, r) if y1 - y0 >= ch // 3)

        while at < len(flow) and flow[at].type == "block" and (
            flow[at].label == "series" or _text_lines(flow[at].rect) <= 1
        ):
            at += 1
        flow[at:at] = front

    # 인물사진(윤곽) 옆의 한 줄짜리 설명(예: '○○○ 대표 ▶')은 사진과 함께 뺀다.
    for r, ik in images:
        if ik != "portrait":
            continue
        for f in flow:
            if f.type == "block" and f.label == "byline" and f.rect.overlaps_y(r) > 0 and min(abs(f.rect.x1 - r.x0), abs(r.x1 - f.rect.x0)) < 8 * ch:
                f.type, f.kind, f.note = "image", "portrait", "인물사진 설명"

    # 제목 바로 아래 작은 한 줄 꼬리표(〈2030년〉, 〈한화M&S 사장〉)는 제목이 아니라 아래 사진·도표의 설명이다.
    # 본문 단에 섞이지 않게 뺀다 (orion, benson, nongshim)
    if title is not None:
        def _under_title_label(f):
            r = f.rect
            return (f.type == "block" and r.y0 >= title.y1 - 2 and r.y0 - title.y1 < 0.6 * title.h
                    and r.h < 0.6 * title.h and r.w < 0.25 * page.w
                    and len(detect_line_runs(tpage, r)) <= 1)
        labels = [f for f in flow if _under_title_label(f)]
        flow = [f for f in flow if f not in labels]
        for f in labels:  # 바로 아래가 본문이면 제목 낱말의 풀이다 → 제목에 붙여 남긴다 (donga_fiber)
            below = [o for o in flow if o.rect.y0 >= f.rect.y1 and o.rect.overlaps_x(f.rect) > 0.5 * f.rect.w]
            if (below and min(below, key=lambda o: o.rect.y0).type == "text"
                    and title.x0 <= f.rect.x0 and f.rect.x1 <= title.x1):
                title = _union(title, f.rect)

    # 블록 안에 통째로 들어 있는 그림은 블록으로 이미 붙으므로 따로 넣지 않는다(중복 방지)
    blocks_r = [f.rect for f in flow if f.type == "block"]
    flow = [
        f for f in flow
        if not (f.type == "image" and f.kind != "portrait" and any(
            o.x0 <= f.rect.x0 + 2 and o.y0 <= f.rect.y0 + 2 and f.rect.x1 <= o.x1 + 2 and f.rect.y1 <= o.y1 + 2
            for o in blocks_r
        ))
    ]

    # 한 줄짜리 꼭지 제목·문패 바로 위아래의 가는 선(괘선)은 블록에 함께 붙인다 ('트렌드 NOW', samyang2)
    # (몇 px 두께의 선만 — 아래 표의 색 띠 같은 넓은 면은 아니다 — cptpp)
    def _covered(yy, x0_, x1_):
        return (page.gray[yy, x0_:x1_] < 250).mean() > 0.7

    for f in flow:
        if f.type != "block" or sum(1 for a, b in detect_line_runs(tpage, f.rect) if b - a >= ch // 3) > 1:
            continue
        r = f.rect
        x0, x1, y0, y1 = r.x0, r.x1, r.y0, r.y1
        for direction in (-1, 1):
            start = r.y0 - 1 if direction < 0 else r.y1
            yy = start
            while 0 <= yy < page.h and abs(yy - start) < 1.2 * ch and not _covered(yy, r.x0, r.x1):
                yy += direction
            if not (0 <= yy < page.h) or abs(yy - start) >= 1.2 * ch:
                continue
            t0 = yy
            while 0 <= yy < page.h and _covered(yy, r.x0, r.x1):
                yy += direction
            thick = abs(yy - t0)
            if thick > max(4, ch // 5):
                continue
            lo, hi = min(t0, yy - direction), max(t0, yy - direction)
            mid_row = max(range(lo, hi + 1), key=lambda y_: (page.gray[y_, r.x0 : r.x1] < 250).mean())
            seg = next(((a, b) for a, b in runs(page.gray[mid_row] < 250, min_gap=3) if a <= r.x0 + 2 and b >= r.x1 - 2), None)
            if seg is None or seg[1] - seg[0] > 1.6 * max(r.w, 1) + 20 * ch:
                continue
            x0, x1 = min(x0, seg[0]), max(x1, seg[1])
            y0, y1 = min(y0, lo), max(y1, hi + 1)
        f.rect = Rect(x0, y0, x1, y1)

    # 제목 오른쪽 위 구석의 날짜·면이 본문 단에 붙어 잡힌 경우: 머리 줄로 옮기고 그 단은 그 아래부터 (kftc)
    if title is not None and (header is None or header.x1 < page.w / 2):
        corner = Rect(int(page.w * 0.6), 0, page.w, max(0, title.y0 - ch // 3))
        sub = ink[corner.y0 : corner.y1, corner.x0 : corner.x1]
        ys, xs = np.flatnonzero(sub.any(axis=1)), np.flatnonzero(sub.any(axis=0))
        if ys.size and corner.x0 + xs[-1] > page.w - 3 * ch and ys[0] < 3 * ch:
            rc = Rect(corner.x0 + int(xs[0]), int(ys[0]), corner.x0 + int(xs[-1]) + 1, int(ys[-1]) + 1)
            header = _union(header, rc) if header is not None else rc
            for f in flow:
                if f.rect.overlaps_x(rc) > 0 and f.rect.y0 < rc.y1 + 2 and f.rect.y1 > rc.y1 + 2 * ch:
                    f.rect = Rect(f.rect.x0, rc.y1 + 2, f.rect.x1, f.rect.y1)

    # 두 단에 걸친 상자는 바탕색이 없어도 도표다 → 한 단으로 줄이지 않고 아래 두 단 자리에 크게 놓는다 (gmo)
    for f in flow:
        if f.type == "block" and f.label == "box" and f.rect.w > 1.6 * col_w and len(detect_line_runs(tpage, f.rect)) >= 3:
            r = f.rect
            f.type, f.kind, f.label, f.note = "image", "graphic", "", "바탕색 없는 도표"
            f.rect = page.clip(Rect(r.x0 - 3, r.y0 - 3, r.x1 + 3, r.y1 + 3))

    grow = lambda r: page.clip(Rect(r.x0 - ch // 3, r.y0 - ch // 4, r.x1 + ch // 3, r.y1 + ch // 4)) if r else r  # noqa: E731
    _grow_tint(page, flow)
    layout = Layout(image=path, header=grow(header), footer=grow(footer), title=title, flow=flow)
    return layout, preview(page, layout)


def _split_wrap(ink: np.ndarray, b: Rect, lr, images, ch) -> list[tuple[Rect, bool]]:
    """Split a column block into runs of full-width lines and lines shortened by an image."""
    if not lr:
        return [(b, False)]
    flags = []
    for y0, y1 in lr:
        row = Rect(b.x0, y0, b.x1, y1)
        hit = any(r.overlaps_y(row) > 0 and r.overlaps_x(b) > ch for r, _ in images)
        flags.append(hit)
    # 사진 윤곽을 비켜 앞이 들어간 줄이 셋 넘게 이어지면 짧아진 줄이다 (문단 첫 줄 들여쓰기는 하나뿐이다 — seoul_rocket)
    lefts = [int(c[0]) if (c := np.flatnonzero(ink[y0:y1, b.x0 : b.x1].any(axis=0))).size else 0 for y0, y1 in lr]
    for i, j in runs(np.array([x > 1.1 * ch for x in lefts])):
        if j - i >= 3 and max(lefts[i:j]) - min(lefts[i:j]) < 0.5 * ch:
            flags[i:j] = [True] * (j - i)
    out = []
    start = 0
    for i in range(1, len(lr) + 1):
        if i == len(lr) or flags[i] != flags[start]:
            seg_rows = lr[start:i]
            ys0 = seg_rows[0][0]
            ys1 = seg_rows[-1][1]
            if flags[start]:
                sub = ink[ys0:ys1, b.x0 : b.x1]
                cols = np.flatnonzero(sub.any(axis=0))
                x0 = b.x0 + int(cols[0]) if cols.size else b.x0
                x1 = b.x0 + int(cols[-1]) + 1 if cols.size else b.x1
                seg = Rect(x0, ys0, x1, ys1)
            else:
                seg = Rect(b.x0, ys0, b.x1, ys1)
            out.append((seg, flags[start]))
            start = i
    return out


COLORS = {
    "header": (128, 0, 128),
    "footer": (128, 0, 128),
    "title": (220, 0, 0),
    "text": (0, 90, 255),
    "wrap": (255, 140, 0),
    "block": (0, 150, 150),
    "image": (0, 160, 0),
}


def preview(page: Page, layout: Layout) -> Image.Image:
    img = Image.fromarray(page.rgb).convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")

    def box(r: Rect, color, label):
        d.rectangle(r.as_list(), outline=color + (255,), width=3)
        d.rectangle([r.x0, r.y0, r.x0 + 8 * len(label) + 6, r.y0 + 14], fill=color + (210,))
        d.text((r.x0 + 3, r.y0 + 1), label, fill=(255, 255, 255, 255))

    if layout.header:
        box(layout.header, COLORS["header"], "header")
    if layout.footer:
        box(layout.footer, COLORS["footer"], "footer")
    if layout.title:
        box(layout.title, COLORS["title"], "title")
    for i, f in enumerate(layout.flow):
        if f.type == "text":
            box(f.rect, COLORS["wrap" if f.wrap else "text"], f"{i}:text{' wrap' if f.wrap else ''}")
        elif f.type == "image":
            box(f.rect, COLORS["image"], f"{i}:{f.kind}")
        else:
            box(f.rect, COLORS["block"], f"{i}:{f.label}")
    return img
