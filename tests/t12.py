import importlib.machinery, importlib.util, os, tempfile
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); f=tempfile.mktemp(); open(f,"w").write("x")
import atexit
os.register_at_fork if False else None
orig=os._exit
def fake(c): print("deleted:",not os.path.exists(f)); orig(0)
os._exit=fake
app.finish_uninstall(f,False)
