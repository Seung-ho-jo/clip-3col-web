"""글이 큰 사진 위에 얹힌 지면(로켓 — seoul_rocket): 배경을 지워 보통 지면처럼 바꾼다.

글자는 원본 화소를 배경 밝기로 나눠 흰 종이 위로 옮기고, 사진 속 물체는 글자를 지운 사진 조각으로 빈 단에 놓는다.
어두운 띠 위의 흰 글씨 사진 설명은 검은 글씨로 뒤집어 사진 폭에 맞춰 사진 아래에 다시 놓는다.
"""

from __future__ import annotations

import os

import cv2
import numpy as np
from PIL import Image

from .imageops import Rect, runs


def flatten_file(path: str, info: dict | None = None) -> str | None:
    out = flatten(Image.open(path))
    if out is None:
        return None
    new = os.path.splitext(path)[0] + "_flat.png"
    if info is not None:
        info.update(out.info)
    out.save(new)
    return new


def detect_any(path: str):
    """detect 와 같다. 본문 단을 못 찾았는데 글 뒤에 사진이 깔린 지면이면 배경을 지우고 다시 찾는다."""
    from .detect import detect
    from .layout import count_columns

    try:
        found, err = detect(path), None
        if count_columns(found[0]) >= 2:
            return found
    except Exception as e:  # noqa: BLE001 — 못 찾은 것과 같다
        found, err = None, e
    info: dict = {}
    new = flatten_file(path, info)
    if new:
        layout, prev = detect(new)
        if count_columns(layout) >= 2:
            layout.flat = True
            for f in layout.flow:
                if f.type == "image":
                    f.kind = "photo"  # 하늘처럼 평평한 배경이라 도표로 보이지만 사진이다
            if info.get("piece"):  # 다시 놓은 사진 설명은 사진과 한 덩어리다
                box = Rect(*info["piece"])
                pics = [f for f in layout.flow if f.type == "image" and f.rect.overlaps_x(box) > 0 and f.rect.overlaps_y(box) > 0]
                if pics:
                    pics[0].rect = box
                    layout.flow = [f for f in layout.flow if f is pics[0] or not (box.x0 - 3 <= (f.rect.x0 + f.rect.x1) / 2 <= box.x1 + 3 and f.rect.y0 >= box.y0 - 3)]
            return layout, prev
    if err:
        raise err
    return found


def _reflow(cap: np.ndarray, width: int, ch: int) -> np.ndarray | None:
    """흰 바탕 검은 글씨 줄들을 낱말 단위로 잘라 폭에 맞춰 다시 놓는다."""
    ink = cap < 140
    words = []
    for a, b in runs(ink.any(1), min_gap=1):
        if b - a < 0.4 * ch:
            continue
        cols = runs(ink[a:b].any(0), min_gap=max(2, int(0.24 * ch)))
        words += [(cap[max(0, a - 2) : b + 2, x0:x1], x0 - (cols[i - 1][1] if i else x0 - 2)) for i, (x0, x1) in enumerate(cols)]
    if not words or max(w.shape[1] for w, _ in words) > width:
        return None
    pitch, space = int(1.3 * max(w.shape[0] for w, _ in words)), int(0.3 * ch)
    rows, x = [[]], 0
    for w, gap in words:
        gap = min(gap, space) if rows[-1] else 0
        if x + gap + w.shape[1] > width:
            rows.append([])
            x = gap = 0
        rows[-1].append((x + gap, w))
        x += gap + w.shape[1]
    out = np.full((pitch * len(rows), width), 255, np.uint8)
    for r, row in enumerate(rows):
        for x0, w in row:
            out[r * pitch : r * pitch + w.shape[0], x0 : x0 + w.shape[1]] = w
    return out


def flatten(img: Image.Image) -> Image.Image | None:
    """배경 사진을 지운 지면. 배경이 깔린 지면이 아니면 None."""
    rgb = np.asarray(img.convert("RGB"))
    g = np.asarray(img.convert("L"))
    H, W = g.shape
    if float(((g > 40) & (g < 240)).mean()) < 0.5:
        return None
    ch = max(12, round(W / 83)) if W > 1100 else 24  # 스크랩 지면의 본문 글자 높이 어림
    k = np.ones((int(1.4 * ch) | 1,) * 2, np.uint8)
    bg = cv2.morphologyEx(rgb, cv2.MORPH_CLOSE, k)  # 어두운 글자를 지운 배경
    bgg = np.maximum(cv2.cvtColor(bg, cv2.COLOR_RGB2GRAY), 1).astype(np.float32)
    ratio = np.clip(g / bgg, 0, 1)
    flat = np.clip((ratio - 0.12) / 0.76, 0, 1)
    sky = float(np.median(bgg[bgg < 245]))

    # 어두운 띠(사진 설명)
    dark = bgg < 0.6 * sky
    band = [(a, b) for a, b in runs(((g < 0.6 * sky).mean(1) > 0.7), min_gap=ch) if b - a > 1.5 * ch]
    caption = None
    for a, b in band:
        base = float(np.median(g[a:b]))
        caption = (255 - 255 * np.clip((g[a + 2 : b - 2].astype(np.float32) - base - 25) / max(30.0, 200 - base), 0, 1)).astype(np.uint8)
        caption[:, (caption < 140).mean(0) > 0.9] = 255  # 띠 양옆의 흰 여백
        flat[a - 2 : b + 3] = 1
        dark[a - 2 : b + 3] = False

    # 사진 속 물체: 글자보다 훨씬 큰 덩어리
    obj = np.zeros((H, W), np.uint8)
    for m, lim in ((flat < 0.6, 5 * ch), (dark, 2 * ch)):
        n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
        big = [i for i in range(1, n) if max(st[i, 2], st[i, 3]) > lim and st[i, 1] > 1.5 * ch]
        obj[np.isin(lab, big)] = 1
    out = np.full((H, W, 3), 255, np.uint8)
    if obj.any():
        obj = cv2.dilate(obj, np.ones((ch | 1, 5), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(obj, np.ones((4 * ch, 3 * ch), np.uint8)), connectivity=8)
        main = 1 + int(np.argmax(st[1:, 4]))
        obj[lab != main] = 0
        for y in np.flatnonzero(obj.any(1)):
            xs = np.flatnonzero(obj[y])
            obj[y, xs[0] : xs[-1] + 1] = 1
        # 물체에 걸친 자잘한 무늬도 함께 지운다. 글자는 물체 밖에 있으므로 남는다
        flat[obj > 0] = 1
    n, lab, st, _ = cv2.connectedComponentsWithStats((flat < 0.6).astype(np.uint8), connectivity=8)
    speck = np.isin(lab, [i for i in range(1, n) if st[i, 4] < 3 or (st[i, 2] <= 4 and st[i, 3] > 1.6 * ch)])
    flat[speck] = 1
    out[:] = (255 * flat).astype(np.uint8)[..., None]
    if not obj.any():
        return Image.fromarray(out)

    # 물체가 있는 빈 단 자리에 사진 조각을 놓는다
    ys, xs = np.flatnonzero(obj.any(1)), np.flatnonzero(obj.any(0))
    y0, y1, cx = max(0, int(ys[0]) - ch), min([int(ys[-1]) + 1] + [a - 3 for a, _ in band if a > ys[0]]), int(xs[0] + xs[-1]) // 2
    text = flat < 0.6
    low = text[(y0 + y1) // 2 : y1].mean(0) > 0.04  # 물체 둘레에 남은 부스러기는 글줄이 아니다
    left, right = np.flatnonzero(low[:cx]), np.flatnonzero(low[cx:])
    x0 = int(left[-1]) + ch // 2 if left.size else max(0, int(xs[0]))
    x1 = cx + int(right[0]) - ch // 2 if right.size else min(W, int(xs[-1]))
    if x1 - x0 < 5 * ch:
        return Image.fromarray(out)
    edge = np.flatnonzero(text[:, max(0, x0 - 3) : x0 + 1].any(1) | text[:, x1 : x1 + 3].any(1))  # 사진 자리에 걸친 제목·부제
    clear = int(edge[-1]) + ch // 2 if edge.size else y0
    text[clear:, x0:x1] = False  # 물체 둘레에 남은 무늬
    out[clear:, x0:x1] = 255
    letters = cv2.dilate((text & (obj == 0)).astype(np.uint8), np.ones((9, 9), np.uint8))
    photo = cv2.inpaint(rgb[y0:y1, x0:x1].copy(), letters[y0:y1, x0:x1], 5, cv2.INPAINT_TELEA)
    piece = [photo]
    cap = _reflow(caption, x1 - x0, ch) if caption is not None else None
    if cap is not None:
        piece += [np.full((ch // 3, x1 - x0, 3), 255, np.uint8), np.repeat(cap[..., None], 3, 2)]
    piece = np.vstack(piece)
    above = np.flatnonzero(text[:, x0:x1].any(1))
    at = int(above[-1]) + ch if above.size else y0
    need = at + piece.shape[0] + 2
    if need > H:
        out = np.vstack([out, np.full((need - H, W, 3), 255, np.uint8)])
    out[at : at + piece.shape[0], x0:x1] = piece
    done = Image.fromarray(out)
    done.info["piece"] = (x0, at, x1, at + piece.shape[0])  # 사진 + 설명 자리
    return done
