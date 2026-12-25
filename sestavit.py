"""Postaví instalacka/VHS-nahravac-Setup.exe, jedno exe se vším uvnitř. Spuštění: py sestavit.py"""
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
BUILD, OUT = ROOT / "sestaveni", ROOT / "instalacka" / "VHS-nahravac-Setup.exe"
PY = BUILD / "python" / "python.exe"
FW = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
APP = ["nahravac.pyw", "vhs.py", "ai.py", "zvuk.py", "popisky.json", "ikona.ico"]
SKIP = ("python/Doc/", "python/include/", "python/libs/", "python/Lib/test/", "python/Scripts/",
        "python/Lib/site-packages/torch/include/", "modely/.cache/")     # k běhu netřeba


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT)


if not PY.exists():
    run("py", "install", "-y", f"--target={PY.parent}", "3.13")
run(PY, "-m", "pip", "install", "-q", "--no-warn-script-location", "--only-binary", ":all:",
    "-r", "requirements.txt")
run(PY, "ai.py")                 # stáhne modely, když chybí, a zkusí je načíst
run(PY, "test_vhs.py")
# mimo Visual C++ od Microsoftu, který na cizím počítači být nemusí
for dll in ("msvcp140.dll", "msvcp140_1.dll", "vcomp140.dll"):
    shutil.copy2(Path(os.environ["WINDIR"]) / "System32" / dll, PY.parent)
# předem přeložené knihovny, ať je první spuštění rychlé i po rozbalení s jinými časy
# (bez check: překladač si občas zamkne vlastní soubor, ten se pak jen přeloží až za běhu)
subprocess.run([str(PY), "-W", "ignore", "-m", "compileall", "-qq", "-j", "0", "-f",
                "--invalidation-mode", "unchecked-hash", "-x", r"[\\/](test|lib2to3)[\\/]",
                str(PY.parent / "Lib")])

stub = BUILD / "instalator.stub"
refs = ["System.dll", "System.Core.dll", "System.Windows.Forms.dll", "Microsoft.CSharp.dll",
        "System.Xaml.dll", "System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll",
        "WPF/WindowsBase.dll", "WPF/PresentationCore.dll", "WPF/PresentationFramework.dll"]
run(FW / "csc.exe", "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
    f"/out:{stub}", f"/win32icon:{ROOT / 'ikona.ico'}", f"/res:{ROOT / 'ikona.ico'},ikona.ico",
    f"/res:{ROOT / 'instalator' / 'Setup.xaml'},Setup.xaml", *(f"/r:{FW / r}" for r in refs),
    ROOT / "instalator" / "Setup.cs")

files = [(p, p.relative_to(base).as_posix()) for base, top in ((BUILD, "python"), (ROOT, "modely"))
         for p in sorted((base / top).rglob("*")) if p.is_file()]
OUT.parent.mkdir(exist_ok=True)
part = OUT.with_suffix(".part")
shutil.copyfile(stub, part)
with zipfile.ZipFile(part, "a", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    z.write(stub, "Odinstalovat.exe")           # musí být první, viz Setup.cs
    for name in APP:
        z.write(ROOT / name, name)
    for path, name in files:
        if not name.startswith(SKIP) and not name.endswith((".lib", ".pdb")):
            z.write(path, name, zipfile.ZIP_STORED if name.startswith("modely/") else None)
    longest = max(len(i.filename) for i in z.infolist())
    size = sum(i.file_size for i in z.infolist())
    print(f"souborů {len(z.infolist())}, po rozbalení {size / 1e9:.2f} GB, nejdelší cesta {longest}")
os.replace(part, OUT)
print(f"{OUT}: {OUT.stat().st_size / 1e6:.0f} MB")
