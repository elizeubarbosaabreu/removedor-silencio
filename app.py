#!/usr/bin/env python3
"""
Removedor de Espacos Silenciosos de Video
Estrategia 100% baseada em ffmpeg (silencedetect) — sem ML, sem torch.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


def ffprobe_duration(path: str) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", path],
        capture_output=True, text=True,
    )
    return float(json.loads(r.stdout)["format"]["duration"])


def detect_silence(video_path: str, noise_db: float = -30, min_dur: float = 0.5):
    """Usa ffmpeg silencedetect. Retorna lista de trechos silenciosos (start, end)."""
    cmd = [
        "ffmpeg", "-i", video_path,
        "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
        "-f", "null", "-",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    silences = []
    starts = []
    for line in r.stderr.splitlines():
        if "silence_start" in line:
            val = line.split("silence_start:")[1].split()[0]
            starts.append(float(val))
        elif "silence_end" in line:
            val = line.split("silence_end:")[1].split()[0]
            end = float(val)
            if starts:
                silences.append((starts.pop(), end))
    return silences


def build_keep_segments(silences, duration, gap_min=0.3):
    """Inverte silencios → retorna trechos de fala (start, end)."""
    keep = []
    prev_end = 0.0
    for s_start, s_end in silences:
        if s_start - prev_end > gap_min:
            keep.append((prev_end, s_start))
        prev_end = s_end
    if duration - prev_end > gap_min:
        keep.append((prev_end, duration))

    if not keep:
        return [(0.0, duration)]

    merged = [keep[0]]
    for s in keep[1:]:
        if s[0] - merged[-1][1] <= gap_min:
            merged[-1] = (merged[-1][0], s[1])
        else:
            merged.append(s)
    return merged


def cut_segments(video_path, output_path, segments, crossfade, progress_cb=None):
    n = len(segments)
    if n == 0:
        return

    tmpdir = tempfile.mkdtemp(prefix="rsil_")
    part_files = []

    for i, (start, end) in enumerate(segments):
        if progress_cb:
            progress_cb(f"Cortando trecho {i+1}/{n}...")
        part = os.path.join(tmpdir, f"p{i:04d}.ts")
        part_files.append(part)
        subprocess.run([
            "ffmpeg", "-y",
            "-ss", f"{start:.3f}",
            "-i", video_path,
            "-t", f"{end - start:.3f}",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-b:a", "128k",
            "-f", "mpegts", part,
        ], capture_output=True, check=True)

    if n == 1:
        subprocess.run([
            "ffmpeg", "-y", "-i", part_files[0], "-c", "copy", output_path,
        ], capture_output=True, check=True)
    elif crossfade > 0 and n > 1:
        if progress_cb:
            progress_cb("Aplicando transicoes...")
        _concat_xfade(part_files, output_path, crossfade, progress_cb)
    else:
        concat = os.path.join(tmpdir, "list.txt")
        with open(concat, "w") as f:
            for p in part_files:
                f.write(f"file '{p}'\n")
        subprocess.run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", concat, "-c", "copy", output_path,
        ], capture_output=True, check=True)

    for p in part_files:
        try:
            os.remove(p)
        except Exception:
            pass
    try:
        os.rmdir(tmpdir)
    except Exception:
        pass


def _concat_xfade(parts, output, xf_dur, progress_cb=None):
    n = len(parts)
    inputs = []
    for p in parts:
        inputs += ["-i", p]

    if n == 2:
        d0 = ffprobe_duration(parts[0])
        off = max(0, d0 - xf_dur)
        fc = (
            f"[0:v][1:v]xfade=transition=fade:duration={xf_dur}:offset={off:.3f}[v];"
            f"[0:a][1:a]acrossfade=d={xf_dur}:c1=tri:c2=tri[a]"
        )
        maps = ["-map", "[v]", "-map", "[a]"]
    else:
        vchain = "[0:v]"
        achain = "[0:a]"
        off_acc = max(0, ffprobe_duration(parts[0]) - xf_dur)

        filters = []
        for i in range(1, n):
            out_v = "[v]" if i == n - 1 else f"[v{i}]"
            out_a = "[a]" if i == n - 1 else f"[a{i}]"
            filters.append(
                f"{vchain}[{i}:v]xfade=transition=fade:duration={xf_dur}:offset={off_acc:.3f}{out_v}"
            )
            filters.append(
                f"{achain}[{i}:a]acrossfade=d={xf_dur}:c1=tri:c2=tri{out_a}"
            )
            vchain = out_v
            achain = out_a
            seg_dur = ffprobe_duration(parts[i])
            off_acc = off_acc + seg_dur - xf_dur

        fc = ";".join(filters)
        maps = ["-map", "[v]", "-map", "[a]"]

    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", fc,
    ] + maps + [
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "128k",
        output,
    ]

    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if progress_cb:
            progress_cb("Transicao falhou, usando concat simples...")
        tmpdir = tempfile.mkdtemp(prefix="rsil_fb_")
        cl = os.path.join(tmpdir, "list.txt")
        with open(cl, "w") as f:
            for p in parts:
                f.write(f"file '{p}'\n")
        subprocess.run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", cl, "-c", "copy", output,
        ], capture_output=True, check=True)
        try:
            os.remove(cl)
            os.rmdir(tmpdir)
        except Exception:
            pass


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("Removedor de Silencio")
        self.root.geometry("700x560")
        self.root.resizable(False, False)
        self.root.configure(bg="#1e1e2e")

        self.video = tk.StringVar()
        self.output = tk.StringVar()
        self.noise_db = tk.DoubleVar(value=-30)
        self.min_silence = tk.DoubleVar(value=0.5)
        self.gap_merge = tk.DoubleVar(value=0.4)
        self.crossfade = tk.DoubleVar(value=0.15)
        self.running = False

        self._ui()

    def _ui(self):
        bg, fg, ac, sf = "#1e1e2e", "#cdd6f4", "#89b4fa", "#313244"
        s = ttk.Style()
        s.theme_use("clam")
        s.configure("TFrame", background=bg)
        s.configure("TLabel", background=bg, foreground=fg, font=("Segoe UI", 10))
        s.configure("TButton", font=("Segoe UI", 10, "bold"), padding=6)
        s.configure("TCheckbutton", background=bg, foreground=fg)
        s.configure("Horizontal.TProgressbar", background=ac, troughcolor=sf)
        s.configure("Title.TLabel", background=bg, foreground=ac,
                     font=("Segoe UI", 16, "bold"))
        s.configure("Sub.TLabel", background=bg, foreground="#585b7a",
                     font=("Segoe UI", 9))

        m = ttk.Frame(self.root, padding=15)
        m.pack(fill="both", expand=True)

        ttk.Label(m, text="Removedor de Silencio", style="Title.TLabel").pack(
            pady=(0, 2))
        ttk.Label(m, text="Usa ffmpeg silencedetect — leve e rapido",
                  style="Sub.TLabel").pack(pady=(0, 12))

        f1 = ttk.Frame(m)
        f1.pack(fill="x", pady=4)
        ttk.Label(f1, text="Video de entrada:").pack(anchor="w")
        r1 = ttk.Frame(f1)
        r1.pack(fill="x")
        ttk.Entry(r1, textvariable=self.video).pack(
            side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(r1, text="Procurar", command=self._browse_in).pack(
            side="right")

        f2 = ttk.Frame(m)
        f2.pack(fill="x", pady=4)
        ttk.Label(f2, text="Saida:").pack(anchor="w")
        r2 = ttk.Frame(f2)
        r2.pack(fill="x")
        ttk.Entry(r2, textvariable=self.output).pack(
            side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(r2, text="Procurar", command=self._browse_out).pack(
            side="right")

        ttk.Separator(m, orient="horizontal").pack(fill="x", pady=8)

        sf2 = ttk.Frame(m)
        sf2.pack(fill="x")
        left = ttk.Frame(sf2)
        left.pack(side="left", fill="x", expand=True, padx=(0, 10))
        right = ttk.Frame(sf2)
        right.pack(side="right", fill="x", expand=True)

        self._slider(left, "Sensibilidade (dB ruido):", self.noise_db,
                     -60, -10, 1, "{:.0f}")
        self._slider(left, "Silencio minimo (s):", self.min_silence,
                     0.1, 3.0, 0.1, "{:.1f}")
        self._slider(right, "Juntar silencios proximos (s):", self.gap_merge,
                     0.0, 2.0, 0.1, "{:.1f}")
        self._slider(right, "Crossfade entre cortes (s):", self.crossfade,
                     0.0, 1.0, 0.05, "{:.2f}")

        ttk.Separator(m, orient="horizontal").pack(fill="x", pady=8)

        self.progress = tk.DoubleVar()
        ttk.Progressbar(m, variable=self.progress, maximum=100,
                        style="Horizontal.TProgressbar").pack(
                            fill="x", pady=(0, 4))
        self.status = ttk.Label(m, text="Pronto")
        self.status.pack(anchor="w")

        bf = ttk.Frame(m)
        bf.pack(fill="x", pady=12)
        self.btn = ttk.Button(bf, text="INICIAR", command=self._run)
        self.btn.pack(side="right", padx=4)
        ttk.Button(bf, text="Visualizar silencios",
                   command=self._preview).pack(side="right", padx=4)

    def _slider(self, parent, label, var, lo, hi, step, fmt):
        f = ttk.Frame(parent)
        f.pack(fill="x", pady=3)
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text=label).pack(side="left")
        val = ttk.Label(top, text=fmt.format(var.get()), width=6)
        val.pack(side="right")
        ttk.Scale(
            f, from_=lo, to=hi, variable=var, orient="horizontal",
            command=lambda v, vl=val, f2=fmt: vl.config(
                text=f2.format(float(v)))
        ).pack(fill="x")

    def _browse_in(self):
        p = filedialog.askopenfilename(filetypes=[
            ("Video", "*.mp4 *.mkv *.avi *.mov *.webm *.flv *.ts"),
            ("Todos", "*.*")])
        if p:
            self.video.set(p)
            if not self.output.get():
                b = Path(p)
                self.output.set(
                    str(b.parent / f"{b.stem}_sem_silencio{b.suffix}"))

    def _browse_out(self):
        p = filedialog.asksaveasfilename(
            defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4"), ("MKV", "*.mkv")])
        if p:
            self.output.set(p)

    def _set(self, txt):
        self.status.config(text=txt)
        self.root.update_idletasks()

    def _pbar(self, v):
        self.progress.set(v)
        self.root.update_idletasks()

    def _preview(self):
        v = self.video.get()
        if not v or not os.path.isfile(v):
            messagebox.showwarning("Aviso", "Selecione um video valido.")
            return

        def job():
            try:
                self.running = True
                self.btn.config(state="disabled")
                dur = ffprobe_duration(v)
                self._set(
                    f"Duracao: {dur:.1f}s — detectando silencios...")
                sil = detect_silence(
                    v, self.noise_db.get(), self.min_silence.get())
                keep = build_keep_segments(sil, dur, self.gap_merge.get())
                total_fala = sum(e - s for s, e in keep)
                rem = dur - total_fala
                pct = rem / dur * 100 if dur else 0
                info = (
                    f"Silencios encontrados: {len(sil)}\n"
                    f"Trechos de fala: {len(keep)}\n\n"
                    f"Duracao original: {dur:.1f}s\n"
                    f"Duracao estimada saida: ~{total_fala:.1f}s\n"
                    f"Silencio removido: {rem:.1f}s ({pct:.0f}%)")
                self.root.after(
                    0, lambda: messagebox.showinfo("Resultado", info))
                self._set("Preview concluido.")
            except Exception as e:
                self.root.after(
                    0, lambda m=str(e): messagebox.showerror("Erro", m))
                self._set(f"Erro: {e}")
            finally:
                self.running = False
                self.root.after(
                    0, lambda: self.btn.config(state="normal"))

        threading.Thread(target=job, daemon=True).start()

    def _run(self):
        v, o = self.video.get(), self.output.get()
        if not v or not os.path.isfile(v):
            messagebox.showwarning("Aviso", "Selecione um video valido.")
            return
        if not o:
            messagebox.showwarning("Aviso", "Defina o arquivo de saida.")
            return
        if self.running:
            return

        def job():
            try:
                self.running = True
                self.root.after(
                    0, lambda: self.btn.config(state="disabled"))
                self._pbar(0)

                dur = ffprobe_duration(v)
                self._set(f"Duracao: {dur:.1f}s")
                self._pbar(5)

                self._set("Detectando silencios com ffmpeg...")
                sil = detect_silence(
                    v, self.noise_db.get(), self.min_silence.get())
                self._pbar(30)

                keep = build_keep_segments(sil, dur, self.gap_merge.get())
                total_fala = sum(e - s for s, e in keep)
                rem_pct = (dur - total_fala) / dur * 100 if dur else 0
                self._set(
                    f"{len(keep)} trechos de fala | "
                    f"{rem_pct:.0f}% silencio removido")
                self._pbar(40)

                self._set("Cortando e juntando...")
                cut_segments(v, o, keep, self.crossfade.get(),
                             progress_cb=lambda m: self._set(m))
                self._pbar(90)

                final = ffprobe_duration(o)
                saved = dur - final
                self._pbar(100)
                self._set(
                    f"Concluido! {dur:.1f}s -> {final:.1f}s "
                    f"(economia {saved:.1f}s)")
                self.root.after(0, lambda: messagebox.showinfo(
                    "Pronto",
                    f"Original: {dur:.1f}s\n"
                    f"Final: {final:.1f}s\n"
                    f"Removido: {saved:.1f}s\n\n{o}"))

            except Exception as e:
                self._set(f"Erro: {e}")
                self.root.after(
                    0, lambda m=str(e): messagebox.showerror("Erro", m))
            finally:
                self.running = False
                self.root.after(
                    0, lambda: self.btn.config(state="normal"))

        threading.Thread(target=job, daemon=True).start()


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
