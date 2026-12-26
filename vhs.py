"""Jádro VHS nahrávače: nahrávání přes ffmpeg, hlídání konce kazety, čtení titulku."""
import csv
import ctypes
import difflib
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

KEY = 2                          # klíčový snímek (místo pro střih) každé 2 s
W, H, FPS = 360, 288, 2          # zmenšený obraz pro analýzu
VIEW = 5                         # náhled dostává 5× víc snímků než analýza, tedy 10 za sekundu
ENOUGH = 30 * FPS                # tolik světlých snímků stačí k poznání černých okrajů
LIVE_FRAMES = 3 * FPS            # tolik souvislých dobrých snímků = opravdový obraz
QUIET_DB = -45.0
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
MODELS = Path(__file__).with_name("modely")      # AI modely u programu, instalačka je má v sobě


def ffmpeg_exe():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


# ---------------------------------------------------------------- zařízení

def parse_devices(text):
    found = {"video": [], "audio": []}
    for name, kinds in re.findall(r'"([^"]+)" \(([^)]*)\)', text):
        for kind in found:
            if kind in kinds and name not in found[kind]:
                found[kind].append(name)
    return found["video"], found["audio"]


def find_grabber(names):
    """První zařízení, které vypadá jako grabber, nebo "". Webkamera na USB to není."""
    return next((n for n in names if "cam" not in n.lower() and any(
        k in n.lower() for k in ("usb", "av to", "grab", "capture", "easycap"))), "")


def list_devices():
    if sys.platform != "win32":
        return [], []
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-list_devices", "true",
                        "-f", "dshow", "-i", "dummy"],
                       capture_output=True, creationflags=NO_WINDOW)
    return parse_devices(r.stderr.decode("utf-8", "replace"))


# Grabbery s čipem MS2100/MS2106 se hlásí jako mono 96 kHz, ale posílají stereo 48 kHz: vzorky
# levého a pravého kanálu se střídají a první je navíc (stejně to opravuje i jádro Linuxu).
MIXED = ["-sample_rate", "96000", "-channels", "1", "-sample_size", "16"]
UNMIX = ("aeval=if(mod(n\\,2)\\,0*st(0\\,val(0))\\,2*ld(0))|if(mod(n\\,2)\\,0\\,2*val(0))"
         ":c=stereo,aresample=48000:ochl=stereo,")


def is_mixed(audio):
    """Je to zvukový vstup grabberu s čipem MS2100/MS2106?"""
    if sys.platform != "win32":
        return False
    import winreg
    name, desc, path = ("{a45c254e-df1c-4efd-8020-67d146a850e0},2",
                        "{b3f8fa53-0004-438e-9003-51a46e139bfc},6",
                        "{b3f8fa53-0004-438e-9003-51a46e139bfc},2")
    root = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as devices:
        for i in range(winreg.QueryInfoKey(devices)[0]):
            try:
                with winreg.OpenKey(devices, winreg.EnumKey(devices, i) + r"\Properties") as k:
                    get = lambda key: winreg.QueryValueEx(k, key)[0]
                    if f"{get(name)} ({get(desc)})" == audio and "VID_534D&PID_0021" in get(path):
                        return True
            except OSError:          # neúplný záznam po dávno odpojeném zařízení
                pass
    return False


def unmix(inp):
    """Začátek zvukového filtru pro vstup z device_input."""
    return UNMIX if MIXED[0] in inp else ""


def device_input(video, audio, forced_pal):
    args = ["-f", "dshow", "-rtbufsize", "512M"]
    if audio and is_mixed(audio):
        args += MIXED
    if forced_pal:
        args += ["-video_size", "720x576", "-framerate", "25"]
    return args + ["-i", f"video={video}" + (f":audio={audio}" if audio else "")]


def device_inputs(video, audio):
    """Nejdřív PAL, a když ho zařízení neumí, jeho výchozí režim."""
    return [device_input(video, audio, True), device_input(video, audio, False)]


def monitor_output(url, inp):
    return ["-map", "0:a?", "-af", unmix(inp) + "anull", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-f", "s16le", url]


class Viewer:
    """Živý náhled a zvuk, když se nenahrává. Nic neukládá. Před nahráváním se musí zastavit,
    zařízení umí používat jen jeden."""

    def __init__(self, inputs, show, monitor_url):
        self.inputs, self.show, self.url = inputs, show, monitor_url
        self.alive, self.seen, self.process = True, False, None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        size = 2 * W * 2 * H * 3
        for inp in self.inputs:
            if self.seen or not self.alive:
                break
            p = self.process = subprocess.Popen(
                [ffmpeg_exe(), "-hide_banner", "-loglevel", "quiet", *inp, "-map", "0:v",
                 "-vf", f"yadif,fps={FPS * VIEW},scale={2 * W}:{2 * H},format=rgb24",
                 "-f", "rawvideo", "pipe:1", *(monitor_output(self.url, inp) if self.url else [])],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=NO_WINDOW)
            while len(data := p.stdout.read(size)) == size:
                self.seen = True
                if self.alive:
                    self.show(data)
            p.wait()
        self.alive = False

    def stop(self):
        """Vrátí se, až je zařízení volné."""
        self.alive = False
        end = time.monotonic() + 5
        while self.thread.is_alive():
            p = self.process
            try:
                if p and time.monotonic() > end:
                    p.kill()
                elif p:
                    p.stdin.write(b"q")
                    p.stdin.flush()
            except OSError:          # už skončil
                pass
            self.thread.join(0.1)


# ---------------------------------------------------------------- kvalita a kodek

# strop datového toku obrazu [kb/s] a cílová kvalita (crf): H.264, H.265
QUALITY = {"Archivní": ((10000, 18), (6500, 20)),
           "Vyvážená": ((4000, 21), (2600, 23)),
           "Malá": ((2000, 24), (1300, 26))}
CODECS = ["H.264", "H.265"]
AUDIO_KBPS = 160
# Full HD na výšku; VHS je 4:3, černé pruhy po stranách si přidá až přehrávač
FULL_HD = "scale=1440:1080:flags=lanczos:out_color_matrix=bt709"


def gb_per_hour(quality, codec):
    """Nejvyšší možná velikost hodiny videa."""
    return (QUALITY[quality][CODECS.index(codec)][0] + AUDIO_KBPS) * 1000 / 8 * 3600 / 1e9


def encoder(quality, codec):
    rate, crf = QUALITY[quality][CODECS.index(codec)]
    args = ["-crf", str(crf), "-maxrate", f"{rate}k", "-bufsize", f"{2 * rate}k",
            # H.265 s „veryfast“ ve Full HD sotva stíhá naživo
            "-preset", "superfast" if codec == "H.265" else "veryfast", "-pix_fmt", "yuv420p",
            "-force_key_frames", f"expr:gte(t,n_forced*{KEY})"]
    if codec == "H.265":
        return ["-c:v", "libx265", "-x265-params", "open-gop=0:log-level=error", *args]
    return ["-c:v", "libx264", *args]


# ---------------------------------------------------------------- analýza obrazu

def solid_fraction(frame):
    """Jaká část obrazu má jednu barvu (modrá / černá obrazovka)."""
    f = frame.astype(np.int16)
    med = np.median(f.reshape(-1, 3), axis=0)
    return float((np.abs(f - med).max(axis=2) < 28).mean())


def classify(frame, prev):
    """Vrací (stav, podíl jednolité plochy); stav: obraz | prazdno | zrneni | zamrzlo"""
    solid = solid_fraction(frame)
    if solid > 0.93:
        return "prazdno", solid
    if prev is not None:
        a, b = frame.mean(axis=2), prev.mean(axis=2)
        if np.abs(a - b).mean() < 0.05:
            return "zamrzlo", solid
        blocks = a.reshape(8, H // 8, 8, W // 8).mean(axis=(1, 3))
        if a.std() > 6 and b.std() > 6 and blocks.std() < 12:
            corr = ((a - a.mean()) * (b - b.mean())).mean() / (a.std() * b.std())
            if abs(corr) < 0.15:
                return "zrneni", solid
    return "obraz", solid


def edge(lit, seen, limit):
    """Šířka trvale černého okraje od začátku pole; 0 = žádný, nebo podezřele široký."""
    used = np.flatnonzero(lit > seen * 0.02)     # jednotlivé vadné snímky nevadí
    n = int(used[0]) if len(used) else 0
    return n + 2 if 4 <= n <= limit else 0       # +2: rozmazaný přechod


def picture_shape(part, wide):
    """Černé okraje (vlevo, nahoře, vpravo, dole) v bodech analýzy a poměr stran po odříznutí."""
    left = right = top = bottom = 0
    if part.seen >= ENOUGH:
        left, right = (edge(x, part.seen, 2 * W // 10) for x in (part.cols, part.cols[::-1]))
        top, bottom = (edge(x, part.seen, 2 * H // 4) for x in (part.rows, part.rows[::-1]))
    shape = (16 / 9 if wide else 4 / 3) * (1 - (left + right) / (2 * W)) / (1 - (top + bottom) / (2 * H))
    for usual in (4 / 3, 16 / 9):                # malý rozdíl dorovná roztažením
        if abs(shape / usual - 1) < 0.06:
            shape = usual
    return left, top, right, bottom, shape


def picture_fix(part):
    """Filtr, který odřízne černé okraje a srovná tvar; prázdný = obraz je v pořádku."""
    left, top, right, bottom, shape = picture_shape(part, part.wide)
    if not (left or right or top or bottom or part.wide):
        return ""
    w, h = 1 - (left + right) / (2 * W), 1 - (top + bottom) / (2 * H)
    width = min(1920, 1080 * shape)
    return (f"crop=iw*{w:.5f}:ih*{h:.5f}:iw*{left / (2 * W):.5f}:ih*{top / (2 * H):.5f},"
            f"scale={2 * round(width / 2)}:{2 * round(width / shape / 2)}:flags=lanczos,setsar=1")


class TapeWatcher:
    """Pevná pravidla: kde začíná obsah a od kdy není obraz."""

    def __init__(self):
        self.prev = None
        self.n = 0
        self.live_run = 0
        self.start = None        # první skutečný obraz [s]
        self.dead_since = None   # od kdy není obraz [s]
        self.loud_blank = 0
        self.dead_frames = 0
        self.nonempty = deque(maxlen=30 * FPS)
        self.state = "prazdno"

    @property
    def now(self):
        return self.n / FPS

    @property
    def dead(self):
        return 0.0 if self.dead_since is None else self.now - self.dead_since

    @property
    def loud(self):              # obraz prázdný, ale zvuk hraje
        return self.loud_blank > self.dead_frames / 2

    def next_part(self):
        """Předchozí část je uzavřená, hledá se začátek další (čas běží dál)."""
        self.start = self.dead_since = None
        self.live_run = self.dead_frames = self.loud_blank = 0
        self.nonempty.clear()

    def feed(self, frame, db):
        t = self.now
        self.n += 1
        self.state, solid = classify(frame, self.prev)
        self.prev = frame
        if self.state == "obraz":
            self.live_run += 1
            if self.live_run >= LIVE_FRAMES:
                self.dead_since, self.dead_frames, self.loud_blank = None, 0, 0
                if self.start is None:
                    first = t - (LIVE_FRAMES - 1) / FPS
                    # titulek na jednolitém pozadí těsně před obrazem neodřízneme
                    self.start = max(0.0, min([first, *self.nonempty]) - 1)
            return
        self.live_run = 0
        if self.start is None and self.state == "prazdno" and solid < 0.99:
            self.nonempty.append(t)
        if self.dead_since is None:
            self.dead_since = t
        self.dead_frames += 1
        if self.state == "prazdno" and db > QUIET_DB:
            self.loud_blank += 1


# ---------------------------------------------------------------- nahrávání

class RecordingError(RuntimeError):
    pass


@dataclass
class Settings:
    folder: Path
    video: str = ""
    audio: str = ""
    limit: int = 30
    max_minutes: int = 300
    deinterlace: bool = True
    quality: str = "Vyvážená"
    codec: str = "H.264"
    denoise: bool = True
    read_title: bool = True
    ai_start: bool = True        # tyhle tři a wide jde měnit i za běhu
    ai_stop: bool = True
    next_tape: bool = True
    wide: bool = False           # sražený širokoúhlý obraz roztáhnout na 16:9
    manual: bool = False         # „Nahrát ručně“: nečekat na obraz
    monitor_url: str = ""        # kam posílat kopii zvuku pro ukazatel a poslech
    test_input: list = field(default_factory=list)


REASONS = {"end": "konec kazety", "user": "zastaveno ručně", "off": "hlídání vypnuto",
           "max": "maximální délka", "lost": "zařízení přestalo posílat obraz",
           "eof": "zdroj skončil", "wait": "čekání",
           "disk": "dochází místo na disku"}
SEGMENT = 20                     # délka dočasných kousků [s]
RESERVE = 3 * 10**9              # tolik místa na disku vždy zůstane volné
MAX_WAIT = 12 * 3600             # při dlouhém čekání jednou za čas začít nanovo


class Part:
    """Jedno budoucí video."""

    def __init__(self):
        self.start = self.end = None
        self.reason = ""
        self.user_title = None   # název napsaný uživatelem má přednost
        self.title = ""
        self.readings = []
        self.pending = 0         # snímky čekající na přečtení titulku
        self.wide = False
        self.seen = 0            # kolik světlých snímků prošlo a kde v nich nebyla černá
        self.rows, self.cols = np.zeros(2 * H), np.zeros(2 * W)

    def look(self, frame):
        """Sbírá podklady pro odříznutí černých okrajů."""
        # shortcut: prahy jasu jsou odhad, doladit podle skutečné kazety
        light = frame.mean(axis=2)
        if light.mean() > 30:    # tmavá scéna o okrajích nic neřekne
            self.seen += 1
            self.rows += light.mean(axis=1) > 20
            self.cols += light.mean(axis=0) > 20


class Segments:
    """Dočasné kousky nepřetržité nahrávky; maže jen ty, které už nikdo nepotřebuje."""

    def __init__(self, folder):
        self.dir = free_name(folder / f"_rozpracovano {datetime.now():%Y-%m-%d %H-%M-%S}")
        self.dir.mkdir()
        self.lock = threading.Lock()
        self.held = []           # části čekající na uložení
        self.floor = 0.0         # od tohoto času kousky potřebuje běžící nahrávání
        self.disposable = False
        self.closed = False      # ffmpeg skončil, další kousky nepřibudou

    def listing(self):
        try:
            with open(self.dir / "seznam.csv", encoding="utf-8", newline="") as f:
                rows = [(self.dir / r[0], float(r[1]), float(r[2]))
                        for r in csv.reader(f) if len(r) == 3 and r[2]]
        except (OSError, ValueError):
            rows = []
        if self.closed:          # po výpadku poslední kousek v seznamu chybí
            last = max(self.dir.glob("*.ts"), default=None)
            if last and last not in [r[0] for r in rows]:
                a = rows[-1][2] if rows else 0.0
                rows.append((last, a, a + duration(last)))
        return rows

    def clean(self):
        with self.lock:
            for path, a, b in self.listing():
                if b <= self.floor and not any(
                        b > p.start - 2 and (p.end is None or a < p.end) for p in self.held):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass

    def disk_full(self):
        """Hotové video potřebuje na chvíli stejně místa jako jeho kousky."""
        size = sum(f.stat().st_size for f in self.dir.glob("*.ts"))
        return shutil.disk_usage(self.dir).free < size + RESERVE

    def remove_all(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Recorder:
    """ffmpeg nahrává nepřetržitě po malých kouscích. Hotová část se skládá do MP4
    v jiném vlákně, takže další část se nahrává hned a nic mezi nimi nechybí."""

    def __init__(self, settings, status=lambda **kw: None):
        self.s, self.status = settings, status
        self.stop_event = threading.Event()
        self.start_event = threading.Event()
        self.keep_event = threading.Event()
        self.good_input = None
        self.part = Part()
        self.saved, self.failed = [], []
        self.savers = []
        self.too_slow = False
        self.db = -99.0
        self.log = deque(maxlen=30)

    def stop(self):
        self.stop_event.set()

    def start_now(self):
        self.start_event.set()

    def keep_going(self):
        self.keep_event.set()

    def run(self):
        """Vrátí [(soubor, důvod)] všech nahraných částí."""
        self.s.folder.mkdir(parents=True, exist_ok=True)
        hours = ((shutil.disk_usage(self.s.folder).free - RESERVE)
                 / (2e9 * gb_per_hour(self.s.quality, self.s.codec)))
        self.status(event=(0, f"místo na disku stačí zhruba na {max(0, hours):.0f} h videa"))
        # seznam musí vzniknout dřív, než si založíme vlastní složku
        leftovers = sorted(self.s.folder.glob("_rozpracovano *"))
        rescue = threading.Thread(target=self._rescue, args=(leftovers,), daemon=True)
        rescue.start()
        keep_awake(True)
        try:
            why = self._session()
            while why in ("wait", "lost") and not self.stop_event.is_set():
                if why == "lost":
                    why = self._reconnect()
                else:
                    why = self._session()
            for t in (rescue, *self.savers):
                t.join()
        finally:
            keep_awake(False)
        if self.failed:
            raise RecordingError("Část videa se nepodařilo složit. Nahrávka není ztracená, "
                                 "je v této složce:\n" + "\n".join(self.failed))
        return self.saved

    def _reconnect(self):
        """Zařízení vypadlo: zkoušet ho otevřít, dokud se nevrátí nebo to uživatel nevypne."""
        self.status(event=(0, "zařízení vypadlo, zkouším ho znovu připojit"))
        self.s.manual = False
        while not self.stop_event.is_set():
            self.status(reconnecting=True)
            if self.stop_event.wait(3):
                break
            try:
                return self._session()
            except RecordingError:
                pass
        return "off"

    def _rescue(self, folders):
        """Složí nahrávky, které zbyly po pádu programu nebo výpadku proudu."""
        for folder in folders:
            try:
                pieces = sorted(folder.glob("*.ts"))
                newest = max(f.stat().st_mtime for f in [folder, *pieces])
                if time.time() - newest < 60:
                    continue     # nejspíš ji právě používá jiné okno programu
                if pieces:
                    self.status(event=(0, "našla jsem nedokončenou nahrávku, zachraňuji ji"))
                    out = free_name(self.s.folder / f"Obnoveno {folder.name[14:]}.mp4")
                    assemble(pieces, 0, None, out, max(1, (len(pieces) - 1) * SEGMENT))
                    self.status(event=(0, f"zachráněno: {out.name}"))
                shutil.rmtree(folder, ignore_errors=True)
            except Exception as e:   # složka zůstane, zkusí se to příště
                self.status(event=(0, f"nahrávku se zatím nepodařilo zachránit: {e}"))

    def _session(self):
        s = self.s
        inputs = [self.good_input] if self.good_input else [s.test_input] if s.test_input else \
            device_inputs(s.video, s.audio)
        for inp in inputs:
            why = self._attempt(inp)
            if why:
                self.good_input = inp
                return why
        raise RecordingError("Zařízení se nepodařilo otevřít. Není puštěné OBS nebo jiný "
                             "program, který ho používá?\n\n" + "\n".join(list(self.log)[-6:]))

    def _attempt(self, inp):
        s = self.s
        self.log.clear()
        self.db = -99.0
        store = Segments(s.folder)
        pre = "yadif," if s.deinterlace else ""
        smooth = "hqdn3d=3:2:5:4" if s.denoise else "null"
        # prokládaný obraz se musí zvětšovat po půlsnímcích, jinak se „hřebínky“ rozmažou
        full_hd = f"{FULL_HD}:interl={int(not s.deinterlace)},setsar=1"
        cmd = [ffmpeg_exe(), "-hide_banner", "-nostats", "-y", *inp, "-filter_complex",
               f"[0:v]{pre}setdar=4/3,split[r0][a];[r0]{smooth},{full_hd}[rec];"
               f"[a]fps={FPS * VIEW},scale={2 * W}:{2 * H},format=rgb24[an]",
               "-map", "[rec]", "-map", "0:a?",
               *encoder(s.quality, s.codec), "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k"]
        if s.audio or s.test_input:
            cmd += ["-af", unmix(inp) + "aresample=async=1,asetnsamples=12000,astats=metadata=1:reset=1,"
                           "ametadata=print:key=lavfi.astats.Overall.RMS_level"]
        cmd += ["-f", "segment", "-segment_format", "mpegts", "-segment_time", str(SEGMENT),
                "-segment_list", "seznam.csv", "-segment_list_type", "csv", "%06d.ts",
                "-map", "[an]", "-f", "rawvideo", "pipe:1"]
        if s.monitor_url and (s.audio or s.test_input):
            cmd += monitor_output(s.monitor_url, inp)
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, creationflags=NO_WINDOW, cwd=store.dir)
        frames = queue.Queue()
        draining = threading.Event()
        size = 2 * W * 2 * H * 3

        def read_frames():
            while True:
                data = p.stdout.read(size)
                if len(data) < size:
                    frames.put(None)
                    return
                if not draining.is_set():
                    frames.put(data)

        def read_log():
            for line in p.stderr:
                line = line.decode("utf-8", "replace").strip()
                m = re.search(r"RMS_level=(\S+)", line)
                if m:
                    try:
                        self.db = float(m[1])
                    except ValueError:
                        pass
                elif "pts_time" not in line:
                    self.log.append(line)
                    if "too full" in line and not self.too_slow:
                        self.too_slow = True
                        self.status(event=(0, "POZOR: počítač nestíhá, vynechávají se snímky. "
                                              "Zvol H.264 a zavři ostatní programy."))

        threads = [threading.Thread(target=f, daemon=True) for f in (read_frames, read_log)]
        for t in threads:
            t.start()

        from ai import LiveAI
        live = LiveAI(self._event, s.read_title)
        jobs = queue.Queue()
        saver = threading.Thread(target=self._saver, args=(jobs, store, live), daemon=True)
        saver.start()
        self.savers.append(saver)
        w = TapeWatcher()
        self.part = Part()
        why = None
        try:
            why = self._loop(frames, w, live, store, jobs, p)
        finally:
            draining.set()
            try:
                p.stdin.write(b"q")
                p.stdin.close()
            except OSError:          # ffmpeg už skončil sám
                pass
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            for t in threads:
                t.join(5)
            store.closed = True
            # po neočekávané chybě kousky zůstanou a příště se z nich nahrávka obnoví
            store.disposable = bool(why) or w.n == 0
            jobs.put(None)
            if why != "lost":        # po výpadku se hned připojuje znovu, ukládá se vedle
                if why and w.n:
                    self.status(phase="uklada", free=why != "wait")   # po "wait" se zařízení hned otevírá znovu
                saver.join()
        if w.n == 0:
            return why if why == "off" else None
        if why == "eof" and not self.saved and not self.failed:
            raise RecordingError("Zařízení přestalo posílat obraz.")
        return why

    def _event(self, part, t, text):
        self.status(event=(max(0, t - (part.start or 0)), text))

    # ------------------------------------------------ ukládání na pozadí

    def _close_part(self, part, end, why, store, jobs):
        part.end, part.reason, part.wide = end, REASONS[why], self.s.wide
        with store.lock:
            store.held.append(part)
        jobs.put(part)
        self.part = Part()
        self.status(closed=True)

    def _saver(self, jobs, store, live):
        while (part := jobs.get()) is not None:
            try:
                path = self._save(part, store)
            except Exception as e:   # kousky zůstanou na disku
                self.failed.append(str(store.dir))
                self.status(event=(0, f"ukládání se nepovedlo: {e}"))
                continue
            with store.lock:
                store.held.remove(part)
            store.clean()
            end = time.monotonic() + 600
            while part.user_title is None and part.pending and live.want_title \
                    and time.monotonic() < end:
                time.sleep(0.2)
            title = part.title if part.user_title is None else part.user_title
            path = rename(path, title)
            self.saved.append((path, part.reason))
            self.status(saved=path, reason=part.reason)
        live.close()
        if store.disposable and not store.held:
            store.remove_all()

    def _save(self, part, store):
        # počkat, až ffmpeg dopíše kousek, ve kterém část končí
        while not store.closed:
            done = store.listing()
            if part.end is not None and done and done[-1][2] >= part.end:
                break
            time.sleep(0.5)
        start = float(part.start // KEY * KEY)      # střih přesně na klíčovém snímku
        pieces = [x for x in store.listing()
                  if x[2] > start and (part.end is None or x[1] < part.end)]
        if not pieces:
            raise RecordingError("chybí nahraná data")
        length = min(part.end or pieces[-1][2], pieces[-1][2]) - start
        out = free_name(store.dir.parent / f"VHS {datetime.now():%Y-%m-%d %H-%M-%S}.mp4")
        fix = picture_fix(part)
        if fix:
            self._event(part, part.start, "srovnávám okraje a tvar obrazu, uložení potrvá déle")
            fix = ["-vf", fix, *encoder(self.s.quality, self.s.codec)]
        assemble([x[0] for x in pieces], start - pieces[0][1], length, out, fix=fix or [])
        return out

    # ------------------------------------------------ rozhodování

    def _loop(self, frames, w, live, store, jobs, process):
        """Vrací důvod, proč skončilo celé nahrávání."""
        s = self.s
        part = self.part
        if s.manual:
            part.start = 0.0
            self._event(part, 0, "nahrávám na tvůj pokyn")
        self.start_event.clear()
        self.keep_event.clear()
        last = time.monotonic()
        quiet_until = next_title = next_clean = 0.0
        count = 0
        ai_dead_since = None
        announced = asked = ai_told = False

        def finish(why):
            if part.start is not None:
                cut = w.start is not None and w.dead > 5
                self._close_part(part, w.dead_since + 2 if cut else None, why, store, jobs)
            return why

        while True:
            if self.stop_event.is_set():
                return finish("off" if part.start is None else "user")
            try:
                data = frames.get(timeout=0.5)
            except queue.Empty:
                if time.monotonic() - last > 20:
                    return finish("lost")
                continue
            if data is None:
                try:
                    ok = s.test_input and process.wait(5) == 0
                except subprocess.TimeoutExpired:
                    ok = False
                return finish("eof" if ok else "lost")
            last = time.monotonic()
            self.status(view=data)
            count += 1
            if count % VIEW != 1:    # analýze stačí každý pátý
                continue
            full = np.frombuffer(data, np.uint8).reshape(2 * H, 2 * W, 3)
            small = full.reshape(H, 2, W, 2, 3).mean(axis=(1, 3)).astype(np.uint8)
            was_dead = w.dead if w.start is not None else 0
            w.feed(small, self.db)
            now = w.now
            if live.error and not ai_told:
                ai_told = True
                self._event(part, now,
                            f"AI neběží, hlídám jen podle pravidel ({live.error[:80]})")
            live.latest = (now, full)
            ai_no = live.says_no_picture(now)
            if w.state == "obraz" and not ai_no:
                part.look(full)

            # titulek: první 3 minuty od začátku obrazu
            if live.want_title and w.start is not None and w.state == "obraz" \
                    and now - w.start < 180 and now >= next_title:
                live.add_title(part, now, full)
                next_title = now + 1.5

            # ---- začátek
            if part.start is None:
                if self.start_event.is_set():
                    part.start = w.start if w.start is not None else max(0.0, now - 1)
                    self._event(part, now, "nahrávám na tvůj pokyn")
                elif w.start is not None and ai_no is not True \
                        and (ai_no is False or live.error or now - w.start > 15):
                    if s.ai_start:
                        part.start = w.start
                        self._event(part, w.start, "začal obraz, nahrávám")
                    elif not announced:
                        announced = True
                        self._event(part, now, "vidím obraz, čekám na tvoje povolení")
                if part.start is None:
                    if w.start is None and now >= MAX_WAIT:
                        return "wait"
                    if w.start is not None and w.dead > s.limit:
                        w.next_part()        # dohrálo bez povolení
                        part = self.part = Part()
                        announced = False
            self.start_event.clear()

            if now >= next_clean:
                next_clean = now + 5
                store.floor = (part.start if part.start is not None else
                               w.start if w.start is not None else now - 40) - 2
                store.clean()
                if store.disk_full():
                    self._event(part, now, "dochází místo na disku, ukládám a končím")
                    return finish("disk")

            # ---- konec
            countdown = None
            if part.start is not None:
                if was_dead > 5 and w.dead == 0:
                    self._event(part, now, "obraz je zpátky, nahrávám dál")
                    asked = False
                    quiet_until = 0.0
                if ai_no:
                    ai_dead_since = now if ai_dead_since is None else ai_dead_since
                elif ai_no is False:
                    ai_dead_since = None
                if self.keep_event.is_set():
                    quiet_until = now + 600
                    asked = False
                    self._event(part, now, "nahrávám dál, znovu se ozvu za 10 minut")
                if w.start is not None and now >= quiet_until:
                    left = []
                    if w.dead > 0:
                        # AI nesouhlasí nebo hraje zvuk: počkat výrazně déle
                        doubt = 4 if w.loud or ai_no is False else 1
                        left.append(s.limit * doubt - w.dead)
                    if ai_dead_since is not None and w.dead == 0:
                        left.append(s.limit * 2 - (now - ai_dead_since))
                    if left and (w.dead > 5 or ai_dead_since is not None):
                        countdown = max(0, min(left))
                        if countdown == 0 and s.ai_stop:
                            if w.dead == 0:
                                w.dead_since = ai_dead_since
                            if not s.next_tape or s.manual:
                                self._event(part, now, "konec, zastavuji")
                                return finish("end")
                            self._event(part, now, "konec části, ukládám na pozadí a hlídám dál")
                            finish("end")
                            w.next_part()
                            part = self.part
                            ai_dead_since = countdown = None
                            announced = asked = False
                            quiet_until = next_title = 0.0
                        elif countdown == 0 and not asked:
                            asked = True
                            self._event(part, now, "vypadá to na konec, čekám na tebe")
                if part.start is not None and now - part.start >= s.max_minutes * 60:
                    return finish("max")
            self.keep_event.clear()

            verdict = live.verdicts[-1] if live.verdicts else None
            self.status(phase="ceka" if part.start is None else "nahrava",
                        seconds=now - (part.start or 0), db=self.db, state=w.state,
                        ai=verdict and verdict[1:], ai_ready=live.ready, ai_error=live.error,
                        picture=w.start is not None, countdown=countdown, title=part.title,
                        saving=len(store.held))


def keep_awake(on):
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def duration(path):
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)],
                       capture_output=True, creationflags=NO_WINDOW)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr.decode("utf-8", "replace"))
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


def assemble(pieces, skip, length, out, at_least=None, fix=()):
    """Spojí kousky do MP4, obraz překóduje jen kvůli opravě (fix). Při chybě nic nemaže
    a vyhodí výjimku."""
    low = 0x4000 if sys.platform == "win32" else 0      # nižší priorita než nahrávání
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(pieces[0])],
                       capture_output=True, creationflags=NO_WINDOW)
    tag = ["-tag:v", "hvc1"] if b"Video: hevc" in r.stderr else []   # kvůli Applu
    # ffmpeg porovnává i čas dekódování, který je u klíčového snímku o pár snímků dřív;
    # bez rezervy by ho zahodil a chyběly by první 2 s obrazu
    lead = 0.3 if skip > 0.3 else 0
    p = subprocess.Popen([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-n",
                          "-f", "mpegts", "-i", "pipe:0",
                          *(["-ss", f"{skip - lead:.2f}"] if lead else []),
                          *(["-t", f"{length + lead:.2f}"] if length else []), "-map", "0", "-c", "copy",
                          *fix, *tag,
                          "-movflags", "+faststart", str(out)],
                         stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         creationflags=NO_WINDOW | low)
    try:
        for piece in pieces:
            with open(piece, "rb") as f:
                shutil.copyfileobj(f, p.stdin, 1 << 20)
        p.stdin.close()
    except OSError:              # ffmpeg už má celou délku a dál nečte
        pass
    p.wait()
    if p.returncode != 0 or duration(out) < (at_least or length) - 3:
        out.unlink(missing_ok=True)
        raise RecordingError("video se nepodařilo složit (není plný disk?)")


# ---------------------------------------------------------------- titulek

OSD = {"PLAY", "STOP", "REC", "PAUSE", "REW", "FF", "SP", "LP", "EP", "AUTO", "TRACKING",
       "VCR", "VIDEO", "AV", "AV1", "AV2", "HIFI", "HI-FI", "STEREO", "MONO", "NO", "SIGNAL",
       "PAL", "SECAM", "NTSC", "AM", "PM", "VHS", "COUNTER"}


def clean_text(text):
    words = []
    for w in text.split():
        bare = w.strip(".,;|_-*►▶<>[]()").upper()
        if not bare or bare in OSD or re.fullmatch(r"-?\d{1,2}([:.]\d{2}){1,2}", bare):
            continue             # nápisy videa, hodiny, počítadlo
        words.append(w)
    text = " ".join(words)
    is_date = re.search(r"\d{1,2}[./ -]+\d{1,2}[./ -]+\d{2,4}", text)
    letters = sum(c.isalpha() for c in text)
    return text if letters >= 3 or is_date else ""


def pick_title(readings):
    """readings: [(čas, text, jistota, výška písma 0-1, svislá poloha 0-1)]"""
    groups = []
    t0 = readings[0][0] if readings else 0
    for r in readings:
        for g in groups:
            if difflib.SequenceMatcher(None, g[0][1].lower(), r[1].lower()).ratio() > 0.7:
                g.append(r)
                break
        else:
            groups.append([r])

    def score(g):
        conf, height, y = (float(np.mean([r[i] for r in g])) for i in (2, 3, 4))
        return (conf * height * min(len(g), 3)
                * (1 - 0.5 * min(1, (g[0][0] - t0) / 180))       # dřívější má přednost
                * (0.3 if y > 0.75 else 1))       # dole bývají titulky k dialogům

    groups = [g for g in groups if len(g) >= 2]
    return max(max(groups, key=score), key=lambda r: r[2])[1] if groups else ""


_reader = None


def ocr_reader():
    global _reader
    if _reader is None:
        import easyocr
        import torch
        torch.set_num_threads(max(1, min(4, (os.cpu_count() or 2) // 2)))
        MODELS.mkdir(exist_ok=True)
        _reader = easyocr.Reader(["cs", "en"], gpu=False, verbose=False,
                                 model_storage_directory=str(MODELS),
                                 user_network_directory=str(MODELS))
    return _reader


def read_text(img, t):
    """Přečte text z BGR snímku; vrátí řádek pro pick_title, nebo None."""
    if solid_fraction(img) > 0.999:
        return None
    h = img.shape[0]
    boxes = [b for b in ocr_reader().readtext(np.ascontiguousarray(img))
             if b[2] >= 0.4 and not re.fullmatch(r"\W*\d{1,3}\W*", b[1])]   # počítadla
    text = clean_text(" ".join(b[1] for b in boxes))
    if not text:
        return None
    ys = [[pt[1] for pt in b[0]] for b in boxes]
    return (t, text, float(np.mean([b[2] for b in boxes])),
            max(max(y) - min(y) for y in ys) / h, float(np.mean(ys)) / h)


def safe_filename(title):
    title = unicodedata.normalize("NFC", title)
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", title)
    return re.sub(r"\s+", " ", title)[:80].strip(" .-")


def free_name(path):
    n, out = 2, path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


def rename(path, title):
    title = safe_filename(title)
    if not title:
        return path
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", title):
        title = "VHS " + title
    out = free_name(path.with_name(title + path.suffix))
    try:
        os.rename(path, out)
    except OSError:
        return path
    return out
