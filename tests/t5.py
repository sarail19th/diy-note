import importlib.machinery, importlib.util, os, json, tempfile
os.environ["HOME"]=tempfile.mkdtemp()
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
app=dn.App(); r=app.root
def pump():
    for _ in range(8): r.update()
w=app.notes[0]; t=w.text; pump()
t.insert("end-1c","☐ บันทึกขออนุมัติเดินทาง\n☐ แก้บันทึกประชุม Cisco\n☐ แผนติดตั้ง IIG PoP SG ใหม่ CU\nplain english only\n")
w.rescan(); pump()
T=[n for n in t.tag_names() if n.startswith("T:")]
print("Thai tags:",len(T), T[0])
print("sizes:", sorted({json.loads(n[2:])["s"] for n in T}), "base", w.n["size"], "family", w.thai_family())
# Thai tags cover only Thai runs, not Latin
rng=t.tag_ranges(T[0]); print("first range text:", t.get(rng[0],rng[1]))
# bold + size on Thai part
t.tag_add("sel","1.2","1.8"); w.toggle_fmt("bold"); w.apply_fmt(size=20); t.tag_remove("sel","1.0","end"); w.rescan()
T2=sorted({json.loads(n[2:])["s"] for n in t.tag_names() if n.startswith("T:")}); print("sizes after:",T2)
# native font skips tagging
t.tag_add("sel","2.0","2.end"); w.apply_fmt(family="Tahoma"); t.tag_remove("sel","1.0","end"); w.rescan()
rng=[t.get(a,b) for tg in t.tag_names() if tg.startswith("T:") for a,b in zip(t.tag_ranges(tg)[::2],t.tag_ranges(tg)[1::2])]
print("line 2 Thai still tagged?", any("แก้" in x for x in rng))
# scale change
w.n["thai_scale"]=1.5; w.apply_thai(); print("scale 1.5 sizes:",sorted({json.loads(n[2:])["s"] for n in t.tag_names() if n.startswith("T:")}))
app.save(manual=True); d=json.load(open(dn.DATA)); print("saved has T: tags?", "T:" in json.dumps(d), "thai_scale", d["notes"][0]["thai_scale"])
w.open_settings(); pump(); w._close_settings()
print("OK")
