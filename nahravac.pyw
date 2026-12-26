"""Okno VHS nahrávače."""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

import aktualizace
import vhs
import zvuk

CONFIG = Path.home() / ".vhs-nahravac.json"
NO_AUDIO = "(bez zvuku)"
WELCOME = "Vlož kazetu, zapni hlídání a pusť video. Zbytek udělám."
BG, PANEL, FG, DIM, RED, GREEN, AMBER = (
    "#16181d", "#22252c", "#eceef2", "#9aa1ad", "#e5484d", "#46a758", "#f0a020")
SEES = {"obraz": "vidím normální záběr", "zrneni": "vidím zrnění",
        "prazdno": "vidím prázdnou obrazovku", "zamrzlo": "obraz zamrzl"}


def clock(t):
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02}:{t % 60:02}"


class App:
    def __init__(self, root):
        self.root, self.rec, self.q = root, None, queue.Queue()
        self.viewer = self.viewing = None            # živý náhled, když se nenahrává
        self.busy = False                            # zařízení drží nahrávání
        self.trouble = False
        self.offer = None                            # novější verze na GitHubu
        self.known, self.looked, self.views = vhs.Part(), vhs.Part(), 0     # tvar náhledu
        self.countdown = None
        self.title_edited = False
        root.title("VHS nahrávač")
        root.configure(bg=BG)
        root.resizable(False, False)
        self.style()
        cfg = {}
        try:
            cfg = json.loads(CONFIG.read_text("utf-8"))
        except (OSError, ValueError):
            pass
        s = lambda k, d: tk.StringVar(value=str(cfg.get(k, d)))
        b = lambda k: tk.BooleanVar(value=cfg.get(k, True))
        self.video, self.audio = s("video", ""), s("audio", "")
        self.folder = s("folder", Path.home() / "Videos" / "VHS")
        self.limit, self.maxlen = s("limit", 30), s("max", 300)
        self.quality, self.codec = s("quality", "Vyvážená"), s("codec", "H.264")
        if self.quality.get() not in vhs.QUALITY:
            self.quality.set("Vyvážená")
        if self.codec.get() not in vhs.CODECS:
            self.codec.set("H.264")
        self.denoise = b("denoise")
        self.title_on, self.deint = b("title_on"), b("deint")
        self.ai_start, self.ai_stop, self.next = b("ai_start"), b("ai_stop"), b("next")
        self.wide = tk.BooleanVar(value=False)       # platí pro kazetu, proto se neukládá
        self.name = tk.StringVar()
        self.listen = tk.BooleanVar(value=False)     # po spuštění je vždy ticho
        self.volume = tk.DoubleVar(value=cfg.get("volume", 70))
        self.monitor = zvuk.Monitor()
        self.monitor.volume = self.volume.get() / 100
        self.last_frame = 0.0

        f = ttk.Frame(root, padding=14)
        f.grid()
        top = ttk.Frame(f)
        top.grid(row=0, column=0, sticky="we")
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="VHS nahrávač", font=("", 13, "bold")).grid(row=0, column=0, sticky="w")
        self.badge = tk.Label(top, bg=PANEL, fg=DIM, padx=10, pady=3, font=("", 10, "bold"))
        self.badge.grid(row=0, column=2)
        self.link = tk.Label(top, bg=BG, font=("", 10))
        self.link.grid(row=0, column=1, padx=(0, 12))
        self.connected(None)
        # na menších obrazovkách menší náhled, aby se vešla i tlačítka
        low = root.winfo_screenheight() / (root.winfo_fpixels("1i") / 96) < 900
        self.pw, self.ph = (480, 270) if low else (640, 360)
        self.black = tk.PhotoImage(width=self.pw, height=self.ph)
        self.black.put("black", to=(0, 0, self.pw, self.ph))
        self.preview = tk.Label(f, image=self.black, bd=0)
        self.preview.grid(row=1, column=0, pady=(10, 0))
        self.ai_line = tk.Label(f, bg=PANEL, fg=FG, anchor="w", justify="left", padx=12, pady=8,
                                wraplength=self.pw - 25, font=("", 11))
        self.ai_line.grid(row=2, column=0, sticky="we", pady=(10, 0))

        self.build_mixer(f)
        name = ttk.Frame(f)
        name.grid(row=4, column=0, sticky="we", pady=(10, 4))
        name.columnconfigure(1, weight=1)
        ttk.Label(name, text="Název videa").grid(row=0, column=0, padx=(0, 8))
        self.name_box = ttk.Entry(name, textvariable=self.name)
        self.name_box.grid(row=0, column=1, sticky="we")
        self.name_box.bind("<KeyRelease>", self.edited)

        # nastavení je vidět v klidu (vedle náhledu, ať se okno vejde na výšku), deník při hlídání
        self.panel = ttk.Frame(f)
        self.panel.grid(row=1, column=1, rowspan=8, sticky="n", padx=(18, 0), pady=(10, 0))
        self.panel.columnconfigure(1, weight=1)
        self.build_settings(self.panel)
        self.journal = tk.Text(f, height=3 if low else 7, width=62, bg=PANEL, fg=FG, bd=0, padx=12, pady=8,
                               state="disabled", highlightthickness=0, wrap="word", font=("", 10))
        self.journal.grid(row=6, column=0, sticky="we", pady=(4, 0))

        perms = ttk.Frame(f)
        perms.grid(row=7, column=0, sticky="we", pady=8)
        for text, var in (("AI smí sama spustit nahrávání", self.ai_start),
                          ("AI smí sama zastavit", self.ai_stop),
                          ("Potom hlídat dál (další část i kazeta)", self.next),
                          ("Roztáhnout na šířku (když jsou lidé úzcí a vytáhlí)", self.wide)):
            ttk.Checkbutton(perms, text=text, variable=var, command=self.permissions).pack(anchor="w")

        buttons = ttk.Frame(f)
        buttons.grid(row=8, column=0, sticky="we")
        buttons.columnconfigure((0, 1), weight=1, uniform="b")
        self.b1 = ttk.Button(buttons, style="Main.TButton")
        self.b1.grid(row=0, column=0, sticky="we", padx=(0, 4))
        self.b2 = ttk.Button(buttons)
        self.b2.grid(row=0, column=1, sticky="we", padx=(4, 0))

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.idle(WELCOME)
        self.refresh()
        self.poll()
        self.draw_levels()
        threading.Thread(target=self.watch_devices, daemon=True).start()

    def style(self):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor="#3a3f4a",
                     lightcolor=PANEL, darkcolor=PANEL, arrowcolor=FG, insertcolor=FG,
                     troughcolor=PANEL)
        st.configure("TButton", background="#343945", padding=9, relief="flat")
        st.map("TButton", background=[("disabled", PANEL), ("active", "#434a59")],
               foreground=[("disabled", "#666c78")])
        st.configure("Main.TButton", background=RED, foreground="white")
        st.map("Main.TButton", background=[("disabled", PANEL), ("active", "#f05b60")])
        st.map("TCheckbutton", background=[("active", BG)],
               indicatorcolor=[("selected", GREEN), ("!selected", PANEL)])
        for w in ("TCombobox", "TEntry", "TSpinbox"):
            st.map(w, fieldbackground=[("readonly", PANEL), ("disabled", BG)],
                   foreground=[("readonly", FG)], selectbackground=[("readonly", PANEL)],
                   selectforeground=[("readonly", FG)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)

    def build_mixer(self, f):
        m = ttk.Frame(f)
        m.grid(row=3, column=0, sticky="we", pady=(10, 0))
        m.columnconfigure(0, weight=1)
        self.meter = tk.Canvas(m, height=30, width=200, bg=BG, highlightthickness=0)
        self.meter.grid(row=0, column=0, sticky="we", padx=(0, 12))
        ttk.Checkbutton(m, text="Poslech", variable=self.listen,
                        command=self.toggle_listen).grid(row=0, column=1)
        ttk.Scale(m, from_=0, to=100, length=90, variable=self.volume,
                  command=self.set_volume).grid(row=0, column=2, padx=(8, 0))

    def draw_levels(self):
        """Ukazatel jako v OBS: zelená, žlutá, červená = přebuzeno."""
        c, width = self.meter, self.meter.winfo_width()
        c.delete("all")
        for i, (label, db) in enumerate(zip("LP", self.monitor.current())):
            y = 3 + i * 14
            c.create_text(2, y + 5, text=label, fill=DIM, anchor="w", font=("", 8))
            x = lambda d: 16 + (width - 16) * max(0, min(1, (d + 60) / 60))
            c.create_rectangle(16, y, width, y + 10, fill=PANEL, width=0)
            for a, b, color in ((-60, -20, GREEN), (-20, -6, AMBER), (-6, 0, RED)):
                if db > a:
                    c.create_rectangle(x(a), y, x(min(b, db)), y + 10, fill=color, width=0)
        self.root.after(80, self.draw_levels)

    def toggle_listen(self):
        try:
            self.monitor.listen(self.listen.get())
        except Exception as e:
            self.listen.set(False)
            messagebox.showerror("VHS nahrávač", "Poslech nejde zapnout, nahrávání to ale "
                                                 f"neovlivní.\n\n{e}")

    def set_volume(self, _value):
        self.monitor.volume = self.volume.get() / 100

    def build_settings(self, f):
        def row(r, label, widget, extra=None):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            widget.grid(row=r, column=1, sticky="we", columnspan=1 if extra else 2, padx=(8, 0))
            if extra:
                extra.grid(row=r, column=2, padx=(6, 0), sticky="we")
        small = dict(padding=3)
        ttk.Style().configure("Small.TButton", **small)
        self.vbox = ttk.Combobox(f, textvariable=self.video, state="readonly")
        self.abox = ttk.Combobox(f, textvariable=self.audio, state="readonly")
        for box in (self.vbox, self.abox):
            box.bind("<<ComboboxSelected>>", self.reselect)
        row(0, "Obraz", self.vbox,
            ttk.Button(f, text="Obnovit", style="Small.TButton", command=self.refresh))
        row(1, "Zvuk", self.abox)
        row(2, "Ukládat do", ttk.Entry(f, textvariable=self.folder),
            ttk.Button(f, text="Vybrat…", style="Small.TButton", command=self.pick))
        row(3, "Ukončit video po (s bez obrazu)",
            ttk.Spinbox(f, from_=15, to=1800, increment=15, textvariable=self.limit))
        row(4, "Nejdéle (minut)",
            ttk.Spinbox(f, from_=10, to=600, increment=10, textvariable=self.maxlen))
        self.size = ttk.Label(f, foreground=DIM)
        for r, label, var, values in ((5, "Kvalita", self.quality, list(vhs.QUALITY)),
                                      (6, "Kodek", self.codec, vhs.CODECS)):
            box = ttk.Combobox(f, textvariable=var, state="readonly", values=values)
            row(r, label, box)
            box.bind("<<ComboboxSelected>>", self.show_size)
        self.size.grid(row=7, column=1, columnspan=2, sticky="w", padx=(8, 0))
        self.show_size()
        ttk.Checkbutton(f, text="Vyhladit šum (hezčí obraz, menší soubor)",
                        variable=self.denoise).grid(row=8, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(f, text="Pojmenovat podle titulku", variable=self.title_on).grid(
            row=9, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(f, text="Odstranit prokládání (vodorovné „hřebínky“)",
                        variable=self.deint).grid(row=10, column=0, columnspan=3, sticky="w")
        self.version = ttk.Button(f, text=f"Verze {aktualizace.VERSION}", command=self.upgrade)
        if aktualizace.INSTALLED:
            self.version.grid(row=11, column=0, columnspan=3, sticky="w", pady=(14, 0))
            threading.Thread(target=self.look, args=(False,), daemon=True).start()

    # ------------------------------------------------------------ aktualizace

    def look(self, clicked):
        """Ve vlákně: je na GitHubu nová verze? Bez kliknutí mlčí, i když nejde internet."""
        offer, text = None, f"Máš nejnovější verzi {aktualizace.VERSION}."
        try:
            offer = aktualizace.newer()
        except Exception:
            text = "GitHub teď neodpovídá. Zkontroluj internet a zkus to znovu."
        if offer:
            text = f"Je tu nová verze {offer[0]}. Klikni na Aktualizovat, nastavení ti zůstane."
        self.q.put(dict(offer=offer, text=text if offer or clicked else ""))

    def fetch(self, offer):
        """Ve vlákně: stáhne novou verzi."""
        try:
            self.q.put(dict(ready=aktualizace.fetch(*offer[1:])))
        except Exception as e:
            self.q.put(dict(offer=offer, text=f"Stažení se nepovedlo: {e}"))

    def upgrade(self):
        self.version.config(state="disabled")
        if self.offer:
            self.say(f"Stahuju verzi {self.offer[0]} z GitHubu…")
            threading.Thread(target=self.fetch, args=(self.offer,), daemon=True).start()
        else:
            self.say("Dívám se na GitHub, jestli není nová verze…")
            threading.Thread(target=self.look, args=(True,), daemon=True).start()

    def show_size(self, _event=None):
        gb = vhs.gb_per_hour(self.quality.get(), self.codec.get())
        note = "přehraje se všude" if self.codec.get() == "H.264" else "chce silnější počítač"
        self.size.config(text=f"zhruba do {gb:.1f} GB za hodinu, {note}".replace(".", ","))

    # ------------------------------------------------------------ zařízení a nastavení

    def connected(self, on):
        self.is_connected = on
        text, color = {True: ("připojeno", GREEN), False: ("odpojeno", RED),
                       None: ("zjišťuji…", DIM)}[on]
        self.link.config(text=f"● {text}", fg=color)

    def watch_devices(self):
        """Když neběží náhled ani nahrávání, každé 3 s zjistí, co je zapojené."""
        while True:
            time.sleep(3)
            if not self.busy and not (self.viewer and self.viewer.alive):
                try:
                    self.q.put(dict(devices=vhs.list_devices()))
                except Exception:
                    pass

    def refresh(self):
        try:
            self.set_devices(*vhs.list_devices())
        except Exception as e:
            self.set_devices([], [])
            self.say(f"Zařízení nelze načíst: {e}", RED)

    def set_devices(self, v, a):
        self.vbox["values"], self.abox["values"] = v, [NO_AUDIO, *a]
        # vybrané zařízení se nemění, ani když je zrovna odpojené; bez grabberu zůstane prázdno
        if not self.video.get():
            self.video.set(vhs.find_grabber(v))
        if not self.audio.get() and self.video.get() in v:
            self.audio.set(vhs.find_grabber(a))
        if not self.video.get() and not self.trouble:
            self.trouble = True
            self.say("Připoj grabber, nebo vyber zařízení v poli Obraz.", AMBER)
        self.connected(bool(self.video.get()) and self.video.get() in v
                       or bool(os.environ.get("VHS_TEST_SOUBOR")))
        self.watch()

    def test_input(self):
        test = os.environ.get("VHS_TEST_SOUBOR")
        return ["-re", "-i", test] if test else []

    def watch(self, _event=None):
        """Drží živý náhled vybraného zařízení, když ho nemá nahrávání."""
        chosen = self.video.get(), self.audio.get()
        if self.viewer and self.viewer.alive and chosen == self.viewing:
            return
        if self.viewer:
            if not self.viewer.alive and not self.viewer.seen and not self.rec:
                self.trouble = True
                self.say("Grabber je připojený, ale obraz nejde otevřít. "
                         "Nepoužívá ho jiný program?", AMBER)
            self.viewer.stop()
            self.viewer = None
        if self.busy or not self.is_connected:
            return
        audio = "" if chosen[1] == NO_AUDIO else chosen[1]
        test = self.test_input()
        self.viewing, self.last_frame = chosen, time.monotonic()
        self.viewer = vhs.Viewer([test] if test else vhs.device_inputs(chosen[0], audio),
                                 lambda data: self.q.put(dict(view=data)),
                                 self.monitor.url if audio or test else "")

    def reselect(self, _event):
        self.connected(self.video.get() in self.vbox["values"])
        self.watch()

    def pick(self):
        d = filedialog.askdirectory(initialdir=self.folder.get())
        if d:
            self.folder.set(d)

    def save_config(self):
        keys = dict(video=self.video, audio=self.audio, folder=self.folder, limit=self.limit,
                    max=self.maxlen, title_on=self.title_on, deint=self.deint, quality=self.quality,
                    codec=self.codec, denoise=self.denoise, volume=self.volume,
                    ai_start=self.ai_start, ai_stop=self.ai_stop, next=self.next)
        try:
            CONFIG.write_text(json.dumps({k: v.get() for k, v in keys.items()},
                                         ensure_ascii=False), "utf-8")
        except OSError:
            pass

    def permissions(self):
        if self.rec:
            s = self.rec.s
            s.ai_start, s.ai_stop, s.next_tape, s.wide = (
                self.ai_start.get(), self.ai_stop.get(), self.next.get(), self.wide.get())
        self.save_config()

    # ------------------------------------------------------------ ovládání

    def begin(self, manual=False):
        try:
            limit, maxlen = max(15, int(self.limit.get())), max(1, int(self.maxlen.get()))
        except ValueError:
            messagebox.showerror("VHS nahrávač", "Časy musí být celá čísla.")
            return
        test = self.test_input()
        if not self.video.get() and not test:
            messagebox.showerror("VHS nahrávač", "Není vybrané zařízení pro obraz.")
            return
        self.refresh()
        if not self.is_connected:
            messagebox.showerror("VHS nahrávač", f"Zařízení „{self.video.get()}“ není připojené. "
                                 "Zapoj USB, nebo vyber jiné.")
            return
        if not self.audio.get() and not test:
            messagebox.showerror("VHS nahrávač", "Vyber zvuk z grabberu. Když ho nahrát nechceš, "
                                 f"vyber {NO_AUDIO}.")
            return
        self.save_config()
        audio = self.audio.get()
        s = vhs.Settings(
            folder=Path(self.folder.get()), video=self.video.get(),
            audio="" if audio == NO_AUDIO else audio, limit=limit, max_minutes=maxlen,
            deinterlace=self.deint.get(), quality=self.quality.get(),
            codec=self.codec.get(), denoise=self.denoise.get(), read_title=self.title_on.get(), manual=manual,
            ai_start=self.ai_start.get(), ai_stop=self.ai_stop.get(), next_tape=self.next.get(),
            wide=self.wide.get(),
            monitor_url=self.monitor.url,
            test_input=test)
        self.last_frame = 0.0
        self.busy = True
        self.rec = vhs.Recorder(s, lambda **kw: self.q.put(kw))
        self.clear_name()
        if manual:
            self.name.set("")
        self.panel.grid_remove()
        self.preview.config(image=self.black)
        self.journal.config(state="normal")
        self.journal.delete("1.0", "end")
        self.journal.config(state="disabled")
        self.journal.grid()
        self.say("Otevírám zařízení…")
        self.set_buttons("Vypnout hlídání", self.rec.stop, "Nahrávat hned", self.rec.start_now)
        viewer, self.viewer = self.viewer, None
        threading.Thread(target=self.work, args=(self.rec, viewer)).start()

    def work(self, rec, viewer):
        try:
            if viewer:
                viewer.stop()        # uvolní zařízení pro nahrávání
            self.q.put(dict(done=rec.run()))
        except Exception as e:
            self.q.put(dict(done=[], error=str(e)))

    def edited(self, _event):
        if self.rec:
            self.title_edited = True
            self.rec.part.user_title = self.name.get()

    def clear_name(self):
        self.title_edited = False
        self.name.set("")

    def set_buttons(self, t1, c1, t2=None, c2=None):
        self.b1.config(text=t1, command=c1, state="normal" if c1 else "disabled")
        self.b2.config(text=t2 or "", command=c2 or (lambda: None),
                       state="normal" if c2 else "disabled")

    def say(self, text, color=FG):
        self.ai_line.config(text=text, fg=color)

    def idle(self, text, color=FG):
        self.badge.config(text="PŘIPRAVENO", fg=DIM, bg=PANEL)
        self.journal.grid_remove()
        self.panel.grid()
        self.say(text, color)
        self.set_buttons("Zapnout hlídání", self.begin, "Nahrát ručně", lambda: self.begin(True))

    def note(self, t, text):
        self.journal.config(state="normal")
        self.journal.insert("end", f"{clock(t)}   {text}\n")
        self.journal.see("end")
        self.journal.config(state="disabled")

    # ------------------------------------------------------------ zobrazování

    def poll(self):
        last = view = None
        while not self.q.empty():
            m = self.q.get()
            if "devices" in m:
                if not self.busy:
                    self.set_devices(*m["devices"])
                continue
            if "view" in m:
                view = m["view"]
                continue
            if "seconds" in m:
                last = m
                continue
            if "event" in m:
                self.note(*m["event"])
                continue
            if "offer" in m:
                self.offer = m["offer"]
                self.version.config(state="normal", text=f"Aktualizovat na {self.offer[0]}"
                                    if self.offer else f"Verze {aktualizace.VERSION}")
                if m["text"] and not self.rec:
                    self.say(m["text"], AMBER if self.offer else FG)
                continue
            if "ready" in m:
                self.version.config(state="normal")
                if self.rec:         # nahrávání má přednost, tlačítko zůstane
                    continue
                try:
                    aktualizace.start(m["ready"])
                except OSError as e:
                    self.say(f"Aktualizace se nespustila: {e}", RED)
                    continue
                self.close()
                return
            last = None
            if "done" in m:
                self.finish(m)
            elif "saved" in m:
                self.note(0, f"uloženo: {m['saved'].name}")
                self.root.bell()
            elif "reconnecting" in m:
                self.last_frame = 0.0
                self.connected(False)
                self.preview.config(image=self.black)
                self.badge.config(text="VÝPADEK", fg="white", bg=RED)
                self.say("Zařízení neposílá obraz. Zkontroluj USB, zkouším to znovu.", RED)
                self.set_buttons("Vypnout hlídání", self.rec.stop)
            elif "closed" in m:
                self.clear_name()
            else:
                self.badge.config(text="UKLÁDÁM", fg="black", bg=AMBER)
                self.say("Ukládám video a dočítám titulek…")
                self.set_buttons("Ukládám…", None)
                if m["free"]:
                    self.busy = False
                    self.watch()
        if view:
            self.last_frame = time.monotonic()
            self.show_view(view)
            if self.trouble:
                self.trouble = False
                self.say(WELCOME)
        if last and self.rec:
            self.show(last)
        if self.viewer and time.monotonic() - self.last_frame > 5:   # odpojené USB
            self.viewer.stop()
            self.viewer = None
            self.connected(False)
            self.preview.config(image=self.black)
        if self.busy and self.last_frame:
            self.connected(time.monotonic() - self.last_frame < 3)
        self.root.after(50, self.poll)

    def show_view(self, data):
        """Ukáže obraz oříznutý a v tom tvaru, v jakém bude uložené video."""
        im = Image.frombytes("RGB", (2 * vhs.W, 2 * vhs.H), data)
        if self.busy:
            part = self.rec.part
        else:
            part = self.looked
            self.views += 1
            if self.views % vhs.VIEW == 0:
                part.look(np.asarray(im))
        if part.seen >= vhs.ENOUGH:      # do té doby platí poslední známý tvar
            self.known = part
            if not self.busy:            # v klidu se kazeta může vyměnit, zkoumá se znovu
                self.looked = vhs.Part()
        left, top, right, bottom, shape = vhs.picture_shape(self.known, self.wide.get())
        w = min(self.pw, round(self.ph * shape))
        h = round(w / shape)
        box = Image.new("RGB", (self.pw, self.ph))
        box.paste(im.resize((w, h), box=(left, top, im.width - right, im.height - bottom)),
                  ((self.pw - w) // 2, (self.ph - h) // 2))
        self.img = ImageTk.PhotoImage(box)
        self.preview.config(image=self.img)

    def show(self, m):
        if not self.title_edited and self.focus() is not self.name_box:
            self.name.set(m["title"])
        elif not self.title_edited and m["title"] and not self.name.get():
            self.name.set(m["title"])

        if m["ai_error"]:
            sees = "AI neběží, hlídám podle pravidel"
        elif not m["ai"]:
            sees = "AI se probouzí"
        else:
            state, p = m["ai"]
            sure = p if state == "obraz" else 1 - p
            sees = f"AI: {SEES[state]} ({sure * 100:.0f} %)"
        sound = f"zvuk {m['db']:.0f} dB" if m["db"] > -60 else "ticho"
        rec = self.rec
        if m["saving"]:
            sees = "Předchozí část se ukládá na pozadí. " + sees
        if m["phase"] == "ceka":
            self.badge.config(text="ČEKÁM", fg="black", bg=AMBER)
            if m["picture"] and not self.ai_start.get():
                self.say(f"{sees}. Mám začít nahrávat? Začátek mám schovaný.", AMBER)
            else:
                self.say(f"{sees}. Čekám na obraz.")
            self.set_buttons("Vypnout hlídání", rec.stop, "Nahrávat hned", rec.start_now)
            return
        self.badge.config(text=f"● REC {clock(m['seconds'])}", fg="white", bg=RED)
        left = m["countdown"]
        if left is None:
            self.say(f"{sees}, {sound}.")
            self.set_buttons("Zastavit a uložit", rec.stop)
            return
        if self.ai_stop.get():
            self.say(f"{sees}. Vypadá to na konec, video ukončím za {left:.0f} s.", AMBER)
        else:
            self.say(f"{sees}. Vypadá to na konec. Mám zastavit?", AMBER)
        self.set_buttons("Zastavit hned", rec.stop, "Nahrávat dál", rec.keep_going)

    def focus(self):
        try:
            return self.root.focus_get()
        except KeyError:         # otevřený rozbalovací seznam
            return None

    def finish(self, m):
        self.rec = None
        self.busy = False
        self.clear_name()
        if m.get("error"):
            self.idle(f"Chyba: {m['error']}", RED)
            messagebox.showerror("VHS nahrávač", m["error"])
        elif m["done"]:
            path, reason = m["done"][-1]
            count = f"Uloženo videí: {len(m['done'])}. " if len(m["done"]) > 1 else ""
            self.idle(f"{count}Hotovo ({reason}): {path.name}", GREEN)
        else:
            self.idle("Hlídání je vypnuté, nic se nenahrálo.")
        self.watch()

    def close(self):
        if self.rec:
            messagebox.showinfo("VHS nahrávač", "Nejdřív nahrávání zastav a počkej na uložení.")
        else:
            self.save_config()
            if self.viewer:
                self.viewer.stop()
            self.monitor.close()
            self.root.destroy()


if __name__ == "__main__":
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
        # vlastní ikona na hlavním panelu místo ikony Pythonu
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VHS-nahravac")
    tk_root = tk.Tk()
    if sys.platform == "win32":
        tk_root.iconbitmap(default=str(Path(__file__).with_name("ikona.ico")))
    App(tk_root)
    tk_root.mainloop()
