# -*- coding: utf-8 -*-
"""把"目测比例框"吸附到真实墨迹，避免化学结构被切边。

模型给的是页面比例的目测框，服务端过去直接按比例裁，于是结构常常被切掉
一部分（环、COOH、A/B/C/D/E 字母）。这里用连通域把框扩到完整图形：

1. 以请求框为中心渲染一个稍大的窗口；
2. 在请求框内找最深的墨点作种子，做连通填充，得到该图形所在连通域的包围盒；
3. 与请求框取并集、加白边，再夹在页面内。

连通域不会跨白边连到相邻文字行，所以不会把下面的题干一起吞进来。
"""
import numpy as np
import pymupdf
from PIL import Image, ImageDraw

INK_LEVEL = 200          # 灰度低于此视为墨迹
SEED_MARGIN = .35        # 窗口比请求框每侧多出的比例（相对页面）；连通域会在白边处断开，窗口给大些更安全


def _render(page, clip, dpi):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), clip=clip,
                          colorspace=pymupdf.csGRAY, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    return arr, 72.0 / dpi


def _component_box(page, rect, dpi=150):
    """返回请求框内墨迹所在连通域在页面坐标里的包围盒；找不到则 None。"""
    width, height = page.rect.width, page.rect.height
    window = pymupdf.Rect(max(0, rect.x0 - width * SEED_MARGIN),
                          max(0, rect.y0 - height * SEED_MARGIN),
                          min(width, rect.x1 + width * SEED_MARGIN),
                          min(height, rect.y1 + height * SEED_MARGIN))
    arr, scale = _render(page, window, dpi)
    ink = arr < INK_LEVEL
    if not ink.any():
        return None
    # 请求框在窗口像素里的范围
    px0 = max(0, int((rect.x0 - window.x0) / scale))
    py0 = max(0, int((rect.y0 - window.y0) / scale))
    px1 = min(arr.shape[1], int((rect.x1 - window.x0) / scale))
    py1 = min(arr.shape[0], int((rect.y1 - window.y0) / scale))
    inner = ink[py0:py1, px0:px1]
    if not inner.any():
        return None
    ys, xs = np.nonzero(inner)
    seed = (px0 + int(xs[len(xs) // 2]), py0 + int(ys[len(ys) // 2]))

    image = Image.fromarray(np.where(ink, 0, 255).astype(np.uint8), "L")
    filled = image.copy()
    ImageDraw.floodfill(filled, seed, 128, thresh=0)
    marked = np.array(filled) == 128
    if not marked.any():
        return None
    ys, xs = np.nonzero(marked)
    box = pymupdf.Rect(window.x0 + xs.min() * scale, window.y0 + ys.min() * scale,
                       window.x0 + (xs.max() + 1) * scale, window.y0 + (ys.max() + 1) * scale)
    return box


def _extend(box, window, ink, scale, gap_px=6, cap_frac=.04, page=None):
    """按投影游程向外扩：小间隙（断笔、点状标记）桥接，大空白（行间距）停止。"""
    rows = np.flatnonzero(ink.any(axis=1))
    cols = np.flatnonzero(ink.any(axis=0))
    if not len(rows) or not len(cols):
        return box
    top = int(round((box.y0 - window.y0) / scale))
    bottom = int(round((box.y1 - window.y0) / scale))
    left = int(round((box.x0 - window.x0) / scale))
    right = int(round((box.x1 - window.x0) / scale))

    def walk(index, positions, step, limit_px):
        moved = index
        for _ in range(64):
            if step < 0:
                near = positions[positions < moved]
                if not len(near) or moved - near[-1] > gap_px:
                    break
                moved = int(near[-1])
            else:
                near = positions[positions >= moved]
                if not len(near) or near[0] - moved > gap_px:
                    break
                moved = int(near[0]) + 1
            if abs(moved - index) > limit_px:
                break
        return moved

    limit = int(min(window.height, page.rect.height * cap_frac) / scale) if page else 10 ** 6
    top = max(0, walk(top, rows, -1, limit))
    bottom = min(ink.shape[0], walk(bottom, rows, 1, limit))
    xlimit = int(min(window.width, page.rect.width * cap_frac) / scale) if page else 10 ** 6
    left = max(0, walk(left, cols, -1, xlimit))
    right = min(ink.shape[1], walk(right, cols, 1, xlimit))
    return pymupdf.Rect(window.x0 + left * scale, window.y0 + top * scale,
                        window.x0 + right * scale, window.y0 + bottom * scale)


def refine(page, rect, *, pad_ratio=0.004, dpi=150):
    """把请求框扩到完整图形，返回新的裁剪矩形（页面坐标）。"""
    rect = pymupdf.Rect(rect) & page.rect
    if rect.is_empty or rect.width <= 0 or rect.height <= 0:
        return rect
    try:
        box = _component_box(page, rect, dpi)
    except Exception:
        box = None
    if box is None or box.get_area() <= 0:
        box = rect
    elif box.get_area() >= rect.get_area() * .5:
        # 种子落在足够大的连通域里（真图形）才做游程扩展；
        # 文字行里的框只连通到一个字或一小截笔画，不扩。
        box = box | rect
        try:
            box = _extend_box(page, box, dpi)
        except Exception:
            pass
    else:
        box = box | rect
    pad_x = page.rect.width * pad_ratio
    pad_y = page.rect.height * pad_ratio
    out = pymupdf.Rect(box.x0 - pad_x, box.y0 - pad_y, box.x1 + pad_x, box.y1 + pad_y) & page.rect
    # 失控扩张（把整页正文都框进来）就退回原框，交给人工/模型重给
    if out.get_area() > max(rect.get_area() * 6, page.rect.get_area() * 0.5):
        return rect
    return out


def _extend_box(page, box, dpi):
    width, height = page.rect.width, page.rect.height
    window = pymupdf.Rect(max(0, box.x0 - width * SEED_MARGIN),
                          max(0, box.y0 - height * SEED_MARGIN),
                          min(width, box.x1 + width * SEED_MARGIN),
                          min(height, box.y1 + height * SEED_MARGIN))
    arr, scale = _render(page, window, dpi)
    ink = arr < INK_LEVEL
    if not ink.any():
        return box
    return _extend(box, window, ink, scale, page=page)

