# VHS nahrávač

[English](README.md) | **Česky**

Program pro Windows, který přes USB grabber převede VHS kazety do počítače. Vložíš kazetu, pustíš přehrávání a zbytek udělá sám: začne nahrávat, když se objeví obraz, přečte titulek a pojmenuje podle něj soubor, a na konci kazety se zastaví.

![Okno programu při nahrávání](docs/okno.png)

## Co umí

- **Živý náhled** pořád: před nahráváním, při něm i po něm, s ukazatelem zvuku a možností poslechu.
- **Sám začne a skončí.** Malá AI přímo v počítači pozná skutečný obraz od zrnění a prázdné obrazovky. Může taky jen navrhovat a čekat na tebe.
- **Víc nahrávek na jedné kazetě** uloží jako samostatná videa.
- **Pojmenuje soubor** podle titulku na obrazovce (česky a anglicky). Název jde i napsat ručně.
- **Výstup ve Full HD.** Běžná kazeta se zvětší na 1440×1080 (4:3). Černé okraje se odříznou a z filmu s pruhy bude 16:9 (1920×1080). Pro kazety, kde jsou lidé úzcí a vytáhlí, je tu přepínač.
- **H.264 nebo H.265**, tři stupně kvality, odstranění prokládání a vyhlazení šumu.
- **Pád programu nahrávku nezničí.** Ukládá se po krátkých kouscích a při dalším spuštění se složí.
- **Soukromí.** Všechno běží v počítači, žádné video se nikam neposílá.

## Pro jaký je grabber

Program není vázaný na jeden typ. Měl by fungovat s každým grabberem, který Windows ukáže jako kameru a zvukový vstup.

Vyzkoušený je s jedním: levným USB grabberem s čipem MacroSilicon MS210x, kterému Windows říká „USB Video“ a „USB Digital Audio“ (USB ID `534d:0021`). ID toho svého najdeš ve Správci zařízení → zařízení → Vlastnosti → Podrobnosti → ID hardwaru.

## Instalace

Potřebuješ 64bitové Windows 10 nebo 11.

Hotová instalačka tu zatím ke stažení není, přibude, až bude program vyzkoušený se skutečnou kazetou. Do té doby si stáhni projekt a spusť `SPUSTIT.bat`. Při prvním spuštění si stáhne Python 3.13, pokud nemáš vhodnou verzi, knihovny a asi 450 MB modelů AI. Potřebuje k tomu [správce instalací Pythonu](https://www.python.org/downloads/) (příkaz `py`).

## Aktualizace

Nainstalovaný program se po spuštění podívá na GitHub. Když vyjde nová verze, tlačítko s číslem verze se změní na **Aktualizovat**. Klikni na něj a nová verze se stáhne, nainstaluje a zase zapne, nastavení i videa zůstanou. Stahuje se jen samotný program, ne knihovny a modely AI. Nahrávání to nikdy nepřeruší.

## Co zatím neumí nebo není ověřené

- Je to raná verze. Vyzkoušená je s grabberem a s umělými kazetami, se skutečnou VHS kazetou ještě ne.
- Grabber se nejdřív zkouší otevřít v normě PAL (720×576, 25 snímků za sekundu). NTSC vyzkoušené není.
- Grabbery MS210x hlásí Windows zvuk jako mono 96 kHz, i když je to ve skutečnosti stereo 48 kHz. Program to opravuje. Se skutečnou kazetou ještě není ověřené, jestli není prohozená levá a pravá strana.
- H.265 ve Full HD potřebuje rychlejší procesor.

## Stavba instalačky

```
py sestavit.py
```

Vznikne `instalacka/VHS-nahravac-Setup.exe` (asi 860 MB) se vším uvnitř a `VHS-nahravac-aktualizace.exe` (asi 0,2 MB), aktualizace, která patří do vydání na GitHubu. Číslo verze je v `aktualizace.py`. `python test_vhs.py` zkontroluje odřezávání okrajů.

| Soubor | Co v něm je |
|---|---|
| `nahravac.pyw` | okno programu |
| `vhs.py` | grabber, nahrávání, rozbor obrazu, ukládání |
| `ai.py`, `popisky.json` | AI, která hlídá obraz a čte titulky |
| `zvuk.py` | ukazatel zvuku a poslech |
| `aktualizace.py` | aktualizace z GitHubu |
| `instalator/`, `sestavit.py` | instalačka a její stavba |

## Použité cizí části

[FFmpeg](https://ffmpeg.org/) (sestavení pod GPLv3 z [gyan.dev](https://www.gyan.dev/ffmpeg/builds/)), [CLIP](https://huggingface.co/Xenova/clip-vit-base-patch32), [EasyOCR](https://github.com/JaidedAI/EasyOCR), [ONNX Runtime](https://onnxruntime.ai/), [PyTorch](https://pytorch.org/) a další knihovny Pythonu ze souboru `requirements.txt`. Každá má svou vlastní licenci.

## Licence programu

[MIT](LICENSE)
