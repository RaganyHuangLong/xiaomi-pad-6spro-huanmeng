# -*- coding: utf-8 -*-
"""数一张页面画面里"像花屏块"的纯白小矩形（宽正好 8 图素、高 4 或 8 图素的连通块）。
    PYTHONUTF8=1 python3 hm_blocks.py <png> [x0 x1 y0 y1]   区域按图素，默认是消息列表那块
只数纯白块，所以结果是"花屏块数的下限"；正常文字几乎不会正好是 8×4 的纯白矩形。"""
import sys
import numpy as np
from PIL import Image

def count(path, box):
    im = np.asarray(Image.open(path).convert('RGB'), dtype=np.int16)
    x0, x1, y0, y1 = box
    sub = im[y0:y1, x0:x1]
    bright = sub.min(axis=2) > 235
    seen = np.zeros(bright.shape, bool)
    n = 0
    ys, xs = np.nonzero(bright)
    for sy, sx in zip(ys, xs):
        if seen[sy, sx]:
            continue
        stack = [(sy, sx)]; seen[sy, sx] = True; cells = []
        while stack:
            y, x = stack.pop(); cells.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < bright.shape[0] and 0 <= nx < bright.shape[1] and bright[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True; stack.append((ny, nx))
        w = max(c[1] for c in cells) - min(c[1] for c in cells) + 1
        h = max(c[0] for c in cells) - min(c[0] for c in cells) + 1
        if w == 8 and h in (4, 8) and len(cells) >= 8 * h * 0.85:
            n += 1
    return n

if __name__ == '__main__':
    box = tuple(int(v) for v in sys.argv[2:6]) if len(sys.argv) >= 6 else (2354, 3022, 330, 1614)
    print(count(sys.argv[1], box))
