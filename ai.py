"""Živá AI: každé 2 s posoudí obraz (CLIP) a na začátku kazety čte titulek (EasyOCR)."""
import json
import os
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

import vhs

MODEL = ("Xenova/clip-vit-base-patch32", "onnx/vision_model.onnx",
         "6b7c523703ae26e39be4b03774966f8571c7f523")


def model_path():
    path = vhs.MODELS / MODEL[1]
    if not path.exists():
        from huggingface_hub import hf_hub_download
        hf_hub_download(MODEL[0], MODEL[1], revision=MODEL[2], local_dir=vhs.MODELS)
    return str(path)


class Judge:
    """Porovná snímek s popisky typu „záběr z domácího videa“ / „zrnění“ / „modrá obrazovka“."""

    def __init__(self):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self.net = ort.InferenceSession(model_path(), opts, providers=["CPUExecutionProvider"])
        data = json.loads(Path(__file__).with_name("popisky.json").read_text("utf-8"))
        self.emb, self.labels = np.array(data["emb"], "f4"), np.array(data["stav"])

    def __call__(self, frame):
        """Vrací (stav, pravděpodobnost skutečného obrazu)."""
        from PIL import Image
        x = np.asarray(Image.fromarray(frame).resize((224, 224), Image.BICUBIC), "f4") / 255
        x = (x - [.48145466, .4578275, .40821073]) / [.26862954, .26130258, .27577711]
        e = self.net.run(None, {"pixel_values": x.transpose(2, 0, 1)[None].astype("f4")})[0][0]
        s = 100 * self.emb @ (e / np.linalg.norm(e))
        p = np.exp(s - s.max())
        p /= p.sum()
        probs = {k: float(p[self.labels == k].sum()) for k in ("obraz", "zrneni", "prazdno")}
        if probs["obraz"] > 0.5:
            return "obraz", probs["obraz"]
        return max(("zrneni", "prazdno"), key=probs.get), probs["obraz"]


class LiveAI:
    """Běží ve vlastních vláknech, aby nikdy nebrzdila nahrávání."""

    _judge = None
    _lock = threading.Lock()

    def __init__(self, event, want_title=True):
        self.event, self.want_title = event, want_title
        self.verdicts = deque(maxlen=3)      # (čas, stav, pravděpodobnost)
        self.error = None
        self.ready = False
        self.latest = None
        self.titles = queue.Queue()
        self.alive = True
        self.threads = [threading.Thread(target=self._watch, daemon=True)]
        if want_title:
            self.threads.append(threading.Thread(target=self._read, daemon=True))
        for t in self.threads:
            t.start()

    def close(self):
        self.alive = False

    def add_title(self, part, t, frame):
        if part.pending >= 20:   # pomalý počítač: raději vynechat než nabírat skluz
            return
        part.pending += 1
        self.titles.put((part, t, frame))

    def says_no_picture(self, now):
        """True / False podle většiny posledních posudků, None = AI nemá co říct."""
        fresh = [v for v in self.verdicts if now - v[0] < 12]
        if len(fresh) < 2:
            return None
        return sum(v[1] != "obraz" for v in fresh) > len(fresh) / 2

    def _watch(self):
        low_priority()
        try:
            with LiveAI._lock:
                if LiveAI._judge is None:
                    LiveAI._judge = Judge()
            self.ready = True
            while self.alive:
                item, self.latest = self.latest, None
                if item:
                    self.verdicts.append((item[0], *LiveAI._judge(item[1])))
                time.sleep(1.8 if item else 0.1)
        except Exception as e:
            self.ready, self.error = False, str(e)

    def _read(self):
        low_priority()
        while self.alive:
            try:
                part, t, frame = self.titles.get(timeout=0.3)
            except queue.Empty:
                continue
            try:
                reading = vhs.read_text(frame[:, :, ::-1], t)
                if reading:
                    part.readings.append(reading)
                    title = vhs.safe_filename(vhs.pick_title(part.readings))
                    if title and title != part.title:
                        part.title = title
                        self.event(part, t, f"titulek: {title}")
            except Exception as e:
                self.event(part, t, f"titulek nejde číst: {e}")
                self.want_title = False
                return
            finally:
                part.pending -= 1


def low_priority():
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentThread.restype = ctypes.c_void_p
        k.SetThreadPriority(ctypes.c_void_p(k.GetCurrentThread()), -1)
    elif hasattr(os, "setpriority"):
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)


if __name__ == "__main__":       # volá SPUSTIT.bat: stáhne modely předem
    Judge()
    vhs.ocr_reader()
    print("AI je pripravena.")
