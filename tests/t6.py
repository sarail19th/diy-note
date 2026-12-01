import importlib.machinery, importlib.util, os, json, tempfile
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); r=app.root
def pump():
    for _ in range(8): r.update()
w=app.notes[0]; t=w.text; w.title_var.set("Orig"); t.insert("end-1c","hello world"); t.tag_add("sel","1.0","1.5"); w.toggle_fmt("bold"); w.use_theme("daisy"); pump()
# context menu build (monkeypatch popup)
import tkinter as tk
tk.Menu.tk_popup=lambda self,x,y: print("menu items:",[self.entrycget(i,"label") for i in range(self.index("end")+1) if self.type(i)!="separator"])
E=type("E",(),dict(x_root=10,y_root=10))()
w.context_menu(E); w.set_editing(False); w.context_menu(E)
app.duplicate_note(w); pump()
n2=app.notes[1]; print("copy:",n2.n["header"], n2.n["bg"]["theme"], n2.dump_text()==w.dump_text(), n2.n["id"]!=w.n["id"], n2.n["x"]-w.n["x"])
t.config(state="normal"); t.tag_add("sel","1.0","end-1c"); print("select-all ok", t.get(*t.tag_ranges("sel")))
print("OK")
