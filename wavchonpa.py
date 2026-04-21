import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import wave
import struct
import os
import json
import sys
import subprocess
from pathlib import Path

# tkinterdnd2 が無ければ自動インストール
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _DND_AVAILABLE = True
except ImportError:
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "tkinterdnd2"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        from tkinterdnd2 import TkinterDnD, DND_FILES
        _DND_AVAILABLE = True
    except Exception:
        _DND_AVAILABLE = False


# ============================================================
#  WAV バイナリ処理（音質劣化なし）
# ============================================================

def read_wav_raw(filepath):
    with wave.open(filepath, 'rb') as w:
        params = w.getparams()
        frames = w.readframes(w.getnframes())
    return params, frames


def write_wav_raw(filepath, params, frames):
    with wave.open(filepath, 'wb') as w:
        w.setparams(params)
        w.writeframes(frames)


def combine_wavs(file_list, output_path, manifest_path):
    if not file_list:
        raise ValueError("ファイルが選択されていません")

    base_params, base_frames = read_wav_raw(file_list[0])
    combined_frames = base_frames
    manifest = [{"filename": os.path.basename(file_list[0]), "n_frames": base_params.nframes}]

    for fp in file_list[1:]:
        params, frames = read_wav_raw(fp)
        if (params.nchannels != base_params.nchannels or
                params.sampwidth != base_params.sampwidth or
                params.framerate != base_params.framerate):
            raise ValueError(
                f"フォーマットが一致しません: {os.path.basename(fp)}\n"
                f"期待: ch={base_params.nchannels}, rate={base_params.framerate}, width={base_params.sampwidth}\n"
                f"実際: ch={params.nchannels}, rate={params.framerate}, width={params.sampwidth}"
            )
        combined_frames += frames
        manifest.append({"filename": os.path.basename(fp), "n_frames": params.nframes})

    total_frames = sum(m["n_frames"] for m in manifest)
    out_params = base_params._replace(nframes=total_frames)
    write_wav_raw(output_path, out_params, combined_frames)

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump({
            "params": {
                "nchannels": base_params.nchannels,
                "sampwidth": base_params.sampwidth,
                "framerate": base_params.framerate,
            },
            "files": manifest
        }, f, ensure_ascii=False, indent=2)

    return manifest


def split_wav(input_path, manifest_path, output_dir):
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    params_info = manifest["params"]
    files = manifest["files"]
    _, all_frames = read_wav_raw(input_path)
    sampwidth = params_info["sampwidth"]
    os.makedirs(output_dir, exist_ok=True)

    offset = 0
    written = []
    for entry in files:
        n_frames = entry["n_frames"]
        byte_count = n_frames * sampwidth * params_info["nchannels"]
        chunk = all_frames[offset: offset + byte_count]
        offset += byte_count
        out_path = os.path.join(output_dir, entry["filename"])
        out_params = (
            params_info["nchannels"],
            params_info["sampwidth"],
            params_info["framerate"],
            n_frames,
            "NONE",
            "not compressed"
        )
        write_wav_raw(out_path, out_params, chunk)
        written.append(out_path)

    return written


def collect_wavs_from_drop(raw):
    """tkinterdnd2 のドロップデータ（波カッコ区切り or スペース区切り）からパスを抽出"""
    import re
    # {パス} 形式（スペース含むパス）
    paths = re.findall(r'\{([^}]+)\}', raw)
    # 残りのスペース区切り
    remainder = re.sub(r'\{[^}]+\}', '', raw).strip()
    if remainder:
        paths += [p for p in remainder.split() if p]
    return paths


# ============================================================
#  GUI
# ============================================================

BG      = "#0f0f11"
SURFACE = "#1a1a1f"
SURFACE2= "#242429"
BORDER  = "#2e2e35"
ACCENT  = "#7c6fef"
ACCENT2 = "#a89ff5"
TEXT    = "#e8e6f0"
TEXT2   = "#8b899a"
ERR     = "#e05c5c"

YU  = "Yu Gothic UI"
FONT      = (YU, 10)
FONT_B    = (YU, 10, "bold")
FONT_H    = (YU, 13, "bold")
FONT_MONO = (YU, 9)


class DragListbox(tk.Frame):
    """並び替え＆D&D対応リストボックス"""

    def __init__(self, master, on_drop_paths=None, **kw):
        super().__init__(master, bg=SURFACE2, bd=0, highlightthickness=0)
        self._paths = []
        self._on_drop_paths = on_drop_paths  # callback(list[str])

        sb = tk.Scrollbar(self, bg=SURFACE2, troughcolor=SURFACE2,
                          bd=0, highlightthickness=0, width=12)
        self.lb = tk.Listbox(
            self, bg=SURFACE2, fg=TEXT, selectbackground=ACCENT,
            selectforeground="white", activestyle="none",
            font=FONT, bd=0, highlightthickness=0, relief="flat",
            yscrollcommand=sb.set
        )
        sb.config(command=self.lb.yview)
        sb.pack(side="right", fill="y")
        self.lb.pack(side="left", fill="both", expand=True)

        self.lb.bind("<ButtonPress-1>", self._start_drag)
        self.lb.bind("<B1-Motion>", self._do_drag)
        self._drag_idx = None

        # D&D
        if _DND_AVAILABLE and on_drop_paths:
            self.lb.drop_target_register(DND_FILES)
            self.lb.dnd_bind("<<Drop>>", self._on_dnd_drop)
            self._hint = tk.Label(
                self, text="ここにファイル / フォルダをドロップ",
                bg=SURFACE2, fg=TEXT2, font=FONT
            )
            self._hint.place(relx=0.5, rely=0.5, anchor="center")
            self.lb.bind("<<ListboxSelect>>", lambda e: None)

    def _on_dnd_drop(self, event):
        raw_paths = collect_wavs_from_drop(event.data)
        wavs = []
        for p in raw_paths:
            if os.path.isdir(p):
                wavs += sorted(
                    [os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith(".wav")],
                    key=lambda x: os.path.basename(x).lower()
                )
            elif p.lower().endswith(".wav"):
                wavs.append(p)
        if wavs and self._on_drop_paths:
            self._on_drop_paths(wavs)

    def _start_drag(self, e):
        self._drag_idx = self.lb.nearest(e.y)

    def _do_drag(self, e):
        i = self.lb.nearest(e.y)
        if i != self._drag_idx and 0 <= i < len(self._paths):
            self._paths[self._drag_idx], self._paths[i] = (
                self._paths[i], self._paths[self._drag_idx]
            )
            self._drag_idx = i
            self._refresh()
            self.lb.selection_clear(0, "end")
            self.lb.selection_set(i)

    def _refresh(self):
        self.lb.delete(0, "end")
        for p in self._paths:
            self.lb.insert("end", os.path.basename(p))
        # ヒント表示制御
        if hasattr(self, '_hint'):
            if self._paths:
                self._hint.place_forget()
            else:
                self._hint.place(relx=0.5, rely=0.5, anchor="center")

    def add_files(self, paths):
        for p in paths:
            if p not in self._paths:
                self._paths.append(p)
        self._refresh()

    def remove_selected(self):
        sel = list(self.lb.curselection())
        for i in reversed(sel):
            del self._paths[i]
        self._refresh()

    def clear(self):
        self._paths.clear()
        self._refresh()

    def get_paths(self):
        return list(self._paths)

    def count(self):
        return len(self._paths)


BaseClass = TkinterDnD.Tk if _DND_AVAILABLE else tk.Tk


class App(BaseClass):
    def __init__(self):
        super().__init__()
        self.title("wavちょんぱ")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.minsize(700, 580)

        self._style()
        self._build()
        self.geometry("760x640")

    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab",
                    background=SURFACE2, foreground=TEXT2,
                    padding=[18, 8], font=FONT_B, borderwidth=0)
        s.map("TNotebook.Tab",
              background=[("selected", SURFACE)],
              foreground=[("selected", TEXT)])
        s.configure("TFrame", background=BG)
        s.configure("Accent.TButton",
                    background=ACCENT, foreground="white",
                    font=FONT_B, borderwidth=0, relief="flat", padding=[14, 7])
        s.map("Accent.TButton",
              background=[("active", ACCENT2)])
        s.configure("Sub.TButton",
                    background=SURFACE2, foreground=TEXT2,
                    font=FONT, borderwidth=0, relief="flat", padding=[10, 5])
        s.map("Sub.TButton",
              background=[("active", BORDER)])

    def _label(self, parent, text, **kw):
        kw.setdefault("bg", BG)
        kw.setdefault("fg", TEXT)
        kw.setdefault("font", FONT)
        return tk.Label(parent, text=text, **kw)

    def _section(self, parent, text):
        f = tk.Frame(parent, bg=BG)
        tk.Label(f, text=text, bg=BG, fg=ACCENT2, font=FONT_B).pack(anchor="w")
        tk.Frame(f, bg=BORDER, height=1).pack(fill="x", pady=(3, 8))
        return f

    def _build(self):
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", padx=24, pady=(20, 4))
        tk.Label(header, text="wavちょんぱ",
                 bg=BG, fg=TEXT, font=(YU, 16, "bold")).pack(side="left")
        tk.Label(header, text=" — WAV 結合 / 分割ツール",
                 bg=BG, fg=TEXT2, font=(YU, 11)).pack(side="left", pady=2)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=16, pady=10)

        self._build_combine_tab(nb)
        self._build_split_tab(nb)

        self.status_var = tk.StringVar(value="準備完了")
        bar = tk.Frame(self, bg=SURFACE, height=28)
        bar.pack(fill="x", side="bottom")
        tk.Label(bar, textvariable=self.status_var,
                 bg=SURFACE, fg=TEXT2, font=FONT_MONO,
                 anchor="w", padx=12).pack(fill="x")

    # ---- 結合タブ ----
    def _build_combine_tab(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="  結合  ")
        pad = dict(padx=20)

        hint = "WAVファイルを追加（ドラッグで並び替え可能）"
        if _DND_AVAILABLE:
            hint += "  ／  ファイル・フォルダをここにドロップ可"
        sec1 = self._section(tab, hint)
        sec1.pack(fill="x", **pad, pady=(14, 0))

        list_frame = tk.Frame(tab, bg=SURFACE2,
                              highlightthickness=1,
                              highlightbackground=BORDER)
        list_frame.pack(fill="both", expand=True, padx=20, pady=(0, 6))

        self.combine_list = DragListbox(list_frame, on_drop_paths=self._on_drop)
        self.combine_list.pack(fill="both", expand=True, padx=2, pady=2)

        btn_row = tk.Frame(tab, bg=BG)
        btn_row.pack(fill="x", padx=20, pady=(0, 10))
        ttk.Button(btn_row, text="ファイルを追加",
                   style="Sub.TButton",
                   command=self._add_combine_files).pack(side="left", padx=(0, 6))
        ttk.Button(btn_row, text="フォルダをまとめて追加",
                   style="Sub.TButton",
                   command=self._add_combine_folder).pack(side="left", padx=(0, 6))
        ttk.Button(btn_row, text="選択を削除",
                   style="Sub.TButton",
                   command=self.combine_list.remove_selected).pack(side="left", padx=(0, 6))
        ttk.Button(btn_row, text="すべてクリア",
                   style="Sub.TButton",
                   command=self.combine_list.clear).pack(side="left")

        sec2 = self._section(tab, "出力先")
        sec2.pack(fill="x", **pad, pady=(4, 0))

        out_row = tk.Frame(tab, bg=BG)
        out_row.pack(fill="x", padx=20, pady=(0, 4))
        self.combine_out = tk.StringVar()
        tk.Entry(out_row, textvariable=self.combine_out,
                 bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                 relief="flat", font=FONT, bd=0,
                 highlightthickness=1,
                 highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        ttk.Button(out_row, text="参照",
                   style="Sub.TButton",
                   command=self._browse_combine_out).pack(side="left")

        tk.Label(tab, text="※ マニフェストファイル（.json）が同フォルダに自動保存されます",
                 bg=BG, fg=TEXT2, font=(YU, 9)).pack(anchor="w", padx=20, pady=(0, 8))

        ttk.Button(tab, text="結合実行",
                   style="Accent.TButton",
                   command=self._run_combine).pack(anchor="e", padx=20, pady=(0, 14))

    def _on_drop(self, paths):
        self.combine_list.add_files(paths)
        self._status(f"{len(paths)} ファイルをドロップで追加しました")

    def _add_combine_files(self):
        paths = filedialog.askopenfilenames(
            title="WAVファイルを選択",
            filetypes=[("WAV files", "*.wav"), ("All files", "*.*")]
        )
        if paths:
            self.combine_list.add_files(list(paths))
            self._status(f"{len(paths)} ファイルを追加しました")

    def _add_combine_folder(self):
        folder = filedialog.askdirectory(title="WAVが入ったフォルダを選択")
        if not folder:
            return
        paths = sorted(
            [os.path.join(folder, f) for f in os.listdir(folder)
             if f.lower().endswith(".wav")],
            key=lambda p: os.path.basename(p).lower()
        )
        if not paths:
            messagebox.showinfo("情報", "フォルダ内にWAVファイルが見つかりませんでした")
            return
        self.combine_list.add_files(paths)
        self._status(f"{len(paths)} ファイルをフォルダから追加しました")

    def _browse_combine_out(self):
        p = filedialog.asksaveasfilename(
            title="結合後のWAVを保存",
            defaultextension=".wav",
            filetypes=[("WAV files", "*.wav")]
        )
        if p:
            self.combine_out.set(p)

    def _run_combine(self):
        files = self.combine_list.get_paths()
        if not files:
            messagebox.showerror("エラー", "ファイルが追加されていません")
            return
        out = self.combine_out.get().strip()
        if not out:
            messagebox.showerror("エラー", "出力先ファイルを指定してください")
            return

        manifest_path = str(Path(out).with_suffix(".manifest.json"))
        try:
            self._status("結合中...")
            self.update_idletasks()
            manifest = combine_wavs(files, out, manifest_path)
            total = sum(m["n_frames"] for m in manifest)
            self._status(f"結合完了 — {len(manifest)} ファイル / 合計 {total:,} フレーム")
            messagebox.showinfo(
                "結合完了",
                f"{len(manifest)} ファイルを結合しました。\n\n"
                f"出力: {out}\n"
                f"マニフェスト: {manifest_path}"
            )
        except Exception as e:
            self._status(f"エラー: {e}")
            messagebox.showerror("エラー", str(e))

    # ---- 分割タブ ----
    def _build_split_tab(self, nb):
        tab = tk.Frame(nb, bg=BG)
        nb.add(tab, text="  分割  ")
        pad = dict(padx=20)

        sec1 = self._section(tab, "結合済みWAVファイル")
        sec1.pack(fill="x", **pad, pady=(14, 0))

        row1 = tk.Frame(tab, bg=BG)
        row1.pack(fill="x", padx=20, pady=(0, 10))
        self.split_wav_var = tk.StringVar()
        tk.Entry(row1, textvariable=self.split_wav_var,
                 bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                 relief="flat", font=FONT, bd=0,
                 highlightthickness=1,
                 highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        ttk.Button(row1, text="参照",
                   style="Sub.TButton",
                   command=self._browse_split_wav).pack(side="left")

        sec2 = self._section(tab, "マニフェストファイル（.manifest.json）")
        sec2.pack(fill="x", **pad, pady=(4, 0))

        row2 = tk.Frame(tab, bg=BG)
        row2.pack(fill="x", padx=20, pady=(0, 10))
        self.split_manifest_var = tk.StringVar()
        tk.Entry(row2, textvariable=self.split_manifest_var,
                 bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                 relief="flat", font=FONT, bd=0,
                 highlightthickness=1,
                 highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        ttk.Button(row2, text="参照",
                   style="Sub.TButton",
                   command=self._browse_manifest).pack(side="left")

        sec3 = self._section(tab, "出力フォルダ")
        sec3.pack(fill="x", **pad, pady=(4, 0))

        row3 = tk.Frame(tab, bg=BG)
        row3.pack(fill="x", padx=20, pady=(0, 10))
        self.split_out_var = tk.StringVar()
        tk.Entry(row3, textvariable=self.split_out_var,
                 bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                 relief="flat", font=FONT, bd=0,
                 highlightthickness=1,
                 highlightbackground=BORDER,
                 highlightcolor=ACCENT).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))
        ttk.Button(row3, text="参照",
                   style="Sub.TButton",
                   command=self._browse_split_out).pack(side="left")

        sec4 = self._section(tab, "マニフェスト内容プレビュー")
        sec4.pack(fill="x", **pad, pady=(4, 0))

        preview_frame = tk.Frame(tab, bg=SURFACE2,
                                 highlightthickness=1,
                                 highlightbackground=BORDER)
        preview_frame.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        self.preview_text = tk.Text(
            preview_frame, bg=SURFACE2, fg=TEXT2,
            font=FONT_MONO, bd=0, relief="flat",
            state="disabled", height=6, wrap="none",
            selectbackground=ACCENT
        )
        self.preview_text.pack(fill="both", expand=True, padx=6, pady=4)

        self.split_manifest_var.trace_add("write", self._load_manifest_preview)

        ttk.Button(tab, text="分割実行",
                   style="Accent.TButton",
                   command=self._run_split).pack(anchor="e", padx=20, pady=(0, 14))

    def _browse_split_wav(self):
        p = filedialog.askopenfilename(
            title="結合済みWAVを選択",
            filetypes=[("WAV files", "*.wav"), ("All files", "*.*")]
        )
        if p:
            self.split_wav_var.set(p)
            guess_manifest = str(Path(p).with_suffix(".manifest.json"))
            if os.path.exists(guess_manifest):
                self.split_manifest_var.set(guess_manifest)
            self.split_out_var.set(str(Path(p).parent / "split_output"))

    def _browse_manifest(self):
        p = filedialog.askopenfilename(
            title="マニフェストを選択",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")]
        )
        if p:
            self.split_manifest_var.set(p)

    def _browse_split_out(self):
        p = filedialog.askdirectory(title="出力フォルダを選択")
        if p:
            self.split_out_var.set(p)

    def _load_manifest_preview(self, *_):
        mp = self.split_manifest_var.get().strip()
        self.preview_text.config(state="normal")
        self.preview_text.delete("1.0", "end")
        if mp and os.path.exists(mp):
            try:
                with open(mp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                p = data.get("params", {})
                lines = [
                    f"フォーマット: {p.get('nchannels','-')}ch  "
                    f"{p.get('framerate','-')} Hz  "
                    f"{p.get('sampwidth','-')*8 if p.get('sampwidth') else '-'} bit",
                    f"分割数: {len(data.get('files',[]))} ファイル",
                    ""
                ]
                for i, e in enumerate(data.get("files", []), 1):
                    lines.append(f"  {i:2}. {e['filename']}  ({e['n_frames']:,} frames)")
                self.preview_text.insert("1.0", "\n".join(lines))
            except Exception as ex:
                self.preview_text.insert("1.0", f"読み込みエラー: {ex}")
        self.preview_text.config(state="disabled")

    def _run_split(self):
        wav = self.split_wav_var.get().strip()
        manifest = self.split_manifest_var.get().strip()
        outdir = self.split_out_var.get().strip()

        if not wav:
            messagebox.showerror("エラー", "WAVファイルを指定してください")
            return
        if not manifest:
            messagebox.showerror("エラー", "マニフェストファイルを指定してください")
            return
        if not outdir:
            messagebox.showerror("エラー", "出力フォルダを指定してください")
            return
        if not os.path.exists(wav):
            messagebox.showerror("エラー", f"WAVファイルが見つかりません:\n{wav}")
            return
        if not os.path.exists(manifest):
            messagebox.showerror("エラー", f"マニフェストが見つかりません:\n{manifest}")
            return

        try:
            self._status("分割中...")
            self.update_idletasks()
            written = split_wav(wav, manifest, outdir)
            self._status(f"分割完了 — {len(written)} ファイル出力")
            messagebox.showinfo("分割完了",
                                f"{len(written)} ファイルに分割しました。\n\n出力先: {outdir}")
        except Exception as e:
            self._status(f"エラー: {e}")
            messagebox.showerror("エラー", str(e))

    def _status(self, msg):
        self.status_var.set(msg)
        self.update_idletasks()


if __name__ == "__main__":
    app = App()
    app.mainloop()
