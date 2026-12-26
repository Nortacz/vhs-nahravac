"""Aktualizace z GitHubu: zjistí nejnovější vydání, stáhne ho a spustí."""
import hashlib
import json
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import truststore

VERSION = "1.0.5"                # jediné místo s číslem verze, sestavit.py ho dá i instalačce
LATEST = "https://api.github.com/repos/Nortacz/vhs-nahravac/releases/latest"
FILE = "VHS-nahravac-aktualizace.exe"
FOLDER = Path(__file__).parent
INSTALLED = (FOLDER / "Odinstalovat.exe").exists()      # ze zdrojových souborů se neaktualizuje


def number(version):
    return tuple(int(x) for x in version.lstrip("v").split("."))


def read(url):
    request = urllib.request.Request(url, headers={"User-Agent": "VHS-nahravac"})
    windows = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)       # certifikáty ověřují Windows
    with urllib.request.urlopen(request, timeout=15, context=windows) as r:
        return r.read()


def newer():
    """(verze, adresa, otisk) novějšího vydání, nebo None."""
    try:
        release = json.loads(read(LATEST))
    except urllib.error.HTTPError as e:
        if e.code == 404:        # zatím žádné vydání
            return None
        raise
    for a in release["assets"]:
        if a["name"] == FILE and number(release["tag_name"]) > number(VERSION):
            return release["tag_name"].lstrip("v"), a["browser_download_url"], a["digest"]
    return None


def fetch(url, digest):
    """Stáhne aktualizaci. Bude se spouštět, proto musí přesně sedět otisk z GitHubu."""
    data = read(url)
    if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
        raise OSError("soubor nedorazil celý, zkus to znovu")
    path = Path(tempfile.gettempdir()) / "VHS-nahravac-aktualizace" / FILE
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    return path


def start(path):
    """Program se pak musí zavřít, aktualizace na to čeká a potom ho zase zapne."""
    subprocess.Popen([str(path), "--aktualizuj", str(FOLDER)], cwd=path.parent)
