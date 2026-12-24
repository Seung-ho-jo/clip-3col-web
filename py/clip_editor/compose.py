"""Assemble the 3-column clip and verify that no glyph was lost or duplicated."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw

from .detect import MID_SUMMARY
from .imageops import Page, Rect, portrait_mask, resize, strip_rules, to_ink, tone_mask
from .layout import Layout
from .textflow import (
    Metrics,
    Paragraph,
    assign_bands,
    build_regions,
    estimate_metrics,
    mark_wrap,
    paragraphs,
    render_line,
    render_packed,
    repack,
    segment_atoms,
)
from .title import TitleResult, build_title


@dataclass
class Options:
    columns: int = 3
    title_area_ratio: float = 7.0  # 제목 글자 면적 / 본문 글자 면적
    max_height_ratio: float = 1.6  # 편집본 세로/가로가 이 값(A4 한 장 정도 — 사용자 편집본 1.43·1.58)을 넘으면 사진을 큰 것부터 뺀다
    max_graphic_ratio: float = 3.0  # 도표를 넣어도 이 값을 넘으면 가장 큰 도표부터 뺀다
    gutter: float = 1.5  # 단 사이 간격 (본문 글자 높이 배수)
    margin: float = 2.0
    keep_size_label: bool = False  # 하단 크기 표기 '(5.08×30.18)cm' — 필요 없는 정보라 넣지 않음 (kimchi 피드백)
    rule: bool = False  # 머리 줄 아래 구분선 (사용자 피드백으로 긋지 않음 — samyang2)
    wide_ratio: float = 2.0  # 원래 폭이 단 폭의 이 배수 이상인 그림은 3단 아래 전체 폭으로
    join_default: str = "punct"  # 다시 짠 문단의 줄 이음: punct(문장부호 뒤만 띄움) | space | none


@dataclass(eq=False)
class Item:
    kind: str  # line | packed | block | image
    img: np.ndarray
    ids: list[str]  # source unit ids carried by this item (line ids or atom ids)
    label: str = ""
    para: int | None = None
    pad: int = 0  # paper rows above/below inside img
    textmask: np.ndarray | None = None  # slice: which pixels are body-text ink (for verification)
    align: str = "center"  # 3단 아래 그림의 가로 자리 (줄인 사진은 왼쪽 — jelly)

    @property
    def h(self) -> int:
        return self.img.shape[0]


@dataclass
class Placement:
    item: Item
    x: int
    y: int
    column: int


@dataclass
class Result:
    image: Image.Image
    annotated: Image.Image
    report: dict = field(default_factory=dict)
    joins: Image.Image | None = None
    page: Page | None = None  # text page (images painted out) the glyphs were cut from
    paras: list | None = None


def _pad_block(page: Page, img: np.ndarray, width: int, pad: int, align: str = "left") -> np.ndarray:
    out = np.empty((img.shape[0] + 2 * pad, max(width, img.shape[1]), 3), dtype=np.uint8)
    out[:] = page.paper_rgb
    x = (out.shape[1] - img.shape[1]) // 2 if align == "center" else (out.shape[1] - img.shape[1] if align == "right" else 0)
    out[pad : pad + img.shape[0], x : x + img.shape[1]] = img
    return out


def regroup_wide(img: np.ndarray, page: Page, width: int, ch: int) -> np.ndarray:
    """A header wider than the edit (매체명 ... 날짜·면) is re-spaced, not shrunk:
    groups separated by wide blanks keep their size; the first goes left, the last right."""
    from .imageops import runs as _runs

    ink = to_ink(img, page.threshold)
    if img.shape[1] < 0.7 * width:
        # 좁은 지면(1단 기사)의 머리: 매체명 줄은 왼쪽, 오른쪽에 붙어 있던 날짜·면 줄은 편집본 오른쪽 끝으로 (kimchi)
        bands = _runs(ink.any(axis=1), min_gap=max(2, ch // 4))
        if len(bands) >= 2:
            # 왼쪽 줄(매체명)과 오른쪽 줄(날짜·면)을 각각 맨 위에서부터 쌓아, 둘의 윗선을 맞춘다 (kimchi 피드백)
            left, right = [], []
            for a, b in bands:
                xs = np.flatnonzero(ink[a:b].any(axis=0))
                piece = img[a:b, xs[0] : xs[-1] + 1]
                (right if xs[0] > 0.25 * img.shape[1] else left).append(piece)
            gap = max(2, ch // 4)
            h = max(sum(p_.shape[0] for p_ in col) + gap * max(0, len(col) - 1) for col in (left, right))
            out = np.empty((h, width, 3), dtype=np.uint8)
            out[:] = page.paper_rgb
            for col, side in ((left, "l"), (right, "r")):
                y = 0
                for p_ in col:
                    x = 0 if side == "l" else width - p_.shape[1]
                    out[y : y + p_.shape[0], x : x + p_.shape[1]] = p_
                    y += p_.shape[0] + gap
            return out
    if img.shape[1] <= width:
        # 편집본보다 좁은 두 단짜리 지면: 매체명은 왼쪽 끝, 날짜·면은 오른쪽 끝 (maeil_nb)
        parts = _runs(ink.any(axis=0), min_gap=3 * ch)
        if len(parts) == 2 and parts[1][1] - parts[1][0] < 0.4 * width:
            out = np.empty((img.shape[0], width, 3), dtype=np.uint8)
            out[:] = page.paper_rgb
            (a, b), (c, d) = parts
            out[:, : b - a] = img[:, a:b]
            out[:, width - (d - c) :] = img[:, c:d]
            return out
        return img
    groups = _runs(ink.any(axis=0), min_gap=3 * ch)
    if len(groups) < 2:
        return img
    total = sum(b - a for a, b in groups)
    if total + (len(groups) - 1) * 2 * ch > width:
        return img
    out = np.empty((img.shape[0], width, 3), dtype=np.uint8)
    out[:] = page.paper_rgb
    pad = 2
    first, last = groups[0], groups[-1]

    def top_aligned(x0_, x1_):
        # 각 무리를 맨 위로 올려 매체명과 날짜·면의 윗선을 맞춘다 (kimchi 피드백, captain)
        piece = img[:, x0_:x1_]
        ys = np.flatnonzero(ink[:, x0_:x1_].any(axis=1))
        if not ys.size:
            return piece
        moved = np.empty_like(piece)
        moved[:] = page.paper_rgb
        moved[: piece.shape[0] - ys[0]] = piece[ys[0] :]
        return moved

    top0 = int(np.flatnonzero(ink.any(axis=1))[0]) if ink.any() else 0
    # 그림 가장자리에 닿은 글자도 안전하게 (lowsugar 처럼 x=0 에서 시작하는 매체명 — jelly)
    a = top_aligned(max(0, first[0] - pad), min(img.shape[1], first[1] + pad))
    out[top0:, : a.shape[1]] = a[: img.shape[0] - top0]
    b = top_aligned(max(0, last[0] - pad), min(img.shape[1], last[1] + pad))
    out[top0:, width - b.shape[1] :] = b[: img.shape[0] - top0]
    mids = groups[1:-1]
    if mids:
        mw = mids[-1][1] - mids[0][0]
        x = (width - mw) // 2
        out[:, x : x + mw] = img[:, mids[0][0] : mids[-1][1]]
    return out


def _fit_width(img: np.ndarray, width: int) -> tuple[np.ndarray, bool]:
    if img.shape[1] <= width:
        return img, False
    s = width / img.shape[1]
    return resize(img, width, int(round(img.shape[0] * s))), True


def float_to_boundaries(items: list[Item]) -> list[Item]:
    """Blocks and images that sit inside a paragraph (사이드바·도표 등) move to the end of that paragraph,
    so that no sentence is interrupted by them."""
    texty = lambda it: it.kind in ("line", "packed", "slice")  # noqa: E731
    out = list(items)
    k = 0
    while k < len(out):
        it = out[k]
        if not texty(it) and it.label != "midsub":  # 중간 요약글은 원래 읽는 자리를 그대로 기억 (단 끝에 놓임)
            prev = next((out[j] for j in range(k - 1, -1, -1) if texty(out[j])), None)
            nxt_i = next((j for j in range(k + 1, len(out)) if texty(out[j])), None)
            if prev is not None and nxt_i is not None and out[nxt_i].para == prev.para:
                end = nxt_i
                while end + 1 < len(out) and (not texty(out[end + 1]) or out[end + 1].para == prev.para):
                    if not texty(out[end + 1]):
                        break
                    end += 1
                out.insert(end + 1, out.pop(k))
                continue
        k += 1
    return out


def pack_columns(items: list[Item], n: int, reserve: list[int] | None = None) -> list[list[Item]]:
    """reserve[k]: 그 단 아래에 비워 둘 높이 (단 2개 폭 도표 자리)."""
    if not items:
        return [[] for _ in range(n)]
    reserve = list(reserve or [0] * n)
    mids = [it for it in items if it.label == "midsub"]
    if mids and n >= 2:
        # 본문 중간 요약글은 빼고 흘린 뒤, 원래 읽는 자리와 가장 가까운 단 끝에 붙이고 그만큼 그 단을 비워 다시 흘린다
        rest = [it for it in items if it.label != "midsub"]
        pos = {id(m_): sum(1 for x in items[: items.index(m_)] if x.label != "midsub") for m_ in mids}
        where: dict = {}
        for m_ in mids:
            # 단마다 그 단 끝에 둔다고 보고 흘려 본 뒤, 단 끝이 원래 읽는 자리와 가장 가까운 단을 고른다
            def miss(k):
                w = {**where, id(m_): k}
                c = pack_columns(rest, n, [r + sum(x.h for x in mids if w.get(id(x)) == j) for j, r in enumerate(reserve)])
                return abs(sum(len(cc) for cc in c[: k + 1]) - pos[id(m_)])
            where[id(m_)] = min(range(n - 1), key=miss)
        cols = pack_columns(rest, n, [r + sum(m_.h for m_ in mids if where.get(id(m_)) == k) for k, r in enumerate(reserve)])
        for m_ in mids:
            cols[where[id(m_)]].append(m_)
        return cols

    def fill(limit: int) -> list[list[Item]] | None:
        cols: list[list[Item]] = [[]]
        h = 0
        for it in items:
            cap = limit - reserve[min(len(cols) - 1, n - 1)]
            if cols[-1] and h + it.h > cap:
                cols.append([])
                h = 0
            cols[-1].append(it)
            h += it.h
        return cols if len(cols) <= n else None

    def lowest() -> int:
        lo, hi = max(it.h for it in items), sum(it.h for it in items) + max(reserve)
        while lo < hi:
            mid = (lo + hi) // 2
            if fill(mid):
                hi = mid
            else:
                lo = mid + 1
        return lo

    lo = lowest()
    # 세로로 긴 사진 하나 때문에 단 끝이 크게 비면, 단 길이가 고르게 되는 가장 가까운 문단 경계로 사진을 옮긴다 (seoul_rocket)
    ideal = (sum(it.h for it in items) + sum(reserve)) / n
    big = [it for it in items if it.kind == "image" and it.h > 0.4 * lo]
    if n >= 3 and len(big) == 1 and lo > 1.12 * ideal:
        k0, best = items.index(big[0]), (lo, 0, items)
        rest = [it for it in items if it is not big[0]]
        for j in range(1, len(rest) + 1):
            if j < len(rest) and not (rest[j - 1].kind in ("line", "packed", "slice") and rest[j - 1].para != rest[j].para):
                continue
            items = rest[:j] + big + rest[j:]
            best = min(best, (lowest(), abs(j - k0), items), key=lambda t: (round(t[0] / (0.03 * ideal)), t[1]))
        lo, items = best[0], best[2]
    cols = fill(lo)
    cols += [[] for _ in range(n - len(cols))]
    # 단 끝 문장이 다음 단 첫 줄로 곧바로 이어지고 문장 중간이 끊기지 않도록, 그림·블록을
    # 같은 단 안의 가장 가까운 문단 경계로 옮긴다 (단 맨 위·맨 아래는 문장이 이어지는 자리라 피함).
    texty = lambda it: it.kind in ("line", "packed", "slice")  # noqa: E731
    for ci, col in enumerate(cols):
        later = any(cols[k] for k in range(ci + 1, n))
        for it in [x for x in col if not texty(x) and x.label != "midsub"]:
            k = col.index(it)
            rest = col[:k] + col[k + 1 :]

            def para_before(j):
                return next((rest[t].para for t in range(j - 1, -1, -1) if texty(rest[t])), None)

            def para_after(j):
                return next((rest[t].para for t in range(j, len(rest)) if texty(rest[t])), None)

            def ok(j):
                if j == 0:
                    return ci == 0 or not any(texty(x) for x in rest)
                if j == len(rest):
                    if not later:
                        return True
                    # 다음 단이 새 문단으로 시작하면 단 맨 아래도 문단 경계다 (donga_kfood: 사진 아래 한 줄만 떨어져 있었다)
                    nx = next((x.para for c_ in cols[ci + 1 :] for x in c_ if texty(x)), None)
                    return it.kind == "image" and nx is not None and nx != para_before(j)
                pb, pa = para_before(j), para_after(j)
                return pb is None or pa is None or pb != pa

            def nice(j):  # 한 줄짜리 문단(◇ 중간제목 등) 바로 뒤는 피한다
                pb = para_before(j)
                return pb is None or sum(1 for x in rest if texty(x) and x.para == pb) > 1

            if ok(k) and nice(k):
                continue
            cands = [j for j in range(len(rest) + 1) if ok(j) and nice(j)] or [
                j for j in range(len(rest) + 1) if ok(j)
            ]
            if cands:
                j = min(cands, key=lambda c: abs(c - k))
            elif k == 0:
                j = 1  # 경계가 없으면 한 줄만이라도 앞으로 (단 첫 줄이 앞 단에서 이어지게)
            elif k == len(col) - 1:
                j = len(rest) - 1
            else:
                continue
            col[:] = rest[:j] + [it] + rest[j:]
    # 단 맨 끝에 한 줄짜리 문단(◇ 중간제목)만 남으면 다음 단 맨 위로 넘겨 본문과 붙인다 (samyang2)
    counts: dict = {}
    for it in items:
        if texty(it):
            counts[it.para] = counts.get(it.para, 0) + 1
    for ci in range(n - 1):
        col, nxt = cols[ci], cols[ci + 1]
        if len(col) > 1 and nxt and texty(col[-1]) and counts.get(col[-1].para) == 1 and texty(nxt[0]):
            nxt.insert(0, col.pop())
    return cols


@dataclass
class Analysis:
    src: Page  # original page (images are cut from here)
    page: Page  # page with images painted out (text is cut from here)
    regions: list
    metrics: Metrics
    paragraphs: list[Paragraph]
    cut_glyph_px: int
    covered_glyph_px: int = 0


def analyze(layout: Layout) -> Analysis:
    src = Page(layout.image)
    flow = layout.flow
    # 본문 글줄은 그림을 지운 페이지에서 찾는다 (사진 조각이 글줄로 섞이지 않게).
    from .detect import estimate_char_h

    img_mask = np.zeros((src.h, src.w), dtype=bool)
    tone = None
    ch0 = 0
    suspicious = 0
    silhouettes: dict = {}
    for f in flow:
        if f.type != "image":
            continue
        r = src.clip(f.rect)
        if f.kind == "portrait" or f.mask == "silhouette":
            if tone is None:
                ch0 = estimate_char_h(src)
                tone = tone_mask(src.gray, ch0)
            t_ = tone
            if f.mask == "silhouette":
                # 색이 진한 그림(음식·제품 사진 등)은 채도로도 윤곽을 잡는다
                rgb = src.rgb.astype(np.int16)
                sat = (rgb.max(axis=2) - rgb.min(axis=2)) > 60
                t_ = tone | sat
                # 거의 흰 그림(흰 캐릭터 팝콘통 등)은 연한 면으로 윤곽을 잡는다 — 글자 번짐은 열림 연산으로 버림 (chiikawa)
                import cv2 as _cv2

                light = ((src.gray > 120) & (src.gray < 253)).astype(np.uint8)
                t_ = t_ | _cv2.morphologyEx(light, _cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)).astype(bool)
            pm = portrait_mask(src.ink, t_, r, ch0)
            img_mask[r.y0 : r.y1, r.x0 : r.x1] |= pm
            silhouettes[id(f)] = (r, pm)
            suspicious += covered_glyph_ink(src.ink, t_, r, pm, ch0)  # 윤곽을 잡은 그 면 기준 (chiikawa)
        else:
            img_mask[r.y0 : r.y1, r.x0 : r.x1] = True
    text_mask = np.zeros_like(img_mask)
    for f in flow:
        if f.type == "text":
            r = src.clip(f.rect)
            text_mask[r.y0 : r.y1, r.x0 : r.x1] = True
    img_mask = absorb_image_ink(src.ink, img_mask, text_mask)
    from .imageops import rule_mask

    img_mask |= rule_mask(src.ink, estimate_char_h(src)) & text_mask  # 본문 영역에 걸친 괘선·테두리
    cut = cut_glyph_ink(src.ink, img_mask, text_mask)
    page = src.masked_copy(img_mask)

    regions = build_regions(page, flow)
    m = estimate_metrics(regions, layout.column_width)
    mark_wrap(regions, m, flow)
    # 사진 때문에 짧아진 줄 옆에 넣을 그림(인물 윤곽 사진이 아닌 것)이 있으면, 그 단을 그림 조각째 오린다.
    kept = [page.clip(f.rect) for f in flow if f.type == "image" and f.kind != "portrait"]
    for r in regions:
        if not r.wrap or not r.lines:
            continue
        colr = Rect(r.text_left, r.lines[0].ink.y0, r.text_left + m.column_width, r.lines[-1].ink.y1)
        if any(k.overlaps_x(colr) > m.char_h and k.overlaps_y(colr) > m.char_h for k in kept):
            r.slice, r.wrap = True, False
            for l in r.lines:
                l.wrap = False
    assign_bands(regions, m)
    segment_atoms(page, regions, m)
    fix_indent_beside_images(regions, img_mask, m)
    paras = paragraphs(flow, regions)
    an = Analysis(src, page, regions, m, paras, cut, suspicious)
    an.silhouettes = silhouettes
    return an


def covered_glyph_ink(ink: np.ndarray, tone: np.ndarray, r: Rect, pm: np.ndarray, ch: int) -> int:
    """Glyph-sized ink blobs that the portrait mask covers but that are nowhere near its tone area
    (= probably body text swallowed by the mask)."""
    import cv2

    from .imageops import silhouette

    core = silhouette(tone[r.y0 : r.y1, r.x0 : r.x1], 1)  # hole-filled, (almost) not grown
    sub = ink[r.y0 : r.y1, r.x0 : r.x1] & pm
    n, lab, st, _ = cv2.connectedComponentsWithStats(sub.astype(np.uint8), connectivity=8)
    px = 0
    for k in range(1, n):
        x, y, w, h, area = st[k]
        if 0.4 * ch <= h <= 1.3 * ch and w <= 3 * ch and not core[lab == k].any():
            px += int(area)
    return px


def fix_indent_beside_images(regions, img_mask: np.ndarray, m: Metrics) -> None:
    """Lines starting right of a (cut-out) photo follow its contour: measure indent from the photo edge."""
    for r in regions:
        offs = {}
        for l in r.lines:
            x_lo = max(0, r.rect.x0 - 3 * m.char_h)
            rows = img_mask[l.ink.y0 : l.ink.y1, x_lo : l.ink.x0]
            cols = np.flatnonzero(rows.any(axis=0)) if rows.size else np.array([])
            if cols.size:
                offs[l.id] = l.ink.x0 - (x_lo + int(cols[-1]) + 1)
        if not offs:
            continue
        base = sorted(offs.values())[len(offs) // 4]
        prev = None
        for l in r.lines:
            if l.id in offs:
                # 윤곽선 간격은 들쭉날쭉하므로, 앞줄이 문장부호(. " 등)로 끝날 때만 문단 시작으로 본다.
                ended = bool(prev and prev.atoms and (prev.atoms[-1].low or prev.atoms[-1].w < 0.5 * m.char_h))
                l.indent = offs[l.id] - base > 0.5 * m.char_h and (prev is None or ended)
            prev = l


def build(layout: Layout, opt: Options | None = None) -> Result:
    opt = opt or Options()
    flow = layout.flow
    an = analyze(layout)
    src, page, regions, m, paras = an.src, an.page, an.regions, an.metrics, an.paragraphs
    masked_text_ink = an.cut_glyph_px
    covered_px = an.covered_glyph_px
    cw = m.column_width
    para_of = {l.id: p for p in paras for l in p.lines}
    by_index = {r.index: r for r in regions}
    report: dict = {
        "metrics": m.__dict__,
        "removed": [],
        "repacked": [],
        "notes": [],
    }

    bottom: list[Item] = []
    removed_now: list = []
    dropped: set[int] = set()  # 너무 커서 뺀 도표 (flow index)
    shrink: dict[int, float] = {}  # 길어서 줄인 사진 (flow index → 배율). 설명 글은 원래 크기 그대로

    def shrink_photo(img: np.ndarray, s_: float) -> np.ndarray:
        """사진 부분만 s_ 배로 줄이고 아래 사진 설명은 원래 글자 크기로 붙인다 (jelly — 사용자 편집본)."""
        g = np.asarray(Image.fromarray(img).convert("L"))
        tone_rows = ((g > 50) & (g < 200)).mean(axis=1)
        cut = len(tone_rows)
        for y_ in range(len(tone_rows) - 1, -1, -1):  # 아래에서부터: 연속 계조가 시작되는 줄 = 사진의 끝
            if tone_rows[max(0, y_ - 4) : y_ + 1].min() > 0.2:
                cut = y_ + 1
                break
        pic, cap = img[:cut], img[cut:]
        pic = resize(pic, max(1, int(round(pic.shape[1] * s_))), max(1, int(round(pic.shape[0] * s_))))
        if not cap.size:
            return pic
        out = np.empty((pic.shape[0] + cap.shape[0], max(pic.shape[1], cap.shape[1]), 3), dtype=np.uint8)
        out[:] = page.paper_rgb
        out[: pic.shape[0], : pic.shape[1]] = pic
        out[pic.shape[0] :, : cap.shape[1]] = cap
        return out

    def attached_to_graphic(r: Rect) -> bool:
        d = max(3, m.char_h // 2)
        for g in flow:
            if g.type != "image" or g.kind != "graphic":
                continue
            q = page.clip(g.rect)
            near_x = q.x0 - d <= r.x1 and r.x0 <= q.x1 + d
            near_y = q.y0 - d <= r.y1 and r.y0 <= q.y1 + d
            if near_x and near_y and (q.overlaps_x(r) > m.char_h or q.overlaps_y(r) > m.char_h):
                return True
        return False

    def trim_photo_edge(img: np.ndarray, avail: int):
        """Cut a photo off the left/right edge of a graphic box so the rest fits `avail` px.

        사진 부분은 열마다 결(texture)이 촘촘하고, 도표·표 부분은 글자·선 사이로 평평한 바탕이 많다.
        """
        import cv2

        g = np.asarray(Image.fromarray(img).convert("L")).astype(np.float32)
        h, w = g.shape
        if w <= avail:
            return img
        sd = np.sqrt(np.maximum(cv2.blur(g * g, (7, 7)) - cv2.blur(g, (7, 7)) ** 2, 0))
        tex = ((sd > 4) & (sd < 40)).mean(axis=0)
        tex = np.convolve(tex, np.ones(15) / 15, mode="same")
        tone = ((g > 50) & (g < 200)).mean(axis=0)  # 사진은 중간 톤이 넓게 깔린다 (표·글자는 아님)
        # 오른쪽 가장자리가 사진인 경우
        for xr in range(w // 2, int(0.85 * w)):
            if (np.percentile(tex[xr : w - 8], 10) > 0.45 and tex[xr:].mean() > 0.6 and tex[:xr].mean() < 0.45
                    and tone[xr:].mean() > 0.4):
                return img[:, : min(avail, w)] if xr <= avail else None
        for xl in range(w // 2, int(0.15 * w), -1):
            if (np.percentile(tex[8:xl], 10) > 0.45 and tex[:xl].mean() > 0.6 and tex[xl:].mean() < 0.45
                    and tone[:xl].mean() > 0.4):
                return img[:, max(0, w - avail) :] if w - xl <= avail else None
        return None

    text_rects = [page.clip(f.rect) for f in flow if f.type == "text"]

    def _right_aligned(r: Rect) -> bool:
        """원본에서 단 오른쪽 끝에 붙어 있던 기자명은 편집본에서도 오른쪽에 (chiikawa)."""
        col = [t for t in text_rects if t.x0 - m.char_h <= r.x0 and r.x1 <= t.x1 + m.char_h]
        return bool(col) and r.x0 - min(t.x0 for t in col) > 2 * m.char_h

    def slice_rect(reg) -> Rect:
        return Rect(reg.text_left, reg.lines[0].band.y0, reg.text_left + cw, reg.lines[-1].band.y1)

    slice_rects = [slice_rect(r) for r in regions if r.slice]
    silh = getattr(an, "silhouettes", {})
    image_items = [f for f in flow if f.type == "image" and f.kind != "portrait"]

    def image_crop(r: Rect, item=None) -> np.ndarray:
        """Crop an image from the original, erasing body-text ink that falls inside it
        (그림 상자에 걸친 본문 글자는 본문 쪽에 이미 들어가므로 그림에서 지운다)."""
        import cv2

        crop = src.crop_rgb(r).copy()
        erase = np.zeros(crop.shape[:2], dtype=bool)
        for t in text_rects:
            x0, y0, x1, y1 = max(r.x0, t.x0), max(r.y0, t.y0), min(r.x1, t.x1), min(r.y1, t.y1)
            if x1 > x0 and y1 > y0:
                erase[y0 - r.y0 : y1 - r.y0, x0 - r.x0 : x1 - r.x0] |= page.ink[y0:y1, x0:x1]
        for t in slice_rects:  # 단째 오려 붙인 부분은 그림에서 뺀다
            x0, y0, x1, y1 = max(r.x0, t.x0), max(r.y0, t.y0), min(r.x1, t.x1), min(r.y1, t.y1)
            if x1 > x0 and y1 > y0:
                erase[y0 - r.y0 : y1 - r.y0, x0 - r.x0 : x1 - r.x0] = True
        # 원본에서 겹쳐 있던 다른 그림의 조각은 지운다 (윤곽 그림은 그 윤곽만, 나머지는 상자째)
        mine = silh.get(id(item)) if item is not None else None
        for o in image_items:
            if o is item:
                continue
            orr = page.clip(o.rect)
            x0, y0, x1, y1 = max(r.x0, orr.x0), max(r.y0, orr.y0), min(r.x1, orr.x1), min(r.y1, orr.y1)
            if x1 <= x0 or y1 <= y0:
                continue
            if orr.x0 <= r.x0 and orr.y0 <= r.y0 and orr.x1 >= r.x1 and orr.y1 >= r.y1 and id(o) not in silh:
                continue  # 나를 통째로 품은 바탕 그림(트럭 그림 위의 표 등)은 지우지 않는다
            if id(o) in silh:
                _, om = silh[id(o)]
                erase[y0 - r.y0 : y1 - r.y0, x0 - r.x0 : x1 - r.x0] |= om[y0 - orr.y0 : y1 - orr.y0, x0 - orr.x0 : x1 - orr.x0]
            else:
                keep = np.zeros((y1 - y0, x1 - x0), dtype=bool)
                if mine is not None:
                    keep = mine[1][y0 - r.y0 : y1 - r.y0, x0 - r.x0 : x1 - r.x0]
                erase[y0 - r.y0 : y1 - r.y0, x0 - r.x0 : x1 - r.x0] |= ~keep
        if erase.any():
            erase = cv2.dilate(erase.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
            crop[erase] = page.paper_rgb
        return crop

    def n_lines(img: np.ndarray) -> int:
        from .imageops import runs as _runs

        # 얇은 괘선(회색 띠 등)은 글줄로 세지 않는다 (samyang2)
        return sum(1 for a, b in _runs(to_ink(img, page.threshold).any(axis=1), min_gap=2) if b - a >= m.char_h // 3)

    def center_lines(img: np.ndarray, width: int) -> np.ndarray:
        """Move each text line of a block to the horizontal centre of `width` (lines stay whole)."""
        from .imageops import runs as _runs

        ink = to_ink(img, page.threshold)
        out = np.empty((img.shape[0], max(width, img.shape[1]), 3), dtype=np.uint8)
        out[:] = page.paper_rgb
        tint = int(np.min(page.paper_rgb)) - img.min(axis=2).astype(int) > 8  # 옅은 바탕 띠 (hankyung_cake)
        rows = _runs(ink.any(axis=1), min_gap=2)
        color = (img.max(axis=2).astype(int) - img.min(axis=2)) > 30
        if len(rows) >= 4 and color.mean() > 0.05:  # 색 막대가 있는 도표: 줄마다 옮기면 깨진다 → 통째로 가운데 (chosun_samsung)
            nx = (out.shape[1] - img.shape[1]) // 2
            out[:, nx : nx + img.shape[1]] = img
            return out
        # 줄 사이 빈 행은 위아래 줄에 나눠 붙인다
        bounds = [0] + [(rows[k][1] + rows[k + 1][0]) // 2 for k in range(len(rows) - 1)] + [img.shape[0]]
        for k in range(len(rows)):
            y0, y1 = bounds[k], bounds[k + 1]
            cols = np.flatnonzero(ink[y0:y1].any(axis=0))
            if cols.size == 0:
                continue
            band = np.flatnonzero(tint[y0:y1].sum(axis=0) >= max(10, 0.3 * (y1 - y0)))
            if band.size > 1.3 * cols.size:
                cols = np.union1d(cols, band)
            x0, x1 = int(cols[0]), int(cols[-1]) + 1
            nx = (out.shape[1] - (x1 - x0)) // 2
            out[y0:y1, nx : nx + x1 - x0] = img[y0:y1, x0:x1]
        return out

    def make_items(include_photos: bool) -> tuple[list[Item], list[Item], list[Item]]:
        items: list[Item] = []
        top_blocks: list[Item] = []
        pre_title: list[Item] = []
        bottom.clear()
        removed_now.clear()
        emitted: set[int] = set()
        seen_text = False
        for i, f in enumerate(flow):
            if f.type in ("block", "image") and f.kind != "portrait" and layout.title and f.rect.y1 <= layout.title.y0:
                # 제목 위에 있던 요소(그래픽 띠 등)는 제목 위에 그대로 둔다
                pre_title.append(Item(f.type, src.crop_rgb(page.clip(f.rect)), [f"{'B' if f.type == 'block' else 'I'}{i}"], label=f.label or f.kind))
                continue
            if f.type == "text" and i in by_index and by_index[i].slice:
                reg = by_index[i]
                sr = slice_rect(reg)
                textmask = page.ink[sr.y0 : sr.y1, sr.x0 : sr.x1].copy()
                items.append(
                    Item("slice", src.crop_rgb(sr), [l.id for l in reg.lines],
                         para=para_of[reg.lines[-1].id].index, textmask=textmask)
                )
                seen_text = True
                continue
            if f.type == "text" and i in by_index:
                for l in by_index[i].lines:
                    p = para_of[l.id]
                    if p.repack:
                        if p.index in emitted:
                            continue
                        emitted.add(p.index)
                        for pl in repack(p, m, layout.joins, opt.join_default):
                            items.append(
                                Item("packed", render_packed(page, pl, cw), [a.id for a, _ in pl.atoms], para=p.index)
                            )
                    else:
                        items.append(Item("line", render_line(page, l, cw), [l.id], para=p.index))
                    seen_text = True
            elif f.type == "block":
                img = src.crop_rgb(page.clip(f.rect))
                label = f.label or "block"
                if img.shape[1] > cw:
                    # 상자가 글자보다 조금 넓게 잡혀 단 폭을 넘는 경우는 글자 폭으로 줄여 본다 (outdoor)
                    xs = np.flatnonzero(page.ink[page.clip(f.rect).y0 : page.clip(f.rect).y1, page.clip(f.rect).x0 : page.clip(f.rect).x1].any(axis=0))
                    if xs.size and xs[-1] + 1 - xs[0] <= 1.05 * cw:
                        img = img[:, xs[0] : xs[-1] + 1]
                        if img.shape[1] > cw:  # 5% 이내 넘침은 살짝 줄여 단 안에 (chiikawa)
                            img, _ = _fit_width(img, cw)
                if img.shape[1] > cw and not seen_text:
                    top_blocks.append(Item("block", img, [f"B{i}"], label=label))
                    continue
                img, scaled = _fit_width(img, cw)
                if scaled:
                    report["notes"].append(f"{label}(flow[{i}])이 단 폭보다 넓어 단 폭에 맞춰 축소했습니다.")
                pad = m.pitch // 2
                if label in ("subtitle", "kicker"):
                    if n_lines(img) >= 2:  # 여러 줄 요약글은 줄마다 단 가운데 (cancer), 한 줄 소제목은 왼쪽 (dept)
                        img = center_lines(img, cw)
                if f.note == MID_SUMMARY:
                    label = "midsub"  # 본문 중간 요약글: 단 끝에 붙는다
                items.append(Item("block", _pad_block(page, img, cw, pad, align="right" if label == "byline" and _right_aligned(page.clip(f.rect)) else "left"),
                                  [f"B{i}"], label=label, pad=pad))
            elif f.type == "image":
                r = page.clip(f.rect)
                if f.kind == "portrait":
                    continue
                if f.kind == "photo" and not include_photos:
                    continue
                if f.kind == "photo" and attached_to_graphic(r):
                    removed_now.append((i, f, "도표·그래픽에 붙어 있는 사진 (도표만 살림)"))
                    continue
                if i in dropped:
                    continue
                crop = image_crop(r, f)
                if f.kind == "graphic" and crop.shape[1] > 1.3 * cw:
                    from .chartclean import strip_edge_photo

                    cleaned = strip_edge_photo(crop, m.char_h)
                    if cleaned is not None and cleaned.shape[1] < 0.95 * crop.shape[1]:
                        report["notes"].append(f"graphic(flow[{i}]) 뒤에 깔린 사진을 지우고 도표만 남김")
                        crop = cleaned
                if crop.shape[1] > W - 2 * margin and f.kind == "graphic":
                    trimmed = trim_photo_edge(crop, W - 2 * margin)
                    if trimmed is not None:
                        report["notes"].append(f"graphic(flow[{i}]) 가장자리의 사진 부분을 잘라 3단 폭에 맞춤")
                        crop = trimmed
                # 단 안에 넣으려면 70% 아래로 줄여야 하는 넓은 사진도 3단 아래로 (xmas — 나란히 놓인 사진 2장)
                wide_photo = f.kind == "photo" and crop.shape[1] > cw / 0.7 and any(
                    o is not f and o.type == "image" and o.kind == "photo" and abs(o.rect.y0 - f.rect.y0) < m.char_h
                    and abs(o.rect.y1 - f.rect.y1) < 2 * m.char_h for o in flow)
                if crop.shape[1] >= opt.wide_ratio * cw or (f.kind == "graphic" and crop.shape[1] > 1.3 * cw) or wide_photo:
                    # 단 1개에 넣으려면 많이 줄여야 하는 도표도 2단 빈자리로 (outdoor)
                    # 여러 단에 걸친 넓은 그림은 단 안에 줄여 넣지 않고 3단 아래에 전체 폭으로 둔다
                    if i in shrink:
                        bottom.append(Item("image", shrink_photo(crop, shrink[i]), [f"I{i}"], label=f.kind, align="left"))
                        continue
                    bottom.append(Item("image", crop, [f"I{i}"], label=f.kind))
                    continue
                img, scaled = _fit_width(crop, cw)
                if scaled and include_photos and r.w > 1.6 * cw:
                    report["notes"].append(
                        f"{f.kind}(flow[{i}])을 단 폭에 맞춰 {cw / r.w:.0%}로 축소 — 사진 설명 글자도 함께 작아짐"
                    )
                pad = m.pitch // 2
                items.append(
                    Item("image", _pad_block(page, img, cw, pad, align="center"), [f"I{i}"], label=f.kind, pad=pad)
                )
        return float_to_boundaries(items), top_blocks, pre_title

    # Title
    char_h = m.char_h
    report["char_h"] = int(char_h)  # 본문 글자 높이(px) — 워드로 모을 때 기사끼리 글자 크기를 맞추는 기준
    margin = int(opt.margin * char_h)
    gutter = int(opt.gutter * char_h)
    W = 2 * margin + opt.columns * cw + (opt.columns - 1) * gutter
    title: TitleResult | None = None
    if layout.title:
        title = build_title(page, layout.title, char_h, W - 2 * margin, opt.title_area_ratio, layout.title_break)
        report["notes"].extend(title.notes)

    header = strip_rules(src.crop_rgb(page.clip(layout.header)), page.threshold) if layout.header else None
    if header is not None:
        if min(page.paper_rgb) < 235:
            # 지면 바탕이 색 상자(연살구 등)이고 머리 줄은 흰 바탕일 때, 흰 바탕을 지면 색으로 (captain)
            hw = header.astype(np.int16)
            white = (hw.min(axis=2) > 225) & ((hw.max(axis=2) - hw.min(axis=2)) < 20)
            header = header.copy()
            header[white] = page.paper_rgb
        header = regroup_wide(header, page, W - 2 * margin, char_h)
        header, s = _fit_width(header, W - 2 * margin)
        if s:
            report["notes"].append("상단 매체명·날짜·면 표시가 3단 폭보다 넓어 축소했습니다.")
    footer = strip_rules(src.crop_rgb(page.clip(layout.footer)), page.threshold) if layout.footer else None
    if footer is not None:
        footer, _ = _fit_width(footer, W - 2 * margin)

    offs: dict = {"top": [0] * opt.columns}

    def pair_side_by_side() -> None:
        """3단 아래에 갈 그림 둘이 높이가 비슷하고 나란히 3단 폭에 들어가면 한 줄로 붙인다 (xmas)."""
        k = 0
        while k + 1 < len(bottom):
            a_, b_ = bottom[k], bottom[k + 1]
            ha, hb = a_.img.shape[0], b_.img.shape[0]
            avail = W - 2 * margin
            tot = a_.img.shape[1] + b_.img.shape[1] + gutter
            if abs(ha - hb) <= 0.15 * max(ha, hb) and tot <= 1.1 * avail:
                if tot > avail:  # 10% 이내로 넘치면 둘 다 살짝 줄여 나란히
                    s_ = (avail - gutter) / (tot - gutter)
                    a_ = Item("image", resize(a_.img, int(a_.img.shape[1] * s_), int(ha * s_)), a_.ids, label=a_.label)
                    b_ = Item("image", resize(b_.img, int(b_.img.shape[1] * s_), int(hb * s_)), b_.ids, label=b_.label)
                    ha, hb = a_.img.shape[0], b_.img.shape[0]
                h_ = max(ha, hb)
                row = np.empty((h_, a_.img.shape[1] + gutter + b_.img.shape[1], 3), dtype=np.uint8)
                row[:] = page.paper_rgb
                row[:ha, : a_.img.shape[1]] = a_.img
                row[:hb, a_.img.shape[1] + gutter :] = b_.img
                bottom[k : k + 2] = [Item("image", row, a_.ids + b_.ids, label=a_.label)]
            k += 1

    def assemble(include_photos: bool):
        items, top_blocks, pre_title = make_items(include_photos)
        pair_side_by_side()
        # 단 2개 폭 그림은 마지막 두 단 아래에 자리를 미리 비워 두고 글을 흘린다 (첫 단이 가장 길어짐)
        two_ = 2 * cw + gutter
        res = [0] * opt.columns
        for b in bottom:
            if b.img.shape[1] <= 1.05 * two_ and opt.columns >= 2:
                for k in range(opt.columns - 2, opt.columns):
                    res[k] += int(b.img.shape[0] * min(1.0, two_ / b.img.shape[1])) + m.pitch // 2
        # 2단 폭에 들어가는 긴 부제는 1·2단 위에만 걸치고, 3단은 위로 올린다 (sejong, diplo)
        top_off = [0] * opt.columns
        spans = []
        for b in top_blocks:
            if opt.columns >= 3 and b.img.shape[1] <= two_:
                h_ = b.img.shape[0] + m.pitch // 2
                spans.append((b, top_off[0]))
                top_off[0] += h_
                top_off[1] += h_
        cols = pack_columns(items, opt.columns, [r + t for r, t in zip(res, top_off)])
        # 각 단 첫 조각(본문 줄·부제·문패)의 첫 잉크 줄을 같은 높이로 맞춘다 — 조각마다 위 여백이 달라
        # 단 꼭대기가 들쭉날쭉해 보이던 것 (11/6 피드백)
        def ink_top(img):
            rows = np.flatnonzero((to_ink(img, page.threshold) | (np.asarray(Image.fromarray(img).convert("L")) < 235)).any(axis=1))
            return int(rows[0]) if rows.size else 0

        tops = {ci: ink_top(c[0].img) for ci, c in enumerate(cols) if c and top_off[ci] == 0}
        span_tops = [ink_top(b.img) for b, dy in spans if dy == 0]
        target = max(list(tops.values()) + span_tops, default=0)
        top_off = list(top_off)
        for ci, t in tops.items():
            top_off[ci] += target - t
        spans = [(b, dy + (target - ink_top(b.img) if dy == 0 else 0)) for b, dy in spans]
        offs["top"] = top_off
        y = max(4, char_h // 4)  # 로고 바로 위에서 자른다 (2026-12-24 피드백)
        layout_plan: list[tuple[str, np.ndarray, int, int]] = []
        if header is not None:
            layout_plan.append(("header", header, margin, y))
            y += header.shape[0] + char_h // 2
        for b in pre_title:
            img, s_ = _fit_width(b.img, W - 2 * margin)
            layout_plan.append(("pretitle:" + b.label, img, (W - img.shape[1]) // 2, y))
            y += img.shape[0] + char_h // 2
        rule_y = None
        if opt.rule and (header is not None or title is not None):
            rule_y = y
            y += 2
        if title is not None:
            line_h = max(t.shape[0] for t in title.lines)
            gap = int(0.12 * line_h)
            pad = int(0.45 * line_h)
            block_h = sum(t.shape[0] for t in title.lines) + gap * (len(title.lines) - 1)
            y += pad
            for t in title.lines:
                layout_plan.append(("title", t, (W - t.shape[1]) // 2, y))
                y += t.shape[0] + gap
            y += pad - gap
            title_box = (rule_y, y, block_h, pad)
        else:
            title_box = None
        for b in top_blocks:
            if any(b is sb for sb, _ in spans):
                continue
            img, _ = _fit_width(b.img, W - 2 * margin)
            layout_plan.append(("topblock:" + b.label, img, margin, y))
            y += img.shape[0] + m.pitch // 2
        body_y = y
        for b, dy in spans:
            # 여러 줄 요약글은 두 단의 가운데, 한 줄 소제목은 왼쪽 끝에 (dept)
            sx = margin + ((two_ - b.img.shape[1]) // 2 if n_lines(b.img) >= 2 else 0)
            layout_plan.append(("spanblock:" + b.label, b.img, sx, body_y + dy))
        bottoms = [body_y + top_off[k] + sum(it.h for it in c) for k, c in enumerate(cols)]
        two = 2 * cw + gutter
        for b in bottom:
            img = b.img
            if two < img.shape[1] <= 1.05 * two:  # 2단 폭보다 아주 조금 넓으면 살짝 줄여 2단에
                img, _ = _fit_width(img, two)
            if img.shape[1] <= two:
                # 단 2개 폭에 들어가는 그림: 가장 일찍 끝나는 이웃한 두 단 아래 빈자리에
                i0 = min(range(len(cols) - 1), key=lambda k: (max(bottoms[k], bottoms[k + 1]), -k))
                yy = max(bottoms[i0], bottoms[i0 + 1]) + m.pitch // 2
                # 가운데에 띄우지 않고 왼쪽 단의 왼쪽 끝(2·3단 자리면 2단 왼쪽)에 맞춘다 (outdoor)
                x0 = margin + i0 * (cw + gutter)
                layout_plan.append(("bottom:" + b.label, img, x0, yy))
                bottoms[i0] = bottoms[i0 + 1] = yy + img.shape[0]
            else:
                img, s_ = _fit_width(img, W - 2 * margin)
                yy = max(bottoms) + m.pitch
                layout_plan.append(("bottom:" + b.label, img, margin if b.align == "left" else (W - img.shape[1]) // 2, yy))
                bottoms = [yy + img.shape[0]] * len(cols)
        y = max(bottoms)
        if footer is not None and opt.keep_size_label:  # 하단 크기 표기는 기본으로 뺀다 (kimchi 피드백)
            y += m.pitch
            fx = margin
            if layout.footer and (layout.footer.x0 + layout.footer.x1) / 2 > page.w / 2:
                fx = W - margin - footer.shape[1]
            layout_plan.append(("footer", footer, fx, y))
            y += footer.shape[0]
        H = y + margin
        return items, top_blocks, cols, layout_plan, body_y, H, rule_y, title_box

    # 편집본이 A4 한 장(세로/가로 ≤ √2)에 들어가도록 사진을 큰 것부터 하나씩 뺀다 (업계뉴스 사람 편집본)
    photos = [i for i, f in enumerate(flow) if f.type == "image" and f.kind == "photo"]
    state = assemble(True)
    while state[5] / W > opt.max_height_ratio:
        left = [i for i in photos if i not in dropped and any(f"I{i}" in it.ids for it in state[0] + state[1] + bottom)]
        if not left:
            break
        big = max(left, key=lambda i: flow[i].rect.w * flow[i].rect.h)
        # 3단 아래 넓은 사진은 빼기 전에 먼저 줄여 본다 (설명 글은 그대로, 왼쪽 맞춤 — jelly 사용자 편집본)
        if big not in shrink and any(f"I{big}" in b.ids for b in bottom):
            full = next(b for b in bottom if f"I{big}" in b.ids).img.shape[1]
            fit = None
            for s_ in (0.9, 0.8, 0.7, 0.6):
                if full * min(1.0, (W - 2 * margin) / full) * s_ <= 2 * cw + gutter:
                    break  # 두 단 폭보다 작게는 줄이지 않는다
                shrink[big] = min(1.0, (W - 2 * margin) / full) * s_
                if assemble(True)[5] / W <= opt.max_height_ratio:
                    fit = shrink[big]
                    break
            if fit is not None:
                report["notes"].append(f"사진(flow[{big}])이 커서 {fit:.0%}로 줄여 왼쪽에 맞춤 — 사진 설명은 원래 크기")
                state = assemble(True)
                continue
            shrink.pop(big, None)
        dropped.add(big)
        report["removed"].append(
            {"flow": big, "kind": "photo", "rect": flow[big].rect.as_list(),
             "reason": f"사진 포함 시 편집본 세로/가로 {state[5] / W:.2f} > {opt.max_height_ratio} (A4 한 장을 넘음)"}
        )
        state = assemble(True)
    if any(i not in dropped for i in photos):
        report["notes"].append(f"사진 포함 편집본 세로/가로 {state[5] / W:.2f} ≤ {opt.max_height_ratio} (A4 한 장) → 남은 사진 유지")
    # 도표도 너무 커서 편집본이 지나치게 길어지면 가장 큰 것부터 뺀다
    while state[5] / W > opt.max_graphic_ratio and bottom:
        big = max(bottom, key=lambda b: b.img.shape[0])
        idx = int(big.ids[0][1:])
        dropped.add(idx)
        report["removed"].append(
            {"flow": idx, "kind": flow[idx].kind, "rect": flow[idx].rect.as_list(),
             "reason": f"너무 큰 도표 — 넣으면 편집본 세로/가로 {state[5] / W:.2f} > {opt.max_graphic_ratio}"}
        )
        state = assemble(True)
    for i, f, why in removed_now:
        report["removed"].append({"flow": i, "kind": f.kind, "rect": f.rect.as_list(), "reason": why})
    for i, f in enumerate(flow):
        if f.type == "image" and f.kind == "portrait":
            report["removed"].append({"flow": i, "kind": "portrait", "rect": f.rect.as_list(), "reason": "본문이 윤곽을 따라 감싼 인물사진"})

    items, top_blocks, cols, plan, body_y, H, rule_y, title_box = state
    canvas = np.empty((H, W, 3), dtype=np.uint8)
    canvas[:] = page.paper_rgb
    for _, img, x, y in plan:
        canvas[y : y + img.shape[0], x : x + img.shape[1]] = img
    if rule_y is not None:
        canvas[rule_y : rule_y + 2, margin : W - margin] = 40
    placements: list[Placement] = []
    for ci, col in enumerate(cols):
        x = margin + ci * (cw + gutter)
        y = body_y + offs["top"][ci]
        for it in col:
            w = min(it.img.shape[1], W - x)
            canvas[y : y + it.h, x : x + w] = it.img[:, :w]
            placements.append(Placement(it, x, y, ci))
            y += it.h

    two_c = 2 * cw + gutter
    for b in bottom:
        if b.img.shape[1] <= 1.05 * two_c:
            scale = min(1.0, two_c / b.img.shape[1])
            report["notes"].append(f"{b.label}({b.ids[0]})은 단 2개 폭이라 2·3단 아래 빈자리에 배치 ({scale:.0%} 크기)")
        else:
            scale = min(1.0, (W - 2 * margin) / b.img.shape[1])
            report["notes"].append(f"넓은 {b.label}({b.ids[0]})은 3단 본문 아래에 전체 폭으로 배치 ({scale:.0%} 크기)")
    report["notes"] = list(dict.fromkeys(report["notes"]))
    report["layout"] = {
        "width": W, "height": H, "column_width": cw, "gutter": gutter, "columns": opt.columns,
        "column_heights": [sum(it.h for it in c) for c in cols],
        "column_lines": [sum(1 for it in c if it.kind in ("line", "packed")) for c in cols],
        "height_ratio": round(H / W, 3),
    }
    if title is not None:
        rule, end, block_h, pad = title_box
        report["title"] = {
            "break_after_atom": title.break_after,
            "break_reason": title.break_reason,
            "lines": [ids for ids in title.atom_ids],
            "area_ratio": round(title.area_ratio, 2),
            "vertical_padding_top_bottom": [pad, pad],
        }
    for p in paras:
        if p.repack:
            out_lines = [pl for pl in placements if pl.item.kind == "packed" and pl.item.para == p.index]
            report["repacked"].append(
                {
                    "paragraph": p.index,
                    "source_lines": [l.id for l in p.lines],
                    "source_line_count": len(p.lines),
                    "wrapped_lines": [l.id for l in p.lines if l.wrap],
                    "output_line_count": len(out_lines),
                    "output_position": [
                        {"column": pl.column + 1, "y": pl.y} for pl in out_lines[:1]
                    ],
                    "joins_with_space": [f"{a}→{b}" for a, b, s in p.joins if s],
                    "joins_without_space": [f"{a}→{b}" for a, b, s in p.joins if not s],
                }
            )
    report["verification"] = verify(page, regions, paras, placements, canvas, title, layout)
    report["verification"]["ink_text_under_images_px"] = masked_text_ink
    report["verification"]["glyphs_under_portrait_px"] = covered_px
    if covered_px > 40:
        report["verification"]["ok"] = False
    if masked_text_ink > max(20, 0.002 * report["verification"]["ink_source_px"]):
        report["verification"]["ok"] = False
    image = Image.fromarray(canvas)
    return Result(
        image=image,
        annotated=annotate(image, placements, cols, m),
        report=report,
        joins=joins_sheet(page, paras, m),
        page=page,
        paras=paras,
    )


def joins_sheet(page: Page, paras, m: Metrics) -> Image.Image | None:
    """Contact sheet of every line join inside re-packed paragraphs, to check spacing by eye."""
    rows = []
    for p in paras:
        if not p.repack:
            continue
        by_id = {l.id: l for l in p.lines}
        for a, b, space in p.joins:
            la, lb = by_id[a], by_id[b]
            if not la.atoms or not lb.atoms:
                continue
            ta = la.atoms[-6:]
            tb = lb.atoms[:6]
            left = page.crop_rgb(Rect(ta[0].x0, la.band.y0, ta[-1].x1, la.band.y1))
            right = page.crop_rgb(Rect(tb[0].x0, lb.band.y0, tb[-1].x1, lb.band.y1))
            rows.append((f"{a} > {b} : {'SPACE' if space else 'JOIN'}", left, right))
    if not rows:
        return None
    label_w = 16 * 8 + 20
    sep = 3 * m.char_h
    h = max(max(l.shape[0], r.shape[0]) for _, l, r in rows)
    w = label_w + max(l.shape[1] for _, l, _ in rows) + sep + max(r.shape[1] for _, _, r in rows) + 20
    sheet = Image.new("RGB", (w, len(rows) * (h + 6) + 6), page.paper_rgb)
    d = ImageDraw.Draw(sheet)
    lw = max(l.shape[1] for _, l, _ in rows)
    for i, (label, l, r) in enumerate(rows):
        y = 6 + i * (h + 6)
        d.text((6, y + h // 3), label, fill=(200, 0, 0) if "SPACE" in label else (0, 0, 200))
        sheet.paste(Image.fromarray(l), (label_w + lw - l.shape[1], y))
        x = label_w + lw + sep // 2
        d.line([(x, y), (x, y + h)], fill=(200, 200, 200))
        sheet.paste(Image.fromarray(r), (label_w + lw + sep, y))
    return sheet


def _ink_parts(ink: np.ndarray, img_mask: np.ndarray, text_mask: np.ndarray):
    import cv2

    n, lab = cv2.connectedComponents((ink & text_mask).astype(np.uint8), connectivity=8)
    inside = np.bincount(lab[img_mask & text_mask].ravel(), minlength=n)
    outside = np.bincount(lab[~img_mask & text_mask].ravel(), minlength=n)
    inside[0] = outside[0] = 0
    return lab, inside, outside


def absorb_image_ink(ink: np.ndarray, img_mask: np.ndarray, text_mask: np.ndarray) -> np.ndarray:
    """Grow the image mask over ink blobs that lie mostly inside it (photo edges, not glyphs)."""
    lab, inside, outside = _ink_parts(ink, img_mask, text_mask)
    mostly = (inside > 0) & (inside >= outside)
    return img_mask | (mostly[lab] & (lab > 0))


def cut_glyph_ink(ink: np.ndarray, img_mask: np.ndarray, text_mask: np.ndarray) -> int:
    """Ink of glyphs that straddle an image mask edge inside text regions (= glyph cut by the image box)."""
    _, inside, outside = _ink_parts(ink, img_mask, text_mask)
    cut = (inside > 0) & (outside > 0)
    return int(inside[cut].sum())


def verify(page: Page, regions, paras, placements: list[Placement], canvas: np.ndarray, title, layout: Layout) -> dict:
    expected_lines = {l.id: l for r in regions for l in r.lines}
    repacked_atoms = {a.id for p in paras if p.repack for l in p.lines for a in l.atoms}
    count: dict[str, int] = {}
    for pl in placements:
        if pl.item.kind in ("line", "packed", "slice"):
            for i in pl.item.ids:
                count[i] = count.get(i, 0) + 1
    missing, dup = [], []
    for lid, l in expected_lines.items():
        if l.atoms and l.atoms[0].id in repacked_atoms:
            for a in l.atoms:
                c = count.get(a.id, 0)
                if c == 0:
                    missing.append(a.id)
                elif c > 1:
                    dup.append(a.id)
        else:
            c = count.get(lid, 0)
            if c == 0:
                missing.append(lid)
            elif c > 1:
                dup.append(lid)

    # Ink conservation: ink cut from the page vs ink found in the pasted text strips.
    src_ink = 0
    for l in expected_lines.values():
        b = l.band
        src_ink += int(page.ink[max(0, b.y0) : b.y1, b.x0 : b.x1].sum())
    out_ink = 0
    for pl in placements:
        if pl.item.kind in ("line", "packed", "slice"):
            strip = canvas[pl.y : pl.y + pl.item.h, pl.x : pl.x + pl.item.img.shape[1]]
            got = to_ink(strip, page.threshold)
            if pl.item.textmask is not None:  # 그림 조각이 섞인 단: 본문 글자 자리만 센다
                tm = pl.item.textmask[: got.shape[0], : got.shape[1]]
                got = got[: tm.shape[0], : tm.shape[1]] & tm
            out_ink += int(got.sum())
    # Ink inside text regions that no line band picked up (would mean a cut-off glyph).
    uncovered = 0
    for r in regions:
        mask = page.ink[r.rect.y0 : r.rect.y1, r.rect.x0 : r.rect.x1].copy()
        for l in r.lines:
            b = l.band
            y0, y1 = max(b.y0, r.rect.y0) - r.rect.y0, min(b.y1, r.rect.y1) - r.rect.y0
            if y1 > y0:
                mask[y0:y1, :] = False
        uncovered += int(mask.sum())

    title_check = None
    if title is not None:
        used = [i for row in title.atom_ids for i in row]
        title_check = {
            "atoms": len(used),
            "unique": len(set(used)),
            "ok": len(used) == len(set(used)),
        }
    diff = out_ink - src_ink
    ok = not missing and not dup and abs(diff) <= max(20, 0.002 * src_ink) and uncovered <= max(20, 0.002 * src_ink)
    res = {
        "ok": bool(ok and (title_check is None or title_check["ok"])),
        "source_lines": len(expected_lines),
        "missing": missing,
        "duplicated": dup,
        "ink_source_px": src_ink,
        "ink_output_px": out_ink,
        "ink_diff_px": diff,
        "ink_uncovered_in_regions_px": uncovered,
        "title": title_check,
    }
    res["ocr"] = ocr_check(page, regions, placements, canvas)
    return res


def ocr_check(page: Page, regions, placements, canvas) -> dict | None:
    try:
        import pytesseract  # type: ignore
    except Exception:
        return {"available": False, "note": "pytesseract/tesseract(kor) 미설치 → OCR 대조 생략 (픽셀 장부 검증만 수행)"}
    try:
        def ocr(img: np.ndarray) -> str:
            return pytesseract.image_to_string(Image.fromarray(img), lang="kor+eng", config="--psm 6")

        src = "".join(ocr(page.crop_rgb(r.rect)) for r in regions)
        out_parts = []
        for ci in sorted({p.column for p in placements}):
            strips = [p for p in placements if p.column == ci and p.item.kind in ("line", "packed")]
            if not strips:
                continue
            y0 = min(p.y for p in strips)
            y1 = max(p.y + p.item.h for p in strips)
            x0 = strips[0].x
            out_parts.append(ocr(canvas[y0:y1, x0 : x0 + strips[0].item.img.shape[1]]))
        out = "".join(out_parts)
        norm = lambda s: [c for c in s if not c.isspace()]  # noqa: E731
        from collections import Counter

        a, b = Counter(norm(src)), Counter(norm(out))
        return {
            "available": True,
            "source_chars": sum(a.values()),
            "output_chars": sum(b.values()),
            "only_in_source": dict((a - b).most_common(30)),
            "only_in_output": dict((b - a).most_common(30)),
            "note": "OCR 오인식이 섞이므로 참고용. 확정 판정은 픽셀 장부 검증 기준.",
        }
    except Exception as e:  # tesseract binary/lang missing
        return {"available": False, "note": f"OCR 실패: {e}"}


def annotate(image: Image.Image, placements: list[Placement], cols, m: Metrics) -> Image.Image:
    img = image.convert("RGB").copy()
    d = ImageDraw.Draw(img, "RGBA")
    for pl in placements:
        it = pl.item
        box = [pl.x, pl.y, pl.x + it.img.shape[1] - 1, pl.y + it.h - 1]
        if it.kind == "packed":
            d.rectangle(box, fill=(255, 140, 0, 50))
        elif it.kind == "image":
            d.rectangle(box, outline=(0, 160, 0, 255), width=3)
        elif it.kind == "block":
            d.rectangle(box, outline=(0, 90, 255, 255), width=2)
    seen = set()
    for pl in placements:
        if pl.item.kind == "packed" and pl.item.para not in seen:
            seen.add(pl.item.para)
            d.text((pl.x + 2, pl.y), f"P{pl.item.para}", fill=(220, 60, 0, 255))
    for ci in range(len(cols)):
        col = [p for p in placements if p.column == ci]
        if col:
            d.text((col[0].x, col[0].y - 12), f"{ci + 1}", fill=(200, 0, 0, 255))
    return img
