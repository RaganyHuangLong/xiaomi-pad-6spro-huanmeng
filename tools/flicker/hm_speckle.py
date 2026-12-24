# -*- coding: utf-8 -*-
"""给一批页面截图打"花屏分"：数画面里孤立的小方块（和四周颜色差很大、内部颜色均匀的小块）。
    PYTHONUTF8=1 python3 hm_speckle.py <目录> [--top N]

做法：对若干种块大小 s，用积分图算每个 s×s 小格的平均颜色和外面一圈环的平均颜色，
两者相差超过阈值的算一个候选；再要求小格内部颜色均匀。输出每张图的计数，按高低排序。
正常的视频画面在细线条、文字边缘也会有一些候选，花屏的帧会多出很多倍。
"""
import sys, pathlib, os
import numpy as np
from PIL import Image

def box_mean(a, s):
    """每个 s×s 小格的平均值（小格以 s 为步长对齐），返回 (H//s, W//s)。"""
    H, W = a.shape
    c = np.pad(a.astype(np.float64), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    hh, ww = H // s, W // s
    return (c[s:s * hh + 1:s, s:s * ww + 1:s] - c[0:s * hh:s, s:s * ww + 1:s]
            - c[s:s * hh + 1:s, 0:s * ww:s] + c[0:s * hh:s, 0:s * ww:s]) / (s * s)

def speckle_count(path, sizes=(8, 12, 16), diff=48.0, flat=14.0):
    im = Image.open(path).convert('L')
    g = np.asarray(im, dtype=np.float64)
    total = 0
    for s in sizes:
        m = box_mean(g, s)
        m2 = box_mean(g * g, s)
        std = np.sqrt(np.maximum(m2 - m * m, 0))
        big = box_mean(g, 3 * s)                 # 3s×3s 的大格，里面正好 3×3 个小格
        # 大格中心那个小格与"外圈 8 个小格"平均颜色的差
        inner = m[1::3, 1::3][:big.shape[0], :big.shape[1]]
        inner_std = std[1::3, 1::3][:big.shape[0], :big.shape[1]]
        ring = (big * 9 - inner) / 8
        cand = (np.abs(inner - ring) > diff) & (inner_std < flat)
        total += int(cand.sum())
    return total

def main():
    d = pathlib.Path(sys.argv[1])
    top = int(sys.argv[sys.argv.index('--top') + 1]) if '--top' in sys.argv else 8
    rows = []
    for p in sorted(d.glob('shot-*.jpg')):
        try:
            rows.append((speckle_count(p), p.name))
        except Exception as e:
            print('读不出', p.name, e)
    if not rows:
        print('没有截图'); return
    vals = sorted(r[0] for r in rows)
    n = len(vals)
    print(f'{n} 张；中位 {vals[n // 2]}，最小 {vals[0]}，最大 {vals[-1]}')
    print('最高的几张：', ', '.join(f'{name}={c}' for c, name in sorted(rows, reverse=True)[:top]))

if __name__ == '__main__':
    main()
