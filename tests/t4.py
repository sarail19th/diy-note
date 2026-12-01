import importlib.machinery, importlib.util, os, tempfile, subprocess
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
from tkinter import messagebox
messagebox.showinfo=lambda *a,**k: print("INFO:",a[1][:50])
app=dn.App(); r=app.root
def pump():
    import time
    for _ in range(6): r.update()
    time.sleep(.2)
    for _ in range(4): r.update()
w=app.notes[0]; w.win.geometry("+20+20"); pump()
w.start_fit()                       # plain color -> message
w.use_theme("gingham"); w.text.insert("end-1c","Typing area test\n☐ item"); pump()
print("inset before:",w.n["bg"]["inset"], w.win.geometry())
w.start_fit(); pump()
E=lambda x,y: type("E",(),dict(x=x,y=y))()
cw,ch=w.canvas.winfo_width(),w.canvas.winfo_height(); print("canvas",cw,ch)
w.fit_move(E(int(cw*0.05),int(ch*0.12)),"nw")     # grow to top-left
w.fit_move(E(int(cw*0.97),int(ch*0.95)),"se")     # grow to bottom-right
pump(); print("inset after:",w.n["bg"]["inset"])
subprocess.run(["import","-window","root","/home/claude/out/preview4.png"])
w.reset_fit(); print("reset:",w.n["bg"]["inset"])
w.fit_move(E(int(cw*0.1),0),"w"); w.end_fit(); pump()
print("fitting",w.fitting, "items left:",len(w.canvas.find_withtag("fit")), w.n["bg"]["inset"])
w.set_editing(False); w.set_editing(True); w.start_fit(); w.toggle_collapse(); print("collapse ends fit:",w.fitting)
print("OK")
