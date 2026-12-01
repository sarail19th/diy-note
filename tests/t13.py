import importlib.machinery, importlib.util, os, tempfile, threading, time
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); app.lock=dn.single_instance(); app.poll_lock()
res={}
def second(): res["lk"]=dn.ask_running_to_quit()
th=threading.Thread(target=second); th.start()
app.root.after(6000,app.root.destroy); app.root.mainloop(); th.join()
print("second got lock:", res["lk"] is not None)
