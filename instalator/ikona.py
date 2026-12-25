"""Nakreslí ikona.ico (kazeta VHS s červenou tečkou nahrávání)."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
im = Image.new("RGBA", (S, S))
d = ImageDraw.Draw(im)
d.rounded_rectangle((24, 184, 1000, 840), 72, fill="#343945")          # tělo kazety
d.rounded_rectangle((104, 256, 920, 624), 40, fill="#eceef2")          # štítek
d.rounded_rectangle((184, 336, 840, 560), 112, fill="#16181d")         # okénko
for x in (296, 728):                                                   # cívky
    d.ellipse((x - 84, 364, x + 84, 532), fill="#eceef2")
    d.ellipse((x - 36, 412, x + 36, 484), fill="#16181d")
d.ellipse((424, 648, 600, 824), fill="#e5484d")                        # nahrávání
im.save(Path(__file__).parent.parent / "ikona.ico",
        sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
