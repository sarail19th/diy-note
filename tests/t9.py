import importlib.machinery, importlib.util, os, tempfile, subprocess
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
from tkinter import messagebox, ttk
asked=[]
messagebox.askyesno=lambda *a,**k: (asked.append(a[1]), True)[1]
app=dn.App(); r=app.root
def pump():
    import time
    for _ in range(6): r.update()
    time.sleep(.2)
    for _ in range(4): r.update()
a=app.notes[0]; a.win.geometry("+20+20"); a.title_var.set("Keep A")
app.new_note(); b=app.notes[1]; b.title_var.set("Remove me"); app.new_note(); c=app.notes[2]; c.title_var.set("Keep C"); pump()
b.open_settings(); pump(); b.settings.geometry("+500+20"); pump(); nb=[c for c in b.settings.winfo_children() if c.winfo_class()=="TNotebook"][0]; print("tabs",[nb.tab(i,"text").strip() for i in range(nb.index("end"))])
subprocess.run(["import","-window","root","/home/claude/out/preview6.png"])
def find(wd,text):
    for ch in wd.winfo_children():
        if isinstance(ch,ttk.Button) and ch.cget("text")==text: return ch
        x=find(ch,text)
        if x: return x
print("buttons present:", [t for t in ("✖ Remove this note","⧉ Duplicate note","♻ Trash","Backup & startup…","Quit DeskNote","Restart") if find(b.settings,t)])
find(b.settings,"✖ Remove this note").invoke(); pump()
print("notes left:",[x.n["header"] for x in app.notes], "trash:",len(app.store.data["trash"]), "settings closed:", b.settings is None or not b.settings.winfo_exists() if b.settings else True)
app.quit(); print("quit prompt:", app.quit_win.title())
