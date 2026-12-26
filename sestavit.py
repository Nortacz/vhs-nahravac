"""Postaví do složky instalacka jedno exe se vším uvnitř a malou aktualizaci. Spuštění: py sestavit.py"""
import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
BUILD, OUT = ROOT / "sestaveni", ROOT / "instalacka"
PY = BUILD / "python" / "python.exe"
FW = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
APP = ["nahravac.pyw", "vhs.py", "ai.py", "zvuk.py", "aktualizace.py", "popisky.json",
       "requirements.txt", "ikona.ico"]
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

version = re.search(r'VERSION = "([\d.]+)"', (ROOT / "aktualizace.py").read_text("utf-8"))[1]
(BUILD / "verze.cs").write_text(f'[assembly: System.Reflection.AssemblyVersion("{version}.0")]\n')
stub = BUILD / "instalator.stub"
refs = ["System.dll", "System.Core.dll", "System.Windows.Forms.dll", "Microsoft.CSharp.dll",
        "System.Xaml.dll", "System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll",
        "WPF/WindowsBase.dll", "WPF/PresentationCore.dll", "WPF/PresentationFramework.dll"]
run(FW / "csc.exe", "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
    f"/out:{stub}", f"/win32icon:{ROOT / 'ikona.ico'}", f"/res:{ROOT / 'ikona.ico'},ikona.ico",
    f"/res:{ROOT / 'instalator' / 'Setup.xaml'},Setup.xaml", *(f"/r:{FW / r}" for r in refs),
    ROOT / "instalator" / "Setup.cs", BUILD / "verze.cs")

files = [(p, p.relative_to(base).as_posix()) for base, top in ((BUILD, "python"), (ROOT, "modely"))
         for p in sorted((base / top).rglob("*")) if p.is_file()]
OUT.mkdir(exist_ok=True)


def pack(name, files):
    part = OUT / f"{name}.part"
    shutil.copyfile(stub, part)
    with zipfile.ZipFile(part, "a", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(stub, "Odinstalovat.exe")       # musí být první, viz Setup.cs
        for app in APP:
            z.write(ROOT / app, app)
        for path, inside in files:
            if not inside.startswith(SKIP) and not inside.endswith((".lib", ".pdb")):
                z.write(path, inside, zipfile.ZIP_STORED if inside.startswith("modely/") else None)
        longest = max(len(i.filename) for i in z.infolist())
        size = sum(i.file_size for i in z.infolist())
        print(f"souborů {len(z.infolist())}, po rozbalení {size / 1e9:.2f} GB, nejdelší cesta {longest}")
    os.replace(part, OUT / name)
    print(f"{OUT / name}: {(OUT / name).stat().st_size / 1e6:.1f} MB, verze {version}")


# shortcut: aktualizace nenese knihovny ani modely; když se změní, musí si lidé stáhnout celou instalačku
pack("VHS-nahravac-aktualizace.exe", [])
pack("VHS-nahravac-Setup.exe", files)
