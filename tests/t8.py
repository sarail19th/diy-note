import importlib.machinery, importlib.util, os, tempfile, subprocess
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); r=app.root
def pump():
    import time
    for _ in range(6): r.update()
    time.sleep(.2)
    for _ in range(4): r.update()
w=app.notes[0]; w.set_editing(False); w.use_theme("daisy"); w.text.config(state="normal"); w.text.insert("end-1c","☐ บันทึกขออนุมัติเดินทาง\n☐ แก้บันทึกประชุม Cisco"); w.text.config(state="disabled")
w.win.geometry("+20+20"); pump()
print("default frame",w.n["bg"]["frame"], w.n["bg"]["inset"])
notes=[w]
for f in (1.0,0.4):
    app.new_note(); x=app.notes[-1]; x.set_editing(False); x.use_theme("daisy"); x.n["bg"]["frame"]=f; x.n["bg"]["inset"]=dn.frame_inset("daisy",f); x.text.config(state="normal"); x.text.insert("end-1c","☐ frame %.1f\nHello สวัสดี"%f); x.text.config(state="disabled"); x.bg_changed(); x.win.geometry("+%d+20"%(20+360*len(notes))); notes.append(x)
pump()
# slider callback via dialog
w.open_settings(); pump()
import tkinter as tk
from tkinter import ttk
def scales(wd,out):
    for c in wd.winfo_children():
        if isinstance(c,ttk.Scale): out.append(c)
        scales(c,out)
out=[]; scales(w.settings,out); print("scales",len(out))
frame_scale=[sc for sc in out if abs(float(sc.cget("to"))-1.5)<1e-6][0]
frame_scale.set(0.4); pump(); print("after slider:",w.n["bg"]["frame"], w.n["bg"]["inset"], dn.frame_inset("daisy",0.4))
subprocess.run(["import","-window","root","/home/claude/out/preview5.png"])
w._close_settings(); print("OK")
