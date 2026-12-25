"""Zkouška srovnávání obrazu: python test_vhs.py"""
import numpy as np

import vhs

NOISE = np.random.default_rng(1).integers(60, 200, (576, 720, 3), np.uint8)


def fix(top=0, bottom=0, left=0, right=0, wide=False, frames=100, odd=None):
    part = vhs.Part()
    part.wide = wide
    for i in range(frames):
        f = NOISE.copy()
        if i != odd:             # jeden vadný snímek přes celou plochu
            f[:top] = f[576 - bottom:] = 5
            f[:, :left] = f[:, 720 - right:] = 5
        part.look(f)
    return vhs.picture_fix(part)


assert fix() == ""                                        # dobrý obraz se nepřekóduje
assert fix(left=2, right=2) == ""                         # pár bodů nestojí za to
assert "scale=1440:1080" in fix(left=12, right=10, top=6)
assert "scale=1920:1080" in fix(top=72, bottom=72)        # 16:9 s pruhy
assert "scale=1920:1080" in fix(top=72, bottom=72, odd=5)
assert "scale=1920:8" in fix(top=124, bottom=124)         # kino 2,35:1 se nezdeformuje
assert "scale=1920:1080" in fix(wide=True)                # sražený obraz
assert fix(left=200) == ""                                # polovina obrazu tmavá: nesahat
assert fix(top=72, bottom=72, frames=20) == ""            # málo podkladů
assert vhs.picture_shape(vhs.Part(), False) == (0, 0, 0, 0, 4 / 3)      # náhled, než se to pozná
assert vhs.picture_shape(vhs.Part(), True)[4] == 16 / 9
print("OK")
