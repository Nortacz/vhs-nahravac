"""Ukazatel hlasitosti a poslech. Nahrávání na tomhle nezávisí: ffmpeg sem jen posílá
kopii zvuku, a když ji nikdo nečte, prostě se zahodí."""
import socket
import threading
import time
from collections import deque

import numpy as np

RATE = 48000
SILENCE = -90.0


def to_db(x):
    return max(SILENCE, 20 * float(np.log10(max(x, 1e-6))))


class Monitor:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.5)
        self.url = f"udp://127.0.0.1:{self.sock.getsockname()[1]}?pkt_size=1400"
        self.levels = (SILENCE, SILENCE)      # levý, pravý kanál (špičky, dB)
        self.last = 0.0
        self.volume = 0.7
        self.stream = None
        self.buffer = deque()
        self.size = 0
        self.lock = threading.Lock()
        self.alive = True
        threading.Thread(target=self._receive, daemon=True).start()

    def current(self):
        """Hlasitost L/P; po výpadku zvuku spadne na ticho."""
        return self.levels if time.monotonic() - self.last < 1 else (SILENCE, SILENCE)

    def _receive(self):
        peak, count = np.zeros(2), 0
        while self.alive:
            try:
                data = self.sock.recv(65536)
            except OSError:              # i vypršení čekání
                continue
            x = np.frombuffer(data[:len(data) // 4 * 4], "<i2").reshape(-1, 2) / 32768
            peak = np.maximum(peak, np.abs(x).max(axis=0, initial=0))
            count += len(x)
            if count >= RATE // 10:
                self.levels, self.last = (to_db(peak[0]), to_db(peak[1])), time.monotonic()
                peak, count = np.zeros(2), 0
            if self.stream:
                with self.lock:
                    self.buffer.append(x.astype("f4"))
                    self.size += len(x)
                    while self.size > RATE // 2:      # nenabírat zpoždění
                        self.size -= len(self.buffer.popleft())

    def _play(self, out, frames, _time, _status):
        out[:] = 0
        done = 0
        with self.lock:
            while done < frames and self.buffer:
                x = self.buffer.popleft()
                n = min(len(x), frames - done)
                out[done:done + n] = x[:n] * self.volume
                if n < len(x):
                    self.buffer.appendleft(x[n:])
                done += n
                self.size -= n

    def listen(self, on):
        """Zapne / vypne poslech do sluchátek. Při chybě vyhodí výjimku."""
        if self.stream:
            stream, self.stream = self.stream, None
            stream.close()
        with self.lock:
            self.buffer.clear()
            self.size = 0
        if on:
            import sounddevice as sd
            stream = sd.OutputStream(samplerate=RATE, channels=2, dtype="float32",
                                     callback=self._play)
            stream.start()
            self.stream = stream

    def close(self):
        try:
            self.listen(False)
        finally:
            self.alive = False
            self.sock.close()
