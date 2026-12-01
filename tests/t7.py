import importlib.machinery, importlib.util, os, json, tempfile, zipfile
home=tempfile.mkdtemp(); os.environ["HOME"]=home
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
from tkinter import messagebox, filedialog
messagebox.askyesno=lambda *a,**k: True
messagebox.showinfo=lambda *a,**k: print("INFO:",str(a[1])[:60].replace("\n"," "))
app=dn.App(); r=app.root
def pump():
    for _ in range(8): r.update()
w=app.notes[0]; t=w.text; pump()
t.insert("end-1c","Plain BOLD red link end"); 
t.tag_add("sel","1.6","1.10"); w.toggle_fmt("bold"); w.apply_fmt(fg="#cc0000")
t.tag_remove("sel","1.0","end"); t.tag_add("sel","1.14","1.18")
dn.simpledialog.askstring=lambda *a,**k:"https://example.com"; w.make_link()
t.tag_remove("sel","1.0","end"); t.tag_add("sel","1.6","1.19"); t.event_generate("<<Copy>>"); pump()
print("rich saved:", app.rich["text"], [x[1][:1] for x in app.rich["segs"]])
app.new_note(); w2=app.notes[1]; pump(); t2=w2.text
w2.on_paste()   # direct call (clipboard is shared)
pump(); print("pasted:", repr(t2.get("1.0","end-1c")))
names=[n for n in t2.tag_names("1.2") if n.startswith(("f:","lnk:"))]; print("tags at pasted bold part:", names)
print("link tag present:", any(n.startswith("lnk:") for n in t2.tag_names("1.9")) , [n for n in t2.tag_names() if n.startswith("lnk:")])
# plain paste fallback
app.rich=None; t2.delete("1.0","end"); app.root.clipboard_clear(); app.root.clipboard_append("just plain"); w2.on_paste() ; print("fallback returns None -> default paste")
# ---- app dialog, backup, uninstall
app.open_app_dialog(); pump()
dest=os.path.join(home,"bk.zip"); filedialog.asksaveasfilename=lambda *a,**k: dest
app.backup(r); print("backup zip entries:", zipfile.ZipFile(dest).namelist()[:3])
prog=os.path.join(home,"fake_program.pyw"); open(prog,"w").write("x"); app.program_path=lambda: prog
# keep notes
captured=[]
orig=app.finish_uninstall
def fin(pr,wipe): orig(pr,wipe)
app.finish_uninstall=lambda pr,wipe: (print("finish_uninstall wipe=",wipe,"exists before:",os.path.exists(pr)), orig(pr,wipe), print("program exists after:",os.path.exists(pr),"notes dir exists:",os.path.isdir(dn.APP_DIR)))
# click through uninstall dialog: find Uninstall toplevel and invoke its button
app.uninstall(r); pump()
from tkinter import ttk
top=[c for c in r.winfo_children() if isinstance(c,dn.tk.Toplevel) and c.title()=="Uninstall DeskNote"][0]
def find(wd):
    for c in wd.winfo_children():
        if isinstance(c,ttk.Button) and c.cget("text")=="Uninstall": return c
        x=find(c)
        if x: return x
find(top).invoke()
print("DONE")
