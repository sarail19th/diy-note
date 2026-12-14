# DeskNote

Translucent sticky notes for the Windows desktop. Python 3 + tkinter, in a single file: `desknote.pyw`.

![DeskNote notes sorted on a wallpaper with To do, Doing and Done cards, with group tabs at the right edge of the screen](docs/desktop.png)

## Download

For Windows 10 or 11, 64-bit. Nothing else to install.

1. Download [DeskNote.zip](DeskNote.zip?raw=true).
2. Right-click the zip and choose **Extract All**. Do not run it from inside the zip.
3. Put the folder somewhere it can stay, and double-click `DeskNote.exe`.

The program is not signed, so Windows may warn before the first run: choose **More info**, then **Run anyway**. `README.txt` in the folder explains how to use it.

## Run from source

Double-click `desknote.pyw`, or:

```powershell
pythonw desknote.pyw
```

Needs Python 3.8 or later. [Pillow](https://pypi.org/project/pillow/) is optional, but themes and picture backgrounds need it:

```powershell
python -m pip install pillow
```

## Features

- Translucent notes with per-note opacity, kept behind other windows unless "Always on top" is set
- Multiple notes with optional header and date, collapse, resize, view mode and edit mode
- Per-word formatting, checkboxes, bulleted and numbered lists, indent, horizontal line, emoji picker
- Links and folder paths (Ctrl+click in view mode)
- Themes and picture backgrounds
- Note groups, opened and closed from a translucent tab at the right screen edge (one tab with a list, or a tab per group)
- Wallpaper maker: a desktop picture with up to 18 named cards to sort notes on, saved as a PNG that you set as the Windows background yourself (needs Pillow)
- Default English and Thai fonts for new notes
- Trash (30 days), backup, startup toggle, uninstall

## Screenshots

Editing a note:

<img src="docs/editing.png" alt="A note in edit mode, with the Format, Insert and Note toolbar" width="500">

Wallpaper maker:

<img src="docs/wallpaper-maker.png" alt="The wallpaper maker, with choices for cards, background, names and colours" width="800">

## Data

Notes are saved every 3 seconds to `~/.desknote/data.json`, with a `.bak` copy. Pictures are stored in `~/.desknote/bg`.

## Build an .exe

Run `build_exe.bat`. It installs PyInstaller and Pillow into `build\env`, leaving your own Python as it is, then writes the folder `dist\DeskNote`, with `DeskNote.exe`, `_internal` and `README.txt` (the instructions for whoever gets it, copied from `packaging`) in it.

To share it, zip the whole folder. On the other PC, unzip it where it can stay and run `DeskNote.exe`, which needs `_internal` beside it. If you move the folder later, turn Start with Windows and the New menu entry off and on again. The program is not signed, so Windows may warn before the first run.

## Tests

`tests/t*.py` are tkinter smoke and regression scripts written for Linux (`xvfb-run -a python3 tN.py`). They hardcode `/home/claude/out/desknote.pyw`, so change that path first.

**Do not run them on Windows as they are.** They redirect only `HOME`, which Python on Windows ignores, so they would use your real notes in `~/.desknote`, the real startup entry and any running copy of DeskNote.

Windows-only behaviour has no automated test.
