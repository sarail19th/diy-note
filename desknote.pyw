"""DeskNote - translucent sticky notes for the Windows desktop.

Run: double-click desknote.pyw   (needs Python 3.8+ from python.org; nothing else to install)

View mode  : a plain note. Hover it for  ⚙ (appearance)  and  ✕ (remove)  on the top bar,
             ✎ (edit)  at the bottom right and  ＋ (new note)  at the bottom left.
             Drag anywhere on the top bar to move. Drag the folded corner to resize.
             Click ☐ to tick it. Ctrl+click a link or folder path to open it.
             Double-click the text (or click ✎) to edit.
Desktop    : optionally, right-click > New > DeskNote (Backup & startup turns it on).
Groups     : right-click a note > Group. A tab at the right screen edge opens and closes each group;
             right-click the tab for more, including its style (one tab, or a tab per group).
Edit mode  : toolbars appear on the note (Format / Insert / Note). Click ✔ when done.
Wallpaper  : ⚙ > This note & app > Make wallpaper saves a desktop picture with cards to sort notes on.
Data is saved automatically (every 3 s) to  ~/.desknote/data.json
Removed notes go to Trash for 30 days.
"""
import copy
import contextlib
import ctypes
import ctypes.wintypes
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
# "DeskNote" in the right-click New menu, for this Windows user only. That menu lists file types,
# so this is a made-up one that runs a command instead of creating a file
NEW_EXT = r"Software\Classes\.desknotenew"
NEW_TYPE = "DeskNote.NewNote"
NEW_TYPE_KEY = r"Software\Classes\DeskNote.NewNote"
TRASH_DAYS = 30

PALETTE = ["#fff3a0", "#ffd6e0", "#c9f2c7", "#bfe3ff", "#e3d4ff", "#ffe0b8", "#e8e8e8", "#2b2b2b"]
GROUP_COLORS = (("Blue", "#4a90e2"), ("Green", "#5bb56a"), ("Pink", "#e8728f"), ("Yellow", "#f2c230"),
                ("Purple", "#9b7be0"), ("Orange", "#e88f3a"))
EDGE_STYLES = (("A", "One tab"), ("B", "A tab per group"))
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
# fonts that draw Thai themselves (no fallback needed); Windows is asked, this list is for elsewhere
THAI_NATIVE = {"Tahoma", "Leelawadee UI", "Leelawadee", "Angsana New", "Cordia New", "Browallia New",
               "TH Sarabun New", "THSarabunNew", "Mali", "Itim", "Sriracha", "Kodchasan", "Charm"}

UI = "TkDefaultFont"


# ------------------------------------------------------------------ helpers
BULLETS = ("•", "◦", "▪")  # one shape per level
# a line of a list: indent, then a bullet, a tick box, a number or a letter, then the words
LIST_RE = re.compile(r"^([ \t]*)(?:([•◦▪])|([☐☑])|([0-9]{1,3})([.)])|([a-z])([.)])) (.*)$")


def list_level(indent):
    return len(indent.expandtabs(4)) // 4


def list_item(line):
    """What a list line is made of, or None for ordinary writing. start..end is the mark, space included."""
    m = LIST_RE.match(line)
    if not m:
        return None
    level = list_level(m.group(1))
    if m.group(6) and not level:
        return None  # "a. " at the margin is ordinary writing
    kind = "bullet" if m.group(2) else "check" if m.group(3) else "num"
    n = int(m.group(4)) if m.group(4) else ord(m.group(6)) - 96 if m.group(6) else 0
    return {"level": level, "kind": kind, "n": n, "letter": bool(m.group(6)),
            "suffix": m.group(5) or m.group(7) or "", "start": len(m.group(1)), "end": m.start(8)}


def number_mark(n, letter, suffix):
    return (chr(97 + (n - 1) % 26) if letter else str(n)) + suffix + " "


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


def short_date(iso):
    """Date for a note's top bar, kept short so the header has room. The year only if it is not this one."""
    try:
        d = datetime.fromisoformat(iso)
    except Exception:
        return ""
    text = "%d %s" % (d.day, d.strftime("%b"))
    return text if d.year == datetime.now().year else "%s %d" % (text, d.year)


def first_line(n):
    s = "".join(seg for seg, _ in n.get("text", [])).strip()
    return s.split("\n")[0] if s else "(empty)"


def keep_off_taskbar(hwnd):
    """Make a window a tool window, so it is not in the taskbar or Alt+Tab (Windows)."""
    u = ctypes.windll.user32
    ex = u.GetWindowLongW(hwnd, -20)
    if (ex & 0x00000080) and not (ex & 0x00040000):
        return
    u.SetWindowLongW(hwnd, -20, (ex & ~0x00040000) | 0x00000080)  # remove APPWINDOW, add TOOLWINDOW
    u.ShowWindow(hwnd, 0)
    u.ShowWindow(hwnd, 8)  # SW_SHOWNA: re-map without stealing focus


def window_handle(win):
    return ctypes.windll.user32.GetAncestor(win.winfo_id(), 2) or win.winfo_id()


def startup_path():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup", "DeskNote.vbs")


def launch_parts():
    """The program (and script) that starts DeskNote without a console window."""
    if getattr(sys, "frozen", False):  # running as DeskNote.exe
        return [sys.executable]
    py = sys.executable
    pyw = py[:-10] + "pythonw.exe" if py.lower().endswith("python.exe") else py
    return [pyw, os.path.abspath(__file__)]


def bundle_dir():
    """The _internal folder beside a folder-style DeskNote.exe, else None."""
    if not getattr(sys, "frozen", False):
        return None
    libs = os.path.abspath(getattr(sys, "_MEIPASS", ""))
    home = os.path.dirname(os.path.abspath(sys.executable))
    beside = os.path.normcase(os.path.dirname(libs)) == os.path.normcase(home)
    return libs if beside and os.path.basename(libs) == "_internal" else None


def set_startup(on):
    p = startup_path()
    if not on:
        if os.path.exists(p):
            os.remove(p)
        return
    cmd = '"' + " ".join('""%s""' % part for part in launch_parts()) + '"'
    with open(p, "w", encoding="utf-8") as f:
        f.write('CreateObject("WScript.Shell").Run ' + cmd + ", 0, False\n")


def menu_command():
    return " ".join('"%s"' % part for part in launch_parts()) + " --new"


def menu_icon():
    """The New menu picture: a yellow note with a red push pin (needs Pillow)."""
    im = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    paper, edge, fold = "#ffe46b", "#b8860b", "#ffc933"
    shape = [(90, 200), (934, 200), (934, 664), (664, 934), (90, 934)]
    corner = [(664, 934), (664, 664), (934, 664)]
    d.polygon(shape, fill=paper)
    d.polygon(corner, fill=fold)
    for pts in (shape + shape[:1], corner):
        d.line(pts, fill=edge, width=56, joint="curve")
    for x, y in shape:  # rounded corners
        d.ellipse((x - 27, y - 27, x + 27, y + 27), fill=edge)
    for y, end in ((480, 780), (660, 540)):  # two lines of writing
        d.rounded_rectangle((220, y, end, y + 76), 38, fill=edge)
    d.ellipse((362, 30, 662, 330), fill="#f0524f", outline="#9c2320", width=44)
    d.ellipse((432, 90, 512, 170), fill="#ffb9b7")
    return im.resize((256, 256), Image.LANCZOS)


def menu_icon_path():
    return os.path.join(APP_DIR, "menu.ico")


def desktop_menu_on():
    """True if the New menu entry exists and starts this copy of DeskNote."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, NEW_EXT + r"\ShellNew") as k:
            return winreg.QueryValueEx(k, "Command")[0] == menu_command()
    except (ImportError, OSError):
        return False


def set_desktop_menu(on):
    import winreg
    user = winreg.HKEY_CURRENT_USER
    icon = menu_icon_path()
    if on:
        winreg.SetValue(user, NEW_EXT, winreg.REG_SZ, NEW_TYPE)
        winreg.SetValue(user, NEW_TYPE_KEY, winreg.REG_SZ, "DeskNote")  # the menu text
        if HAVE_PIL:  # without it Windows shows a blank page
            os.makedirs(APP_DIR, exist_ok=True)
            menu_icon().save(icon, format="ICO", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 256)])
            winreg.SetValue(user, NEW_TYPE_KEY + r"\DefaultIcon", winreg.REG_SZ, icon)
        with winreg.CreateKey(user, NEW_EXT + r"\ShellNew") as k:
            winreg.SetValueEx(k, "Command", 0, winreg.REG_SZ, menu_command())
    else:
        # the first removes the menu item; the others stay if Windows has added keys inside them
        if os.path.exists(icon):
            os.remove(icon)
        for key in (NEW_EXT + r"\ShellNew", NEW_EXT, NEW_TYPE_KEY + r"\DefaultIcon", NEW_TYPE_KEY):
            try:
                winreg.DeleteKey(user, key)
            except FileNotFoundError:
                pass
            except OSError:
                if key.endswith("ShellNew"):
                    raise
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # tell Windows file types changed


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


_has_thai = {}


def has_thai(family):
    """True if the font draws Thai itself, so Thai needs no other font and no scaling."""
    if not IS_WIN:
        return family in THAI_NATIVE
    if family not in _has_thai:
        _has_thai[family] = _ask_windows_thai(family)
    return _has_thai[family]


def _ask_windows_thai(family):
    """Both checks are needed: symbol and old bitmap fonts return glyphs for Thai codes, and some fonts
    claim Thai in their signature without having the letters."""
    W = ctypes.wintypes
    gdi = ctypes.WinDLL("gdi32")  # a private copy, so the types set here affect nothing else
    gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleDC.argtypes = W.HDC, [W.HDC]
    gdi.CreateFontW.restype = W.HFONT
    gdi.CreateFontW.argtypes = [ctypes.c_int] * 5 + [W.DWORD] * 8 + [W.LPCWSTR]
    gdi.SelectObject.restype, gdi.SelectObject.argtypes = W.HGDIOBJ, [W.HDC, W.HGDIOBJ]
    gdi.DeleteObject.argtypes, gdi.DeleteDC.argtypes = [W.HGDIOBJ], [W.HDC]
    gdi.GetTextFaceW.argtypes = [W.HDC, ctypes.c_int, W.LPWSTR]
    gdi.GetTextCharsetInfo.argtypes = [W.HDC, ctypes.c_void_p, W.DWORD]
    gdi.GetGlyphIndicesW.restype = W.DWORD
    gdi.GetGlyphIndicesW.argtypes = [W.HDC, W.LPCWSTR, ctypes.c_int, ctypes.POINTER(W.WORD), W.DWORD]
    dc = gdi.CreateCompatibleDC(None)
    font = gdi.CreateFontW(-20, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, family)
    old = gdi.SelectObject(dc, font)
    try:
        face = ctypes.create_unicode_buffer(64)
        gdi.GetTextFaceW(dc, 64, face)
        if face.value.lower() != family.lower():  # not installed: Windows picked a substitute
            return False
        signature = (W.DWORD * 6)()
        gdi.GetTextCharsetInfo(dc, signature, 0)
        sample = "กสิ่"
        glyphs = (W.WORD * len(sample))()
        gdi.GetGlyphIndicesW(dc, sample, len(sample), glyphs, 1)  # 1: mark missing letters 0xFFFF
        return bool(signature[0] & (1 << 24)) and all(g != 0xFFFF for g in glyphs)  # bit 24: Thai
    finally:
        gdi.SelectObject(dc, old)
        gdi.DeleteObject(font)
        gdi.DeleteDC(dc)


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
            tw.update_idletasks()  # keep it on the screen when the widget is at the right edge
            x = max(0, min(self.w.winfo_rootx(), tw.winfo_screenwidth() - tw.winfo_reqwidth()))
            tw.geometry("+%d+%d" % (x, self.w.winfo_rooty() + self.w.winfo_height() + 4))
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
    guide = ttk.Frame(top)
    guide.pack(padx=8, pady=6)
    ttk.Label(guide, image=pic(top, "guide_crop")).pack(side="left", padx=(0, 10))
    ttk.Label(guide, text="Drag a box around the note itself.\nLeave out shadows and the background.").pack(side="left")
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
    ttk.Button(bt, text="Select whole picture", command=reset).pack(side="left", padx=2)
    ttk.Button(bt, text="Use this crop", command=ok).pack(side="left", padx=2)
    ttk.Button(bt, text="Cancel", command=top.destroy).pack(side="left", padx=2)


# ------------------------------------------------------------------ dialog look: pictures and styles
BLUE = "#1f5fae"
FOOT = "#f3f4f6"
RED = "#d93025"


def draw_icon(name, k):
    """Small line drawings for buttons and hints (need Pillow). `k` is the screen scale (1 = 96 dpi)."""
    name, _, tone = name.partition("@")
    big = {"pic": (34, 28), "crop": (34, 28), "area": (34, 28), "thin": (42, 32), "thick": (42, 32),
           "faded": (42, 32), "solid": (42, 32), "desktop": (90, 54), "ontop": (90, 54),
           "guide_area": (130, 96), "guide_crop": (190, 70)}
    w, h = big.get(name, (20, 20))
    S = 4 * k
    ink = (255, 255, 255, 255) if tone == "w" else (43, 76, 116, 255)
    img = Image.new("RGBA", (int(w * S), int(h * S)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def xy(v):
        return [c * S for c in v]

    def line(*v, c=ink, t=1.5):
        d.line(xy(v), fill=c, width=max(1, int(t * S)), joint="curve")

    def rect(*v, fill=None, c=ink, t=1.5):
        d.rectangle(xy(v), fill=fill, outline=c, width=max(1, int(t * S)) if c else 0)

    def oval(*v, fill=None, c=ink, t=1.5):
        d.ellipse(xy(v), fill=fill, outline=c, width=max(1, int(t * S)) if c else 0)

    def arc(*v, a=0, b=360):
        d.arc(xy(v), a, b, fill=ink, width=max(1, int(1.5 * S)))

    def dashes(x0, y0, x1, y1, c=ink, t=1.2, step=5):
        for x in range(int(x0), int(x1), step):
            for y in (y0, y1):
                line(x, y, min(x + step * 0.6, x1), y, c=c, t=t)
        for y in range(int(y0), int(y1), step):
            for x in (x0, x1):
                line(x, y, x, min(y + step * 0.6, y1), c=c, t=t)

    gold, paper, edge = "#f6c64d", "#fffae4", "#777766"
    if name == "look":
        rect(3, 3, 17, 17)
        line(3, 14, 7, 10, 11, 14, 13, 12, 17, 16)
        oval(11, 5.5, 14, 8.5)
    elif name == "text":
        line(2, 16, 6.5, 4, 11, 16)
        line(3.5, 12, 9.5, 12)
        line(13, 16, 13, 11, 14, 9, 16.5, 9, 18, 11, 18, 16)
        line(13, 13, 18, 13)
    elif name == "gear":
        oval(7, 7, 13, 13)
        for v in ((10, 2, 10, 5), (10, 15, 10, 18), (2, 10, 5, 10), (15, 10, 18, 10),
                  (4.3, 4.3, 6.5, 6.5), (13.5, 13.5, 15.7, 15.7), (15.7, 4.3, 13.5, 6.5), (6.5, 13.5, 4.3, 15.7)):
            line(*v)
    elif name == "pic":
        rect(2, 3, 32, 25)
        oval(8, 7, 14, 13)
        line(2, 22, 11, 14, 18, 20, 23, 16, 32, 24)
    elif name == "crop":
        line(10, 1, 10, 21, 28, 21)
        line(5, 7, 23, 7, 23, 27)
    elif name == "area":
        rect(2, 2, 32, 26, fill=gold, c=edge, t=1)
        rect(8, 7, 26, 21, fill="white", c=None)
        dashes(8, 7, 26, 21)
        line(11, 12, 23, 12)
        line(11, 16, 20, 16)
    elif name in ("thin", "thick", "solid", "faded"):
        inset = {"thin": (3, 3), "thick": (11, 10)}.get(name, (6, 6))
        rect(1, 1, 41, 31, fill=gold, c=edge, t=1)
        rect(inset[0], inset[1], 42 - inset[0], 32 - inset[1], fill=paper, c=None)
        if name == "faded":
            img.putalpha(img.getchannel("A").point(lambda v: int(v * 0.3)))
    elif name == "remove":
        line(4, 6, 16, 6)
        line(8, 6, 8, 3.5, 12, 3.5, 12, 6)
        line(6, 6, 7, 17, 13, 17, 14, 6)
    elif name == "wall":
        rect(2, 3, 18, 17)
        line(7.3, 3, 7.3, 17)
        line(12.7, 3, 12.7, 17)
    elif name == "dup":
        rect(3, 3, 13, 14)
        line(13, 6, 17, 6, 17, 17, 7, 17, 7, 14)
    elif name == "trash":
        line(3, 7, 17, 7, 15, 17, 5, 17, 3, 7)
        line(7, 7, 7, 4, 13, 4, 13, 7)
        line(8, 10, 8, 14)
        line(12, 10, 12, 14)
    elif name == "disk":
        line(3, 3, 14, 3, 17, 6, 17, 17, 3, 17, 3, 3)
        line(6, 3, 6, 8, 13, 8, 13, 3)
        line(6, 17, 6, 12, 14, 12, 14, 17)
    elif name == "quit":
        arc(3, 4, 17, 18, a=-55, b=235)
        line(10, 2, 10, 10)
    elif name == "restart":
        arc(4, 4, 16, 16, a=0, b=315)
        line(14.5, 2, 14.5, 7, 9.5, 7)
    elif name in ("desktop", "ontop"):
        rect(0, 0, 90, 54, fill="#cfe0f3", c=None)

        def note():
            rect(10, 8, 44, 42, fill="#fff3a0", c="#888877", t=1)

        def window():
            rect(28, 16, 80, 48, fill="white", c="#445566", t=1)
            rect(28, 16, 80, 23, fill="#445566", c=None)
        for draw in ((note, window) if name == "desktop" else (window, note)):
            draw()
    elif name == "guide_area":
        rect(1, 1, 129, 95, fill=gold, c=edge, t=1)
        rect(26, 22, 104, 74, fill=paper, c=None)
        dashes(26, 22, 104, 74, c="#c0392b", t=2, step=8)
        for y in (42, 50):
            line(40, y, 90 if y == 42 else 76, y, c="#999999")
        for v, head in (((3, 48, 23, 48), (19, 44, 23, 48, 19, 52)), ((127, 48, 107, 48), (111, 44, 107, 48, 111, 52)),
                        ((65, 3, 65, 19), (61, 15, 65, 19, 69, 15)), ((65, 93, 65, 77), (61, 81, 65, 77, 69, 81))):
            line(*v, c=BLUE, t=2)
            line(*head, c=BLUE, t=2)
    elif name == "guide_crop":
        rect(1, 5, 77, 65, fill="#9aa5b1", c=None)
        rect(18, 14, 60, 56, fill=gold, c=None)
        rect(26, 22, 52, 48, fill=paper, c=None)
        rect(15, 11, 63, 59, c="#ff3366", t=2)
        line(88, 35, 110, 35, c="#333333", t=2)
        line(103, 29, 110, 35, 103, 41, c="#333333", t=2)
        rect(122, 5, 182, 65, fill=gold, c=None)
        rect(133, 16, 171, 54, fill=paper, c=None)
    gap = 5 if h <= 28 and name not in ("thin", "thick", "faded", "solid") else 0
    out = img.resize((max(1, int(w * k)), max(1, int(h * k))), Image.LANCZOS)
    if gap:  # space between the icon and the button text
        wide = Image.new("RGBA", (out.width + int(gap * k), out.height), (0, 0, 0, 0))
        wide.paste(out, (0, 0))
        out = wide
    return out


def pen_picture(wd, color):
    """The edit pen as a right hand holds it, tip down to the left: ✎ turned left to right.
    None without Pillow or the symbol font; the button then shows the plain ✎."""
    if not HAVE_PIL:
        return None
    try:
        from PIL import ImageFont
        px = round(12 * wd.winfo_fpixels("1i") / 72) * 4  # drawn large, then shrunk: smooth thin lines
        try:
            font = ImageFont.truetype("msgothic.ttc", px)  # the pencil Windows shows for ✎ in a label
        except OSError:
            font = ImageFont.truetype("seguisym.ttf", px)
        label = tkfont.Font(root=wd, font=(UI, 12, "bold"))  # the same room as the ✎ text takes
        w, h = label.measure("✎"), label.metrics("linespace")
        box = font.getbbox("✎")
        ink = Image.new("L", (w * 4, h * 4), 0)
        at = ((w * 4 - box[2] - box[0]) // 2, (h * 4 - box[3] - box[1]) // 2)
        ImageDraw.Draw(ink).text(at, "✎", font=font, fill=255, stroke_width=1, stroke_fill=255)  # as bold as the label
        ink = ink.resize((w, h), Image.Resampling.LANCZOS)
        pen = Image.new("RGBA", (w, h), color)
        pen.putalpha(ink.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
        return ImageTk.PhotoImage(pen, master=wd)
    except Exception:
        return None


def scale_of(wd):
    return max(1.0, wd.winfo_fpixels("1i") / 96.0)


def pic(wd, name):
    """Cached picture for a button or label; "" (no picture) without Pillow."""
    if not HAVE_PIL:
        return ""
    cache = wd._root().__dict__.setdefault("_pics", {})
    if name not in cache:
        cache[name] = ImageTk.PhotoImage(draw_icon(name, scale_of(wd)), master=wd._root())
    return cache[name]


def swatch(img, color, w, h):
    img.put("#666666", to=(0, 0, w, h))
    img.put(color, to=(1, 1, w - 1, h - 1))


def dialog_styles(wd):
    """White dialogs with dark headings, so the parts stand out."""
    st = ttk.Style(wd)
    for name in ("W.TFrame", "W.TLabel", "W.TCheckbutton", "W.TRadiobutton",
                 "W.Horizontal.TScale", "W.TSeparator"):
        st.configure(name, background="white")
    st.configure("Head.W.TLabel", font=(UI, 10, "bold"))
    st.configure("Soft.W.TLabel", foreground="#5f6368")
    st.configure("Value.W.TLabel", foreground=BLUE, font=(UI, 10, "bold"))
    st.configure("Foot.TFrame", background=FOOT)
    st.configure("Saved.TLabel", background=FOOT, foreground="#1d7a3c")
    st.configure("Link.TLabel", background=FOOT, foreground="#666666", font=(UI, 8, "underline"))


def section(parent, text, row, soft=""):
    """Bold heading with a line under it."""
    f = ttk.Frame(parent, style="W.TFrame")
    f.grid(row=row, column=0, sticky="ew", padx=10, pady=(7, 2))
    top = ttk.Frame(f, style="W.TFrame")
    top.pack(fill="x")
    ttk.Label(top, text=text, style="Head.W.TLabel").pack(side="left")
    if soft:
        ttk.Label(top, text="  " + soft, style="Soft.W.TLabel").pack(side="left")
    ttk.Separator(f, style="W.TSeparator").pack(fill="x")


def footer(d, done, saved=True):
    """Bottom strip of a settings window. Changes apply at once, so the button only closes."""
    f = ttk.Frame(d, style="Foot.TFrame", padding=(10, 7))
    if saved:
        ttk.Label(f, text="\u2713 Changes are saved automatically", style="Saved.TLabel").pack(side="left")
    ttk.Button(f, text="Done", command=done, default="active").pack(side="right")
    return f


def keep_on_screen(d, x, y):
    """Place a dialog near (x, y) without letting its bottom or right edge leave the main screen."""
    d.update_idletasks()
    sw, sh = d.winfo_screenwidth(), d.winfo_screenheight()
    if 0 <= x < sw:
        x = max(0, min(x, sw - d.winfo_reqwidth() - int(20 * scale_of(d))))  # room for the window frame
        y = max(0, min(y, sh - d.winfo_reqheight() - int(90 * scale_of(d))))
    d.geometry("+%d+%d" % (x, y))


def resolve_thai(name, fallback):
    """The font that draws Thai: the chosen one if installed, else a Windows Thai font."""
    have = set(installed_fonts())
    for f in (name, "Leelawadee UI", "Tahoma"):
        if f and f in have:
            return f
    return fallback


def font_rows(d, parent, get, put):
    """English and Thai font choosers. `get()` returns the current four values, `put(**changes)` applies them.
    Returns (frame, refresh, flush); flush applies a size that was typed but not yet entered."""
    f = ttk.Frame(parent, style="W.TFrame")
    fams = installed_fonts()
    fam_vars = {"font": tk.StringVar(), "thai_font": tk.StringVar()}
    num_vars = {"size": tk.StringVar(), "thai_scale": tk.StringVar()}
    state = {"quiet": False, "job": None, "dirty": set()}
    root = parent._root()

    def flush(*_):
        if state["job"]:
            root.after_cancel(state["job"])
            state["job"] = None
        dirty, state["dirty"] = state["dirty"], set()
        now, changes = get(), {}
        for key in dirty:
            try:
                v = int(num_vars[key].get())
            except ValueError:
                continue
            if key == "size" and 6 <= v <= 96 and v != int(now["size"]):
                changes["size"] = v
            elif key == "thai_scale" and 50 <= v <= 250 and v != int(round(float(now["thai_scale"]) * 100)):
                changes["thai_scale"] = v / 100.0
        if changes:  # all at once: applying one redraws the fields
            put(**changes)

    def typed(key):
        if state["quiet"]:
            return
        state["dirty"].add(key)
        if state["job"]:
            root.after_cancel(state["job"])
        state["job"] = root.after(700, lambda: d.winfo_exists() and flush())

    def refresh():
        v = get()
        state["quiet"] = True
        for key, var in fam_vars.items():
            var.set(v[key])
        if "size" not in state["dirty"]:
            num_vars["size"].set(str(int(v["size"])))
        if "thai_scale" not in state["dirty"]:
            num_vars["thai_scale"].set(str(int(round(float(v["thai_scale"]) * 100))))
        state["quiet"] = False

    def chooser(r, label, fkey, nkey, nlabel, lo, hi, step):
        ttk.Label(f, text=label, style="W.TLabel").grid(row=r, column=0, sticky="w", padx=(0, 8), pady=2)
        cb = ttk.Combobox(f, textvariable=fam_vars[fkey], values=fams, state="readonly", width=18)
        cb.grid(row=r, column=1, pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: (cb.selection_clear(), put(**{fkey: fam_vars[fkey].get()})))
        cb.bind("<MouseWheel>", lambda e: "break")  # scrolling past must not change the font
        ttk.Button(f, text="More fonts", command=lambda: font_picker(
            d, get()[fkey], lambda fam: put(**{fkey: fam}))).grid(row=r, column=2, padx=5, pady=2)
        ttk.Label(f, text=nlabel, style="W.TLabel").grid(row=r, column=3, sticky="e", padx=(2, 4))
        sp = ttk.Spinbox(f, textvariable=num_vars[nkey], from_=lo, to=hi, increment=step, width=5, command=flush)
        sp.grid(row=r, column=4, sticky="w", pady=2)
        sp.bind("<Return>", flush)
        sp.bind("<FocusOut>", flush)
        num_vars[nkey].trace_add("write", lambda *a: typed(nkey))
    chooser(0, "English", "font", "size", "Size", 8, 96, 1)
    chooser(1, "Thai", "thai_font", "thai_scale", "Size %", 70, 200, 5)
    refresh()
    return f, refresh, flush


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
        self._status = ""
        self.hrs = {}
        self.cwin = None
        self.fitting = False
        self.fitbar = None
        self._bgjob = None
        self._pil = None
        self._pil_path = None
        self.photo = None
        self.pen = None
        self.starts = {}  # text marks on the first number of each list level, with that number
        self.nlines = 1
        self.list_job = None
        self.undoing = False
        self.hang_tags = set()
        n.setdefault("thai_scale", 1.2)
        n.setdefault("thai_font", "")
        n.setdefault("bg", default_bg())
        for k, v in default_bg().items():
            n["bg"].setdefault(k, v)
        self.hidden = app.group_closed(n)  # its group is closed: built, but not shown
        w = tk.Toplevel(app.root)
        self.win = w
        if self.hidden:
            w.withdraw()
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
        if os.name != "nt" or self.hidden:  # re-mapping a hidden note would show it
            return
        try:
            keep_off_taskbar(self.hwnd())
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
        # alone at the far right, away from edit and settings, so it is not clicked by habit
        self.btn_x = self._lbl("✕", self.click_remove, "Remove note (goes to Trash)")
        self.x_hot = False
        self.btn_x.bind("<Enter>", lambda e: self.hot_x(True), add="+")
        self.btn_x.bind("<Leave>", lambda e: self.hot_x(False), add="+")
        self.date_lbl = tk.Label(self.bar, font=(UI, 8))
        self.title_var = tk.StringVar(value=n["header"])
        self.title = tk.Entry(self.bar, textvariable=self.title_var, relief="flat", bd=0, width=1,
                              highlightthickness=0, font=(UI, 11, "bold"))
        self.title_var.trace_add("write", lambda *a: self.on_title())
        self.title_lbl = tk.Label(self.bar, anchor="w", font=(UI, 11, "bold"))
        self.drag = tk.Label(self.bar, text="", anchor="w", font=(UI, 9))
        for wd in (self.bar, self.date_lbl, self.drag, self.title_lbl):
            wd.config(cursor="fleur")  # four arrows: these parts drag the note
            wd.bind("<ButtonPress-1>", self.drag_start)
            wd.bind("<B1-Motion>", self.drag_move)
        Tip(self.title_lbl, "Drag to move the note")
        self.date_tip = Tip(self.date_lbl, "")  # the full date and time
        self.bottom = tk.Frame(o)
        self.grip = tk.Canvas(self.bottom, width=26, height=22, highlightthickness=0,
                              cursor=("size_nw_se" if IS_WIN else "bottom_right_corner"))
        self.grip.pack(side="right")  # packed first, so a narrow note never loses it
        self.btn_new = tk.Label(self.bottom, text="＋", cursor="hand2", padx=7, pady=0, bd=0,
                                font=(UI, 11, "bold"))
        self.btn_new.pack(side="left")
        self.btn_new.bind("<Button-1>", lambda e: self.app.new_note() if (self.hover or self.editing) else None)
        Tip(self.btn_new, "New note (Ctrl+N)")
        self.date_foot = tk.Label(self.bottom, font=(UI, 8), bd=0)
        self.foot_tip = Tip(self.date_foot, "")
        self.status = tk.Label(self.bottom, text="", font=(UI, 8), anchor="w")
        self.status.pack(side="left", padx=(4, 8))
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
        t.bind("<space>", self.on_space)
        t.bind("<BackSpace>", self.on_backspace)
        t.bind("<<Undo>>", self.on_undo)
        t.bind("<<Redo>>", self.on_undo)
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
        # floats in the bottom right corner of the writing area, only while wanted (see place_edit)
        self.btn_edit = tk.Label(t, text="✎", cursor="hand2", padx=5, pady=0, bd=0, highlightthickness=1,
                                 font=(UI, 12, "bold"))
        self.btn_edit.bind("<Button-1>", lambda e: self.toggle_edit())
        self.edit_tip = Tip(self.btn_edit, "Edit this note")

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
        m.add_command(label="All fonts", command=lambda: font_picker(self.win, "", self.set_family))
        m.add_command(label="Thai font", command=lambda: font_picker(self.win, self.thai_family(), self.set_thai_font))
        mb.config(menu=m)
        btn(r, "Link", self.make_link, "Make the selected words a link to a web address or folder")
        btn(r, "Clear", self.clear_fmt, "Remove styling from the selected words")
        btn(r, "•≡", lambda: self.toggle_list("bullet"), "Bulleted list (or type - and a space)")
        btn(r, "1≡", lambda: self.toggle_list("num"), "Numbered list (or type 1. and a space)")
        r = row("INSERT")
        btn(r, "☐ Checkbox", self.insert_checks, "Insert checkbox lines (you can also type [] and a space)")
        btn(r, "→ Indent", lambda: self.indent(False), "Indent line (Tab)")
        btn(r, "← Outdent", lambda: self.indent(True), "Outdent line (Shift+Tab)")
        btn(r, "― Line", self.insert_hr, "Insert a horizontal line")
        btn(r, "☺ Emoji", self.emoji_picker, "Insert emoticons and symbols")
        r = row("NOTE")
        btn(r, "＋ New", self.app.new_note, "New note (Ctrl+N)")
        btn(r, "✓ Save", lambda: self.app.save(manual=True), "Save now (Ctrl+S). Notes also autosave")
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
            messagebox.showinfo("DeskNote", "Pick a theme or a picture first (⚙ > Look > Theme).", parent=self.dialog_parent())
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
        self.settings_changed()

    def use_color(self, c):
        self.remember_picture()
        self.n["bg"]["mode"] = "color"
        self.n["color"] = c
        self.bg_changed()

    def use_theme(self, name, frame=0.7):
        if not HAVE_PIL:
            messagebox.showinfo("DeskNote", "Themes need Pillow. Open Command Prompt and run:\n\n    pip install pillow\n\nthen restart DeskNote.", parent=self.dialog_parent())
            return
        t = THEMES[name]
        self.remember_picture()
        self.n["bg"].update(mode="theme", theme=name, frame=frame, inset=frame_inset(name, frame), paper=t["paper"])
        self.n["color"] = t["main"]
        self.bg_changed()

    def remember_picture(self):
        """Keep the picture's writing area and colours before switching to something else."""
        bg = self.n["bg"]
        if bg["mode"] == "image":
            bg["pic"] = dict(inset=list(bg["inset"]), paper=bg["paper"], color=self.n["color"])

    def use_background(self, mode, parent):
        """A radio button in Note settings: switch to that kind of background."""
        bg = self.n["bg"]
        if mode == bg["mode"]:
            return
        if mode == "color":
            self.use_color(self.n["color"])
        elif mode == "theme":
            if bg["theme"] in THEMES:
                self.use_theme(bg["theme"], bg.get("frame", 0.7))
            else:
                self.use_theme(next(iter(THEMES)))
        elif not (HAVE_PIL and bg["image"] and os.path.exists(bg["image"])):
            self.choose_image(parent)  # no earlier picture
        else:
            old = bg.get("pic")
            if not old:
                inset = [0.12, 0.1, 0.12, 0.14]
                with Image.open(bg["image"]) as im:
                    color, paper = image_colors(im.convert("RGB"), inset)
                old = dict(inset=inset, paper=paper, color=color)
            bg.update(mode="image", inset=list(old["inset"]), paper=old["paper"])
            self.n["color"] = old["color"]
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
            messagebox.showinfo("DeskNote", "Choose a picture first (Use my picture).", parent=parent)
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
        top.title("Set the writing area")
        top.attributes("-topmost", True)
        top.resizable(False, False)
        top.configure(bg="white")
        dialog_styles(top)
        k = scale_of(top)
        body = ttk.Frame(top, style="W.TFrame", padding=(10, 8))
        body.pack(fill="both")
        guide = ttk.Frame(body, style="W.TFrame")
        guide.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Label(guide, image=pic(top, "guide_area"), style="W.TLabel").pack(side="left", padx=(0, 10))
        words = ttk.Frame(guide, style="W.TFrame")
        words.pack(side="left")
        ttk.Label(words, text="Move the sliders until the dashed text box\nfits the blank paper.",
                  style="W.TLabel").pack(anchor="w")
        ttk.Label(words, text="Each slider pushes one edge inwards.", style="Soft.W.TLabel").pack(anchor="w")
        for i, name in enumerate(("Left margin", "Top margin", "Right margin", "Bottom margin")):
            ttk.Label(body, text=name, style="W.TLabel").grid(row=i + 1, column=0, sticky="w")
            v = tk.DoubleVar(value=bg["inset"][i])
            pct = ttk.Label(body, text="%d%%" % round(bg["inset"][i] * 100), style="Value.W.TLabel", width=4,
                            anchor="e")
            pct.grid(row=i + 1, column=2, sticky="e")

            def upd(_=None, i=i, v=v, pct=pct):
                bg["inset"][i] = round(min(0.45, max(0.0, v.get())), 3)
                pct.config(text="%d%%" % round(bg["inset"][i] * 100))
                self.place_text()
                self.touch()
            ttk.Scale(body, from_=0.0, to=0.45, variable=v, command=upd, length=int(220 * k),
                      style="W.Horizontal.TScale").grid(row=i + 1, column=1, padx=8, pady=3)
        chip = tk.PhotoImage(master=top, width=int(18 * k), height=int(14 * k))
        top._chip = chip

        def show_chip():
            swatch(chip, bg.get("paper") or self.n["color"], int(18 * k), int(14 * k))

        def paper():
            c = colorchooser.askcolor(parent=top, title="Paper color (text box)")
            if c and c[1]:
                bg["paper"] = c[1]
                self.apply_theme()
                show_chip()

        def auto():
            if bg["mode"] == "image" and self.pil_image() is not None:
                bg["paper"] = image_colors(self.pil_image(), bg["inset"])[1]
            elif bg["mode"] == "theme":
                bg["paper"] = THEMES[bg["theme"]]["paper"]
            self.apply_theme()
            show_chip()
        bt = ttk.Frame(body, style="W.TFrame")
        bt.grid(row=5, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Button(bt, text=" Paper color", image=chip, compound="left", command=paper).pack(side="left")
        ttk.Button(bt, text="Auto paper color", command=auto).pack(side="left", padx=6)
        show_chip()
        footer(top, top.destroy).pack(fill="x")

    def layout_bar(self):
        n = self.n
        for wd in (self.btn_col, self.btn_gear, self.btn_x, self.date_lbl, self.date_foot, self.title,
                   self.title_lbl, self.drag):
            wd.pack_forget()
        self.btn_col.pack(side="left")
        if not n["collapsed"]:  # a collapsed note is only its top bar: no remove button there
            self.btn_x.pack(side="right")
        self.btn_gear.pack(side="left")
        if n["show_date"]:
            full = "Added " + pretty_date(n["created"])
            if n["collapsed"]:  # no bottom strip to show it in
                self.date_lbl.config(text=short_date(n["created"]))
                self.date_tip.text = full
                self.date_lbl.pack(side="right", padx=4)
            else:
                self.date_foot.config(text="Added " + short_date(n["created"]))
                self.foot_tip.text = full
                self.date_foot.pack(side="left", padx=(2, 0), before=self.status)
        self.paint_status()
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
        self.btn_edit.config(text="✔" if self.editing else "✎",
                             image="" if self.editing or not self.pen else self.pen)
        self.show_btns(self.hover)

    def show_btns(self, v):
        c = self.fg if (v or self.editing) else self.barbg
        self.btn_gear.config(fg=c)
        self.btn_new.config(fg=self.fg if (v or self.editing) else self.n["color"])
        self.paint_x()
        self.place_edit(v)

    def place_edit(self, v):
        """The edit button covers a little text, so it is there only under the mouse or while editing."""
        if (v or self.editing) and not self.n["collapsed"]:
            self.btn_edit.place(relx=1.0, rely=1.0, anchor="se", x=-3, y=-3, bordermode="outside")
        else:
            self.btn_edit.place_forget()

    def paint_x(self):
        """Remove button: shown only under the mouse, red when pointed at."""
        if self.x_hot:
            self.btn_x.config(bg=RED, fg="white")
        else:
            self.btn_x.config(bg=self.barbg, fg=self.fg if self.hover else self.barbg)

    def hot_x(self, on):
        self.x_hot = on
        self.paint_x()

    def click_remove(self):
        self.hot_x(False)
        self.app.delete_note(self)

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
        for wd in (self.bar, self.btn_col, self.btn_gear, self.date_lbl, self.drag,
                   self.title_lbl, self.tools):
            wd.config(bg=bar)
        self.btn_col.config(fg=fg)
        self.date_lbl.config(fg=sub)
        self.drag.config(fg=sub)
        self.title_lbl.config(fg=fg)
        self.title.config(bg=bar, fg=fg, insertbackground=fg, disabledbackground=bar)
        self.bottom.config(bg=bg)
        self.status.config(bg=bg, fg=sub)
        self.date_foot.config(bg=bg, fg=sub)
        self.btn_new.config(bg=bg)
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
        corner = shade(self.tbg, 1.5 if is_dark(self.tbg) else 0.92)
        self.btn_edit.config(bg=corner, fg=self.tfg, highlightbackground=edge, highlightcolor=edge)
        self.pen = pen_picture(self.btn_edit, self.tfg)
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
        return resolve_thai(self.n.get("thai_font"), self.n["font"])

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
                    if not has_thai(d.get("family", n["font"])):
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
        self.hang_lines()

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
        if self.has_sel():
            self.apply_fmt(family=fam)
            return
        self.n["font"] = fam
        self.drop_fmt("family")
        self.apply_theme()
        self.set_status("Font set for the whole note")
        self.settings_changed()

    def set_size(self, v):
        if self.has_sel():
            self.apply_fmt(size=v)
            return
        self.n["size"] = int(v)
        self.drop_fmt("size")
        self.apply_theme()
        self.set_status("Size set for the whole note")
        self.settings_changed()

    def set_thai_font(self, fam):
        self.n["thai_font"] = fam
        self.apply_thai()
        self.set_status("Thai font set")
        self.settings_changed()

    def note_fonts(self):
        n = self.n
        return dict(font=n["font"], size=n["size"], thai_font=self.thai_family(),
                    thai_scale=n.get("thai_scale", 1.2))

    def put_note_fonts(self, font=None, size=None, thai_font=None, thai_scale=None):
        """Fonts chosen in Note settings: always for the whole note, whatever is selected."""
        n = self.n
        if font:
            n["font"] = font
            self.drop_fmt("family")
        if size:
            n["size"] = int(size)
            self.drop_fmt("size")
        if thai_font:
            n["thai_font"] = thai_font
        if thai_scale:
            n["thai_scale"] = thai_scale
        if font or size:
            self.apply_theme()
        else:
            self.apply_thai()
        self.set_status("Font set for the whole note")
        self.settings_changed()

    def settings_changed(self):
        """Keep an open Note settings window showing the current values."""
        s = self.settings
        if s and s.winfo_exists() and hasattr(s, "_refresh"):
            s._refresh()

    def sel_runs(self):
        t = self.text
        r = t.tag_ranges("sel")
        if not r:
            self.set_status("Select some words first")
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
            self.set_status("Select some words first")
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
        self.nlines = self.line_count()
        self.record_starts()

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
                self.queue_list()
                if self.rescan_job:
                    self.win.after_cancel(self.rescan_job)
                self.rescan_job = self.win.after(400, self.rescan)

    def touch(self):
        self.set_status("Editing…")

    def sel_lines(self):
        """First and last line of the selection, or the cursor's line twice."""
        t = self.text
        if not t.tag_ranges("sel"):
            a = int(t.index("insert").split(".")[0])
            return a, a
        a = int(t.index("sel.first").split(".")[0])
        b = int(t.index("sel.last").split(".")[0])
        if t.index("sel.last").endswith(".0") and b > a:
            b -= 1
        return a, b

    def indent(self, back):
        t = self.text
        if not self.editing:
            return "break"
        a, b = self.sel_lines()
        listed = []
        with self.one_undo():
            for ln in range(a, b + 1):
                old = list_item(self.line_text(ln))
                if back:
                    line = self.line_text(ln)
                    k = 1 if line.startswith("\t") else min(4, len(line) - len(line.lstrip(" ")))
                    if k:
                        t.delete("%d.0" % ln, "%d.%d" % (ln, k))
                else:
                    t.insert("%d.0" % ln, "    ")
                if old:
                    listed.append(ln)
                    self.relevel(ln, old)
            if listed:
                self.renumber(listed[0])
        return "break"

    # ---- bullets and numbering: the marks are ordinary characters, like the tick boxes
    def line_text(self, ln):
        return self.text.get("%d.0" % ln, "%d.end" % ln)

    def line_count(self):
        return int(self.text.index("end-1c").split(".")[0])

    @contextlib.contextmanager
    def one_undo(self, new=True):
        """Edits made inside undo with one Ctrl+Z (new=False: together with the edit just made)."""
        t = self.text
        if new:
            t.edit_separator()
        t.config(autoseparators=False)
        try:
            yield
        finally:
            t.config(autoseparators=True)
            t.edit_separator()

    def set_mark(self, ln, item, mark):
        """Put `mark` in front of a line, in place of the mark of `item` if it has one."""
        t = self.text
        line = self.line_text(ln)
        start = item["start"] if item else len(line) - len(line.lstrip(" \t"))
        end = item["end"] if item else start
        if line[start:end] == mark:
            return
        # the mark looks like the words after it; with no words yet it is left to follow the typing
        tags = ((self.fmt_at("%d.%d" % (ln, end)) or ()),) if line[end:] else ()
        at = "%d.%d" % (ln, start)
        if end > start:
            t.delete(at, "%d.%d" % (ln, end))
        t.insert(at, mark, *tags)

    def relevel(self, ln, old):
        """A list line moved in or out: give it the mark of its new level."""
        line = self.line_text(ln)
        start = len(line) - len(line.lstrip(" \t"))
        level = list_level(line[:start])
        if level == old["level"] or old["kind"] == "check":
            return
        mark = (BULLETS[min(level, 2)] + " " if old["kind"] == "bullet"
                else number_mark(1, level == 1, old["suffix"]))
        self.set_mark(ln, {"start": start, "end": start + old["end"] - old["start"]}, mark)

    def renumber(self, ln):
        """Make the numbers of the list at line ln count up again. The first number of each level stays
        as it was: it is remembered by a text mark, which survives when that line is deleted."""
        t = self.text
        last = self.line_count()
        near = [x for x in (ln, ln + 1) if 1 <= x <= last and list_item(self.line_text(x))]
        if not near:
            return
        a = b = near[0]
        while a > 1 and list_item(self.line_text(a - 1)):
            a -= 1
        while b < last and list_item(self.line_text(b + 1)):
            b += 1
        kept = {}
        for name, first in self.starts.items():
            kept.setdefault(int(t.index(name).split(".")[0]), []).append(first)
        pending, counts = {}, {}
        for i in range(a, b + 1):
            pending.update(kept.get(i, ()))
            item = list_item(self.line_text(i))
            level, number = item["level"], item["kind"] == "num"
            for k in [k for k in counts if k > level or (k == level and not number)]:
                del counts[k]
            if not number:
                continue
            if level in counts:
                n, letter, suffix = counts[level]
                n += 1
            else:
                own = 1 if level else item["n"]  # a new sub-list starts at the beginning
                n, letter, suffix = pending.pop(level, own), item["letter"], item["suffix"]
            counts[level] = (n, letter, suffix)
            self.set_mark(i, item, number_mark(n, letter, suffix))

    def record_starts(self):
        t = self.text
        for name in self.starts:
            t.mark_unset(name)
        self.starts, seen = {}, set()
        for ln in range(1, self.line_count() + 1):
            item = list_item(self.line_text(ln))
            if not item:
                seen.clear()
                continue
            level, number = item["level"], item["kind"] == "num"
            seen = {k for k in seen if k < level or (k == level and number)}
            if number and level not in seen:
                name = "ls%d" % ln
                t.mark_set(name, "%d.0" % ln)
                t.mark_gravity(name, "left")
                self.starts[name] = (level, item["n"])
                seen.add(level)

    def unlist(self, ln):
        """Take the mark off a line. Numbered items below it start again from 1."""
        item = list_item(self.line_text(ln))
        if not item:
            return
        self.text.delete("%d.%d" % (ln, item["start"]), "%d.%d" % (ln, item["end"]))
        if item["kind"] == "num" and ln < self.line_count():
            below = list_item(self.line_text(ln + 1))
            if below and below["kind"] == "num" and below["level"] == item["level"]:
                self.set_mark(ln + 1, below, number_mark(1, below["letter"], below["suffix"]))
                self.renumber(ln + 1)

    def toggle_list(self, kind):
        """The list buttons: add the marks to the cursor's line or the selected lines, or take them off."""
        if not self.editing:
            return
        a, b = self.sel_lines()
        rows = [ln for ln in range(a, b + 1) if a == b or self.line_text(ln).strip()]
        if not rows:
            return
        items = [list_item(self.line_text(ln)) for ln in rows]
        off = all(item and item["kind"] == kind for item in items)
        count = {}
        with self.one_undo():
            for ln, item in zip(rows, items):
                if off:
                    self.unlist(ln)
                    continue
                line = self.line_text(ln)
                level = list_level(line[:len(line) - len(line.lstrip(" \t"))])
                if kind == "bullet":
                    self.set_mark(ln, item, BULLETS[min(level, 2)] + " ")
                elif not item or item["kind"] != "num":
                    count[level] = count.get(level, 0) + 1
                    self.set_mark(ln, item, number_mark(count[level], level == 1, "."))
            if not off:
                self.renumber(rows[0])
        self.text.focus_set()
        self.text.see("insert")

    def queue_list(self):
        if not self.list_job:
            self.list_job = self.win.after_idle(self.list_changed)

    def list_changed(self):
        """After a change: count again if lines came or went, and keep wrapped lines in place."""
        self.list_job = None
        count = self.line_count()
        if self.editing and not self.undoing and count != self.nlines:
            with self.one_undo(new=False):
                self.renumber(int(self.text.index("insert").split(".")[0]))
        self.nlines, self.undoing = count, False
        self.record_starts()
        self.hang_lines()

    def on_undo(self, e):
        self.undoing = True  # what comes back is already numbered as it was
        self.queue_list()

    def hang_lines(self):
        """A long list item wraps under its own words, not under its mark."""
        t, n = self.text, self.n
        for name in self.hang_tags:
            t.tag_remove(name, "1.0", "end")
        for ln in range(1, self.line_count() + 1):
            line = self.line_text(ln)
            item = list_item(line)
            if not item:
                continue
            d = json.loads((self.fmt_at("%d.%d" % (ln, item["start"])) or "f:{}")[2:])
            font = [d.get("family", n["font"]), d.get("size", n["size"])]
            style = " ".join(k for k in ("bold", "italic") if d.get(k))
            if style:
                font.append(style)
            px = int(t.tk.call("font", "measure", tuple(font), "-displayof", t,
                               line[:item["end"]].expandtabs(4)))
            name = "hang%d" % px
            if name not in self.hang_tags:
                t.tag_configure(name, lmargin2=px)
                self.hang_tags.add(name)
            t.tag_add(name, "%d.0" % ln, "%d.0" % (ln + 1))

    def on_return(self, e):
        t = self.text
        if not self.editing or t.tag_ranges("sel"):
            return None
        line = t.get("insert linestart", "insert lineend")
        ln, col = (int(x) for x in t.index("insert").split("."))
        item = list_item(line)
        if item:
            with self.one_undo():
                if col < item["end"]:  # in front of the words: push the whole item down
                    t.insert("insert linestart", "\n")
                elif not line[item["end"]:].strip():  # Enter on an empty item: out one level, or out
                    if item["level"]:
                        self.indent(True)
                    else:
                        self.unlist(ln)
                else:
                    mark = ("☐ " if item["kind"] == "check" else
                            line[item["start"]:item["end"]] if item["kind"] == "bullet" else
                            number_mark(item["n"] + 1, item["letter"], item["suffix"]))
                    t.insert("insert", "\n" + line[:item["start"]] + mark)
                    self.renumber(ln + 1)
            t.see("insert")
            return "break"
        ws = re.match(r"^(\s+)", line)
        if ws:
            t.insert("insert", "\n" + ws.group(1))
            t.see("insert")
            return "break"
        return None

    def on_backspace(self, e):
        """Right after a mark, Backspace takes the whole mark off."""
        t = self.text
        if not self.editing or t.tag_ranges("sel"):
            return None
        ln, col = (int(x) for x in t.index("insert").split("."))
        item = list_item(self.line_text(ln))
        if not item or col != item["end"]:
            return None
        with self.one_undo():
            self.unlist(ln)
        return "break"

    def on_space(self, e):
        """"- " or "* " starts a bullet, "[] " a tick box, and "1. " joins the numbers above."""
        t = self.text
        if not self.editing or t.tag_ranges("sel"):
            return None
        ln = int(t.index("insert").split(".")[0])
        before = t.get("insert linestart", "insert")
        box = re.match(r"^(\s*)\[ ?\]$", before)
        dash = re.match(r"^([ \t]*)[-*]$", before)
        number = re.match(r"^[ \t]*[0-9]{1,3}[.)]$", before)
        if not (box or dash or number):
            return None
        t.insert("insert", " ")
        with self.one_undo():  # its own step, so Ctrl+Z gives back exactly what was typed
            if number:
                self.renumber(ln)
            else:
                mark = "☐ " if box else BULLETS[min(list_level(dash.group(1)), 2)] + " "
                t.delete("%d.%d" % (ln, len((box or dash).group(1))), "insert")
                t.insert("insert", mark)
        t.see("insert")
        return "break"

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
        m.add_command(label="New note", command=self.app.new_note)
        m.add_command(label="Duplicate note", command=lambda: self.app.duplicate_note(self))
        if not self.editing:
            m.add_command(label="Edit this note", command=lambda: self.set_editing(True))
        m.add_separator()
        sub = tk.Menu(m, tearoff=0)
        mine = self.app.group_of(self.n)
        self._group_var = tk.StringVar(master=self.win, value=mine["id"] if mine else "none")
        sub.add_radiobutton(label="No group", variable=self._group_var, value="none",
                            command=lambda: self.app.assign(self, ""))
        for g in self.app.groups():
            sub.add_radiobutton(label=g["name"], variable=self._group_var, value=g["id"],
                                command=lambda g=g: self.app.assign(self, g["id"]))
        sub.add_separator()
        sub.add_command(label="New group", command=lambda: self.app.new_group(self))
        m.add_cascade(label="Group", menu=sub)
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
        self.edit_tip.text = "Done editing" if on else "Edit this note"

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
        self.app.edge.close_panel()
        self.win.lift()
        if e is not None and e.widget is self.text:
            self.text.focus_force()
        else:
            self.win.focus_force()

    def hwnd(self):
        return window_handle(self.win)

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
        if self.hidden:  # a hidden window may not know its size: keep what it had when shown
            return
        n["x"], n["y"] = self.win.winfo_x(), self.win.winfo_y()
        n["w"] = self._pre_w if (self.editing and self.win.winfo_width() == self._forced_w) else self.win.winfo_width()
        if not n["collapsed"]:
            n["h"] = self.win.winfo_height() - (self._extra if self.editing else 0)

    def set_hidden(self, hide):
        """Take the note off the screen, or bring it back as it was (its group closed or opened)."""
        if hide == self.hidden:
            return
        n, w = self.n, self.win
        if hide:
            self._close_settings()
            if self.editing:
                self.set_editing(False)
            self.end_fit()
            w.update_idletasks()
            self.sync()
            self.hidden = True
            self.hover = False
            self.show_btns(False)
            w.withdraw()
            return
        self.hidden = False
        height = self.bar.winfo_reqheight() + 2 if n["collapsed"] else n["h"]
        w.geometry("%dx%d+%d+%d" % (n["w"], height, n["x"], n["y"]))
        w.deiconify()
        w.attributes("-topmost", bool(n["ontop"]))
        w.update_idletasks()
        self.apply_alpha()  # also keeps it out of the taskbar

    def set_status(self, s):
        self._status = s
        self.paint_status()

    def paint_status(self):
        dot = "·  " if self._status and self.n["show_date"] else ""
        try:
            self.status.config(text=dot + self._status)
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
        d = self.settings = tk.Toplevel(self.app.root)
        d.title("Note settings")
        d.attributes("-topmost", True)
        d.resizable(False, False)
        d.configure(bg="white")
        d.protocol("WM_DELETE_WINDOW", self._close_settings)
        dialog_styles(d)
        d._refreshers, d._flushers = [], []

        def refresh():
            for fn in d._refreshers:
                fn()
        d._refresh = refresh

        # own tab bar: the standard Windows tabs are pale grey and cannot be coloured
        head = tk.Frame(d, bg="#e4e7ec")
        head.pack(fill="x")
        tk.Frame(d, bg=BLUE, height=3).pack(fill="x")
        body = ttk.Frame(d, style="W.TFrame")
        body.pack(fill="both", expand=True)
        d.tabs, d.tab_buttons, current = {}, {}, ["look"]
        names = (("look", "Look", "look"), ("text", "Text & Thai", "text"), ("note", "This note & app", "gear"))

        def paint(key, hover=False):
            on = key == current[0]
            icon = d._icons[key] + ("@w" if on else "")
            d.tab_buttons[key].config(bg=BLUE if on else ("#e8f1fc" if hover else "#f7f8fa"),
                                      fg="white" if on else "#222222", image=pic(d, icon),
                                      highlightbackground=BLUE if on else "#aab0ba")

        def select(key):
            for fn in d._flushers:
                fn()
            current[0] = key
            for k_, frame in d.tabs.items():
                if k_ == key:
                    frame.grid()
                else:
                    frame.grid_remove()
                paint(k_)
            refresh()
        d.select_tab = select
        d._icons = {key: icon for key, _, icon in names}
        for i, (key, label, icon) in enumerate(names):
            head.columnconfigure(i, weight=1, uniform="tab")
            b = tk.Label(head, text=label, compound="left", cursor="hand2", padx=8, pady=7, takefocus=True,
                         font=(UI, 10, "bold"), highlightthickness=1, highlightcolor="#ffb000")
            b.grid(row=0, column=i, sticky="ew", padx=(8 if i == 0 else 2, 8 if i == 2 else 2), pady=(7, 0))
            for ev in ("<Button-1>", "<Return>", "<space>"):
                b.bind(ev, lambda e, key=key: select(key))
            b.bind("<Enter>", lambda e, key=key: paint(key, True))
            b.bind("<Leave>", lambda e, key=key: paint(key))
            d.tab_buttons[key] = b
            d.tabs[key] = ttk.Frame(body, style="W.TFrame", padding=(0, 2, 0, 8))
            d.tabs[key].grid(row=0, column=0, sticky="nsew")
            d.tabs[key].columnconfigure(0, weight=1)  # heading lines reach the right edge

        self._look_tab(d, d.tabs["look"])
        self._text_tab(d, d.tabs["text"])
        self._note_tab(d, d.tabs["note"])
        footer(d, self._close_settings).pack(fill="x")

        d.update_idletasks()  # every tab gets the size of the largest one
        body.columnconfigure(0, minsize=max(f.winfo_reqwidth() for f in d.tabs.values()))
        body.rowconfigure(0, minsize=max(f.winfo_reqheight() for f in d.tabs.values()))
        body.columnconfigure(0, weight=1)
        select("look")
        keep_on_screen(d, self.win.winfo_x() + 30, self.win.winfo_y() + 30)

    def _look_tab(self, d, P):
        n = self.n
        k = scale_of(d)
        pad = dict(column=0, padx=10, pady=2, sticky="w")
        v_hdr = tk.BooleanVar(value=n["show_header"])
        v_dt = tk.BooleanVar(value=n["show_date"])

        def flags():
            n["show_header"], n["show_date"] = v_hdr.get(), v_dt.get()
            self.layout_bar()
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=0, **pad)
        ttk.Checkbutton(f, text="Show header", variable=v_hdr, command=flags, style="W.TCheckbutton").pack(side="left")
        ttk.Checkbutton(f, text="Show date added", variable=v_dt, command=flags,
                        style="W.TCheckbutton").pack(side="left", padx=10)

        # one group: a note has a plain color, a theme or a picture, never two at once
        section(P, "Background", 1, "(pick one)")
        v_mode = tk.StringVar(value=n["bg"]["mode"])
        inner = dict(column=0, padx=(34, 10), pady=2, sticky="w")
        d.mode_radios = {}

        def pick():
            want = v_mode.get()
            v_mode.set(n["bg"]["mode"])  # moves only once the background has really changed
            self.use_background(want, d)
        for row, mode, text in ((2, "color", "Plain color"), (4, "theme", "Theme"), (7, "image", "My picture")):
            rb = ttk.Radiobutton(P, text=text, value=mode, variable=v_mode, command=pick, style="W.TRadiobutton")
            rb.grid(row=row, column=0, padx=10, pady=(3, 0), sticky="w")
            d.mode_radios[mode] = rb

        sw = tk.Frame(P, bg="white")
        sw.grid(row=3, **inner)
        for c in PALETTE:
            b = tk.Label(sw, bg=c, width=3, height=1, relief="solid", bd=1, cursor="hand2")
            b.pack(side="left", padx=2)
            b.bind("<Button-1>", lambda e, c=c: self.use_color(c))
        ttk.Button(sw, text="Custom color", command=lambda: (lambda x: x[1] and self.use_color(x[1]))(
            colorchooser.askcolor(parent=d, color=n["color"]))).pack(side="left", padx=6)

        th = tk.Frame(P, bg="white")
        th.grid(row=5, **inner)
        d._refs = []
        if HAVE_PIL:
            for key, tv in THEMES.items():
                ph = ImageTk.PhotoImage(render_theme(key, int(70 * k), int(52 * k), 0.7))
                d._refs.append(ph)
                lb = tk.Label(th, image=ph, cursor="hand2", bd=1, relief="solid")
                lb.pack(side="left", padx=3)
                lb.bind("<Button-1>", lambda e, key=key: self.use_theme(key))
                Tip(lb, tv["label"])
        else:
            tk.Label(th, bg="white", text="Themes and pictures need Pillow.\nOpen Command Prompt and run:  "
                                          "pip install pillow").pack()

        box = ttk.Frame(P, style="W.TFrame")
        box.grid(row=8, **inner)
        b = ttk.Button(box, text="Use my picture", image=pic(d, "pic"), compound="left",
                       command=lambda: self.choose_image(d))
        b.pack(side="left")
        Tip(b, "Use a picture from this PC as the note background")
        crop = ttk.Button(box, text="Crop", image=pic(d, "crop"), compound="left", command=lambda: self.recrop(d))
        crop.pack(side="left", padx=6)
        Tip(crop, "Choose which part of your picture to show")
        keep = tk.BooleanVar(value=n["bg"]["keep"])

        def setkeep():
            n["bg"]["keep"] = keep.get()
            self.render_bg_soon()
        c = ttk.Checkbutton(box, text="Keep proportions", variable=keep, command=setkeep, style="W.TCheckbutton")
        c.pack(side="left", padx=4)
        Tip(c, "On: the picture is not stretched")

        def slider(row, lo, hi, value, left, right, command, title="", indent=10, length=220):
            """Slider with a sample picture at each end and the percentage under it."""
            f = ttk.Frame(P, style="W.TFrame")
            f.grid(row=row, column=0, padx=(indent, 10), sticky="ew")
            f.columnconfigure(2, weight=1)
            if title:
                ttk.Label(f, text=title, style="W.TLabel").grid(row=0, column=0, padx=(0, 4))
            for col, (name, text) in ((1, left), (3, right)):
                f.columnconfigure(col, minsize=int((70 if title else 80) * k))
                ttk.Label(f, text=text, image=pic(d, name), compound="top",
                          style="Soft.W.TLabel").grid(row=0, column=col, rowspan=2)
            var = tk.DoubleVar(value=value)
            sc = ttk.Scale(f, from_=lo, to=hi, variable=var, command=command, length=int(length * k),
                           style="W.Horizontal.TScale")
            sc.grid(row=0, column=2, sticky="ew", padx=6)
            sc.var = var  # keep the variable linked for as long as the slider exists
            pct = ttk.Label(f, text="%d%%" % round(value * 100), style="Value.W.TLabel")
            pct.grid(row=1, column=2)
            return sc, var, pct

        def setframe(v):
            bg = n["bg"]
            if bg["mode"] != "theme":
                return
            f_new, f_old = round(float(v), 2), bg.get("frame", 1.0)
            base = THEMES[bg["theme"]]["inset"]
            bg["inset"] = [round(max(0.0, bg["inset"][i] + (f_new - f_old) * (base[i] - 0.03)), 3) for i in range(4)]
            bg["frame"] = f_new
            fpct.config(text="%d%%" % round(f_new * 100))
            self.place_text()
            self.render_bg_soon()
            self.touch()
        fscale, fvar, fpct = slider(6, 0.3, 1.5, n["bg"].get("frame", 1.0), ("thin", "Thinner"),
                                    ("thick", "Thicker"), setframe, "Frame width", 34, 160)

        section(P, "Writing area", 9, "(themes and pictures)")
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=10, **pad)
        area = ttk.Button(f, text="Set the writing area", image=pic(d, "area"), compound="left",
                          command=lambda: self.writing_area_dialog(d))
        area.pack(side="left")
        ttk.Label(f, text="where the text goes", style="Soft.W.TLabel").pack(side="left", padx=8)

        def background_state():
            mode = n["bg"]["mode"]
            v_mode.set(mode)
            for wd, modes in ((crop, ("image",)), (c, ("image",)), (area, ("theme", "image"))):
                wd.state(["!disabled" if mode in modes else "disabled"])
            on = mode == "theme"
            fscale.state(["!disabled" if on else "disabled"])
            if on:
                fvar.set(n["bg"].get("frame", 1.0))
                fpct.config(text="%d%%" % round(n["bg"].get("frame", 1.0) * 100), style="Value.W.TLabel")
            else:
                fpct.config(text="Pick a theme first", style="Soft.W.TLabel")
        d._refreshers.append(background_state)
        d.frame_scale, d.frame_pct = fscale, fpct
        d.crop_button, d.keep_check, d.area_button = crop, c, area

        section(P, "Opacity", 11)

        def setalpha(v):
            n["alpha"] = round(float(v), 2)
            opct.config(text="%d%%" % round(n["alpha"] * 100))
            self.apply_alpha()
        oscale, _, opct = slider(12, 0.3, 1.0, n["alpha"], ("faded", "See-through"), ("solid", "Solid"), setalpha)
        d.alpha_scale, d.alpha_pct = oscale, opct

    def _text_tab(self, d, P):
        n, app = self.n, self.app
        section(P, "This note", 0)
        f, refresh, flush = font_rows(d, P, self.note_fonts, self.put_note_fonts)
        f.grid(row=1, column=0, padx=10, pady=2, sticky="w")
        d._refreshers.append(refresh)
        d._flushers.append(flush)
        hint = ttk.Label(P, text="", style="Soft.W.TLabel", justify="left")
        hint.grid(row=2, column=0, padx=10, pady=(2, 0), sticky="w")

        def refresh_hint():
            if has_thai(n["font"]):
                hint.config(text="This English font has Thai letters, so Thai uses the same font.\n"
                                 "The Thai font and Size % above are not used.")
            else:
                hint.config(text="%s has no Thai letters, so Thai uses the Thai font.\n"
                                 "Size %% makes Thai match the English size." % n["font"])
        d._refreshers.append(refresh_hint)

        section(P, "Default for new notes", 3)

        def put(**kw):
            app.defaults().update(kw)
            refresh_default()
        f, rows_refresh, rows_flush = font_rows(d, P, app.default_fonts, put)
        f.grid(row=4, column=0, padx=10, pady=2, sticky="w")
        d._flushers.append(rows_flush)
        prev = tk.Canvas(P, width=1, height=1, bg="#fff8c4", highlightthickness=1, highlightbackground="#b59a2e")
        prev.grid(row=5, column=0, padx=10, pady=4, sticky="ew")
        d.preview = prev

        def refresh_default():
            rows_refresh()
            v = app.default_fonts()
            size = min(28, int(v["size"]))  # keep very large sizes inside the window
            thai = (v["font"], size) if has_thai(v["font"]) else (
                v["thai_font"], max(6, int(round(size * float(v["thai_scale"])))))
            prev.delete("all")
            parts = (("en", "Hello, list 123  ", (v["font"], size)),
                     ("th", "สวัสดีครับ", thai))
            metrics = [tkfont.Font(root=d, font=font).metrics() for _, _, font in parts]
            base = max(m["ascent"] for m in metrics)  # both languages sit on one line
            x = 10
            for (tag, text, font), m in zip(parts, metrics):
                item = prev.create_text(x, 6 + base - m["ascent"], text=text, font=font, anchor="nw",
                                        fill="#222222", tags=tag)
                x = prev.bbox(item)[2]
            prev.config(height=12 + base + max(m["descent"] for m in metrics))
        d._refreshers.append(refresh_default)

        def copy_note():
            app.defaults().update(font=n["font"], size=n["size"], thai_font=n.get("thai_font", ""),
                                  thai_scale=n.get("thai_scale", 1.2))
            refresh_default()
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=6, column=0, padx=10, sticky="w")
        ttk.Button(f, text="Copy from this note", command=copy_note).pack(side="left")
        ttk.Label(P, text="New notes always start with these fonts. Changing one note or\n"
                          "one word does not change them. Existing notes stay as they are.",
                  style="Soft.W.TLabel", justify="left").grid(row=7, column=0, padx=10, pady=(4, 0), sticky="w")

    def _note_tab(self, d, P):
        n = self.n
        section(P, "Position", 0)
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=1, column=0, padx=10, pady=2, sticky="ew")
        cards = []

        def paint():
            for value, card in cards:
                on = bool(n["ontop"]) == value
                bg = "#eef5fe" if on else "white"
                card.config(bg=bg, highlightbackground=BLUE if on else "#c9cdd3",
                            highlightcolor="#ffb000")
                for ch in card.winfo_children():
                    ch.config(bg=bg)

        def settop(value):
            n["ontop"] = value
            self.win.attributes("-topmost", value)
            paint()
        for i, (value, icon, title, sub) in enumerate((
                (False, "desktop", "Stay on desktop", "apps cover the note"),
                (True, "ontop", "Always on top", "the note covers apps"))):
            f.columnconfigure(i, weight=1, uniform="card")
            card = tk.Frame(f, highlightthickness=2, cursor="hand2", takefocus=True, padx=6, pady=5)
            card.grid(row=0, column=i, sticky="ew", padx=(0, 8) if i == 0 else 0)
            tk.Label(card, image=pic(d, icon)).pack()
            tk.Label(card, text=title, font=(UI, 10, "bold")).pack()
            tk.Label(card, text=sub, fg="#5f6368", font=(UI, 9)).pack()
            for wd in (card, *card.winfo_children()):
                wd.bind("<Button-1>", lambda e, value=value: settop(value))
            for ev in ("<Return>", "<space>"):
                card.bind(ev, lambda e, value=value: settop(value))
            cards.append((value, card))
        d._refreshers.append(paint)
        d.position_cards = cards

        def buttons(row, *items):
            f = ttk.Frame(P, style="W.TFrame")
            f.grid(row=row, column=0, padx=10, pady=2, sticky="w")
            for i, (text, icon, command, tip) in enumerate(items):
                b = ttk.Button(f, text=text, image=pic(d, icon), compound="left", command=command)
                b.pack(side="left", padx=(0 if i == 0 else 6, 0))
                Tip(b, tip)

        def flushed(fn):
            def run():
                for flush in d._flushers:
                    flush()
                fn()
            return run
        section(P, "This note", 2)
        buttons(3, ("Remove this note", "remove", lambda: self.app.delete_note(self),
                    "Remove only this note (goes to Trash first)"),
                ("Duplicate note", "dup", flushed(lambda: self.app.duplicate_note(self)),
                 "Make a copy of this note"))
        section(P, "All notes", 4)
        buttons(5, ("Trash", "trash", self.app.open_trash, "Restore or permanently delete removed notes"),
                ("Backup & startup", "disk", self.app.open_app_dialog, "Start with Windows, back up your notes"))
        section(P, "Edge tab for groups", 6, soft="shown once you have a group")
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=7, column=0, padx=10, pady=2, sticky="w")
        style = tk.StringVar(master=d, value=self.app.edge_style())
        for i, (value, label) in enumerate(EDGE_STYLES):
            ttk.Radiobutton(f, text=label, variable=style, value=value, style="W.TRadiobutton",
                            command=lambda: self.app.set_edge_style(style.get())).pack(
                side="left", padx=(0 if i == 0 else 14, 0))
        d._refreshers.append(lambda: style.set(self.app.edge_style()))
        d.edge_style_var = style
        section(P, "Wallpaper", 8, soft="cards to sort your notes on")
        buttons(9, ("Make wallpaper", "wall", flushed(lambda: self.app.open_wallpaper(d)),
                    "A desktop picture with cards, which you set as your background"))
        section(P, "DeskNote", 10)
        buttons(11,("Quit DeskNote", "quit", flushed(self.app.quit), "Close all notes. Nothing is deleted"),
                ("Restart", "restart", flushed(lambda: self.app.restart(d)), "Close DeskNote and open it again"))

    def _close_settings(self):
        if self.settings:
            for flush in getattr(self.settings, "_flushers", []):
                flush()  # a size typed just before Done is not lost
            self.settings.destroy()
            self.settings = None


# ------------------------------------------------------------------ desktop wallpaper with cards
# A picture with cards to sort notes on. DeskNote only saves it: the user sets it as the Windows
# background, and moving a note onto a card records nothing.
WALL_COLORS = (("Cream", "#f3ead2"), ("Sage", "#bcd3b0"), ("Sky", "#b9d8f2"), ("Pink", "#f2c5ce"),
               ("Lavender", "#d3c8ee"), ("Sand", "#dcc7a8"), ("Grey", "#c9ced5"), ("Navy", "#243a57"),
               ("Charcoal", "#2b2e33"))
WALL_PATTERNS = (("plain", "Plain"), ("gingham", "Gingham"), ("dots", "Dots"), ("stripes", "Stripes"),
                 ("grid", "Grid"))
WALL_HEADS = ("#4a90e2", "#5bb56a", "#e8728f", "#f2c230", "#9b7be0", "#e88f3a", "#d9534f", "#8a919b", "#243a57")
WALL_PALE = ("#ffffff", "#fdf6d8", "#e6f3df", "#e0effb", "#fbe6ea", "#ece6f8", "#fbeadb", "#eef0f2")
WALL_SIDES = (("left", "on the left"), ("right", "on the right"), ("none", "none"))
WALL_ICONS = ("1 column of icons", "2 columns of icons", "3 columns of icons", "4 columns of icons")
WALL_NAMES = {2: ("To do", "Done"), 3: ("To do", "Doing", "Done"), 4: ("To do", "Doing", "Waiting", "Done"),
              5: ("Ideas", "To do", "Doing", "Waiting", "Done"),
              6: ("Ideas", "To do", "Doing", "Waiting", "Done", "Later")}
WALL_MOST = 18  # 6 columns by 3 rows
WALL_NAME_MAX = 24
HEX_RE = re.compile(r"#[0-9a-fA-F]{6}")


def _is_color(v):
    return isinstance(v, str) and bool(HEX_RE.fullmatch(v))


def wall_setup(raw=None):
    """A complete, valid setup from whatever was saved (also a fresh copy)."""
    raw = raw if isinstance(raw, dict) else {}

    def one_of(key, allowed, default):
        v = raw.get(key)
        return v if isinstance(v, (str, int)) and v in allowed else default

    def per_card(key, ok):
        m = raw.get(key)
        if not isinstance(m, dict):
            return {}
        return {k: v for k, v in m.items() if k in [str(i) for i in range(WALL_MOST)] and ok(v)}
    return dict(cols=one_of("cols", range(2, 7), 3), rows=one_of("rows", range(1, 4), 1),
                names=per_card("names", lambda v: isinstance(v, str)),
                heads=per_card("heads", _is_color), bodies=per_card("bodies", _is_color),
                kind=one_of("kind", ("color", "theme"), "color"),
                color=raw["color"] if _is_color(raw.get("color")) else "#bcd3b0",
                pattern=one_of("pattern", [k for k, _ in WALL_PATTERNS], "gingham"),
                theme=one_of("theme", list(THEMES), "daisy"),
                side=one_of("side", [k for k, _ in WALL_SIDES], "left"), icons=one_of("icons", range(1, 5), 2))


def wall_names(s):
    """Typed names stay with their card; the others follow the usual set for this many cards."""
    total = s["cols"] * s["rows"]
    usual = WALL_NAMES[min(total, 6)]
    return [s["names"].get(str(i), usual[i] if i < len(usual) else "Card %d" % (i + 1)) for i in range(total)]


def wall_cards(s, work, u):
    """[(x, y, w, h)] of the cards in screen pixels. `work` is the screen without the taskbar, `u` the
    screen scale compared with 150%, which the sizes here were chosen at."""
    cols, rows = s["cols"], s["rows"]
    margin, gap, edge = 24 * u, 20 * u, 56 * u  # edge: the group tab does not cover the right-hand card
    room = (10 + 120 * s["icons"]) * u if s["side"] != "none" else 0
    left, top, right, bottom = work
    left += margin + (room if s["side"] == "left" else 0)
    right -= margin + room if s["side"] == "right" else edge
    w = (right - left - gap * (cols - 1)) / cols
    h = (bottom - top - 2 * margin - gap * (rows - 1)) / rows
    return [(left + (i % cols) * (w + gap), top + margin + (i // cols) * (h + gap), w, h) for i in range(cols * rows)]


def mix(a, b, f):
    return _hex(tuple(x + (y - x) * f for x, y in zip(_rgb(a), _rgb(b))))


def wall_look(s):
    """(pattern or theme name, base color, whether it is a theme)."""
    if s["kind"] == "theme":
        return s["theme"], THEMES[s["theme"]]["main"], True
    return s["pattern"], s["color"], False


def _steps(start, stop, step):
    while start < stop:
        yield start
        start += step


def wall_background(name, color, size, k):
    """The patterned background, `size` in pixels; `k` is pixels per design pixel."""
    import random
    W, H = size
    dw, dh = W / k, H / k
    dark = is_dark(color)
    soft = (255, 255, 255, 23 if dark else 140)
    img = Image.new("RGBA", size, color)

    def layer(paint):
        over = Image.new("RGBA", size, (255, 255, 255, 0))
        paint(ImageDraw.Draw(over))
        img.alpha_composite(over)

    def box(*v):
        return [c * k for c in v]

    if name == "gingham":  # two see-through layers, darker where they cross
        fill = (255, 255, 255, 15 if dark else 107)
        layer(lambda d: [d.rectangle(box(0, y, dw, y + 36), fill=fill) for y in _steps(0, dh, 72)])
        layer(lambda d: [d.rectangle(box(x, 0, x + 36, dh), fill=fill) for x in _steps(0, dw, 72)])
    elif name in ("dots", "daisy"):
        step, r = (44, 5) if name == "daisy" else (56, 7)

        def dots(d):
            for row, y in enumerate(_steps(step / 2, dh + step, step)):
                for x in _steps(step / 2 + (step / 2 if row % 2 else 0), dw + step, step):
                    d.ellipse(box(x - r, y - r, x + r, y + r), fill=soft)
        layer(dots)
    elif name == "stripes":
        layer(lambda d: [d.polygon([((x - 18) * k, H), ((x + 18) * k, H), ((x + dh + 18) * k, 0),
                                    ((x + dh - 18) * k, 0)], fill=soft) for x in _steps(-dh, dw + dh, 72)])
    elif name == "grid":
        def grid(d):
            for x in _steps(24, dw, 48):
                d.rectangle(box(x, 0, x + 2, dh), fill=soft)
            for y in _steps(24, dh, 48):
                d.rectangle(box(0, y, dw, y + 2), fill=soft)
        layer(grid)
    elif name == "scallop":  # Pink hearts
        def stitches(d):
            fill, width = (255, 240, 242, 204), max(1, int(3 * k))
            for x in _steps(dw * 0.09, dw, dw * 0.16):
                for y in _steps(0, dh, 36):
                    d.line(box(x, y, x, y + 18), fill=fill, width=width)
            for y in _steps(dh * 0.14, dh, dh * 0.24):
                for x in _steps(0, dw, 36):
                    d.line(box(x, y, x + 18, y), fill=fill, width=width)

        def hearts(d):
            for row, y in enumerate(_steps(60, dh, 150)):
                for x in _steps(170 if row % 2 else 60, dw, 220):
                    _heart(d, x * k, y * k, 26 * k, (255, 255, 255, 166))
        layer(stitches)
        layer(hearts)
    elif name == "sky":
        def stars(d):
            rnd = random.Random(7)
            for _ in range(int(dw * dh / 14000)):
                x, y = rnd.random() * dw, rnd.random() * dh
                _star(d, x * k, y * k, rnd.choice((16, 24)) * k, (255, 255, 255, 230))
        layer(stars)
    return img


def wall_text(text, px):
    """`text` in bold as a mask. Windows draws it: Pillow without raqm would misplace Thai marks."""
    if not IS_WIN:
        from PIL import ImageFont
        font = ImageFont.load_default()
        box = font.getbbox(text)
        mask = Image.new("L", (max(1, box[2]), max(1, box[3])), 0)
        ImageDraw.Draw(mask).text((0, 0), text, fill=255, font=font)
        return mask
    W = ctypes.wintypes

    class HEADER(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG), ("planes", W.WORD),
                    ("bits", W.WORD), ("compression", W.DWORD), ("image", W.DWORD), ("xppm", W.LONG),
                    ("yppm", W.LONG), ("used", W.DWORD), ("important", W.DWORD)]
    gdi = ctypes.WinDLL("gdi32")  # a private copy, so the types set here affect nothing else
    gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleDC.argtypes = W.HDC, [W.HDC]
    gdi.CreateFontW.restype = W.HFONT
    gdi.CreateFontW.argtypes = [ctypes.c_int] * 5 + [W.DWORD] * 8 + [W.LPCWSTR]
    gdi.SelectObject.restype, gdi.SelectObject.argtypes = W.HGDIOBJ, [W.HDC, W.HGDIOBJ]
    gdi.DeleteObject.argtypes, gdi.DeleteDC.argtypes = [W.HGDIOBJ], [W.HDC]
    gdi.GetTextExtentPoint32W.argtypes = [W.HDC, W.LPCWSTR, ctypes.c_int, ctypes.POINTER(W.SIZE)]
    gdi.CreateDIBSection.restype = W.HBITMAP
    gdi.CreateDIBSection.argtypes = [W.HDC, ctypes.c_void_p, W.UINT, ctypes.POINTER(ctypes.c_void_p),
                                     W.HANDLE, W.DWORD]
    gdi.SetTextColor.argtypes = gdi.SetBkColor.argtypes = [W.HDC, W.DWORD]
    gdi.TextOutW.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int, W.LPCWSTR, ctypes.c_int]
    face = "Leelawadee UI" if THAI_RE.search(text) else "Segoe UI"
    length = len(text.encode("utf-16-le")) // 2
    dc = gdi.CreateCompatibleDC(None)
    font = gdi.CreateFontW(-px, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 4, 0, face)  # 4: smooth grey edges
    old_font, bitmap, old_bitmap = gdi.SelectObject(dc, font), None, None
    try:
        size = W.SIZE()
        gdi.GetTextExtentPoint32W(dc, text, length, ctypes.byref(size))
        pad = px // 4
        width, height = max(1, size.cx + 2 * pad), max(1, size.cy)
        info = HEADER(ctypes.sizeof(HEADER), width, -height, 1, 32)  # negative height: top row first
        bits = ctypes.c_void_p()
        bitmap = gdi.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        old_bitmap = gdi.SelectObject(dc, bitmap)
        gdi.SetTextColor(dc, 0xFFFFFF)
        gdi.SetBkColor(dc, 0)
        gdi.TextOutW(dc, pad, 0, text, length)
        gdi.GdiFlush()
        raw = ctypes.string_at(bits, width * height * 4)
        return Image.frombytes("RGB", (width, height), raw, "raw", "BGRX").convert("L")
    finally:
        if bitmap:
            gdi.SelectObject(dc, old_bitmap)
            gdi.DeleteObject(bitmap)
        gdi.SelectObject(dc, old_font)
        gdi.DeleteObject(font)
        gdi.DeleteDC(dc)


def fit_text(text, px, smallest, width):
    """The text mask, made smaller and then cut short until it fits `width`."""
    mask = wall_text(text, px)
    while mask.width > width and px > smallest:
        px -= 1
        mask = wall_text(text, px)
    while mask.width > width and len(text) > 1:
        text = text[:-1]
        mask = wall_text(text.rstrip() + "…", px)
    return mask


def render_wallpaper(s, size, work, u, out_w):
    """The wallpaper, `out_w` pixels wide: the screen width when saved, less for the preview."""
    f = out_w / size[0]
    out = (out_w, max(1, round(size[1] * f)))
    px = f * 2  # drawn twice as large, then reduced, for smooth edges
    k = u * px
    name, color, themed = wall_look(s)
    img = wall_background(name, color, (out[0] * 2, out[1] * 2), k)
    paper = THEMES[name]["paper"] if themed else mix(color, "#ffffff", 0.09 if is_dark(color) else 0.8)
    auto = mix(color, "#ffffff", 0.22) if is_dark(color) else mix(color, "#000000", 0.05)
    alpha = int(255 * (0.96 if themed else 0.88))
    cards = wall_cards(s, work, u)
    for i, (x, y, w, h) in enumerate(cards):
        x0, y0, x1, y1 = [round(v * px) for v in (x, y, x + w, y + h)]
        card = Image.new("RGBA", (max(2, x1 - x0), max(2, y1 - y0)), (0, 0, 0, 0))
        d = ImageDraw.Draw(card)
        body = s["bodies"].get(str(i), paper)
        edges = (0, 0, card.width - 1, card.height - 1)
        if themed and name in ("daisy", "scallop", "sky"):
            _scallop_rect(d, edges, max(2, int(14 * k)), body)
        else:
            d.rounded_rectangle(edges, radius=int(18 * k), fill=body, outline=mix(color, "#000000", 0.2),
                                width=max(1, round(2 * k)))
        card.putalpha(card.getchannel("A").point(lambda v: v * alpha // 255))
        img.alpha_composite(card, (x0, y0))
        d = ImageDraw.Draw(img)
        own = s["heads"].get(str(i))
        band = own or auto
        d.rounded_rectangle((x0 + 18 * k, y0 + 16 * k, x1 - 18 * k, y0 + 70 * k), radius=int(27 * k), fill=band)
        mid = y0 + 43 * k
        if themed and name == "daisy":
            _daisy(d, x0 + 14 * k, y0 + 14 * k, 46 * k)
            _daisy(d, x1 - 14 * k, y1 - 14 * k, 46 * k)
        elif themed and name == "gingham":
            for cx in (x0 + 4 * k, x1 - 4 * k):
                for cy in (y0 + 4 * k, y1 - 4 * k):
                    _daisy(d, cx, cy, 34 * k)
        elif themed:
            for cx in (x0 + 32 * k, x1 - 32 * k):
                if name == "scallop":
                    _heart(d, cx, mid, 20 * k, "#ffffff" if own else "#ee9ca6")
                else:
                    _star(d, cx, mid, 24 * k, "#ffffff" if own or is_dark(band) else mix(color, "#000000", 0.25))
    for i, text in enumerate(wall_names(s)):  # drawn large too: small text is spaced unevenly
        if not text.strip():
            continue
        x, y, w, _ = cards[i]
        band = s["heads"].get(str(i), auto)
        mask = fit_text(text.strip(), max(12, round(30 * k)), max(10, round(14 * k)),
                        max(20, int((w - 100 * u) * px)))
        left = int((x + w / 2) * px - mask.width / 2)
        top = int((y + 43 * u) * px - mask.height / 2)
        img.paste(_rgb("#ffffff" if is_dark(band) else "#2b2b2b") + (255,),
                  (left, top, left + mask.width, top + mask.height), mask)
    return img.resize(out, Image.LANCZOS).convert("RGB")


def wall_thumb(name, color, w, h, faded):
    img = wall_background(name, color, (w * 2, h * 2), w * 2 * 0.4 / 120).resize((w, h), Image.LANCZOS)
    img = img.convert("RGB")
    return Image.blend(img, Image.new("RGB", (w, h), "white"), 0.65) if faded else img


class WallpaperWindow:
    """Make wallpaper: choices on the left, preview and card names on the right."""

    def __init__(self, app):
        self.app = app
        self.store = app.store.data.get("wallpaper")
        if not isinstance(self.store, dict):
            self.store = app.store.data["wallpaper"] = {}
        if not isinstance(self.store.get("setups"), dict):
            self.store["setups"] = {}
        self.setups = self.store["setups"]
        self.setup = wall_setup(self.store.get("last"))
        self.current = self.store.get("current") if self.store.get("current") in self.setups else ""
        self.typing = None   # card whose name has the cursor
        self.picking = None  # card whose colours are open
        self.picker = self.ask_win = self._job = None
        d = self.win = tk.Toplevel(app.root)
        d.withdraw()
        d.title("Make wallpaper")
        d.attributes("-topmost", True)
        d.resizable(False, False)
        d.configure(bg="white")
        d.protocol("WM_DELETE_WINDOW", self.close)
        dialog_styles(d)
        self.k = k = scale_of(d)
        sw, sh = d.winfo_screenwidth(), d.winfo_screenheight()
        self.size, self.work, self.u = (sw, sh), app.edge.work_area(), k / 1.5
        self.pw = max(320, min(int(620 * k), sw - int(390 * k), int((sh - 330 * k) * sw / sh)))
        self.ph = round(sh * self.pw / sw)

        foot = ttk.Frame(d, style="Foot.TFrame", padding=(10, 7))
        foot.pack(side="bottom", fill="x")
        ttk.Label(foot, text="✓ Your choices are kept for next time", style="Saved.TLabel").pack(side="left")
        ttk.Button(foot, text="Close", command=self.close).pack(side="right")
        self.save_button = ttk.Button(foot, text="Save picture", image=pic(d, "disk"), compound="left",
                                      command=self.save_picture, default="active")
        self.save_button.pack(side="right", padx=6)
        self.left = left = ttk.Frame(d, style="W.TFrame", padding=(0, 0, 0, 6))
        left.pack(side="left", fill="y", anchor="n")
        left.columnconfigure(0, weight=1)
        right = ttk.Frame(d, style="W.TFrame", padding=(6, 8, 10, 6))
        right.pack(side="left", fill="both", anchor="n")
        right.columnconfigure(0, weight=1)
        self._build_left(left)
        self._build_right(right)
        shown, self.setup = self.setup, wall_setup(dict(self.setup, cols=6, rows=3))
        self.rebuild_names()  # once with eighteen cards, to keep that much room
        d.update_idletasks()
        self.right.rowconfigure(3, minsize=self.names_frame.winfo_reqheight())
        self.setup = shown
        self.rebuild_names()
        self.refresh()
        self.draw_preview()
        d.update_idletasks()
        x = max(0, (sw - d.winfo_reqwidth()) // 2)
        y = max(0, (self.work[3] - d.winfo_reqheight() - int(40 * k)) // 2)
        d.geometry("+%d+%d" % (x, y))
        d.deiconify()

    # ---- building
    def _segment(self, parent, values, key):
        """A row of number buttons for setup[key]."""
        f = tk.Frame(parent, bg="white")
        buttons = []
        for v in values:
            b = tk.Label(f, text=str(v), width=3, pady=2, cursor="hand2", takefocus=True, font=(UI, 10),
                         highlightthickness=1, highlightcolor="#ffb000")
            b.pack(side="left", padx=(0, 4))
            for ev in ("<Button-1>", "<Return>", "<space>"):
                b.bind(ev, lambda e, v=v: self.set_layout(key, v))
            buttons.append((v, b))
        self.segments[key] = buttons
        return f

    def _swatch(self, parent, color, command, side=22):
        c = tk.Canvas(parent, width=int(side * self.k), height=int(side * self.k), highlightthickness=1,
                      highlightbackground="white", highlightcolor="#ffb000", bd=0, bg="white",
                      cursor="hand2", takefocus=True)
        c.color = color
        for ev in ("<Button-1>", "<Return>", "<space>"):
            c.bind(ev, lambda e: command())
        return c

    def _paint_swatch(self, c, on, faded=False):
        w, h = int(c.cget("width")), int(c.cget("height"))
        c.delete("all")
        edge = max(2, int(2 * self.k))
        if on:
            c.create_rectangle(1, 1, w + 1, h + 1, outline=BLUE, width=edge + 1)
        inset = edge + 1 if on else 1
        c.create_rectangle(1 + inset, 1 + inset, w + 1 - inset, h + 1 - inset,
                           fill=mix(c.color, "#ffffff", 0.65) if faded else c.color,
                           outline="#c9cdd3" if faded else "#8b9099")

    def _thumb(self, parent, label, command):
        b = tk.Label(parent, text=label, compound="top", bg="white", cursor="hand2", takefocus=True,
                     font=(UI, 8), highlightthickness=2, highlightbackground="white", highlightcolor="#ffb000")
        for ev in ("<Button-1>", "<Return>", "<space>"):
            b.bind(ev, lambda e: command())
        return b

    def _build_left(self, P):
        d, k = self.win, self.k
        pad = dict(column=0, padx=10, pady=2, sticky="w")
        self.segments = {}
        section(P, "My setups", 0)
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=1, **pad)
        self.setup_box = ttk.Combobox(f, state="readonly", width=17)
        self.setup_box.pack(side="left")
        self.setup_box.bind("<<ComboboxSelected>>", lambda e: self.use_setup(self.setup_box.get()))
        self.saveas_button = ttk.Button(f, text="Save as", width=8, command=self.save_as)
        self.saveas_button.pack(side="left", padx=4)
        self.delete_button = ttk.Button(f, text="Delete", width=7, command=self.delete_setup)
        self.delete_button.pack(side="left")
        self.setup_state = ttk.Label(P, style="Soft.W.TLabel")
        self.setup_state.grid(row=2, **pad)

        section(P, "Cards", 3)
        for row, label, values, key in ((4, "Columns", range(2, 7), "cols"), (5, "Rows", range(1, 4), "rows")):
            f = ttk.Frame(P, style="W.TFrame")
            f.grid(row=row, **pad)
            ttk.Label(f, text=label, width=9, style="W.TLabel").pack(side="left")
            self._segment(f, values, key).pack(side="left")
            if key == "rows":
                self.total = ttk.Label(f, style="Soft.W.TLabel")
                self.total.pack(side="left", padx=4)

        section(P, "Background", 6, "(pick one)")
        self.kind = tk.StringVar(master=d, value=self.setup["kind"])
        radio = dict(variable=self.kind, style="W.TRadiobutton", command=lambda: self.set("kind", self.kind.get()))
        ttk.Radiobutton(P, text="Colour and pattern", value="color", **radio).grid(row=7, **pad)
        indent = dict(column=0, padx=(28, 10), pady=1, sticky="w")
        f = tk.Frame(P, bg="white")
        f.grid(row=8, **indent)
        self.color_swatches = []
        for i, (label, color) in enumerate(WALL_COLORS):
            c = self._swatch(f, color, lambda color=color: self.pick_color(color))
            c.grid(row=0, column=i, padx=0)
            Tip(c, label)
            self.color_swatches.append(c)
        f = tk.Frame(P, bg="white")
        f.grid(row=9, **indent)
        self.own_swatch = self._swatch(f, "#7fb8a4", self.pick_own_color)
        self.own_swatch.pack(side="left")
        self.own_button = ttk.Button(f, text="Own colour", command=self.pick_own_color)
        self.own_button.pack(side="left", padx=4)
        f = tk.Frame(P, bg="white")
        f.grid(row=10, **indent)
        self.pattern_buttons = []
        for key, label in WALL_PATTERNS:
            b = self._thumb(f, label, lambda key=key: self.pick_look("color", "pattern", key))
            b.pack(side="left")
            self.pattern_buttons.append((key, b))
        ttk.Radiobutton(P, text="Theme", value="theme", **radio).grid(row=11, **pad)
        f = tk.Frame(P, bg="white")
        f.grid(row=12, **indent)
        self.theme_buttons = []
        for key, t in THEMES.items():
            b = self._thumb(f, t["label"].replace(" ", "\n", 1), lambda key=key: self.pick_look("theme", "theme", key))
            b.pack(side="left", padx=1)
            self.theme_buttons.append((key, b))

        section(P, "Room for desktop icons", 13)
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=14, **pad)
        self.side_box = ttk.Combobox(f, state="readonly", width=12, values=[v for _, v in WALL_SIDES])
        self.side_box.pack(side="left")
        self.side_box.bind("<<ComboboxSelected>>",
                           lambda e: self.set("side", WALL_SIDES[self.side_box.current()][0]))
        self.icons_box = ttk.Combobox(f, state="readonly", width=18, values=WALL_ICONS)
        self.icons_box.pack(side="left", padx=6)
        self.icons_box.bind("<<ComboboxSelected>>", lambda e: self.set("icons", self.icons_box.current() + 1))
        ttk.Label(P, text="Room is always left for the taskbar and, on the\nright, for the group tab.",
                  style="Soft.W.TLabel", justify="left").grid(row=15, **pad)
        self._thumbs = {}
        self._thumb_size = (int(46 * k), int(34 * k))

    def _build_right(self, P):
        self.canvas = tk.Canvas(P, width=self.pw, height=self.ph, highlightthickness=1,
                                highlightbackground="#8b9099", bd=0)
        self.canvas.grid(row=0, column=0, sticky="w")
        self.fit = ttk.Label(P, style="Soft.W.TLabel", wraplength=self.pw, justify="left")
        self.fit.grid(row=1, column=0, sticky="w", pady=(3, 0))
        f = ttk.Frame(P, style="W.TFrame")
        f.grid(row=2, column=0, sticky="ew", pady=(6, 2))
        top = ttk.Frame(f, style="W.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Names and colours", style="Head.W.TLabel").pack(side="left")
        ttk.Label(top, text="  the numbers are a guide, not part of the picture",
                  style="Soft.W.TLabel").pack(side="left")
        ttk.Separator(f, style="W.TSeparator").pack(fill="x")
        self.names_frame = tk.Frame(P, bg="white")
        self.names_frame.grid(row=3, column=0, sticky="new")
        for c in range(3):
            self.names_frame.columnconfigure(c, weight=1, uniform="name")
        # the window keeps one size: two lines under the preview (and room for the most names, below)
        probe = ttk.Label(P, text="x\nx", style="Soft.W.TLabel")
        P.rowconfigure(1, minsize=probe.winfo_reqheight() + 3)  # 3: the space above the line
        probe.destroy()
        self.right = P

    def rebuild_names(self):
        for w in self.names_frame.winfo_children():
            w.destroy()
        self.typing = None
        self.chips, self.entries = [], []
        k = self.k
        for i, name in enumerate(wall_names(self.setup)):
            cell = tk.Frame(self.names_frame, bg="white")
            cell.grid(row=i // 3, column=i % 3, sticky="ew", padx=(0, 8), pady=2)
            tk.Label(cell, text=str(i + 1), width=2, bg="#2b2e33", fg="white",
                     font=(UI, 8, "bold")).pack(side="left")
            chip = tk.Canvas(cell, width=int(30 * k), height=int(20 * k), highlightthickness=1,
                             highlightcolor="#ffb000", bd=0, bg="white", cursor="hand2", takefocus=True)
            chip.pack(side="left", padx=4)
            for ev in ("<Button-1>", "<Return>", "<space>"):
                chip.bind(ev, lambda e, i=i: self.open_picker(i))
            Tip(chip, "Header and background colour of card %d" % (i + 1))
            var = tk.StringVar(master=cell, value=name)
            entry = ttk.Entry(cell, textvariable=var, width=10)
            entry.pack(side="left", fill="x", expand=True)
            entry.var = var
            var.trace_add("write", lambda *a, i=i, var=var: self.typed(i, var))
            entry.bind("<FocusIn>", lambda e, i=i: self.cursor_on(i))
            entry.bind("<FocusOut>", lambda e: self.cursor_on(None))
            self.chips.append(chip)
            self.entries.append(entry)

    # ---- showing what is chosen
    def keep(self):
        """Remember the choices (saved with the notes) and say if a saved setup has changed."""
        self.store["last"] = wall_setup(self.setup)
        self.store["current"] = self.current
        changed = self.current and wall_setup(self.setups[self.current]) != wall_setup(self.setup)
        self.setup_state.config(text="Changed. Use Save as to keep it." if changed
                                else "Your last choices are remembered.")

    def refresh(self):
        s = self.setup
        self.setup_box.config(values=list(self.setups))
        self.setup_box.set(self.current or ("Choose a saved setup" if self.setups else "Nothing saved yet"))
        self.delete_button.state(["!disabled" if self.current else "disabled"])
        for key, buttons in self.segments.items():
            for v, b in buttons:
                on = s[key] == v
                b.config(bg=BLUE if on else "#f7f8fa", fg="white" if on else "#222222",
                         highlightbackground=BLUE if on else "#aab0ba")
        self.total.config(text="= %d cards" % (s["cols"] * s["rows"]))
        self.kind.set(s["kind"])
        plain, themed = s["kind"] == "color", s["kind"] == "theme"
        presets = [c for _, c in WALL_COLORS]
        for c in self.color_swatches:
            self._paint_swatch(c, plain and s["color"] == c.color, themed)
        if s["color"] not in presets:
            self.own_swatch.color = s["color"]
        self._paint_swatch(self.own_swatch, plain and s["color"] not in presets, themed)
        self.own_button.state(["disabled" if themed else "!disabled"])
        tw, th = self._thumb_size
        for buttons, name_of, faded, chosen in (
                (self.pattern_buttons, lambda key: s["color"], themed, s["pattern"] if plain else None),
                (self.theme_buttons, lambda key: THEMES[key]["main"], plain, s["theme"] if themed else None)):
            for key, b in buttons:
                group = "p" if buttons is self.pattern_buttons else "t"
                tag = (group, key, name_of(key), faded)
                if tag not in self._thumbs:
                    self._thumbs[tag] = ImageTk.PhotoImage(wall_thumb(key, name_of(key), tw, th, faded),
                                                           master=self.win)
                b.config(image=self._thumbs[tag], fg="#a8adb5" if faded else "#222222",
                         highlightbackground=BLUE if key == chosen else "white")
        self.side_box.current([key for key, _ in WALL_SIDES].index(s["side"]))
        self.icons_box.current(s["icons"] - 1)
        self.icons_box.state(["disabled" if s["side"] == "none" else "!disabled"])
        self.paint_chips()
        self.show_fit()
        self.keep()

    def paint_chips(self):
        for i, c in enumerate(self.chips):
            w, h = int(c.cget("width")), int(c.cget("height"))
            head, body = self.setup["heads"].get(str(i)), self.setup["bodies"].get(str(i))
            c.delete("all")
            if head or body:  # top of the square = header, bottom = card
                c.create_rectangle(1, 1, w, h // 2, fill=head or "#e4e7ec", outline="")
                c.create_rectangle(1, h // 2, w, h, fill=body or "white", outline="")
            else:
                c.create_text(w // 2 + 1, h // 2 + 1, text="Auto", font=(UI, 7), fill="#222222")
            c.create_rectangle(1, 1, w, h, outline="#8b9099")
            c.config(highlightbackground="#ffb000" if self.picking == i else "white")

    def show_fit(self):
        cards, u = wall_cards(self.setup, self.work, self.u), self.u
        _, _, w, h = cards[0]
        note = new_note_data()
        nw, nh = note["w"], note["h"]
        aw, ah = w - 20 * u, h - 90 * u  # inside the card, below its header
        room = max(0, int(aw // nw)) * max(0, int((ah + 10) // (nh + 10)))
        text = "Each card is %d × %d px on your %d × %d screen. " % (round(w), round(h), *self.size)
        if room:
            text += "Room for %d normal note%s (%d × %d) in each card." % (room, "s" if room > 1 else "", nw, nh)
        else:
            text += "A normal note (%d × %d) does not fit: you would make notes about %d × %d." % (
                nw, nh, max(0, int(min(aw, nw)) // 10 * 10), max(0, int(min(ah, nh)) // 10 * 10))
        self.fit.config(text=text, foreground="#5f6368" if room else "#9a5200")

    def preview_soon(self):
        if self._job:
            self.win.after_cancel(self._job)
        self._job = self.win.after(120, self.draw_preview)

    def draw_preview(self):
        self._job = None
        img = render_wallpaper(self.setup, self.size, self.work, self.u, self.pw)
        self._preview = ImageTk.PhotoImage(img, master=self.win)
        self.canvas.delete("all")
        self.canvas.create_image(1, 1, image=self._preview, anchor="nw")
        self.draw_guides()

    def draw_guides(self):
        """A number on every card and a frame round the one being changed. Never in the saved picture."""
        c, f = self.canvas, self.pw / self.size[0]
        c.delete("guide")
        active = self.typing if self.typing is not None else self.picking
        d = max(14, int(42 * self.u * f))
        for i, (x, y, w, h) in enumerate(wall_cards(self.setup, self.work, self.u)):
            if i == active:
                c.create_rectangle(x * f - 2, y * f - 2, (x + w) * f + 4, (y + h) * f + 4, outline="#e8590c",
                                   width=max(3, int(3 * self.k)), tags="guide")
            # in the header, or under it on narrow cards where it would cover the name
            left, top = (x + 22 * self.u) * f, (y + (22 if w >= 300 * self.u else 80) * self.u) * f
            c.create_oval(left, top, left + d, top + d, fill="#e8590c" if i == active else "#2b2e33",
                          outline="white", width=2, tags="guide")
            c.create_text(left + d / 2 + 1, top + d / 2, text=str(i + 1), fill="white",
                          font=(UI, -max(9, int(d * 0.55)), "bold"), tags="guide")

    # ---- changing
    def changed(self):
        self.refresh()
        self.preview_soon()

    def set(self, key, value):
        self.setup[key] = value
        self.changed()

    def set_layout(self, key, value):
        if self.setup[key] != value:
            self.close_picker()
            self.setup[key] = value
            self.rebuild_names()
            self.changed()

    def pick_look(self, kind, key, value):
        if self.setup["kind"] == kind:  # the other group is greyed out until its button is chosen
            self.set(key, value)

    def pick_color(self, color):
        self.pick_look("color", "color", color)

    def pick_own_color(self):
        if self.setup["kind"] != "color":
            return
        got = colorchooser.askcolor(parent=self.win, color=self.setup["color"])[1]
        if got:
            self.set("color", got)

    def typed(self, i, var):
        text = var.get()
        if len(text) > WALL_NAME_MAX:
            text = text[:WALL_NAME_MAX]
            var.set(text)  # does not call this again: Tk is still inside the call for this change
        self.setup["names"][str(i)] = text
        self.keep()
        self.preview_soon()

    def cursor_on(self, i):
        self.typing = i
        self.draw_guides()

    # ---- colours of one card
    def open_picker(self, i):
        if self.picking == i:
            self.close_picker()
            return
        self.close_picker()
        self.picking, self.typing = i, None
        p = self.picker = tk.Toplevel(self.win)
        p.withdraw()
        p.title("Colours of card %d" % (i + 1))
        p.attributes("-topmost", True)
        p.transient(self.win)
        p.resizable(False, False)
        p.configure(bg="white")
        p.protocol("WM_DELETE_WINDOW", self.close_picker)
        p.bind("<Escape>", lambda e: self.close_picker())
        self.fill_picker()
        self.paint_chips()
        self.draw_guides()
        p.update_idletasks()  # over the choices on the left, so the preview stays in view
        x = self.left.winfo_rootx() + int(8 * self.k)
        y = self.chips[i].winfo_rooty() - p.winfo_reqheight() // 2
        keep_on_screen(p, x, y)
        p.deiconify()

    def fill_picker(self):
        p, i, k = self.picker, self.picking, str(self.picking)
        for w in p.winfo_children():
            w.destroy()
        p.swatches = {}
        for part, key, colors in (("Header", "heads", WALL_HEADS), ("Background", "bodies", WALL_PALE)):
            now = self.setup[key].get(k)
            ttk.Label(p, text="%s of card %d" % (part, i + 1), style="Head.W.TLabel").pack(
                anchor="w", padx=10, pady=(8, 2))
            f = tk.Frame(p, bg="white")
            f.pack(anchor="w", padx=10)
            auto = ttk.Button(f, text="Auto ✓" if not now else "Auto", width=7,
                              command=lambda key=key: self.set_card(key, None))
            auto.pack(side="left", padx=(0, 4))
            p.swatches[key] = []
            for color in colors:
                c = self._swatch(f, color, lambda key=key, color=color: self.set_card(key, color))
                c.pack(side="left")
                self._paint_swatch(c, now == color)
                p.swatches[key].append(c)
            own = self._swatch(f, now if now and now not in colors else "#7fb8a4", lambda: None)
            self._paint_swatch(own, bool(now) and now not in colors)
            own.pack(side="left", padx=(6, 0))
            ttk.Button(f, text="Own", width=5, command=lambda key=key: self.own_card_color(key)).pack(side="left")
            for ev in ("<Button-1>", "<Return>", "<space>"):
                own.bind(ev, lambda e, key=key: self.own_card_color(key))
        f = tk.Frame(p, bg="white")
        f.pack(fill="x", padx=10, pady=8)
        p.same_button = ttk.Button(f, text="Same for all cards", command=self.same_for_all)
        p.same_button.pack(side="left")
        ttk.Button(f, text="Done", command=self.close_picker).pack(side="right")

    def set_card(self, key, color):
        if color:
            self.setup[key][str(self.picking)] = color
        else:
            self.setup[key].pop(str(self.picking), None)
        self.fill_picker()
        self.changed()

    def own_card_color(self, key):
        got = colorchooser.askcolor(parent=self.picker, color=self.setup[key].get(str(self.picking), "#7fb8a4"))[1]
        if got and self.picker:
            self.set_card(key, got)

    def same_for_all(self):
        for key in ("heads", "bodies"):
            color = self.setup[key].get(str(self.picking))
            self.setup[key] = {str(i): color for i in range(WALL_MOST)} if color else {}
        self.changed()

    def close_picker(self):
        if self.picker:
            self.picker.destroy()
            self.picker = self.picking = None
            self.paint_chips()
            self.draw_guides()

    # ---- my setups
    def use_setup(self, name):
        if name not in self.setups:
            return
        self.close_picker()
        self.current, self.setup = name, wall_setup(self.setups[name])
        self.rebuild_names()
        self.changed()
        self.win.focus_set()

    def save_as(self):
        if self.ask_win and self.ask_win.winfo_exists():
            self.ask_win.destroy()
        self.close_picker()
        d = self.ask_win = tk.Toplevel(self.win)
        d.title("Save this setup")
        d.attributes("-topmost", True)
        d.transient(self.win)
        d.resizable(False, False)
        ttk.Label(d, text="Setup name, for example Work week").pack(anchor="w", padx=14, pady=(12, 2))
        var = d.var = tk.StringVar(master=d, value=self.current)
        var.trace_add("write", lambda *a: len(var.get()) > 30 and var.set(var.get()[:30]))
        entry = ttk.Entry(d, textvariable=var, width=32, font=(UI, 11))
        entry.pack(padx=14)

        def ok(_=None):
            name = var.get().strip()
            if not name:
                return
            if name in self.setups and not messagebox.askyesno(
                    "Replace setup?", "Replace the saved setup “%s” with what is on screen?" % name,
                    parent=d):
                return
            d.destroy()
            self.setups[name] = wall_setup(self.setup)
            self.current = name
            self.refresh()
        bt = ttk.Frame(d)
        bt.pack(anchor="e", padx=11, pady=10)
        ttk.Button(bt, text="Save", command=ok, default="active").pack(side="left", padx=3)
        ttk.Button(bt, text="Cancel", command=d.destroy).pack(side="left", padx=3)
        d.bind("<Return>", ok)
        d.bind("<Escape>", lambda e: d.destroy())
        d.ok = ok
        keep_on_screen(d, self.saveas_button.winfo_rootx(), self.saveas_button.winfo_rooty() + int(30 * self.k))
        entry.focus_force()
        entry.select_range(0, "end")

    def delete_setup(self):
        name = self.current
        if name and messagebox.askyesno("Delete setup?", "Delete the saved setup “%s”?\n\n"
                                        "What is on screen stays." % name, parent=self.win,
                                        icon="warning", default="no"):
            self.setups.pop(name, None)
            self.current = ""
            self.refresh()

    # ---- the picture
    def save_picture(self):
        folder = self.store.get("folder")
        if not (isinstance(folder, str) and os.path.isdir(folder)):
            folder = os.path.join(os.path.expanduser("~"), "Pictures")
        name = "DeskNote wallpaper"
        if self.current:
            name += " - " + re.sub(r'[\\/:*?"<>|]', "-", self.current)
        path = filedialog.asksaveasfilename(
            parent=self.win, title="Save wallpaper", initialfile=name + ".png", defaultextension=".png",
            initialdir=folder if os.path.isdir(folder) else None, filetypes=[("PNG picture", "*.png")])
        if not path:
            return
        try:
            render_wallpaper(self.setup, self.size, self.work, self.u, self.size[0]).save(path, "PNG")
        except Exception as ex:
            messagebox.showerror("DeskNote", "Could not save the picture:\n%s" % ex, parent=self.win)
            return
        self.store["folder"] = os.path.dirname(path)
        messagebox.showinfo("DeskNote", "Wallpaper saved:\n%s\n\nTo use it, right-click that picture and choose "
                            "“Set as desktop background”. DeskNote does not change your Windows "
                            "background itself." % os.path.normpath(path), parent=self.win)

    def close(self):
        if self._job:
            self.win.after_cancel(self._job)
        self.win.destroy()
        self.app.wall = None


# ------------------------------------------------------------------ edge tab for note groups
DARK, DARK_HOT, SOFT = "#202429", "#363b43", "#9aa1ab"


class EdgeBar:
    """The tab at the right edge of the screen that opens and closes note groups.
    Style "A" is one small tab with a list beside it, style "B" is one tab per group."""
    CLEAR = "#010203"  # painted where a window is to be see-through

    def __init__(self, app):
        self.app = app
        self.scale = scale_of(app.root)
        self.tabs = []  # windows, reused so that a redraw does not flicker
        self.panel = None
        self._job = None
        self._press = None

    def px(self, v):
        return int(round(v * self.scale))

    def work_area(self):
        """(left, top, right, bottom) of the main screen without the taskbar."""
        if IS_WIN:
            r = ctypes.wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):
                return r.left, r.top, r.right, r.bottom
        return 0, 0, self.app.root.winfo_screenwidth(), self.app.root.winfo_screenheight()

    # ---- the tabs
    def refresh(self):
        """Redraw soon (not inside the click that asked: it may remove the window clicked)."""
        if not self._job:
            self._job = self.app.root.after_idle(self.draw)

    def _new_window(self):
        w = tk.Toplevel(self.app.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        c = w.canvas = tk.Canvas(w, highlightthickness=0, bd=0, bg=self.CLEAR, cursor="hand2", width=1, height=1)
        c.pack(fill="both", expand=True)
        if IS_WIN:
            w.attributes("-transparentcolor", self.CLEAR)
        c.bind("<ButtonPress-1>", self._down)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", lambda e, w=w: self._up(w))
        c.bind("<Button-3>", lambda e, w=w: self.menu(w.group, e.x_root, e.y_root))
        w.tip = Tip(c, "")
        return w

    def _wanted(self):
        """(kind, group, width, height, color, opacity) for each tab. None without groups."""
        groups = self.app.groups()
        if not groups:
            return []
        if self.app.edge_style() == "A":
            return [("one", None, self.px(22), self.px(max(80, 24 + 16 * len(groups[:8]))), DARK,
                     0.9 if self.panel else 0.6)]
        font = tkfont.Font(root=self.app.root, font=(UI, 9, "bold"))
        out = [("group", g, self.px(33 if g["open"] else 27),
                max(self.px(60), font.measure(self.label(g)) + self.px(22)), g["color"],
                0.92 if g["open"] else 0.5) for g in groups]
        return out + [("add", None, self.px(27), self.px(27), DARK, 0.6)]

    @staticmethod
    def label(g):
        return g["name"] if len(g["name"]) <= 16 else g["name"][:15] + "…"

    def top_for(self, total):
        _, top, _, bottom = self.work_area()
        y = self.app.store.data["edge"].get("y")
        if y is None:
            y = top + (bottom - top) // 3
        return max(top, min(int(y), bottom - total))

    def draw(self):
        self._job = None
        wanted = self._wanted()
        if not wanted:
            self.close_panel()
        while len(self.tabs) > len(wanted):
            self.tabs.pop().destroy()
        while len(self.tabs) < len(wanted):
            self.tabs.append(self._new_window())
        for w, (kind, group, width, height, color, alpha) in zip(self.tabs, wanted):
            w.kind, w.group, w.size = kind, group, (width, height)
            self._paint(w, color)
            w.attributes("-alpha", alpha)
        self.place()
        if self.panel:
            self.fill_panel()

    def place(self):
        right = self.work_area()[2]
        gap = self.px(4)
        y = self.top_for(sum(w.size[1] + gap for w in self.tabs) - gap)
        for w in self.tabs:
            width, height = w.size
            w.geometry("%dx%d+%d+%d" % (width, height, right - width, y))
            if w.state() == "withdrawn":
                w.deiconify()
                w.update_idletasks()
                if IS_WIN:
                    try:
                        keep_off_taskbar(window_handle(w))
                    except Exception:
                        pass
            y += height + gap

    def top(self):
        """Where the first tab is meant to be."""
        return self.top_for(sum(w.size[1] + self.px(4) for w in self.tabs) - self.px(4))

    def _paint(self, w, color):
        c, (width, height) = w.canvas, w.size
        c.delete("all")
        r = self.px(8)
        for x, y in ((0, 0), (0, height - 2 * r - 1)):  # rounded on the left, square at the screen edge
            c.create_oval(x, y, x + 2 * r, y + 2 * r, fill=color, outline="")
        c.create_rectangle(r, 0, width, height, fill=color, outline="")
        c.create_rectangle(0, r, r, height - r, fill=color, outline="")
        if w.kind == "one":  # a dot per group: filled while open, a ring while closed
            groups = self.app.groups()[:8]
            y = height / 2 - self.px(16) * (len(groups) - 1) / 2
            d = self.px(4)
            for g in groups:
                c.create_oval(width / 2 - d, y - d, width / 2 + d, y + d, width=self.px(1.5), outline=g["color"],
                              fill=g["color"] if g["open"] else color)
                y += self.px(16)
            w.tip.text = "Note groups (drag to move)"
        elif w.kind == "group":
            c.create_text(width / 2, height / 2, text=self.label(w.group), angle=270, fill=fg_for(color),
                          font=(UI, 9, "bold"))
            w.tip.text = "%s %s (right-click for more)" % ("Close" if w.group["open"] else "Open", w.group["name"])
        else:
            c.create_text(width / 2, height / 2, text="＋", fill="white", font=(UI, 11, "bold"))
            w.tip.text = "New group"

    def _down(self, e):
        self._press = [e.y_root, self.tabs[0].winfo_y(), False]

    def _drag(self, e):
        if not self._press:
            return
        start, top, moved = self._press
        if moved or abs(e.y_root - start) > self.px(5):
            self._press[2] = True
            self.close_panel()
            self.app.store.data["edge"]["y"] = top + e.y_root - start
            self.app.store.data["edge"]["y"] = self.top()  # remember a place that is on the screen
            self.place()

    def _up(self, w):
        press, self._press = self._press, None
        if not press or press[2]:  # a drag is not a click
            return
        if w.kind == "one":
            self.toggle_panel()
        elif w.kind == "group":
            self.app.click_group(w.group)
        else:
            self.app.new_group()

    # ---- the list beside the single tab
    def toggle_panel(self):
        if self.panel:
            self.close_panel()
        else:
            self.open_panel()

    def open_panel(self):
        p = self.panel = tk.Toplevel(self.app.root)
        p.withdraw()
        p.overrideredirect(True)
        p.attributes("-topmost", True)
        p.attributes("-alpha", 0.95)
        p.configure(bg=DARK)
        p.bind("<Escape>", lambda e: self.close_panel())
        self.draw()
        p.deiconify()
        if IS_WIN:
            try:
                p.update_idletasks()
                keep_off_taskbar(window_handle(p))
                ctypes.windll.user32.SetForegroundWindow(window_handle(p))
            except Exception:
                pass
        p.focus_force()
        self.app.root.after(300, self._watch, p)

    def close_panel(self):
        p, self.panel = self.panel, None
        if p:
            p.destroy()
            self.refresh()

    def _watch(self, p):
        """Close the list once another program is being used."""
        if p is not self.panel:
            return
        if IS_WIN:
            u = ctypes.windll.user32
            fg, pid = u.GetForegroundWindow(), ctypes.c_ulong()
            u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
            if fg and pid.value != os.getpid():
                self.close_panel()
                return
        self.app.root.after(300, self._watch, p)

    def _link(self, parent, text, command, **kw):
        lb = tk.Label(parent, text=text, cursor="hand2", bg=DARK, fg="#8fc0ff", font=(UI, 9), **kw)
        lb.bind("<Button-1>", lambda e: command())
        return lb

    def fill_panel(self):
        p = self.panel
        for child in p.winfo_children():
            child.destroy()
        tk.Label(p, text="Note groups", bg=DARK, fg=SOFT, font=(UI, 10, "bold")).pack(
            anchor="w", padx=self.px(11), pady=(self.px(7), self.px(3)))
        p.rows = []
        for g in self.app.groups():
            self._row(p, g)
        tk.Frame(p, bg="#444a53", height=1).pack(fill="x", pady=(self.px(4), 0))
        f = tk.Frame(p, bg=DARK)
        f.pack(fill="x", padx=self.px(11), pady=self.px(6))
        self._link(f, "＋ New group", self.app.new_group).pack(side="left")
        self._link(f, "Close all", lambda: self.app.set_all(False)).pack(side="right")
        self._link(f, "Open all", lambda: self.app.set_all(True)).pack(side="right", padx=(self.px(16), self.px(12)))
        p.update_idletasks()
        width = max(self.px(230), p.winfo_reqwidth())
        height = p.winfo_reqheight()
        _, top, right, bottom = self.work_area()
        tab = self.tabs[0]
        y = max(top, min(self.top() - self.px(20), bottom - height))
        p.geometry("%dx%d+%d+%d" % (width, height, right - tab.size[0] - width, y))

    def _row(self, p, g):
        row = tk.Frame(p, bg=DARK, cursor="hand2")
        row.pack(fill="x")
        size = self.px(12)
        chip = tk.Canvas(row, width=size, height=size, bg=g["color"], highlightthickness=0)
        chip.pack(side="left", padx=(self.px(11), self.px(7)), pady=self.px(7))
        name = tk.Label(row, text=self.label(g), bg=DARK, fg="#eeeeee", font=(UI, 10), anchor="w")
        name.pack(side="left", fill="x", expand=True)
        more = tk.Label(row, text="⋯", bg=DARK, fg=SOFT, font=(UI, 11, "bold"), padx=self.px(6))
        more.pack(side="right", padx=(0, self.px(5)))
        width, height, k = self.px(30), self.px(16), self.px(2)
        switch = tk.Canvas(row, width=width, height=height, bg=DARK, highlightthickness=0)
        switch.pack(side="right", padx=self.px(4))
        track = "#4a90e2" if g["open"] else "#555b64"
        switch.create_oval(0, 0, height, height, fill=track, outline="")
        switch.create_oval(width - height, 0, width, height, fill=track, outline="")
        switch.create_rectangle(height / 2, 0, width - height / 2, height + 1, fill=track, outline="")
        x = width - height if g["open"] else 0
        switch.create_oval(x + k, k, x + height - k, height - k, fill="white", outline="")
        count = tk.Label(row, text=str(len(self.app.notes_in(g))), bg=DARK, fg=SOFT, font=(UI, 9))
        count.pack(side="right", padx=self.px(4))
        parts = (row, chip, name, count, switch, more)

        def hot(on):
            for wd in (row, name, count, switch, more):
                wd.config(bg=DARK_HOT if on else DARK)
        row.bind("<Enter>", lambda e: hot(True))
        row.bind("<Leave>", lambda e: hot(False))
        for wd in parts:
            wd.bind("<Button-3>", lambda e: self.menu(g, e.x_root, e.y_root))
            if wd is not more:
                wd.bind("<Button-1>", lambda e: self.app.click_group(g))
        more.bind("<Button-1>", lambda e: self.menu(g, e.x_root, e.y_root))
        p.rows.append((g, switch, more))

    # ---- right-click menu
    def build_menu(self, g):
        app = self.app
        m = tk.Menu(app.root, tearoff=0)
        if g:
            m.add_command(label="Close group" if g["open"] else "Open group",
                          command=lambda: app.set_open(g, not g["open"]))
            m.add_command(label="Rename", command=lambda: app.rename_group(g))
            colors = tk.Menu(m, tearoff=0)
            self._color_var = tk.StringVar(master=app.root, value=g["color"])
            for label, c in GROUP_COLORS:
                colors.add_radiobutton(label=label, variable=self._color_var, value=c,
                                       command=lambda c=c: app.color_group(g, c))
            m.add_cascade(label="Colour", menu=colors)
            m.add_command(label="Delete group", command=lambda: app.delete_group(g))
            m.add_separator()
        m.add_command(label="New group", command=app.new_group)
        m.add_command(label="Open all groups", command=lambda: app.set_all(True))
        m.add_command(label="Close all groups", command=lambda: app.set_all(False))
        style = tk.Menu(m, tearoff=0)
        self._style_var = tk.StringVar(master=app.root, value=app.edge_style())
        for value, label in EDGE_STYLES:
            style.add_radiobutton(label=label, variable=self._style_var, value=value,
                                  command=lambda value=value: app.set_edge_style(value))
        m.add_cascade(label="Style", menu=style)
        m.add_separator()
        m.add_command(label="New note", command=app.new_note)
        m.add_command(label="Quit DeskNote", command=app.quit)  # reachable even with every note closed
        return m

    def menu(self, g, x, y):
        m = self.build_menu(g)
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()


# ------------------------------------------------------------------ app
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        global UI
        fams = set(tkfont.families())
        UI = "Segoe UI" if "Segoe UI" in fams else tkfont.nametofont("TkDefaultFont").actual("family")
        self.store = Store()
        data = self.store.data
        if "defaults" not in data:  # start from the last-chosen fonts that older versions stored
            old = data.pop("style", {})
            data["defaults"] = dict(font=UI, size=12, thai_font="", thai_scale=1.2)
            data["defaults"].update((k, old[k]) for k in data["defaults"] if k in old)
        data.setdefault("groups", [])  # {id, name, color, open}; a note's "group" is an id
        data.setdefault("edge", {"style": "A", "y": None})
        self.notes = []
        self.trash_win = None
        self.name_win = None
        self.wall = None  # the Make wallpaper window
        self.edge = EdgeBar(self)
        for n in list(self.store.data["notes"]):
            n.setdefault("font", UI)
            self.notes.append(NoteWindow(self, n))
        self.first_run = not self.notes
        if not self.notes:
            self.new_note()
        self.edge.draw()
        self.root.after(3000, self.autosave_loop)
        self.root.after(400, self.stick_loop)

    def defaults(self):
        """Fonts every new note starts with (Note settings > Text & Thai)."""
        return self.store.data["defaults"]

    def default_fonts(self):
        """The defaults as shown in settings: an unset Thai font is the one that will be used."""
        v = dict(self.defaults())
        v["thai_font"] = resolve_thai(v.get("thai_font"), v["font"])
        return v

    # ---- groups
    def groups(self):
        return self.store.data["groups"]

    def group_of(self, n):
        return next((g for g in self.groups() if g["id"] == n.get("group")), None)

    def group_closed(self, n):
        g = self.group_of(n)
        return bool(g) and not g["open"]

    def notes_in(self, g):
        return [w for w in self.notes if w.n.get("group") == g["id"]]

    def groups_changed(self):
        self.edge.refresh()
        self.save()

    def click_group(self, g):
        """A click on the tab or the list: open or close. An open group that other programs cover
        is brought forward instead, as closing what cannot be seen would look like nothing."""
        mine = self.notes_in(g)
        if g["open"] and mine and self.covered(mine):
            self.raise_notes(mine)
        else:
            self.set_open(g, not g["open"])

    def set_open(self, g, on):
        g["open"] = bool(on)
        mine = self.notes_in(g)
        for w in mine:
            w.set_hidden(not on)
        if on:
            self.raise_notes(mine)
        self.groups_changed()

    def set_all(self, on):
        for g in self.groups():
            self.set_open(g, on)

    def raise_notes(self, wins):
        """Bring notes in front. They sink back (unless always on top) once another program is used."""
        if not wins:
            return
        if IS_WIN:
            try:
                ctypes.windll.user32.SetForegroundWindow(wins[-1].hwnd())
            except Exception:
                pass
        for w in wins:
            w.win.lift()

    def covered(self, wins):
        """True if none of these notes can be seen at its middle or near its corners."""
        if not IS_WIN:
            return False
        try:
            u = ctypes.WinDLL("user32")
            u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = [ctypes.wintypes.POINT], ctypes.c_void_p
            u.GetAncestor.argtypes, u.GetAncestor.restype = [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p
            ours = {w.hwnd() for w in self.notes if not w.hidden}
            for w in wins:
                x, y = w.win.winfo_rootx(), w.win.winfo_rooty()
                width, height = w.win.winfo_width(), w.win.winfo_height()
                for fx, fy in ((.5, .5), (.1, .1), (.9, .1), (.1, .9), (.9, .9)):
                    h = u.WindowFromPoint(ctypes.wintypes.POINT(x + int(width * fx), y + int(height * fy)))
                    if h and u.GetAncestor(h, 2) in ours:
                        return False
            return True
        except Exception:
            return False

    def assign(self, w, gid):
        w.n["group"] = gid
        g = self.group_of(w.n)
        if g and not g["open"]:  # open it, so the note does not just vanish
            self.set_open(g, True)
        else:
            self.groups_changed()

    def ask_group_name(self, title, initial, done):
        if self.name_win and self.name_win.winfo_exists():
            self.name_win.destroy()
        self.edge.close_panel()
        d = self.name_win = tk.Toplevel(self.root)
        d.title(title)
        d.attributes("-topmost", True)
        d.resizable(False, False)
        ttk.Label(d, text="Group name").pack(anchor="w", padx=14, pady=(12, 2))
        var = d.var = tk.StringVar(master=d, value=initial)
        var.trace_add("write", lambda *a: len(var.get()) > 24 and var.set(var.get()[:24]))
        entry = ttk.Entry(d, textvariable=var, width=28, font=(UI, 11))
        entry.pack(padx=14)

        def ok(_=None):
            name = var.get().strip()
            if name:
                d.destroy()
                done(name)
        bt = ttk.Frame(d)
        bt.pack(anchor="e", padx=11, pady=10)
        ttk.Button(bt, text="OK", command=ok, default="active").pack(side="left", padx=3)
        ttk.Button(bt, text="Cancel", command=d.destroy).pack(side="left", padx=3)
        d.bind("<Return>", ok)
        d.bind("<Escape>", lambda e: d.destroy())
        d.ok = ok
        d.update_idletasks()  # next to the pointer, fully on screen
        x = min(d.winfo_pointerx() - 40, d.winfo_screenwidth() - d.winfo_reqwidth() - 20)
        y = min(d.winfo_pointery() - 20, d.winfo_screenheight() - d.winfo_reqheight() - 80)
        d.geometry("+%d+%d" % (max(0, x), max(0, y)))
        entry.focus_force()
        entry.select_range(0, "end")

    def new_group(self, w=None):
        """Ask for a name; the note it was asked from, if any, goes into the new group."""
        def done(name):
            used = [g["color"] for g in self.groups()]
            color = min((c for _, c in GROUP_COLORS), key=used.count)
            g = {"id": uuid.uuid4().hex, "name": name, "color": color, "open": True}
            self.groups().append(g)
            if w in self.notes:
                w.n["group"] = g["id"]
            self.groups_changed()
        self.ask_group_name("New group", "", done)

    def rename_group(self, g):
        def done(name):
            g["name"] = name
            self.groups_changed()
        self.ask_group_name("Rename group", g["name"], done)

    def color_group(self, g, color):
        g["color"] = color
        self.groups_changed()

    def delete_group(self, g):
        """The notes are kept and, being in no group, shown."""
        mine = self.notes_in(g)
        self.edge.close_panel()
        if mine and not messagebox.askyesno(
                "Delete group?", "Delete the group \"%s\"?\n\nIts %d note(s) are kept and always shown."
                % (g["name"], len(mine)), icon="warning", default="no",
                parent=self.edge.tabs[0] if self.edge.tabs else mine[0].win):
            return
        self.groups().remove(g)
        for n in self.store.data["notes"] + self.store.data["trash"]:
            if n.get("group") == g["id"]:
                n["group"] = ""
        for w in mine:
            w.set_hidden(False)
        self.raise_notes(mine)
        self.groups_changed()

    def edge_style(self):
        return "B" if self.store.data["edge"].get("style") == "B" else "A"

    def set_edge_style(self, style):
        self.store.data["edge"]["style"] = style
        self.edge.close_panel()
        for w in self.notes:
            if w.settings:
                w.settings._refresh()
        self.groups_changed()

    def new_note(self, at=None):
        x, y = 520, 40
        if at:
            x, y = at
        elif self.notes:
            last = self.notes[-1].n
            x, y = last["x"] + 30, last["y"] + 30
        n = new_note_data(x, y)
        n.update(self.defaults())
        n["color"] = PALETTE[len(self.notes) % 6]
        self.store.data["notes"].append(n)
        w = NoteWindow(self, n)
        self.notes.append(w)
        w.set_editing(True)
        return w

    def new_note_from_desktop(self, at=None):
        """Asked for from the desktop menu: put it where the click was, ready to type."""
        w = self.new_note(at)
        win, n = w.win, w.n
        # keep the whole note, toolbar included, on the screen and above the taskbar. The size is
        # worked out from the note, as a window this new does not always report its own yet
        width, height = max(w._forced_w, n["w"]), n["h"] + w._extra
        x = max(0, min(n["x"], win.winfo_screenwidth() - width))
        y = max(0, min(n["y"], win.winfo_screenheight() - height - 60))
        win.geometry("%dx%d+%d+%d" % (width, height, x, y))
        win.update()
        win.lift()
        if IS_WIN:
            ctypes.windll.user32.SetForegroundWindow(w.hwnd())
        w.text.focus_force()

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
        self.groups_changed()

    def delete_note(self, w):
        w.sync()
        n = w.n
        # no header, no text and no picture of the user's: nothing to lose, so no question and no Trash
        empty = not (n.get("header", "").strip() or "".join(seg for seg, _ in n["text"]).strip()
                     or n["bg"].get("image"))
        if not empty and not messagebox.askyesno(
                "Remove note?",
                "Remove this note?\n\nIt moves to Trash for %d days. "
                "You can restore it from Trash (⚙ settings or the note's toolbar)." % TRASH_DAYS,
                parent=w.dialog_parent(), icon="warning", default="no"):
            return
        self.store.data["notes"].remove(n)
        if not empty:
            n["deleted"] = datetime.now().isoformat(timespec="seconds")
            self.store.data["trash"].append(n)
        self.notes.remove(w)
        w.close()
        if not self.notes:
            self.new_note()
        self.edge.refresh()
        self.save()

    def open_wallpaper(self, parent=None):
        if not HAVE_PIL:
            messagebox.showinfo("DeskNote", "The wallpaper needs Pillow. Open Command Prompt and run:\n\n"
                                "    pip install pillow\n\nthen restart DeskNote.", parent=parent)
        elif self.wall and self.wall.win.winfo_exists():
            self.wall.win.deiconify()
            self.wall.win.lift()
        else:
            self.wall = WallpaperWindow(self)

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
                shown = [w for w in self.notes if not w.hidden]
                for w in shown:
                    w.hide_from_taskbar()
                fg = u.GetForegroundWindow()
                pid = ctypes.c_ulong()
                u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                if pid.value != os.getpid():
                    for w in shown:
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
                msg = c.recv(64)
            except OSError:
                msg = b""
            c.close()
            if msg == b"QUIT":
                self.save(manual=True)
                self.lock.close()
                self.root.destroy()
                return
            if msg.startswith(b"NEW"):
                try:
                    at = tuple(int(v) for v in msg.split()[1:3])
                except ValueError:
                    at = ()
                self.root.after_idle(self.new_note_from_desktop, at if len(at) == 2 else None)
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
        d.configure(bg="white")
        dialog_styles(d)

        def close():
            d.destroy()
            self.app_win = None
        d.protocol("WM_DELETE_WINDOW", close)
        pad = dict(padx=12, pady=3, sticky="w")
        r = 0

        def head(text):
            nonlocal r
            ttk.Label(d, text=text, style="Head.W.TLabel").grid(row=r, column=0, padx=12, pady=(10, 0), sticky="w")
            r += 1

        def note(text):
            nonlocal r
            ttk.Label(d, text=text, wraplength=int(430 * scale_of(d)), style="Soft.W.TLabel").grid(row=r, column=0, **pad)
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
                            command=setst, style="W.TCheckbutton").grid(row=r, column=0, **pad)
            r += 1
            note("Untick this to stop DeskNote from opening by itself. Your notes are not affected.")
            head("Desktop menu")
            menu = tk.BooleanVar(value=desktop_menu_on())

            def setmenu():
                try:
                    set_desktop_menu(menu.get())
                except Exception as ex:
                    messagebox.showerror("DeskNote", "Could not change the desktop menu:\n%s" % ex, parent=d)
                    menu.set(desktop_menu_on())
            ttk.Checkbutton(d, text="Add \u201cDeskNote\u201d to the right-click New menu", variable=menu,
                            command=setmenu, style="W.TCheckbutton").grid(row=r, column=0, **pad)
            r += 1
            note("Right-click the desktop, then New. It is listed in folders too. If it does not appear, "
                 "sign out of Windows and back in.")
        else:
            note("Only available on Windows.")
        head("Your notes")
        f = ttk.Frame(d, style="W.TFrame")
        f.grid(row=r, column=0, **pad)
        ttk.Button(f, text="Back up notes", image=pic(d, "disk"), compound="left",
                   command=lambda: self.backup(d)).pack(side="left")
        ttk.Button(f, text="Open notes folder", command=lambda: self.open_target(APP_DIR, d)).pack(side="left", padx=6)
        r += 1
        note("A backup is one .zip file with all notes and pictures. To move notes to another PC, copy the "
             "'.desknote' folder with DeskNote closed.")
        head("About")
        note("Version %s\nProgram: %s\nNotes folder: %s" % (APP_VERSION, self.program_path(), APP_DIR))
        f = footer(d, close, saved=False)
        f.grid(row=r, column=0, sticky="ew", pady=(8, 0))
        # deliberately quiet: a small link, away from the everyday buttons (it still asks before acting)
        link = ttk.Label(f, text="Uninstall DeskNote", style="Link.TLabel", cursor="hand2", takefocus=True)
        link.pack(side="left")
        for ev in ("<Button-1>", "<Return>", "<space>"):
            link.bind(ev, lambda e: self.uninstall(d))
        Tip(link, "Remove the startup entry and the program file. You choose whether to keep your notes")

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
        what = "Delete the program and its _internal folder" if bundle_dir() else "Delete the program file"
        ttk.Label(top, wraplength=440, justify="left", text=(
            "This will:\n  1. Stop DeskNote from starting with Windows and remove its New menu entry\n"
            "  2. Close DeskNote\n"
            "  3. %s:\n       %s\n\nYour %d note(s) and pictures stay in:\n       %s"
            % (what, prog, n_notes, APP_DIR))).pack(padx=14, pady=(12, 6), anchor="w")
        wipe = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Also delete my notes and pictures (cannot be undone)", variable=wipe).pack(
            padx=14, anchor="w")
        bt = ttk.Frame(top)
        bt.pack(anchor="e", padx=14, pady=12)

        def go():
            if wipe.get() and not messagebox.askyesno(
                    "Delete all notes?", "Really delete all %d note(s) and background pictures?\n\n"
                    "This cannot be undone. Use 'Back up notes' first if you might want them." % n_notes,
                    parent=top, icon="warning"):
                return
            if not messagebox.askyesno("Uninstall DeskNote?", "Uninstall DeskNote now?", parent=top, icon="warning"):
                return
            if not wipe.get():
                self.save(manual=True)
            try:
                if IS_WIN:
                    set_startup(False)
                    set_desktop_menu(False)
            except Exception:
                pass
            self.finish_uninstall(prog, wipe.get())
        ttk.Button(bt, text="Uninstall", command=go).pack(side="left", padx=3)
        ttk.Button(bt, text="Cancel", command=top.destroy).pack(side="left", padx=3)

    def finish_uninstall(self, prog, wipe):
        """Delete the program (and optionally the notes), then close."""
        extras = [OLD_CFG] if wipe else []
        if IS_WIN:
            lines = ["@echo off", "set n=0", ":retry", "ping -n 2 127.0.0.1 >nul", 'del /f /q "%s"' % prog]
            libs, left = bundle_dir(), [prog]
            if libs:  # only once the .exe is gone, so nothing is taken from under a running copy
                lines.append('if not exist "%s" rmdir /s /q "%s"' % (prog, libs))
                left.append(libs)
            lines += ['if exist "%s" goto again' % x for x in left]
            lines += ["goto done", ":again", "set /a n+=1", "if %n% LSS 15 goto retry", ":done"]
            if libs:  # no /s: the folder goes only if nothing else is in it
                lines.append('rmdir "%s"' % os.path.dirname(prog))
            if wipe:
                lines.append('rmdir /s /q "%s"' % APP_DIR)
                lines += ['del /f /q "%s"' % x for x in extras]
            lines.append('del /f /q "%~f0"')
            cmd = os.path.join(os.environ.get("TEMP", APP_DIR), "desknote_uninstall.cmd")
            with open(cmd, "w") as f:
                f.write("\r\n".join(lines) + "\r\n")
            subprocess.Popen('cmd /c "%s"' % cmd, creationflags=0x08000000 | 0x00000200, close_fds=True,
                             cwd=os.path.dirname(cmd))  # not in the folder that is being removed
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
            g = self.group_of(n)
            if g and not g["open"]:
                self.set_open(g, True)  # a restored note is there to be seen
            refresh()
            self.groups_changed()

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
        ttk.Button(f, text="Delete forever", command=forever).pack(side="left", padx=2)
        ttk.Button(f, text="Empty Trash", command=empty).pack(side="left", padx=2)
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


def pointer():
    """Where the mouse is on the screen (Windows), else None."""
    if not IS_WIN:
        return None
    pt = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def ask_running_for_note(at):
    """Ask the DeskNote that is already open for a new note. False if it could not be reached."""
    try:
        if IS_WIN:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let it bring the note to the front
        with socket.create_connection(("127.0.0.1", LOCK_PORT), timeout=1) as c:
            c.sendall(b"NEW %d %d" % at if at else b"NEW")
        return True
    except OSError:
        return False


def main():
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    want_note = "--new" in sys.argv[1:]  # started from the desktop right-click menu
    at = pointer() if want_note else None
    lock = single_instance()
    if lock is None and want_note and ask_running_for_note(at):
        return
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
    if want_note and not app.first_run:  # a first run has just made its note
        app.new_note_from_desktop(at)
    app.root.mainloop()


if __name__ == "__main__":
    main()
