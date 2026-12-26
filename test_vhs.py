"""Zkouška srovnávání obrazu: python test_vhs.py"""
import hashlib
import json
import subprocess

import numpy as np

import aktualizace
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

# zvuk z grabberu: jeden vzorek navíc a pak střídavě levý (440 Hz) a pravý (1 kHz) kanál
t = np.arange(48000) / 48000
stereo = np.stack([np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 1000 * t)], 1) * 20000
sent = np.concatenate([[9], stereo.ravel()[:-1]]).astype("<i2").tobytes()
cmd = [vhs.ffmpeg_exe(), "-v", "error", "-f", "s16le", "-ar", "96000", "-ac", "1", "-i", "-",
       "-af", vhs.unmix(vhs.MIXED) + "anull"]
raw = subprocess.run([*cmd, "-f", "s16le", "-"], input=sent, capture_output=True, check=True).stdout
got = np.frombuffer(raw, "<i2").reshape(-1, 2).astype(float)
err = min(np.abs(got[1000 + d:40000 + d] - stereo[1000:40000]).max() for d in range(-2, 3))
assert err < 20, err                                      # kanály oddělené a ve stejný čas
subprocess.run([*cmd, "-c:a", "aac", "-f", "null", "-"], input=sent, check=True)   # kodek ho vezme

# sám se vybere jen grabber, ne mobil ani webkamera
assert vhs.find_grabber(["Mobil (Virtuální kamera Windows)", "USB2.0 HD UVC WebCam", "USB Video"]) == "USB Video"
assert vhs.find_grabber(["Mobil (Virtuální kamera Windows)", "USB2.0 HD UVC WebCam"]) == vhs.find_grabber([]) == ""

# aktualizace: nabídne jen novější vydání se správným souborem a poškozený nespustí
def release(tag, name=aktualizace.FILE):
    asset = dict(name=name, browser_download_url="adresa", digest="sha256:" + hashlib.sha256(b"x").hexdigest())
    aktualizace.read = lambda url: b"poskozeny" if url == "adresa" else json.dumps(
        dict(tag_name=tag, assets=[asset])).encode()
    return aktualizace.newer()


aktualizace.VERSION = "1.0.9"
assert release("v1.0.10")[0] == "1.0.10"
assert release("v1.0.9") is release("v1.0.8") is release("v2.0.0", "jiny.exe") is None
try:
    aktualizace.fetch(*release("v1.1.0")[1:])
    raise SystemExit("poškozená aktualizace prošla")
except OSError:
    pass
print("OK")
