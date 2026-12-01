import importlib.machinery, importlib.util, os, tempfile
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); r=app.root; n=app.notes[0]
for _ in range(6): r.update()
n.text.insert("1.0","hello world")
n.set_family("DejaVu Serif"); n.set_size(18); print(n.n["font"],n.n["size"],n.status.cget("text"))
n.text.tag_add("sel","1.0","1.5"); n.set_size(24); print(n.n["size"], [t for t in n.text.tag_names("1.1") if t.startswith("f:")])
n.open_settings(); r.update(); print("settings ok")
