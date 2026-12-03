"""DeskNote - translucent sticky notes for the Windows desktop.

Run: double-click desknote.pyw   (needs Python 3.8+ from python.org; nothing else to install)

View mode  : a plain note. Hover the top bar for  ✎ (edit)  and  ⚙ (appearance).
             Drag anywhere on the top bar to move. Drag the folded corner to resize.
             Click ☐ to tick it. Ctrl+click a link or folder path to open it.
             Double-click the text (or click ✎) to edit.
Edit mode  : toolbars appear on the note (Format / Insert / Note). Click ✔ when done.
Data is saved automatically (every 3 s) to  ~/.desknote/data.json
Removed notes go to Trash for 30 days.
"""
import copy
import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tkinter as tk
import tkinter.font as tkfont
import uuid
import webbrowser
import zipfile
from datetime import datetime, timedelta
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

try:
    from PIL import Image, ImageDraw, ImageTk
    HAVE_PIL = True
except Exception:
    HAVE_PIL = False

IS_WIN = os.name == "nt"
APP_DIR = os.path.join(os.path.expanduser("~"), ".desknote")
DATA = os.path.join(APP_DIR, "data.json")
OLD_CFG = os.path.join(os.path.expanduser("~"), ".desknote.json")
BG_DIR = os.path.join(APP_DIR, "bg")
APP_VERSION = "2026.12"
LOCK_PORT = 47653
TRASH_DAYS = 30

PALETTE = ["#fff3a0", "#ffd6e0", "#c9f2c7", "#bfe3ff", "#e3d4ff", "#ffe0b8", "#e8e8e8", "#2b2b2b"]
FONTS = ["Segoe UI", "Calibri", "Arial", "Tahoma", "Georgia", "Times New Roman", "Consolas", "Comic Sans MS"]
SIZES = [9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32]
EMOJI = list("☺☻♥♡★☆✔✘✿❀☀☁☂☎✉✎✂⚑⚠⚡♪♫☕⌚✈☑☐➜➤❗❓✨☘♠♣♦✓✗☼☾♀♂❤➕➖⚙⛔")
EXEC_EXT = {".exe", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
            ".scr", ".hta", ".lnk", ".reg", ".cpl", ".jar"}
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
QUOTED_RE = re.compile(r'"([A-Za-z]:\\[^"\n]+|\\\\[^"\n]+)"')
DRIVE_RE = re.compile(r'(?<![\w"])[A-Za-z]:\\[^\s"<>|*?]*')
UNC_RE = re.compile(r'(?<![\w"\\])\\\\[^\s"<>|*?\\]+(?:\\[^\s"<>|*?]+)*')
CHECK_RE = re.compile(r"^(\s*)([☐☑]) (.*)$")
THAI_RE = re.compile(r"[\u0E00-\u0E7F]+")
# fonts that draw Thai themselves (no fallback needed)
THAI_NATIVE = {"Tahoma", "Leelawadee UI", "Leelawadee", "Angsana New", "Cordia New", "Browallia New",
               "TH Sarabun New", "THSarabunNew", "Mali", "Itim", "Sriracha", "Kodchasan", "Charm"}

UI = "TkDefaultFont"


# ------------------------------------------------------------------ helpers
def _rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def shade(c, f):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v * f))) for v in _rgb(c))


def is_dark(c):
    r, g, b = _rgb(c)
    return (0.299 * r + 0.587 * g + 0.114 * b) < 128


def fg_for(c):
    return "#f2f2f2" if is_dark(c) else "#222222"


def default_bg():
    return dict(mode="color", theme="", image="", orig="", inset=[0.1, 0.1, 0.1, 0.1], paper="", keep=False, frame=1.0)


def new_note_data(x=520, y=40):
    return dict(id=uuid.uuid4().hex, header="", show_header=True, show_date=True,
                created=datetime.now().isoformat(timespec="minutes"), color=PALETTE[0],
                alpha=0.92, ontop=False, x=x, y=y, w=340, h=300, collapsed=False,
                font=UI, size=12, text=[], bg=default_bg())


def pretty_date(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y %H:%M")
    except Exception:
        return ""


def first_line(n):
    s = "".join(seg for seg, _ in n.get("text", [])).strip()
    return s.split("\n")[0] if s else "(empty)"


def startup_path():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup", "DeskNote.vbs")


def set_startup(on):
    p = startup_path()
    if not on:
        if os.path.exists(p):
            os.remove(p)
        return
    if getattr(sys, "frozen", False):  # running as DeskNote.exe
        cmd = '"' + '""' + sys.executable + '""' + '"'
    else:
        py = sys.executable
        pyw = py[:-10] + "pythonw.exe" if py.lower().endswith("python.exe") else py
        script = os.path.abspath(__file__)
        cmd = '"' + '""' + pyw + '""' + " " + '""' + script + '""' + '"'
    with open(p, "w", encoding="utf-8") as f:
        f.write('CreateObject("WScript.Shell").Run ' + cmd + ", 0, False\n")


# ------------------------------------------------------------------ storage
class Store:
    def __init__(self):
        os.makedirs(APP_DIR, exist_ok=True)
        self.data = self.load()
        self._last = None
        cutoff = datetime.now() - timedelta(days=TRASH_DAYS)
        keep = []
        for n in self.data["trash"]:
            try:
                if datetime.fromisoformat(n.get("deleted", "")) > cutoff:
                    keep.append(n)
            except Exception:
                keep.append(n)
        self.data["trash"] = keep

    def load(self):
        for p in (DATA, DATA + ".bak"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                d.setdefault("notes", [])
                d.setdefault("trash", [])
                return d
            except Exception:
                continue
        d = {"notes": [], "trash": []}
        try:  # import the old single-note version
            with open(OLD_CFG, "r", encoding="utf-8") as f:
                old = json.load(f)
            n = new_note_data(old.get("x", 520), old.get("y", 40))
            n["w"], n["h"] = old.get("w", 340), old.get("h", 300)
            if old.get("text"):
                n["text"] = [[old["text"], []]]
            d["notes"].append(n)
        except Exception:
            pass
        return d

    def save(self):
        s = json.dumps(self.data, ensure_ascii=True, indent=1)
        if s == self._last:
            return False
        tmp = DATA + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(s)
        if os.path.exists(DATA):
            try:
                shutil.copyfile(DATA, DATA + ".bak")
            except Exception:
                pass
        os.replace(tmp, DATA)
        self._last = s
        return True


# ------------------------------------------------------------------ tooltips + font picker
CUTE = ["Comic Sans MS", "Ink Free", "Segoe Print", "Segoe Script", "Leelawadee UI", "Tahoma",
        "TH Sarabun New", "THSarabunNew", "Angsana New", "Cordia New", "Browallia New", "Mali", "Itim",
        "Sriracha", "Kodchasan", "Charm", "Caveat", "Patrick Hand", "Pacifico"]


def installed_fonts():
    return sorted({f for f in tkfont.families() if not f.startswith("@")}, key=str.lower)


def cute_installed():
    have = set(installed_fonts())
    return [f for f in CUTE if f in have]


class Tip:
    """Small hover label for a widget."""

    def __init__(self, w, text):
        self.w, self.text, self.tw, self.job = w, text, None, None
        w.bind("<Enter>", self.enter, add="+")
        w.bind("<Leave>", self.leave, add="+")
        w.bind("<ButtonPress>", self.leave, add="+")

    def enter(self, e=None):
        self.leave()
        self.job = self.w.after(450, self.show)

    def show(self):
        try:
            tw = self.tw = tk.Toplevel(self.w)
            tw.overrideredirect(True)
            tw.attributes("-topmost", True)
            tk.Label(tw, text=self.text, bg="#333333", fg="#f5f5f5", padx=6, pady=2,
                     font=(UI, 9)).pack()
            tw.geometry("+%d+%d" % (self.w.winfo_rootx(), self.w.winfo_rooty() + self.w.winfo_height() + 4))
        except tk.TclError:
            self.tw = None

    def leave(self, e=None):
        if self.job:
            try:
                self.w.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None
        if self.tw:
            try:
                self.tw.destroy()
            except tk.TclError:
                pass
            self.tw = None


def font_picker(parent, current, on_pick):
    top = tk.Toplevel(parent)
    top.title("Choose font")
    top.attributes("-topmost", True)
    fams, cute, rows = installed_fonts(), cute_installed(), []
    var = tk.StringVar()
    ttk.Label(top, text="Search:").pack(anchor="w", padx=8, pady=(8, 0))
    ttk.Entry(top, textvariable=var).pack(fill="x", padx=8, pady=2)
    # buttons and preview are packed before the list, so shrinking the window only shrinks the list
    bt = ttk.Frame(top)
    bt.pack(side="bottom", anchor="e", padx=8, pady=8)
    prev = tk.Label(top, text="Aa Bb 123   สวัสดีครับ   Hello ☺", height=2, font=(current or UI, 18))
    prev.pack(side="bottom", padx=8, pady=4)
    fr = ttk.Frame(top)
    fr.pack(fill="both", expand=True, padx=8, pady=4)
    lb = tk.Listbox(fr, height=14, width=38, exportselection=False, activestyle="none")
    sb = ttk.Scrollbar(fr, command=lb.yview)
    lb.config(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    lb.pack(side="left", fill="both", expand=True)

    def refill(*_):
        q = var.get().lower()
        rows.clear()
        lb.delete(0, "end")
        if not q and cute:
            rows.append(("— Cute & Thai fonts —", None))
            rows.extend(("   " + f, f) for f in cute)
            rows.append(("— All installed fonts —", None))
        rows.extend(("   " + f, f) for f in fams if q in f.lower())
        for label, _ in rows:
            lb.insert("end", label)

    def chosen():
        s = lb.curselection()
        return rows[s[0]][1] if s else None

    def show(_=None):
        f = chosen()
        if f:
            prev.config(font=(f, 18))

    def ok(_=None):
        f = chosen()
        if f:
            on_pick(f)
            top.destroy()
    var.trace_add("write", refill)
    lb.bind("<<ListboxSelect>>", show)
    lb.bind("<Double-Button-1>", ok)
    ttk.Button(bt, text="Use this font", command=ok).pack(side="left", padx=2)
    ttk.Button(bt, text="Cancel", command=top.destroy).pack(side="left", padx=2)
    refill()
    limit_shrink(top, lb)


def limit_shrink(top, lb, rows=4):
    """Smallest size of a list window: everything else in full, plus a few rows of the list."""
    top.update_idletasks()
    spare = lb.winfo_reqheight() * (int(lb.cget("height")) - rows) // int(lb.cget("height"))
    others = [w.winfo_reqwidth() for w in top.pack_slaves() if lb not in (w, *w.winfo_children())]
    top.minsize(max(others) + 16, top.winfo_reqheight() - spare)


# ------------------------------------------------------------------ backgrounds
THEMES = {
    "daisy": dict(label="Yellow daisies", main="#f6c64d", paper="#fffae4", inset=[0.17, 0.17, 0.17, 0.17]),
    "gingham": dict(label="Green gingham", main="#b4de96", paper="#fbfcf0", inset=[0.15, 0.15, 0.15, 0.15]),
    "scallop": dict(label="Pink hearts", main="#e8a0a6", paper="#ffffff", inset=[0.2, 0.25, 0.2, 0.25]),
    "sky": dict(label="Sky clouds", main="#a0cdf0", paper="#fdfeff", inset=[0.16, 0.16, 0.16, 0.16]),
}


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb)


def _scallop_rect(d, box, r, fill):
    x0, y0, x1, y1 = box
    d.rectangle((x0 + r, y0 + r, x1 - r, y1 - r), fill=fill)
    step = max(2, int(r * 1.6))
    nx = max(2, int((x1 - x0 - 2 * r) / step))
    ny = max(2, int((y1 - y0 - 2 * r) / step))
    for i in range(nx + 1):
        x = x0 + r + (x1 - x0 - 2 * r) * i / nx
        for y in (y0 + r, y1 - r):
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill)
    for i in range(ny + 1):
        y = y0 + r + (y1 - y0 - 2 * r) * i / ny
        for x in (x0 + r, x1 - r):
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def _daisy(d, cx, cy, s, petal=(255, 255, 255), center=(244, 190, 60), edge=(150, 120, 70)):
    import math
    for k in range(8):
        a = k * math.pi / 4
        px, py = cx + math.cos(a) * s * 0.36, cy + math.sin(a) * s * 0.36
        r = s * 0.24
        d.ellipse((px - r, py - r, px + r, py + r), fill=petal, outline=edge)
    r = s * 0.2
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=center, outline=edge)


def _heart(d, cx, cy, s, fill):
    r = s * 0.28
    d.ellipse((cx - 0.26 * s - r, cy - 0.12 * s - r, cx - 0.26 * s + r, cy - 0.12 * s + r), fill=fill)
    d.ellipse((cx + 0.26 * s - r, cy - 0.12 * s - r, cx + 0.26 * s + r, cy - 0.12 * s + r), fill=fill)
    d.polygon([(cx - 0.5 * s, cy - 0.02 * s), (cx + 0.5 * s, cy - 0.02 * s), (cx, cy + 0.55 * s)], fill=fill)


def _star(d, cx, cy, s, fill):
    import math
    pts = []
    for k in range(10):
        a = -math.pi / 2 + k * math.pi / 5
        rr = s * (0.5 if k % 2 == 0 else 0.22)
        pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
    d.polygon(pts, fill=fill)


def _border_points(W, H, mx, my, n=6):
    pts = []
    for i in range(n):
        x = W * (i + 0.5) / n
        pts += [(x, my / 2), (x, H - my / 2)]
    m = max(2, int(n * H / W))
    for i in range(m):
        y = H * (i + 0.5) / m
        pts += [(mx / 2, y), (W - mx / 2, y)]
    return pts


def frame_inset(name, f):
    """Text-box margins for a theme when its frame is scaled by f (1.0 = original)."""
    return [round(max(0.0, v + (f - 1.0) * (v - 0.03)), 3) for v in THEMES[name]["inset"]]


def render_theme(name, w, h, frame=1.0):
    """Original, code-drawn note backgrounds (no characters or logos)."""
    S = 2
    W, H = w * S, h * S
    u = min(W, H) / 100.0
    t = THEMES[name]
    inset = t["inset"]
    base = tuple(int(t["main"][i:i + 2], 16) for i in (1, 3, 5))
    paper = tuple(int(t["paper"][i:i + 2], 16) for i in (1, 3, 5))
    img = Image.new("RGB", (W, H), base)
    d = ImageDraw.Draw(img)
    mx, my = max(3, int(W * (inset[0] - 0.03) * frame)), max(3, int(H * (inset[1] - 0.03) * frame))
    box = (mx, my, W - mx, H - my)
    if name == "daisy":
        step = max(8, int(7 * u))
        r = max(1, int(0.9 * u))
        for row, y in enumerate(range(step // 2, H, step)):
            for x in range(step // 2 + (step // 2 if row % 2 else 0), W, step):
                d.ellipse((x - r, y - r, x + r, y + r), fill="white")
        _scallop_rect(d, box, int(4 * u), paper)
        for cx, cy in _border_points(W, H, mx, my, 5):
            _daisy(d, cx, cy, max(6, int(min(mx, my) * 0.95)))
    elif name == "gingham":
        s_ = max(8, int(6 * u))
        img.paste((255, 255, 255), (0, 0, W, H))
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        for y in range(0, H, s_ * 2):
            od.rectangle((0, y, W, y + s_), fill=base + (120,))
        for x in range(0, W, s_ * 2):
            od.rectangle((x, 0, x + s_, H), fill=base + (120,))
        img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(box, radius=int(5 * u), fill=paper, outline=(120, 170, 100), width=max(1, int(0.6 * u)))
        for cx, cy in ((mx, my), (W - mx, my), (mx, H - my), (W - mx, H - my)):
            _daisy(d, cx, cy, max(6, int(min(mx, my) * 1.3)))
    elif name == "scallop":
        dash = max(6, int(3 * u))
        for x in range(int(W * 0.18), W, int(W * 0.32)):
            for y in range(0, H, dash * 2):
                d.line((x, y, x, y + dash), fill=(255, 235, 238), width=max(1, int(0.5 * u)))
        for y in range(int(H * 0.2), H, int(H * 0.3)):
            for x in range(0, W, dash * 2):
                d.line((x, y, x + dash, y), fill=(255, 235, 238), width=max(1, int(0.5 * u)))
        box = (max(3, int(W * 0.07 * frame)), max(3, int(H * 0.09 * frame)),
               W - max(3, int(W * 0.07 * frame)), H - max(3, int(H * 0.09 * frame)))
        _scallop_rect(d, box, int(3.5 * u), paper)
        hc = (245, 205, 210)
        n = 7
        for i in range(n):
            x = box[0] + (box[2] - box[0]) * (i + 0.5) / n
            _heart(d, x, box[1] + int(6 * u), int(3.5 * u), hc)
            _heart(d, x, box[3] - int(6 * u), int(3.5 * u), hc)
        for i in range(4):
            y = box[1] + (box[3] - box[1]) * (i + 1) / 5
            _heart(d, box[0] + int(6 * u), y, int(3.5 * u), hc)
            _heart(d, box[2] - int(6 * u), y, int(3.5 * u), hc)
    else:  # sky
        import random
        rnd = random.Random(7)
        for _ in range(int(W * H / (900 * S))):
            x, y = rnd.randrange(W), rnd.randrange(H)
            _star(d, x, y, int(rnd.choice((2.5, 3.5)) * u), (255, 255, 255))
        _scallop_rect(d, box, int(7 * u), paper)
    return img.resize((w, h), Image.LANCZOS)


def render_image(pil, w, h, keep, color):
    if keep:
        sc = min(w / pil.width, h / pil.height)
        nw, nh = max(1, int(pil.width * sc)), max(1, int(pil.height * sc))
        out = Image.new("RGB", (w, h), color)
        out.paste(pil.resize((nw, nh), Image.LANCZOS), ((w - nw) // 2, (h - nh) // 2))
        return out
    return pil.resize((w, h), Image.LANCZOS)


def avg_color(pil, box=None):
    im = pil.convert("RGB")
    if box:
        im = im.crop(box)
    return _hex(im.resize((1, 1), Image.BOX).getpixel((0, 0)))


def image_colors(pil, inset):
    """(edge color for the note bar, paper color sampled from the writing area)."""
    w, h = pil.size
    l, t, r, b = inset
    c = (int(w * (l + (1 - l - r) * 0.3)), int(h * (t + (1 - t - b) * 0.3)),
         int(w * (l + (1 - l - r) * 0.7)), int(h * (t + (1 - t - b) * 0.7)))
    paper = avg_color(pil, c)
    k = max(2, w // 40)
    strips = [avg_color(pil, (0, 0, w, k)), avg_color(pil, (0, h - k, w, h)),
              avg_color(pil, (0, 0, k, h)), avg_color(pil, (w - k, 0, w, h))]
    rgb = [_rgb(x) for x in strips]
    edge = _hex(tuple(sum(v[i] for v in rgb) / 4 for i in range(3)))
    return edge, paper


def crop_dialog(parent, pil, on_done):
    top = tk.Toplevel(parent)
    top.title("Crop the note")
    top.attributes("-topmost", True)
    sc = min(720 / pil.width, 520 / pil.height, 1.0)
    dw, dh = int(pil.width * sc), int(pil.height * sc)
    ttk.Label(top, text="Drag a box around the note itself. Leave out shadows and the background.").pack(padx=8, pady=6)
    cv = tk.Canvas(top, width=dw, height=dh, highlightthickness=0, cursor="crosshair")
    cv.pack(padx=8)
    photo = ImageTk.PhotoImage(pil.resize((dw, dh), Image.LANCZOS))
    cv.create_image(0, 0, anchor="nw", image=photo)
    cv.photo = photo
    box = [0, 0, dw, dh]
    rect = cv.create_rectangle(*box, outline="#ff3366", width=3)
    st = {}

    def press(e):
        st["x"], st["y"] = e.x, e.y

    def drag(e):
        x0, y0 = st["x"], st["y"]
        x1, y1 = max(0, min(dw, e.x)), max(0, min(dh, e.y))
        box[:] = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        cv.coords(rect, *box)

    def reset():
        box[:] = [0, 0, dw, dh]
        cv.coords(rect, *box)

    def ok():
        if box[2] - box[0] < 20 or box[3] - box[1] < 20:
            messagebox.showinfo("DeskNote", "Draw a larger box first.", parent=top)
            return
        c = pil.crop((int(box[0] / sc), int(box[1] / sc), int(box[2] / sc), int(box[3] / sc)))
        top.destroy()
        on_done(c)
    cv.bind("<ButtonPress-1>", press)
    cv.bind("<B1-Motion>", drag)
    bt = ttk.Frame(top)
    bt.pack(anchor="e", padx=8, pady=8)
    ttk.Button(bt, text="Use whole picture", command=reset).pack(side="left", padx=2)
    ttk.Button(bt, text="Use this crop", command=ok).pack(side="left", padx=2)
    ttk.Button(bt, text="Cancel", command=top.destroy).pack(side="left", padx=2)


# ------------------------------------------------------------------ a note
class NoteWindow:
    def __init__(self, app, n):
        self.app, self.n = app, n
        self.hover = False
        self.loading = True
        self.editing = False
        self._extra = 0
        self.rescan_job = None
        self.settings = None
        self.hrs = {}
        self.cwin = None
        self.fitting = False
        self.fitbar = None
        self._bgjob = None
        self._pil = None
        self._pil_path = None
        self.photo = None
        n.setdefault("thai_scale", 1.2)
        n.setdefault("thai_font", "")
        n.setdefault("bg", default_bg())
        for k, v in default_bg().items():
            n["bg"].setdefault(k, v)
        w = tk.Toplevel(app.root)
        self.win = w
        w.overrideredirect(True)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        n["x"] = max(-n["w"] + 80, min(n["x"], sw - 80))
        n["y"] = max(0, min(n["y"], sh - 60))
        w.geometry("%dx%d+%d+%d" % (n["w"], n["h"], n["x"], n["y"]))
        self.apply_alpha()
        w.attributes("-topmost", bool(n["ontop"]))
        self.build()
        self.apply_theme()
        self.load_text()
        self.text.config(state="disabled", cursor="arrow")
        self.layout_bar()
        self.pack_body()
        if n["collapsed"]:
            self.set_collapsed(True, init=True)
        self.loading = False
        w.update_idletasks()
        self.hide_from_taskbar()
        w.bind("<Enter>", self.on_enter)
        w.bind("<Leave>", self.on_leave)
        w.bind("<Control-n>", lambda e: self.app.new_note())
        w.bind("<Control-s>", lambda e: self.app.save(manual=True))

    def dialog_parent(self):
        """Owner for a popup: the settings window while it is open (it stays on top, so a popup
        owned by the note would open behind it), otherwise the note."""
        s = self.settings
        return s if s and s.winfo_exists() else self.win

    def hide_from_taskbar(self):
        """Notes are desktop widgets: keep them out of the taskbar and Alt+Tab (Windows).
        Windows can reset the style (e.g. when transparency changes), so this is re-checked often."""
        if os.name != "nt":
            return
        try:
            u = ctypes.windll.user32
            h = self.hwnd()
            ex = u.GetWindowLongW(h, -20)
            if (ex & 0x00000080) and not (ex & 0x00040000):
                return
            u.SetWindowLongW(h, -20, (ex & ~0x00040000) | 0x00000080)  # remove APPWINDOW, add TOOLWINDOW
            u.ShowWindow(h, 0)
            u.ShowWindow(h, 8)  # SW_SHOWNA: re-map without stealing focus
        except Exception:
            pass

    # ---- widgets
    def build(self):
        w, n = self.win, self.n
        o = self.outer = tk.Frame(w, highlightthickness=1)
        o.pack(fill="both", expand=True)
        self.bar = tk.Frame(o)
        self.bar.pack(side="top", fill="x")
        self.btn_col = self._lbl("▾", self.toggle_collapse, "Collapse / expand this note", always=True)
        self.btn_gear = self._lbl("⚙", self.open_settings, "Appearance & settings")
        self.btn_edit = self._lbl("✎", self.toggle_edit, "Edit this note")
        self.date_lbl = tk.Label(self.bar, font=(UI, 8))
        self.title_var = tk.StringVar(value=n["header"])
        self.title = tk.Entry(self.bar, textvariable=self.title_var, relief="flat", bd=0, width=1,
                              highlightthickness=0, font=(UI, 11, "bold"))
        self.title_var.trace_add("write", lambda *a: self.on_title())
        self.title_lbl = tk.Label(self.bar, anchor="w", font=(UI, 11, "bold"))
        self.drag = tk.Label(self.bar, text="", anchor="w", font=(UI, 9))
        for wd in (self.bar, self.date_lbl, self.drag, self.title_lbl):
            wd.bind("<ButtonPress-1>", self.drag_start)
            wd.bind("<B1-Motion>", self.drag_move)
        Tip(self.title_lbl, "Drag to move the note")
        self.bottom = tk.Frame(o)
        self.status = tk.Label(self.bottom, text="", font=(UI, 8), anchor="w")
        self.status.pack(side="left", padx=8)
        self.grip = tk.Canvas(self.bottom, width=26, height=22, highlightthickness=0,
                              cursor=("size_nw_se" if IS_WIN else "bottom_right_corner"))
        self.grip.pack(side="right")
        self.grip.bind("<ButtonPress-1>", self.rs_start)
        self.grip.bind("<B1-Motion>", self.rs_move)
        Tip(self.grip, "Drag the folded corner to resize")
        self.build_tools()
        self.canvas = tk.Canvas(o, highlightthickness=0, bd=0)
        self.canvas.bind("<Configure>", self.on_canvas_resize)
        curs = {"nw": "top_left_corner", "se": "bottom_right_corner", "ne": "top_right_corner",
                "sw": "bottom_left_corner", "n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
                "e": "sb_h_double_arrow", "w": "sb_h_double_arrow"}
        if IS_WIN:
            curs = {"nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw",
                    "n": "size_ns", "s": "size_ns", "e": "size_we", "w": "size_we"}
        for k, cur in curs.items():
            tg = "h_" + k
            self.canvas.tag_bind(tg, "<B1-Motion>", lambda e, k=k: self.fit_move(e, k))
            self.canvas.tag_bind(tg, "<Enter>", lambda e, cur=cur: self.canvas.config(cursor=cur))
            self.canvas.tag_bind(tg, "<Leave>", lambda e: self.canvas.config(cursor=""))
        t = self.text = tk.Text(o, wrap="word", relief="flat", bd=0, padx=10, pady=6, undo=True,
                                insertwidth=2, selectbackground="#4a90e2", selectforeground="#ffffff",
                                inactiveselectbackground="#4a90e2", spacing1=2, spacing3=2,
                                highlightthickness=0)
        self.keep_fmt_on_insert()
        t.tag_configure("done", overstrike=True, foreground="#888888")
        t.tag_configure("autolink", underline=True)
        t.tag_bind("autolink", "<Enter>", lambda e: t.config(cursor="hand2"))
        t.tag_bind("autolink", "<Leave>", lambda e: t.config(cursor="xterm" if self.editing else "arrow"))
        t.bind("<<Modified>>", self.on_modified)
        t.bind("<Configure>", self.on_text_resize)
        t.bind("<Tab>", lambda e: self.indent(False))
        t.bind("<Shift-Tab>", lambda e: self.indent(True))
        t.bind("<ISO_Left_Tab>", lambda e: self.indent(True))
        t.bind("<Return>", self.on_return)
        t.bind("<KeyRelease-space>", self.on_space)
        t.bind("<Button-1>", self.on_click, add="+")
        t.bind("<Double-Button-1>", self.on_double)
        t.bind("<Control-Button-1>", self.on_ctrl_click)
        t.bind("<Button-3>", self.context_menu)
        t.bind("<<Copy>>", self.on_copy)
        t.bind("<<Cut>>", self.on_copy)
        t.bind("<<Paste>>", self.on_paste)
        t.bind("<Control-a>", lambda e: (t.tag_add("sel", "1.0", "end-1c"), "break")[1])
        t.bind("<Control-b>", lambda e: (self.toggle_fmt("bold"), "break")[1])
        t.bind("<Control-i>", lambda e: (self.toggle_fmt("italic"), "break")[1])
        t.bind("<Control-u>", lambda e: (self.toggle_fmt("underline"), "break")[1])
        for wd in (self.bar, self.text):
            wd.bind("<Button-1>", self.activate, add="+")

    def _lbl(self, text, cmd, tip, always=False):
        lb = tk.Label(self.bar, text=text, cursor="hand2", padx=7, font=(UI, 12, "bold"))
        lb.bind("<Button-1>", lambda e: cmd() if (always or self.hover or self.editing) else None)
        Tip(lb, tip)
        lb._tip = lb.master  # keep reference simple
        return lb

    def build_tools(self):
        self.tools = tk.Frame(self.outer)

        def row(caption):
            fr = tk.Frame(self.tools)
            fr.pack(fill="x", pady=1)
            c = tk.Label(fr, text=caption, width=7, anchor="w", font=(UI, 8))
            c.is_cap = True
            c.pack(side="left", padx=(6, 2))
            return fr

        def btn(parent, text, cmd, tip, **kw):
            l = tk.Label(parent, text=text, cursor="hand2", padx=7, pady=2, font=kw.pop("font", (UI, 10)))
            l.bind("<Button-1>", lambda e: cmd())
            l.pack(side="left", padx=2)
            Tip(l, tip)
            return l

        def menu(parent, label, tip):
            mb = tk.Menubutton(parent, text=label, relief="flat", bd=0, padx=6, pady=2, font=(UI, 10))
            mb.pack(side="left", padx=2)
            Tip(mb, tip)
            return mb
        r = row("FORMAT")
        btn(r, "B", lambda: self.toggle_fmt("bold"), "Bold (select words first)", font=(UI, 10, "bold"))
        btn(r, "I", lambda: self.toggle_fmt("italic"), "Italic", font=(UI, 10, "italic"))
        btn(r, "U", lambda: self.toggle_fmt("underline"), "Underline", font=(UI, 10, "underline"))
        btn(r, "A", self.pick_color, "Text color", font=(UI, 10, "bold"))
        mb = menu(r, "Size ▾", "Size: selected words, or the whole note if nothing is selected")
        m = tk.Menu(mb, tearoff=0)
        for v in SIZES:
            m.add_command(label=str(v), command=lambda v=v: self.set_size(v))
        mb.config(menu=m)
        mb = menu(r, "Font ▾", "Font: selected words, or the whole note if nothing is selected")
        m = tk.Menu(mb, tearoff=0)
        for f in cute_installed() or FONTS:
            m.add_command(label=f, command=lambda f=f: self.set_family(f))
        m.add_separator()
        m.add_command(label="All fonts…", command=lambda: font_picker(self.win, "", self.set_family))
        m.add_command(label="Thai font…", command=lambda: font_picker(self.win, self.thai_family(), self.set_thai_font))
        mb.config(menu=m)
        btn(r, "Link", self.make_link, "Make the selected words a link to a web address or folder")
        btn(r, "Clear", self.clear_fmt, "Remove styling from the selected words")
        r = row("INSERT")
        btn(r, "☐ Checkbox", self.insert_checks, "Insert checkbox lines (you can also type [] and a space)")
        btn(r, "→ Indent", lambda: self.indent(False), "Indent line (Tab)")
        btn(r, "← Outdent", lambda: self.indent(True), "Outdent line (Shift+Tab)")
        btn(r, "― Line", self.insert_hr, "Insert a horizontal line")
        btn(r, "☺ Emoji", self.emoji_picker, "Insert emoticons and symbols")
        r = row("NOTE")
        btn(r, "＋ New", self.app.new_note, "New note (Ctrl+N)")
        btn(r, "✓ Save", lambda: self.app.save(manual=True), "Save now (Ctrl+S). Notes also autosave")
        btn(r, "✖ Remove", lambda: self.app.delete_note(self), "Remove this note (goes to Trash first)")
        btn(r, "♻ Trash", self.app.open_trash, "Restore or permanently delete removed notes")
        btn(r, "▣ Fit frame", self.start_fit, "Drag handles to resize the typing area on the background picture")

    def art_on(self):
        return HAVE_PIL and self.n["bg"]["mode"] in ("theme", "image")

    def body(self):
        return self.canvas if self.art_on() else self.text

    def forget_body(self):
        self.text.pack_forget()
        self.canvas.pack_forget()
        self.bottom.pack_forget()
        self.tools.pack_forget()

    def pack_body(self):
        self.forget_body()
        self.bottom.pack(side="bottom", fill="x")
        if self.editing:
            self.tools.pack(side="bottom", fill="x")
        if self.art_on():
            self.canvas.pack(side="top", fill="both", expand=True)
            if self.cwin is None:
                self.cwin = self.canvas.create_window(0, 0, anchor="nw", window=self.text)
            self.place_text()
            self.render_bg_soon()
        else:
            if self.cwin is not None:
                self.canvas.delete(self.cwin)
                self.cwin = None
            self.canvas.delete("art")
            self.text.pack(side="top", fill="both", expand=True)

    def place_text(self):
        if self.cwin is None:
            return
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 30 or ch < 30:
            return
        l, t, r, b = self.n["bg"]["inset"]
        pad = 9 if self.fitting else 0
        self.canvas.coords(self.cwin, int(cw * l) + pad, int(ch * t) + pad)
        self.canvas.itemconfigure(self.cwin, width=max(40, int(cw * (1 - l - r)) - 2 * pad),
                                  height=max(30, int(ch * (1 - t - b)) - 2 * pad))
        self.draw_fit()

    # ---- fit frame (drag the writing area on the picture)
    def start_fit(self):
        if not self.art_on():
            messagebox.showinfo("DeskNote", "Pick a theme or a picture first (⚙ > Themes and pictures).", parent=self.dialog_parent())
            return
        self.fitting = True
        self.place_text()

    def end_fit(self):
        if not self.fitting:
            return
        self.fitting = False
        self.canvas.delete("fit")
        self.place_text()
        self.touch()

    def reset_fit(self):
        bg = self.n["bg"]
        bg["inset"] = frame_inset(bg["theme"], bg.get("frame", 1.0)) if bg["mode"] == "theme" else [0.12, 0.1, 0.12, 0.14]
        self.place_text()

    def draw_fit(self):
        c = self.canvas
        c.delete("fit")
        if not self.fitting:
            return
        cw, ch = c.winfo_width(), c.winfo_height()
        l, t, r, b = self.n["bg"]["inset"]
        x0, y0, x1, y1 = int(cw * l), int(ch * t), int(cw * (1 - r)), int(ch * (1 - b))
        c.create_rectangle(x0, y0, x1, y1, outline="#ff3366", dash=(5, 3), width=2, tags="fit")
        mx, my = (x0 + x1) // 2, (y0 + y1) // 2
        pts = {"nw": (x0, y0), "n": (mx, y0), "ne": (x1, y0), "w": (x0, my), "e": (x1, my),
               "sw": (x0, y1), "s": (mx, y1), "se": (x1, y1)}
        for k, (px, py) in pts.items():
            c.create_rectangle(px - 6, py - 6, px + 6, py + 6, fill="#ff3366", outline="white",
                               tags=("fit", "h_" + k))
        if self.fitbar is None:
            fb = self.fitbar = tk.Frame(c, bg="#ff3366")
            tk.Button(fb, text="✔ Done fitting", relief="flat", command=self.end_fit).pack(side="left", padx=2, pady=2)
            tk.Button(fb, text="Reset", relief="flat", command=self.reset_fit).pack(side="left", padx=2, pady=2)
        c.create_window(cw // 2, 3, anchor="n", window=self.fitbar, tags="fit")

    def fit_move(self, e, k):
        c = self.canvas
        cw, ch = c.winfo_width(), c.winfo_height()
        x, y = max(0, min(cw, e.x)), max(0, min(ch, e.y))
        bg = self.n["bg"]
        l, t, r, b = bg["inset"]
        if "w" in k:
            l = max(0.0, min(x / cw, 1 - r - 0.2))
        if "e" in k:
            r = max(0.0, min(1 - x / cw, 1 - l - 0.2))
        if "n" in k:
            t = max(0.0, min(y / ch, 1 - b - 0.2))
        if "s" in k:
            b = max(0.0, min(1 - y / ch, 1 - t - 0.2))
        bg["inset"] = [round(l, 3), round(t, 3), round(r, 3), round(b, 3)]
        self.place_text()

    def on_canvas_resize(self, e=None):
        self.place_text()
        self.render_bg_soon()

    def render_bg_soon(self):
        if self._bgjob:
            try:
                self.win.after_cancel(self._bgjob)
            except tk.TclError:
                pass
        self._bgjob = self.win.after(90, self.render_bg)

    def pil_image(self):
        path = self.n["bg"]["image"]
        if path != self._pil_path:
            try:
                self._pil = Image.open(path).convert("RGB")
            except Exception:
                self._pil = None
            self._pil_path = path
        return self._pil

    def render_bg(self):
        self._bgjob = None
        if not self.art_on():
            return
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        if cw < 30 or ch < 30:
            return
        bg = self.n["bg"]
        try:
            if bg["mode"] == "theme":
                img = render_theme(bg["theme"], cw, ch, bg.get("frame", 1.0))
            else:
                pil = self.pil_image()
                if pil is None:
                    return
                img = render_image(pil, cw, ch, bg["keep"], self.n["color"])
        except Exception:
            return
        self.photo = ImageTk.PhotoImage(img)
        self.canvas.delete("art")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo, tags="art")
        self.canvas.tag_lower("art")
        self.place_text()

    def bg_changed(self):
        self.apply_theme()
        self.pack_body()
        self.touch()

    def use_color(self, c):
        self.n["bg"]["mode"] = "color"
        self.n["color"] = c
        self.bg_changed()

    def use_theme(self, name):
        if not HAVE_PIL:
            messagebox.showinfo("DeskNote", "Themes need Pillow. Open Command Prompt and run:\n\n    pip install pillow\n\nthen restart DeskNote.", parent=self.dialog_parent())
            return
        t = THEMES[name]
        self.n["bg"].update(mode="theme", theme=name, frame=0.7, inset=frame_inset(name, 0.7), paper=t["paper"])
        self.n["color"] = t["main"]
        self.bg_changed()

    def choose_image(self, parent):
        if not HAVE_PIL:
            messagebox.showinfo("DeskNote", "Images need Pillow. Open Command Prompt and run:\n\n    pip install pillow\n\nthen restart DeskNote.", parent=parent)
            return
        path = filedialog.askopenfilename(parent=parent, title="Choose a picture",
                                          filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("All files", "*.*")])
        if not path:
            return
        try:
            pil = Image.open(path).convert("RGB")
        except Exception as ex:
            messagebox.showerror("DeskNote", "Could not open that picture:\n%s" % ex, parent=parent)
            return
        pil.thumbnail((2000, 2000))
        os.makedirs(BG_DIR, exist_ok=True)
        uid = uuid.uuid4().hex[:10]
        orig = os.path.join(BG_DIR, uid + "_orig.png")
        pil.save(orig)
        self.crop_image(parent, pil, orig, uid)

    def recrop(self, parent):
        o = self.n["bg"].get("orig")
        if not (HAVE_PIL and o and os.path.exists(o)):
            messagebox.showinfo("DeskNote", "Choose a picture first (My image…).", parent=parent)
            return
        uid = os.path.basename(o).split("_")[0]
        self.crop_image(parent, Image.open(o).convert("RGB"), o, uid)

    def crop_image(self, parent, pil, orig, uid):
        def done(c):
            c.thumbnail((1600, 1600))
            out = os.path.join(BG_DIR, uid + "_%d.png" % int(datetime.now().timestamp()))
            c.save(out)
            bg = self.n["bg"]
            if not bg["inset"] or bg["mode"] != "image":
                bg["inset"] = [0.12, 0.1, 0.12, 0.14]
            edge, paper = image_colors(c, bg["inset"])
            bg.update(mode="image", image=out, orig=orig, paper=paper)
            self.n["color"] = edge
            self._pil_path = None
            self.bg_changed()
        crop_dialog(parent, pil, done)

    def writing_area_dialog(self, parent):
        bg = self.n["bg"]
        if bg["mode"] == "color":
            messagebox.showinfo("DeskNote", "Pick a theme or a picture first.", parent=parent)
            return
        top = tk.Toplevel(parent)
        top.title("Writing area")
        top.attributes("-topmost", True)
        ttk.Label(top, text="Move the sliders until the text box fits the blank paper.").grid(
            row=0, column=0, columnspan=2, padx=10, pady=6)
        vars_ = []
        for i, name in enumerate(("Left margin", "Top margin", "Right margin", "Bottom margin")):
            ttk.Label(top, text=name).grid(row=i + 1, column=0, padx=10, sticky="w")
            v = tk.DoubleVar(value=bg["inset"][i])
            vars_.append(v)

            def upd(_=None, i=i, v=v):
                bg["inset"][i] = round(min(0.45, max(0.0, v.get())), 3)
                self.place_text()
                self.touch()
            ttk.Scale(top, from_=0.0, to=0.45, variable=v, command=upd, length=240).grid(row=i + 1, column=1, padx=10, pady=3)

        def paper():
            c = colorchooser.askcolor(parent=top, title="Paper color (text box)")
            if c and c[1]:
                bg["paper"] = c[1]
                self.apply_theme()

        def auto():
            if bg["mode"] == "image" and self.pil_image() is not None:
                bg["paper"] = image_colors(self.pil_image(), bg["inset"])[1]
            elif bg["mode"] == "theme":
                bg["paper"] = THEMES[bg["theme"]]["paper"]
            self.apply_theme()
        bt = ttk.Frame(top)
        bt.grid(row=5, column=0, columnspan=2, pady=8)
        ttk.Button(bt, text="Paper color…", command=paper).pack(side="left", padx=3)
        ttk.Button(bt, text="Auto paper color", command=auto).pack(side="left", padx=3)
        ttk.Button(bt, text="Done", command=top.destroy).pack(side="left", padx=3)

    def layout_bar(self):
        n = self.n
        for wd in (self.btn_col, self.btn_gear, self.btn_edit, self.date_lbl, self.title, self.title_lbl,
                   self.drag):
            wd.pack_forget()
        self.btn_col.pack(side="left")
        self.btn_gear.pack(side="right")
        if not n["collapsed"]:
            self.btn_edit.pack(side="right")
        if n["show_date"]:
            self.date_lbl.config(text=pretty_date(n["created"]))
            self.date_lbl.pack(side="right", padx=4)
        if n["show_header"]:
            if self.editing:
                self.title.pack(side="left", fill="x", expand=True, padx=(2, 0), pady=3)
            else:
                self.title_lbl.config(text=n["header"] or "Untitled",
                                      fg=self.fg if n["header"] else self.sub)
                self.title_lbl.pack(side="left", fill="x", expand=True, padx=(2, 0), pady=3)
        else:
            self.drag.config(text=first_line(n) if n["collapsed"] else "")
            self.drag.pack(side="left", fill="x", expand=True, padx=8, pady=5)
        self.btn_edit.config(text="✔" if self.editing else "✎")
        self.show_btns(self.hover)

    def show_btns(self, v):
        c = self.fg if (v or self.editing) else self.barbg
        self.btn_gear.config(fg=c)
        self.btn_edit.config(fg=c)

    # ---- theme
    def apply_theme(self):
        n = self.n
        bg = n["color"]
        fg = self.fg = fg_for(bg)
        dark = is_dark(bg)
        bar = self.barbg = shade(bg, 1.45 if dark else 0.93)
        sub = self.sub = "#bbbbbb" if dark else "#777777"
        self.linkfg = "#7ab8ff" if dark else "#1a5fd0"
        edge = shade(bg, 1.7 if dark else 0.78)
        btnbg = shade(bar, 1.25 if dark else 1.1)
        self.outer.config(bg=bg, highlightbackground=edge, highlightcolor=edge)
        for wd in (self.bar, self.btn_col, self.btn_gear, self.btn_edit, self.date_lbl, self.drag,
                   self.title_lbl, self.tools):
            wd.config(bg=bar)
        self.btn_col.config(fg=fg)
        self.date_lbl.config(fg=sub)
        self.drag.config(fg=sub)
        self.title_lbl.config(fg=fg)
        self.title.config(bg=bar, fg=fg, insertbackground=fg, disabledbackground=bar)
        self.bottom.config(bg=bg)
        self.status.config(bg=bg, fg=sub)
        for rowf in self.tools.winfo_children():
            rowf.config(bg=bar)
            for wd in rowf.winfo_children():
                if getattr(wd, "is_cap", False):
                    wd.config(bg=bar, fg=sub)
                else:
                    wd.config(bg=btnbg, fg=fg, highlightthickness=1, highlightbackground=edge)
                    if isinstance(wd, tk.Menubutton):
                        wd.config(activebackground=btnbg, activeforeground=fg)
        g = self.grip
        g.config(bg=bg)
        g.delete("all")
        g.create_polygon(26, 0, 26, 22, 4, 22, fill=shade(bg, 1.5 if dark else 0.84), outline=edge)
        g.create_polygon(26, 0, 4, 22, 8, 12, fill=shade(bg, 1.15 if dark else 1.06), outline="")
        pbg = n["bg"].get("paper") if (HAVE_PIL and n["bg"]["mode"] != "color") else ""
        self.tbg = pbg or bg
        self.tfg = fg_for(self.tbg)
        self.linkfg = "#7ab8ff" if is_dark(self.tbg) else "#1a5fd0"
        self.canvas.config(bg=bg)
        self.text.config(bg=self.tbg, fg=self.tfg, insertbackground=self.tfg, font=(n["font"], n["size"]))
        self.refresh_tags()
        self.refresh_hrs()
        if hasattr(self, "title_lbl"):
            self.layout_bar()

    def refresh_tags(self):
        t = self.text
        for name in t.tag_names():
            if name.startswith(("f:", "lnk:")):
                self.ensure_tag(name)
        t.tag_configure("autolink", foreground=self.linkfg)
        self.apply_thai()

    def thai_family(self):
        n = self.n
        have = set(installed_fonts())
        if n.get("thai_font") and n["thai_font"] in have:
            return n["thai_font"]
        for f in ("Leelawadee UI", "Tahoma"):
            if f in have:
                return f
        return n["font"]

    def apply_thai(self):
        """Draw Thai letters in a Thai-capable font, scaled so they match the English size."""
        t, n = self.text, self.n
        for nm in t.tag_names():
            if nm.startswith("T:"):
                t.tag_delete(nm)
        fam, scale = self.thai_family(), float(n.get("thai_scale", 1.2))
        last = int(t.index("end-1c").split(".")[0])
        for ln in range(1, last + 1):
            line = t.get("%d.0" % ln, "%d.end" % ln)
            for m in THAI_RE.finditer(line):
                a, b = m.span()
                i = a
                while i < b:
                    ft = self.fmt_at("%d.%d" % (ln, i))
                    j = i + 1
                    while j < b and self.fmt_at("%d.%d" % (ln, j)) == ft:
                        j += 1
                    d = json.loads(ft[2:]) if ft else {}
                    if d.get("family", n["font"]) not in THAI_NATIVE:
                        size = max(6, int(round(d.get("size", n["size"]) * scale)))
                        font = [fam, size]
                        style = " ".join(k for k in ("bold", "italic") if d.get(k))
                        if style:
                            font.append(style)
                        name = "T:" + json.dumps(
                            {"f": fam, "s": size, "b": bool(d.get("bold")), "i": bool(d.get("italic")),
                             "u": bool(d.get("underline")), "c": d.get("fg", "")}, sort_keys=True)
                        kw = dict(font=tuple(font))
                        if d.get("underline"):
                            kw["underline"] = True
                        if d.get("fg"):
                            kw["foreground"] = d["fg"]
                        t.tag_configure(name, **kw)
                        t.tag_add(name, "%d.%d" % (ln, i), "%d.%d" % (ln, j))
                    i = j
        self.raise_tags()

    def raise_tags(self):
        t = self.text
        for name in t.tag_names():
            if name.startswith("T:"):
                t.tag_raise(name)
        for name in t.tag_names():
            if name.startswith("lnk:"):
                t.tag_raise(name)
        t.tag_raise("autolink")
        t.tag_raise("sel")

    def apply_alpha(self):
        try:
            self.win.attributes("-alpha", float(self.n["alpha"]))
        except tk.TclError:
            pass
        self.hide_from_taskbar()

    # ---- horizontal lines
    def hr_width(self):
        return max(40, self.text.winfo_width() - 30)

    def make_hr(self, index):
        c = "#aaaaaa" if is_dark(self.tbg) else "#8a8a8a"
        fr = tk.Frame(self.text, height=2, width=self.hr_width(), bg=c)
        self.hrs[str(fr)] = fr
        self.text.window_create(index, window=fr, align="center")

    def insert_hr(self):
        t = self.text
        if t.compare("insert", "!=", "insert linestart"):
            t.insert("insert", "\n")
        self.make_hr("insert")
        t.insert("insert", "\n")

    def on_text_resize(self, e=None):
        w = self.hr_width()
        for k, fr in list(self.hrs.items()):
            try:
                fr.config(width=w)
            except tk.TclError:
                self.hrs.pop(k, None)

    def refresh_hrs(self):
        c = "#aaaaaa" if is_dark(self.tbg) else "#8a8a8a"
        for k, fr in list(self.hrs.items()):
            try:
                fr.config(bg=c)
            except tk.TclError:
                self.hrs.pop(k, None)

    # ---- rich text
    def ensure_tag(self, name):
        t, n = self.text, self.n
        if name.startswith("f:"):
            d = json.loads(name[2:])
            font = [d.get("family", n["font"]), d.get("size", n["size"])]
            style = " ".join(k for k in ("bold", "italic") if d.get(k))
            if style:
                font.append(style)
            kw = dict(font=tuple(font), underline=bool(d.get("underline")))
            if "fg" in d:
                kw["foreground"] = d["fg"]
            t.tag_configure(name, **kw)
        elif name.startswith("lnk:"):
            t.tag_configure(name, underline=True, foreground=self.linkfg)
            t.tag_bind(name, "<Enter>", lambda e: t.config(cursor="hand2"))
            t.tag_bind(name, "<Leave>", lambda e: t.config(cursor="xterm" if self.editing else "arrow"))

    def fmt_at(self, idx):
        for tg in self.text.tag_names(idx):
            if tg.startswith("f:"):
                return tg
        return None

    def has_sel(self):
        return bool(self.text.tag_ranges("sel"))

    def keep_fmt_on_insert(self):
        """Text inserted without tags of its own (typing, plain paste, Enter, emoji) takes the
        formatting of the text before it. Tk by itself would fall back to the note's default font."""
        t = self.text
        orig = t._w + "_orig"
        tags_for = t.register(self.insert_tags)
        t.tk.call("rename", t._w, orig)
        t.tk.eval(
            "proc %s {args} {\n"
            "  if {[llength $args] == 3 && [lindex $args 0] eq {insert}} {\n"
            "    set tags [%s [lindex $args 1]]\n"
            "    if {[llength $tags]} { lappend args $tags }\n"
            "  }\n"
            "  tailcall %s {*}$args\n"
            "}" % (t._w, tags_for, orig))

    def insert_tags(self, index):
        t = self.text
        i = t.index(index)
        if t.compare(i, ">", "end-1c"):
            i = t.index("end-1c")
        fmt = None
        j = i
        while fmt is None and t.compare(j, ">", "1.0"):  # nearest character before
            j = t.index(j + "-1c")
            if t.get(j) not in ("", "\n"):  # skip line breaks and horizontal lines
                fmt = self.fmt_at(j) or ""
        j = i
        while fmt is None and t.compare(j, "<", "end-1c"):  # start of note: nearest after
            if t.get(j) not in ("", "\n"):
                fmt = self.fmt_at(j) or ""
            j = t.index(j + "+1c")
        if not fmt:
            return ()
        links = ()
        if t.compare(i, ">", "1.0"):  # typing inside a link keeps it one link
            before = set(t.tag_names(i + "-1c"))
            links = tuple(x for x in t.tag_names(i) if x.startswith("lnk:") and x in before)
        return (fmt,) + links

    def remember(self, **style):
        """The latest font choices; new notes start with them."""
        self.app.store.data.setdefault("style", {}).update(style)

    def drop_fmt(self, key):
        """Whole-note change: remove that setting from individual words so the new one shows."""
        t = self.text
        for old in [x for x in t.tag_names() if x.startswith("f:")]:
            d = json.loads(old[2:])
            if key not in d:
                continue
            del d[key]
            r = t.tag_ranges(old)
            if d and r:
                name = self.fmt_name(d)
                self.ensure_tag(name)
                t.tag_add(name, *r)
            t.tag_delete(old)

    @staticmethod
    def fmt_name(d):
        return "f:" + json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def set_family(self, fam):
        self.remember(font=fam)
        if self.has_sel():
            self.apply_fmt(family=fam)
            return
        self.n["font"] = fam
        self.drop_fmt("family")
        self.apply_theme()
        self.status.config(text="Font set for the whole note")

    def set_size(self, v):
        self.remember(size=int(v))
        if self.has_sel():
            self.apply_fmt(size=v)
            return
        self.n["size"] = int(v)
        self.drop_fmt("size")
        self.apply_theme()
        self.status.config(text="Size set for the whole note")

    def set_thai_font(self, fam):
        self.remember(thai_font=fam)
        self.n["thai_font"] = fam
        self.apply_thai()
        self.status.config(text="Thai font set")

    def sel_runs(self):
        t = self.text
        r = t.tag_ranges("sel")
        if not r:
            self.status.config(text="Select some words first")
            return []
        i, e = t.index(r[0]), t.index(r[1])
        runs = []
        while t.compare(i, "<", e):
            nx = t.index("%s+1c" % i)
            tg = self.fmt_at(i)
            if runs and runs[-1][2] == tg and runs[-1][1] == i:
                runs[-1][1] = nx
            else:
                runs.append([i, nx, tg])
            i = nx
        return runs

    def apply_fmt(self, **ch):
        runs = self.sel_runs()
        if not runs:
            return
        t = self.text
        for a, b, old in runs:
            d = json.loads(old[2:]) if old else {}
            for k, v in ch.items():
                if v in (None, False):
                    d.pop(k, None)
                else:
                    d[k] = v
            if old:
                t.tag_remove(old, a, b)
            if d:
                name = self.fmt_name(d)
                self.ensure_tag(name)
                t.tag_add(name, a, b)
        self.apply_thai()
        self.touch()

    def toggle_fmt(self, key):
        runs = self.sel_runs()
        if not runs:
            return
        d = json.loads(runs[0][2][2:]) if runs[0][2] else {}
        self.apply_fmt(**{key: not d.get(key, False)})

    def pick_color(self):
        if not self.text.tag_ranges("sel"):
            self.status.config(text="Select some words first")
            return
        c = colorchooser.askcolor(parent=self.dialog_parent(), title="Text color")
        if c and c[1]:
            self.apply_fmt(fg=c[1])

    def clear_fmt(self):
        for a, b, old in self.sel_runs():
            if old:
                self.text.tag_remove(old, a, b)
        self.apply_thai()
        self.touch()

    def make_link(self):
        t = self.text
        r = t.tag_ranges("sel")
        if not r:
            messagebox.showinfo("DeskNote", "Select the words that should become a link first.", parent=self.dialog_parent())
            return
        target = simpledialog.askstring("Link", "Paste a web address (https://...) or a folder/file path:",
                                        parent=self.dialog_parent())
        if not target:
            return
        target = target.strip().strip('"')
        if target.lower().startswith("www."):
            target = "https://" + target
        name = "lnk:" + target
        self.ensure_tag(name)
        t.tag_add(name, r[0], r[1])
        self.raise_tags()
        self.touch()

    def dump_text(self, a="1.0", b="end-1c"):
        segs = []
        active = {tg for tg in self.text.tag_names(a) if tg.startswith(("f:", "lnk:"))} if a != "1.0" else set()
        for key, val, _ in self.text.dump(a, b, text=True, tag=True, window=True):
            if key == "tagon":
                if val.startswith(("f:", "lnk:")):
                    active.add(val)
            elif key == "tagoff":
                active.discard(val)
            elif key == "window":
                if val in self.hrs:
                    segs.append(["\x00HR", ["__hr"]])
            elif key == "text":
                tags = sorted(active)
                if segs and segs[-1][1] == tags:
                    segs[-1][0] += val
                else:
                    segs.append([val, tags])
        return segs

    def load_text(self):
        t = self.text
        for s, tags in self.n["text"]:
            if tags == ["__hr"]:
                self.make_hr("end-1c")
                continue
            for tg in tags:
                self.ensure_tag(tg)
            t.insert("end-1c", s, tuple(tags))
        t.edit_reset()
        t.edit_modified(False)
        self.rescan()

    def rescan(self):
        """Re-detect links and tick-box styling."""
        t = self.text
        t.tag_remove("autolink", "1.0", "end")
        t.tag_remove("done", "1.0", "end")
        last = int(t.index("end-1c").split(".")[0])
        for ln in range(1, last + 1):
            content = t.get("%d.0" % ln, "%d.end" % ln)
            spans = []
            for m in URL_RE.finditer(content):
                spans.append((m.start(), m.end() - (len(m.group(0)) - len(m.group(0).rstrip(".,;:)!?]")))))
            for m in QUOTED_RE.finditer(content):
                spans.append(m.span(1))
            for rx in (DRIVE_RE, UNC_RE):
                for m in rx.finditer(content):
                    spans.append((m.start(), m.end() - (len(m.group(0)) - len(m.group(0).rstrip(".,;:)")))))
            for a_, b_ in spans:
                if b_ > a_:
                    t.tag_add("autolink", "%d.%d" % (ln, a_), "%d.%d" % (ln, b_))
        last = int(t.index("end-1c").split(".")[0])
        for ln in range(1, last + 1):
            m = CHECK_RE.match(t.get("%d.0" % ln, "%d.end" % ln))
            if m and m.group(2) == "☑":
                t.tag_add("done", "%d.%d" % (ln, len(m.group(1)) + 2), "%d.end" % ln)
        self.apply_thai()

    # ---- text events
    def on_modified(self, e=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            if not self.loading:
                self.touch()
                if self.rescan_job:
                    self.win.after_cancel(self.rescan_job)
                self.rescan_job = self.win.after(400, self.rescan)

    def touch(self):
        self.status.config(text="Editing…")

    def indent(self, back):
        t = self.text
        if not self.editing:
            return "break"
        if t.tag_ranges("sel"):
            a = int(t.index("sel.first").split(".")[0])
            b = int(t.index("sel.last").split(".")[0])
            if t.index("sel.last").endswith(".0") and b > a:
                b -= 1
        else:
            a = b = int(t.index("insert").split(".")[0])
        for ln in range(a, b + 1):
            if back:
                line = t.get("%d.0" % ln, "%d.end" % ln)
                k = 1 if line.startswith("\t") else min(4, len(line) - len(line.lstrip(" ")))
                if k:
                    t.delete("%d.0" % ln, "%d.%d" % (ln, k))
            else:
                t.insert("%d.0" % ln, "    ")
        return "break"

    def on_return(self, e):
        t = self.text
        if not self.editing or t.tag_ranges("sel"):
            return None
        line = t.get("insert linestart", "insert lineend")
        col = int(t.index("insert").split(".")[1])
        m = CHECK_RE.match(line)
        if m and col >= len(m.group(1)) + 2:
            if m.group(3).strip() == "" and t.compare("insert", "==", "insert lineend"):
                t.delete("insert linestart", "insert lineend")
            else:
                t.insert("insert", "\n" + m.group(1) + "☐ ")
            t.see("insert")
            return "break"
        ws = re.match(r"^(\s+)", line)
        if ws:
            t.insert("insert", "\n" + ws.group(1))
            t.see("insert")
            return "break"
        return None

    def on_space(self, e):
        t = self.text
        if not self.editing:
            return
        m = re.match(r"^(\s*)\[ ?\] $", t.get("insert linestart", "insert"))
        if m:
            t.delete("insert linestart", "insert")
            t.insert("insert", m.group(1) + "☐ ")

    def checkbox_at(self, e):
        t = self.text
        idx = t.index("@%d,%d" % (e.x, e.y))
        ch = t.get(idx)
        if ch and ch in "☐☑":
            bb = t.bbox(idx)
            if bb and bb[0] <= e.x <= bb[0] + bb[2] and not t.get("%s linestart" % idx, idx).strip():
                return idx, ch
        return None

    def on_click(self, e):
        hit = self.checkbox_at(e)
        if hit:
            idx, ch = hit
            t = self.text
            st = t.cget("state")
            t.config(state="normal")
            t.delete(idx, "%s+1c" % idx)
            t.insert(idx, "☑" if ch == "☐" else "☐")
            t.config(state=st)
            self.rescan()
            return "break"

    def on_double(self, e):
        if not self.editing and not self.checkbox_at(e) and not self.n["collapsed"]:
            self.set_editing(True)
            return "break"

    def on_ctrl_click(self, e):
        t = self.text
        idx = t.index("@%d,%d" % (e.x, e.y))
        bb = t.bbox(idx)
        if not bb or not (bb[0] <= e.x <= bb[0] + bb[2]):
            return None
        target = None
        names = t.tag_names(idx)
        for nm in names:
            if nm.startswith("lnk:"):
                target = nm[4:]
        if target is None and "autolink" in names:
            r = t.tag_ranges("autolink")
            for i in range(0, len(r), 2):
                if t.compare(idx, ">=", r[i]) and t.compare(idx, "<", r[i + 1]):
                    target = t.get(r[i], r[i + 1])
        if target:
            self.app.open_target(target, self.win)
            return "break"

    # ---- copy / paste that keeps formatting between notes
    def on_copy(self, e=None):
        t = self.text
        r = t.tag_ranges("sel")
        if r:
            self.app.rich = {"text": t.get(r[0], r[1]).replace("\r\n", "\n"),
                             "segs": self.dump_text(str(r[0]), str(r[1]))}
        return None

    def on_paste(self, e=None):
        if not self.editing:
            return "break"
        rich = getattr(self.app, "rich", None)
        try:
            clip = self.win.clipboard_get().replace("\r\n", "\n")
        except tk.TclError:
            return None
        if not rich or clip != rich["text"]:
            return None
        t = self.text
        r = t.tag_ranges("sel")
        if r:
            t.delete(r[0], r[1])
        for txt, tags in rich["segs"]:
            if tags == ["__hr"]:
                self.make_hr("insert")
                continue
            for tg in tags:
                self.ensure_tag(tg)
            t.insert("insert", txt, tuple(tags))
        t.see("insert")
        self.raise_tags()
        self.rescan()
        return "break"

    def context_menu(self, e):
        t = self.text
        m = tk.Menu(self.win, tearoff=0)
        has_sel = bool(t.tag_ranges("sel"))
        if self.editing:
            m.add_command(label="Cut", state="normal" if has_sel else "disabled",
                          command=lambda: t.event_generate("<<Cut>>"))
        m.add_command(label="Copy", state="normal" if has_sel else "disabled",
                      command=lambda: t.event_generate("<<Copy>>"))
        if self.editing:
            m.add_command(label="Paste", command=lambda: t.event_generate("<<Paste>>"))
        m.add_command(label="Select all", command=lambda: t.tag_add("sel", "1.0", "end-1c"))
        m.add_separator()
        m.add_command(label="Duplicate note", command=lambda: self.app.duplicate_note(self))
        if not self.editing:
            m.add_command(label="Edit this note", command=lambda: self.set_editing(True))
        m.add_separator()
        m.add_command(label="Quit DeskNote", command=self.app.quit)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()
        return "break"

    def on_title(self):
        self.n["header"] = self.title_var.get()
        self.touch()

    # ---- edit mode
    def toggle_edit(self):
        self.set_editing(not self.editing)

    def set_editing(self, on):
        if on == self.editing or (on and self.n["collapsed"]):
            return
        self.editing = on
        w = self.win
        t = self.text
        if on:
            t.config(state="normal", cursor="xterm")
            self.tools.pack(side="bottom", fill="x", before=self.body())
            w.update_idletasks()
            cw, ch = w.winfo_width(), w.winfo_height()
            self._extra = self.tools.winfo_reqheight()
            self._pre_w = cw
            self._forced_w = max(cw, self.tools.winfo_reqwidth() + 6)
            w.geometry("%dx%d" % (self._forced_w, ch + self._extra))
            t.focus_force()
        else:
            self.end_fit()
            self.tools.pack_forget()
            t.tag_remove("sel", "1.0", "end")
            t.config(state="disabled", cursor="arrow")
            cw, ch = w.winfo_width(), w.winfo_height()
            nw = self._pre_w if cw == self._forced_w else cw
            w.geometry("%dx%d" % (nw, max(120, ch - self._extra)))
            self._extra = 0
            w.update_idletasks()
            self.app.save()
        self.btn_edit_tip(on)
        self.layout_bar()

    def btn_edit_tip(self, on):
        pass

    def insert_checks(self):
        t = self.text
        if t.compare("insert", "!=", "insert linestart"):
            t.insert("insert", "\n")
        t.insert("insert", "☐ Sample task\n☑ Finished task\n☐ ")

    def emoji_picker(self):
        p = tk.Toplevel(self.app.root)
        p.title("Emoticons / symbols")
        p.attributes("-topmost", True)
        for i, ch in enumerate(EMOJI):
            b = tk.Button(p, text=ch, width=3, font=("Segoe UI Symbol" if IS_WIN else UI, 13), relief="flat",
                          command=lambda ch=ch: self.text.insert("insert", ch))
            b.grid(row=i // 10, column=i % 10)
        ttk.Label(p, text="Tip: Win + . opens the full Windows emoji panel.").grid(
            row=(len(EMOJI) // 10) + 1, column=0, columnspan=10, pady=4)

    # ---- window behaviour
    def activate(self, e=None):
        self.win.lift()
        if e is not None and e.widget is self.text:
            self.text.focus_force()
        else:
            self.win.focus_force()

    def hwnd(self):
        u = ctypes.windll.user32
        return u.GetAncestor(self.win.winfo_id(), 2) or self.win.winfo_id()

    def on_enter(self, e=None):
        self.hover = True
        self.show_btns(True)

    def on_leave(self, e=None):
        self.win.after(250, self.check_hover)

    def check_hover(self):
        try:
            px, py = self.win.winfo_pointerxy()
            x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
            inside = x <= px < x + self.win.winfo_width() and y <= py < y + self.win.winfo_height()
        except tk.TclError:
            return
        if not inside and not self.settings:
            self.hover = False
            self.show_btns(False)

    def drag_start(self, e):
        self._dx = e.x_root - self.win.winfo_x()
        self._dy = e.y_root - self.win.winfo_y()

    def drag_move(self, e):
        self.win.geometry("+%d+%d" % (e.x_root - self._dx, e.y_root - self._dy))

    def rs_start(self, e):
        self._rw, self._rh = self.win.winfo_width(), self.win.winfo_height()
        self._rx, self._ry = e.x_root, e.y_root

    def rs_move(self, e):
        self.win.geometry("%dx%d" % (max(200, self._rw + e.x_root - self._rx),
                                    max(120, self._rh + e.y_root - self._ry)))

    def toggle_collapse(self):
        self.set_collapsed(not self.n["collapsed"])

    def set_collapsed(self, on, init=False):
        n = self.n
        if on:
            if self.editing:
                self.set_editing(False)
            self.end_fit()
            if not init:
                self.win.update_idletasks()
                n["h"] = self.win.winfo_height()
            n["collapsed"] = True
            self.forget_body()
            self.btn_col.config(text="▸")
            self.layout_bar()
            self.win.update_idletasks()
            self.win.geometry("%dx%d" % (n["w"] if init else self.win.winfo_width(),
                                        self.bar.winfo_reqheight() + 2))
        else:
            n["collapsed"] = False
            self.btn_col.config(text="▾")
            self.layout_bar()
            self.pack_body()
            self.win.geometry("%dx%d" % (self.win.winfo_width(), n["h"]))

    def sync(self):
        n = self.n
        n["text"] = self.dump_text()
        n["x"], n["y"] = self.win.winfo_x(), self.win.winfo_y()
        n["w"] = self._pre_w if (self.editing and self.win.winfo_width() == self._forced_w) else self.win.winfo_width()
        if not n["collapsed"]:
            n["h"] = self.win.winfo_height() - (self._extra if self.editing else 0)

    def set_status(self, s):
        try:
            self.status.config(text=s)
        except tk.TclError:
            pass

    def close(self):
        if self.settings:
            try:
                self.settings.destroy()
            except tk.TclError:
                pass
        self.win.destroy()

    # ---- appearance dialog (gear)
    def open_settings(self):
        if self.settings:
            try:
                self.settings.lift()
                return
            except tk.TclError:
                self.settings = None
        n = self.n
        d = self.settings = tk.Toplevel(self.app.root)
        d.title("Note settings")
        d.attributes("-topmost", True)
        d.resizable(False, False)
        d.protocol("WM_DELETE_WINDOW", self._close_settings)
        pad = dict(padx=10, pady=3, sticky="w")
        nb = ttk.Notebook(d)
        nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        tabs = {k: ttk.Frame(nb) for k in ("look", "text", "note")}
        nb.add(tabs["look"], text="  Look  ")
        nb.add(tabs["text"], text="  Text & Thai  ")
        nb.add(tabs["note"], text="  This note & app  ")
        P = tabs["look"]
        r = 0
        v_hdr = tk.BooleanVar(value=n["show_header"])
        v_dt = tk.BooleanVar(value=n["show_date"])

        def flags():
            n["show_header"], n["show_date"] = v_hdr.get(), v_dt.get()
            self.layout_bar()
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        ttk.Checkbutton(f, text="Show header", variable=v_hdr, command=flags).pack(side="left")
        ttk.Checkbutton(f, text="Show date added", variable=v_dt, command=flags).pack(side="left", padx=10)
        r += 1
        ttk.Label(P, text="Background color").grid(row=r, column=0, **pad)
        r += 1
        sw = tk.Frame(P)
        sw.grid(row=r, column=0, **pad)

        def setcolor(c):
            self.use_color(c)
        for c in PALETTE:
            b = tk.Label(sw, bg=c, width=3, height=1, relief="solid", bd=1, cursor="hand2")
            b.pack(side="left", padx=2)
            b.bind("<Button-1>", lambda e, c=c: setcolor(c))
        ttk.Button(sw, text="Custom…", command=lambda: (lambda x: x[1] and setcolor(x[1]))(
            colorchooser.askcolor(parent=d, color=n["color"]))).pack(side="left", padx=6)
        r += 1
        ttk.Label(P, text="Themes and pictures").grid(row=r, column=0, **pad)
        r += 1
        th = tk.Frame(P)
        th.grid(row=r, column=0, **pad)
        d._refs = []
        if HAVE_PIL:
            for key, tv in THEMES.items():
                ph = ImageTk.PhotoImage(render_theme(key, 84, 66, 0.7))
                d._refs.append(ph)
                lb = tk.Label(th, image=ph, cursor="hand2", bd=1, relief="solid")
                lb.pack(side="left", padx=3)
                lb.bind("<Button-1>", lambda e, k=key: self.use_theme(k))
                Tip(lb, tv["label"])
        else:
            ttk.Label(th, text="Themes and pictures need Pillow.\nOpen Command Prompt and run:  pip install pillow").pack()
        r += 1
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        ttk.Button(f, text="My picture…", command=lambda: self.choose_image(d)).pack(side="left")
        ttk.Button(f, text="Crop…", command=lambda: self.recrop(d)).pack(side="left", padx=3)
        ttk.Button(f, text="Writing area…", command=lambda: self.writing_area_dialog(d)).pack(side="left")
        keep = tk.BooleanVar(value=n["bg"]["keep"])

        def setkeep():
            n["bg"]["keep"] = keep.get()
            self.render_bg_soon()
        ttk.Checkbutton(f, text="Keep proportions", variable=keep, command=setkeep).pack(side="left", padx=6)
        r += 1
        ttk.Label(P, text="Frame width (themes): thinner  <->  thicker").grid(row=r, column=0, **pad)
        r += 1
        fw = tk.DoubleVar(value=n["bg"].get("frame", 1.0))

        def setframe(v):
            bg = n["bg"]
            if bg["mode"] != "theme":
                return
            f_new, f_old = round(float(v), 2), bg.get("frame", 1.0)
            base = THEMES[bg["theme"]]["inset"]
            bg["inset"] = [round(max(0.0, bg["inset"][i] + (f_new - f_old) * (base[i] - 0.03)), 3) for i in range(4)]
            bg["frame"] = f_new
            self.place_text()
            self.render_bg_soon()
            self.touch()
        ttk.Scale(P, from_=0.3, to=1.5, variable=fw, command=setframe, length=330).grid(row=r, column=0, **pad)
        r += 1
        ttk.Label(P, text="Opacity").grid(row=r, column=0, **pad)
        r += 1
        al = tk.DoubleVar(value=n["alpha"])

        def setalpha(v):
            n["alpha"] = round(float(v), 2)
            self.apply_alpha()
        ttk.Scale(P, from_=0.3, to=1.0, variable=al, command=setalpha, length=330).grid(row=r, column=0, **pad)
        r += 1
        P = tabs["text"]
        r = 0
        ttk.Label(P, text="Thai text (Thai letters look smaller in some fonts, so they are enlarged)").grid(row=r, column=0, **pad)
        r += 1
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        tf_lbl = ttk.Label(f, text=self.thai_family(), width=16)
        tf_lbl.pack(side="left")

        def setthaifont(fam):
            self.remember(thai_font=fam)
            n["thai_font"] = fam
            tf_lbl.config(text=fam)
            self.apply_thai()
            refresh_hint()
        hint = ttk.Label(P, text="", wraplength=380, foreground="#666666")

        def refresh_hint():
            if n["font"] in THAI_NATIVE:
                hint.config(text="This note font has Thai letters, so Thai uses the same font.")
            else:
                hint.config(text="The note font (%s) has no Thai letters, so Thai uses: %s.\nPick a font that has both English and Thai (for example Mali or Itim) to make them match." % (n["font"], self.thai_family()))
        ttk.Button(f, text="Thai font…", command=lambda: font_picker(d, self.thai_family(), setthaifont)).pack(side="left")
        ttk.Label(f, text="  Size %").pack(side="left")
        ts = tk.IntVar(value=int(round(float(n.get("thai_scale", 1.2)) * 100)))
        tsp = ttk.Spinbox(f, from_=70, to=200, increment=5, textvariable=ts, width=5)
        tsp.pack(side="left")

        def setthaisize(*_):
            try:
                n["thai_scale"] = max(0.5, min(2.5, int(ts.get()) / 100.0))
            except (tk.TclError, ValueError):
                return
            self.remember(thai_scale=n["thai_scale"])
            self.apply_thai()
        tsp.config(command=setthaisize)
        tsp.bind("<Return>", setthaisize)
        r += 1
        hint.grid(row=r, column=0, **pad)
        refresh_hint()
        d._refresh_hint = refresh_hint
        r += 1
        P = tabs["note"]
        r = 0
        ttk.Label(P, text="Position", font=(UI, 10, "bold")).grid(row=r, column=0, **pad)
        r += 1
        top = tk.BooleanVar(value=n["ontop"])

        def settop():
            n["ontop"] = top.get()
            self.win.attributes("-topmost", n["ontop"])
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        ttk.Radiobutton(f, text="Stay on desktop (behind apps)", variable=top, value=False, command=settop).pack(anchor="w")
        ttk.Radiobutton(f, text="Always on top", variable=top, value=True, command=settop).pack(anchor="w")
        r += 1
        ttk.Separator(P).grid(row=r, column=0, sticky="ew", pady=4)
        r += 1
        ttk.Label(P, text="This note", font=(UI, 10, "bold")).grid(row=r, column=0, **pad)
        r += 1
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        b1 = ttk.Button(f, text="✖ Remove this note", command=lambda: self.app.delete_note(self))
        b1.pack(side="left")
        Tip(b1, "Remove only this note (goes to Trash first)")
        b2 = ttk.Button(f, text="⧉ Duplicate note", command=lambda: self.app.duplicate_note(self))
        b2.pack(side="left", padx=6)
        Tip(b2, "Make a copy of this note")
        r += 1
        ttk.Separator(P).grid(row=r, column=0, sticky="ew", pady=4)
        r += 1
        ttk.Label(P, text="All notes", font=(UI, 10, "bold")).grid(row=r, column=0, **pad)
        r += 1
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        b3 = ttk.Button(f, text="♻ Trash", command=self.app.open_trash)
        b3.pack(side="left")
        Tip(b3, "Restore or permanently delete removed notes")
        b4 = ttk.Button(f, text="Backup & startup…", command=self.app.open_app_dialog)
        b4.pack(side="left", padx=6)
        Tip(b4, "Start with Windows, back up your notes")
        r += 1
        ttk.Separator(P).grid(row=r, column=0, sticky="ew", pady=4)
        r += 1
        ttk.Label(P, text="DeskNote", font=(UI, 10, "bold")).grid(row=r, column=0, **pad)
        r += 1
        f = ttk.Frame(P)
        f.grid(row=r, column=0, **pad)
        b5 = ttk.Button(f, text="Quit DeskNote", command=self.app.quit)
        b5.pack(side="left")
        Tip(b5, "Close all notes. Nothing is deleted")
        b6 = ttk.Button(f, text="Restart", command=lambda: self.app.restart(d))
        b6.pack(side="left", padx=6)
        Tip(b6, "Close DeskNote and open it again")
        r += 1
        ttk.Button(d, text="Done", command=self._close_settings).pack(anchor="e", padx=10, pady=8)
        d.update_idletasks()
        d.geometry("+%d+%d" % (self.win.winfo_x() + 30, self.win.winfo_y() + 30))

    def _close_settings(self):
        if self.settings:
            self.settings.destroy()
            self.settings = None


# ------------------------------------------------------------------ app
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        global UI
        fams = set(tkfont.families())
        UI = "Segoe UI" if "Segoe UI" in fams else tkfont.nametofont("TkDefaultFont").actual("family")
        self.store = Store()
        self.notes = []
        self.trash_win = None
        for n in list(self.store.data["notes"]):
            n.setdefault("font", UI)
            self.notes.append(NoteWindow(self, n))
        if not self.notes:
            self.new_note()
        self.root.after(3000, self.autosave_loop)
        self.root.after(400, self.stick_loop)

    def new_note(self):
        x, y = 520, 40
        if self.notes:
            last = self.notes[-1].n
            x, y = last["x"] + 30, last["y"] + 30
        n = new_note_data(x, y)
        n["font"] = UI
        style = self.store.data.get("style", {})
        n.update((k, style[k]) for k in ("font", "size", "thai_font", "thai_scale") if k in style)
        n["color"] = PALETTE[len(self.notes) % 6]
        self.store.data["notes"].append(n)
        w = NoteWindow(self, n)
        self.notes.append(w)
        w.set_editing(True)

    def duplicate_note(self, w):
        w.sync()
        n = copy.deepcopy(w.n)
        n["id"] = uuid.uuid4().hex
        n["created"] = datetime.now().isoformat(timespec="minutes")
        n["x"], n["y"] = w.n["x"] + 30, w.n["y"] + 30
        if n.get("header"):
            n["header"] += " (copy)"
        n.pop("deleted", None)
        self.store.data["notes"].append(n)
        self.notes.append(NoteWindow(self, n))
        self.save()

    def delete_note(self, w):
        if not messagebox.askyesno("Remove note?",
                                   "Remove this note?\n\nIt moves to Trash for %d days. "
                                   "You can restore it from Trash (⚙ settings or the note's toolbar)." % TRASH_DAYS,
                                   parent=w.dialog_parent(), icon="warning"):
            return
        w.sync()
        n = w.n
        n["deleted"] = datetime.now().isoformat(timespec="seconds")
        self.store.data["notes"].remove(n)
        self.store.data["trash"].append(n)
        self.notes.remove(w)
        w.close()
        if not self.notes:
            self.new_note()
        self.save()

    def save(self, manual=False):
        for w in self.notes:
            w.sync()
        changed = self.store.save()
        if changed or manual:
            stamp = "Saved ✓ " + datetime.now().strftime("%H:%M")
            for w in self.notes:
                w.set_status(stamp)

    def autosave_loop(self):
        try:
            self.save()
        except Exception:
            pass
        self.root.after(3000, self.autosave_loop)

    def stick_loop(self):
        """Keep 'desktop' notes behind other programs."""
        if IS_WIN:
            try:
                u = ctypes.windll.user32
                for w in self.notes:
                    w.hide_from_taskbar()
                fg = u.GetForegroundWindow()
                pid = ctypes.c_ulong()
                u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                if pid.value != os.getpid():
                    for w in self.notes:
                        if not w.n["ontop"]:
                            u.SetWindowPos(w.hwnd(), 1, 0, 0, 0, 0, 0x0013)
            except Exception:
                pass
        self.root.after(400, self.stick_loop)

    def poll_lock(self):
        """Another copy of DeskNote may ask this one to close (e.g. when installing a new version)."""
        try:
            c, _ = self.lock.accept()
            try:
                c.settimeout(0.5)
                msg = c.recv(16)
            except OSError:
                msg = b""
            c.close()
            if msg == b"QUIT":
                self.save(manual=True)
                self.lock.close()
                self.root.destroy()
                return
        except (BlockingIOError, OSError):
            pass
        self.root.after(500, self.poll_lock)

    def quit(self):
        """Ask once, then close every note. Nothing is deleted."""
        d = getattr(self, "quit_win", None)
        if d and d.winfo_exists():
            d.lift()
            return
        d = self.quit_win = tk.Toplevel(self.root)
        d.title("Quit DeskNote?")
        d.attributes("-topmost", True)
        d.resizable(False, False)
        ttk.Label(d, text="Nothing is deleted. Your notes come back next time.").pack(padx=16, pady=(14, 8))

        def go():
            self.save(manual=True)
            self.root.destroy()
        bt = ttk.Frame(d)
        bt.pack(anchor="e", padx=13, pady=(4, 12))
        yes = ttk.Button(bt, text="Quit", command=go)
        yes.pack(side="left", padx=3)
        ttk.Button(bt, text="Cancel", command=d.destroy).pack(side="left", padx=3)
        yes.bind("<Return>", lambda e: go())
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()  # open next to the pointer, fully on screen
        x = min(d.winfo_pointerx() - 40, d.winfo_screenwidth() - d.winfo_reqwidth() - 20)
        y = min(d.winfo_pointery() - 20, d.winfo_screenheight() - d.winfo_reqheight() - 80)
        d.geometry("+%d+%d" % (max(0, x), max(0, y)))
        yes.focus_force()

    def restart(self, parent=None):
        """Save, then close and open DeskNote again."""
        prog = self.program_path()
        if not os.path.exists(prog):
            messagebox.showwarning("DeskNote", "Cannot restart: the program file is no longer here:\n%s" % prog,
                                   parent=parent)
            return
        self.save(manual=True)
        lock = getattr(self, "lock", None)
        if lock:
            lock.close()  # free the single-instance port for the new copy
        cmd = [prog] if getattr(sys, "frozen", False) else [sys.executable, prog]
        try:
            # the variable stops a packaged .exe from reusing this copy's temporary folder
            subprocess.Popen(cmd, close_fds=True, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
        except OSError as ex:
            if lock:
                self.lock = single_instance() or lock
            messagebox.showerror("DeskNote", "Could not restart DeskNote:\n%s" % ex, parent=parent)
            return
        self.root.destroy()

    # ---- app settings / uninstall
    def program_path(self):
        return sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)

    def open_app_dialog(self):
        if getattr(self, "app_win", None):
            try:
                self.app_win.lift()
                return
            except tk.TclError:
                self.app_win = None
        d = self.app_win = tk.Toplevel(self.root)
        d.title("DeskNote - Backup & startup")
        d.attributes("-topmost", True)
        d.resizable(False, False)
        d.protocol("WM_DELETE_WINDOW", lambda: (d.destroy(), setattr(self, "app_win", None)))
        pad = dict(padx=12, pady=3, sticky="w")
        r = 0

        def head(text):
            nonlocal r
            ttk.Label(d, text=text, font=(UI, 10, "bold")).grid(row=r, column=0, padx=12, pady=(10, 0), sticky="w")
            r += 1

        def note(text):
            nonlocal r
            ttk.Label(d, text=text, wraplength=430, foreground="#666666").grid(row=r, column=0, **pad)
            r += 1
        head("Start with Windows")
        if IS_WIN:
            st = tk.BooleanVar(value=os.path.exists(startup_path()))

            def setst():
                try:
                    set_startup(st.get())
                except Exception as ex:
                    messagebox.showerror("DeskNote", "Could not change the startup setting:\n%s" % ex, parent=d)
            ttk.Checkbutton(d, text="Open DeskNote automatically when Windows starts", variable=st,
                            command=setst).grid(row=r, column=0, **pad)
            r += 1
            note("Untick this to stop DeskNote from opening by itself. Your notes are not affected.")
        else:
            note("Only available on Windows.")
        head("Your notes")
        f = ttk.Frame(d)
        f.grid(row=r, column=0, **pad)
        ttk.Button(f, text="Back up notes…", command=lambda: self.backup(d)).pack(side="left")
        ttk.Button(f, text="Open notes folder", command=lambda: self.open_target(APP_DIR, d)).pack(side="left", padx=6)
        r += 1
        note("A backup is one .zip file with all notes and pictures. To move notes to another PC, copy the "
             "'.desknote' folder with DeskNote closed.")
        head("About")
        note("Version %s\nProgram: %s\nNotes folder: %s" % (APP_VERSION, self.program_path(), APP_DIR))
        ttk.Separator(d).grid(row=r, column=0, sticky="ew", padx=12, pady=(8, 0))
        r += 1
        f = ttk.Frame(d)
        f.grid(row=r, column=0, padx=12, pady=10, sticky="ew")
        # deliberately quiet: a small link, away from the everyday buttons (it still asks before acting)
        link = ttk.Label(f, text="Uninstall DeskNote…", font=(UI, 8, "underline"), foreground="#666666",
                         cursor="hand2", takefocus=True)
        link.pack(side="left")
        for ev in ("<Button-1>", "<Return>", "<space>"):
            link.bind(ev, lambda e: self.uninstall(d))
        Tip(link, "Remove the startup entry and the program file. You choose whether to keep your notes")
        ttk.Button(f, text="Close", command=lambda: (d.destroy(), setattr(self, "app_win", None))).pack(side="right")

    def backup(self, parent):
        self.save(manual=True)
        name = "DeskNote-backup-%s.zip" % datetime.now().strftime("%Y%m%d")
        path = filedialog.asksaveasfilename(parent=parent, title="Save backup", initialfile=name,
                                            defaultextension=".zip", filetypes=[("Zip file", "*.zip")])
        if not path:
            return
        try:
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for root, _, files in os.walk(APP_DIR):
                    for fn in files:
                        if fn.endswith(".tmp"):
                            continue
                        full = os.path.join(root, fn)
                        z.write(full, os.path.join(".desknote", os.path.relpath(full, APP_DIR)))
            messagebox.showinfo("DeskNote", "Backup saved:\n%s" % path, parent=parent)
        except Exception as ex:
            messagebox.showerror("DeskNote", "Could not save the backup:\n%s" % ex, parent=parent)

    def uninstall(self, parent):
        prog = self.program_path()
        n_notes = len(self.store.data["notes"]) + len(self.store.data["trash"])
        top = tk.Toplevel(parent)
        top.title("Uninstall DeskNote")
        top.attributes("-topmost", True)
        top.resizable(False, False)
        ttk.Label(top, wraplength=440, justify="left", text=(
            "This will:\n  1. Stop DeskNote from starting with Windows\n  2. Close DeskNote\n"
            "  3. Delete the program file:\n       %s\n\nYour %d note(s) and pictures stay in:\n       %s"
            % (prog, n_notes, APP_DIR))).pack(padx=14, pady=(12, 6), anchor="w")
        wipe = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Also delete my notes and pictures (cannot be undone)", variable=wipe).pack(
            padx=14, anchor="w")
        bt = ttk.Frame(top)
        bt.pack(anchor="e", padx=14, pady=12)

        def go():
            if wipe.get() and not messagebox.askyesno(
                    "Delete all notes?", "Really delete all %d note(s) and background pictures?\n\n"
                    "This cannot be undone. Use 'Back up notes…' first if you might want them." % n_notes,
                    parent=top, icon="warning"):
                return
            if not messagebox.askyesno("Uninstall DeskNote?", "Uninstall DeskNote now?", parent=top, icon="warning"):
                return
            if not wipe.get():
                self.save(manual=True)
            try:
                if IS_WIN:
                    set_startup(False)
            except Exception:
                pass
            self.finish_uninstall(prog, wipe.get())
        ttk.Button(bt, text="Uninstall", command=go).pack(side="left", padx=3)
        ttk.Button(bt, text="Cancel", command=top.destroy).pack(side="left", padx=3)

    def finish_uninstall(self, prog, wipe):
        """Delete the program (and optionally the notes), then close."""
        extras = [OLD_CFG] if wipe else []
        if IS_WIN:
            lines = ["@echo off", "set n=0", ":retry", "ping -n 2 127.0.0.1 >nul",
                     'del /f /q "%s"' % prog, 'if exist "%s" (' % prog,
                     "  set /a n+=1", "  if %n% LSS 15 goto retry", ")"]
            if wipe:
                lines.append('rmdir /s /q "%s"' % APP_DIR)
                lines += ['del /f /q "%s"' % x for x in extras]
            lines.append('del /f /q "%~f0"')
            cmd = os.path.join(os.environ.get("TEMP", APP_DIR), "desknote_uninstall.cmd")
            with open(cmd, "w") as f:
                f.write("\r\n".join(lines) + "\r\n")
            subprocess.Popen('cmd /c "%s"' % cmd, creationflags=0x08000000 | 0x00000200, close_fds=True)
        else:
            for x in [prog] + extras:
                try:
                    os.remove(x)
                except OSError:
                    pass
            if wipe:
                shutil.rmtree(APP_DIR, ignore_errors=True)
        self.root.destroy()
        os._exit(0)

    def open_target(self, target, parent):
        t = target.strip().strip('"')
        if re.match(r"https?://", t, re.I):
            webbrowser.open(t)
            return
        p = os.path.expandvars(t)
        if not os.path.exists(p):
            messagebox.showwarning("DeskNote", "Path not found:\n%s" % p, parent=parent)
            return
        if os.path.isfile(p) and os.path.splitext(p)[1].lower() in EXEC_EXT:
            if not messagebox.askyesno("Open file?", "This will run a program or script:\n%s\n\nContinue?" % p,
                                       parent=parent, icon="warning"):
                return
        try:
            if IS_WIN:
                os.startfile(p)
            else:
                subprocess.Popen(["xdg-open", p])
        except Exception as ex:
            messagebox.showerror("DeskNote", "Could not open:\n%s\n\n%s" % (p, ex), parent=parent)

    # ---- trash
    def open_trash(self):
        if self.trash_win:
            try:
                self.trash_win.lift()
                return
            except tk.TclError:
                self.trash_win = None
        top = self.trash_win = tk.Toplevel(self.root)
        top.title("DeskNote Trash")
        top.attributes("-topmost", True)
        top.protocol("WM_DELETE_WINDOW", lambda: (top.destroy(), setattr(self, "trash_win", None)))
        ttk.Label(top, text="Removed notes are kept for %d days." % TRASH_DAYS).pack(padx=10, pady=(8, 2), anchor="w")
        f = ttk.Frame(top)
        f.pack(side="bottom", padx=10, pady=8, anchor="e")  # before the list: never cut off
        lb = tk.Listbox(top, width=60, height=10, activestyle="none")
        lb.pack(fill="both", expand=True, padx=10, pady=4)

        def refresh():
            lb.delete(0, "end")
            for n in self.store.data["trash"]:
                title = n.get("header") or first_line(n)
                lb.insert("end", "%s   %s" % (n.get("deleted", "")[:16].replace("T", " "), title[:40]))

        def sel():
            s = lb.curselection()
            return s[0] if s else None

        def restore():
            i = sel()
            if i is None:
                return
            n = self.store.data["trash"].pop(i)
            n.pop("deleted", None)
            self.store.data["notes"].append(n)
            self.notes.append(NoteWindow(self, n))
            refresh()
            self.save()

        def forever():
            i = sel()
            if i is None:
                return
            if messagebox.askyesno("Delete forever?", "Permanently delete this note?\nThis cannot be undone.",
                                   parent=top, icon="warning"):
                self.store.data["trash"].pop(i)
                refresh()
                self.save()

        def empty():
            if self.store.data["trash"] and messagebox.askyesno(
                    "Empty Trash?", "Permanently delete all %d notes in Trash?\nThis cannot be undone."
                    % len(self.store.data["trash"]), parent=top, icon="warning"):
                self.store.data["trash"].clear()
                refresh()
                self.save()
        ttk.Button(f, text="Restore", command=restore).pack(side="left", padx=2)
        ttk.Button(f, text="Delete forever…", command=forever).pack(side="left", padx=2)
        ttk.Button(f, text="Empty Trash…", command=empty).pack(side="left", padx=2)
        refresh()
        limit_shrink(top, lb)


def single_instance():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(5)
        s.setblocking(False)
        return s
    except OSError:
        s.close()
        return None


def ask_running_to_quit():
    """A newer copy was started while another one runs: ask the running one to close."""
    try:
        c = socket.create_connection(("127.0.0.1", LOCK_PORT), timeout=1)
        c.sendall(b"QUIT")
        c.close()
    except OSError:
        pass
    import time
    for _ in range(10):
        time.sleep(0.5)
        lk = single_instance()
        if lk:
            return lk
    if IS_WIN:  # an older version does not listen: stop it by its process id
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True,
                                 creationflags=0x08000000).stdout
            for line in out.splitlines():
                if ":%d " % LOCK_PORT in line and "LISTENING" in line:
                    subprocess.run(["taskkill", "/F", "/PID", line.split()[-1]], creationflags=0x08000000)
            time.sleep(1.5)
        except Exception:
            pass
    return single_instance()


def main():
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    lock = single_instance()
    if lock is None:
        r = tk.Tk()
        r.withdraw()
        if not messagebox.askyesno(
                "DeskNote is already running",
                "DeskNote is already running (it may be an older version).\n\n"
                "Close it and start this version instead?\nYour notes are saved automatically."):
            return
        lock = ask_running_to_quit()
        r.destroy()
        if lock is None:
            r = tk.Tk()
            r.withdraw()
            messagebox.showwarning("DeskNote", "Could not close the running DeskNote.\n"
                                   "Quit it from its gear \u2699 menu, then start again.")
            return
    app = App()
    app.lock = lock
    app.poll_lock()
    app.root.mainloop()


if __name__ == "__main__":
    main()
