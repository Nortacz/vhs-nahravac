# VHS nahrávač

**English** | [Česky](README.cs.md)

A Windows program that digitises VHS tapes through a USB video grabber. Put the tape in, press play, and it does the rest: it starts recording when the picture appears, reads the title off the screen to name the file, and stops when the tape ends.

The program's own interface is in Czech only.

![Main window while recording](docs/okno.png)

## What it does

- **Live preview** all the time: before, during and after recording, with a sound meter and optional listening.
- **Starts and stops by itself.** A small AI model running on your computer tells a real picture from noise and a blank screen. It can also only suggest and wait for you.
- **Several recordings on one tape** are saved as separate videos.
- **Names the file** after the title shown on screen (Czech and English). You can type your own.
- **Full HD output.** Normal tapes are upscaled to 1440×1080 (4:3). Black borders are cut off, and letterboxed films become 16:9 (1920×1080). A switch fixes tapes where people look too narrow.
- **H.264 or H.265**, three quality levels, deinterlacing and noise reduction.
- **Nothing is lost in a crash.** The recording is written in short pieces and put back together at the next start.
- **Private.** Everything runs on your computer and no video is sent anywhere.

## Which grabber

The program is not tied to one model. It should work with any grabber that Windows shows as a camera and a sound input.

It has been tested with one: a cheap USB grabber with a MacroSilicon MS210x chip, which Windows calls "USB Video" and "USB Digital Audio" (USB ID `534d:0021`). To find the ID of yours, open Device Manager → the device → Properties → Details → Hardware Ids.

## Installing

You need 64-bit Windows 10 or 11.

There is no ready-made installer to download yet; it will come once the program has been tested with a real tape. Until then, download the repository and run `SPUSTIT.bat`. The first start gets Python 3.13 if you have no suitable version, the libraries and about 450 MB of AI models. This needs the [Python install manager](https://www.python.org/downloads/) (the `py` command).

## Updates

The installed program looks at GitHub when it starts. When a new version is out, the button with the version number changes to **Aktualizovat** (Update). Click it and the new version is downloaded, installed and started; settings and videos stay. Only the program itself is downloaded, not the libraries and AI models. It never interrupts a recording.

## Known limits

- An early version. It has been tested with the grabber and with artificial tapes, but not yet with a real VHS tape.
- It asks the grabber for PAL (720×576, 25 fps) first. NTSC has not been tested.
- MS210x grabbers report their sound to Windows as mono 96 kHz, although it is really stereo 48 kHz. The program corrects this. It has not been checked with a real tape that left and right are not swapped.
- H.265 in Full HD needs a fairly fast processor.

## Building the installer

```
py sestavit.py
```

This makes `instalacka/VHS-nahravac-Setup.exe` (about 860 MB) with everything inside, and `VHS-nahravac-aktualizace.exe` (about 0.2 MB), the update that goes to a GitHub release. The version number is in `aktualizace.py`. `python test_vhs.py` checks the cropping logic.

| File | What is in it |
|---|---|
| `nahravac.pyw` | the window |
| `vhs.py` | grabber, recording, picture analysis, saving |
| `ai.py`, `popisky.json` | AI that watches the picture and reads titles |
| `zvuk.py` | sound meter and listening |
| `aktualizace.py` | updates from GitHub |
| `instalator/`, `sestavit.py` | the installer and its build |

## Third-party parts

[FFmpeg](https://ffmpeg.org/) (GPLv3 build from [gyan.dev](https://www.gyan.dev/ffmpeg/builds/)), [CLIP](https://huggingface.co/Xenova/clip-vit-base-patch32), [EasyOCR](https://github.com/JaidedAI/EasyOCR), [ONNX Runtime](https://onnxruntime.ai/), [PyTorch](https://pytorch.org/) and other Python libraries listed in `requirements.txt`. Each keeps its own licence.

## Licence

[MIT](LICENSE)
