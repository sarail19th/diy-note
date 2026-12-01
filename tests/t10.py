import importlib.machinery, importlib.util, os, tempfile, subprocess
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); r=app.root
def pump():
    import time
    for _ in range(6): r.update()
    time.sleep(.25)
    for _ in range(4): r.update()
w=app.notes[0]; w.win.geometry("+10+10"); w.open_settings(); pump(); w.settings.geometry("+420+10"); pump()
nb=[c for c in w.settings.winfo_children() if c.winfo_class()=="TNotebook"][0]
print("settings size", w.settings.winfo_width(), w.settings.winfo_height())
for i in range(3):
    nb.select(i); pump(); subprocess.run(["import","-window","root","/home/claude/out/tab%d.png"%i])
    print("tab",i,w.settings.winfo_width(), w.settings.winfo_height())
