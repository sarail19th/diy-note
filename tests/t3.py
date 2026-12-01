import importlib.machinery, importlib.util, os, json, tempfile, subprocess
home=tempfile.mkdtemp(); os.environ["HOME"]=home
l=importlib.machinery.SourceFileLoader("dn","/home/claude/out/desknote.pyw"); s=importlib.util.spec_from_loader("dn",l); dn=importlib.util.module_from_spec(s); l.exec_module(dn)
from tkinter import messagebox
messagebox.askyesno=lambda *a,**k: True
from PIL import Image, ImageDraw
# synthetic "photo" of a paper note on a table (original test image)
im=Image.new("RGB",(900,760),(90,60,50)); d=ImageDraw.Draw(im)
d.rectangle((120,90,780,680),fill=(230,170,200)); d.rounded_rectangle((190,160,710,600),radius=40,fill=(252,250,252))
im.save(os.path.join(home,"photo.png"))
app=dn.App(); r=app.root
def pump(n=6):
    for _ in range(n): r.update(); r.update_idletasks()
    import time; time.sleep(0.15)
    for _ in range(4): r.update()
names=list(dn.THEMES)
ws=[app.notes[0]]
for i in range(3): app.new_note(); ws.append(app.notes[-1])
for i,(w,nm) in enumerate(zip(ws,names)):
    w.win.geometry("+%d+%d"%(20+(i%2)*430, 20+(i//2)*380)); w.title_var.set(dn.THEMES[nm]["label"])
    w.set_editing(False); w.use_theme(nm)
    w.text.config(state="normal"); w.text.insert("end-1c","☐ Milk\n☑ Eggs\nHello สวัสดี"); w.text.config(state="disabled")
pump()
# image mode on 5th note via crop callback path
app.new_note(); w5=app.notes[-1]; w5.set_editing(False); w5.win.geometry("+900+20")
pil=Image.open(os.path.join(home,"photo.png")); os.makedirs(dn.BG_DIR,exist_ok=True)
orig=os.path.join(dn.BG_DIR,"abc_orig.png"); pil.save(orig)
captured={}
dn.crop_dialog=lambda parent,p,cb: cb(p.crop((120,90,780,680)))
w5.crop_image(w5.win,pil,orig,"abc"); w5.title_var.set("My picture")
w5.n["bg"]["inset"]=[0.14,0.14,0.14,0.14]; w5.place_text(); w5.bg_changed()
w5.text.config(state="normal"); w5.text.insert("end-1c","Photo background test\n☐ item"); w5.text.config(state="disabled")
pump()
print("img mode:",w5.n["bg"]["mode"], w5.n["bg"]["paper"], w5.n["color"], os.path.exists(w5.n["bg"]["image"]))
# edit mode, collapse in themed note
ws[0].set_editing(True); pump(); print("edit in theme:",ws[0].win.geometry())
subprocess.run(["import","-window","root","/home/claude/out/preview3.png"])
ws[0].set_editing(False); ws[0].toggle_collapse(); pump(); print("collapsed",ws[0].win.geometry()); ws[0].toggle_collapse(); pump(); print("expanded",ws[0].win.geometry())
ws[1].use_color("#ffd6e0"); pump(); print("back to color:",ws[1].n["bg"]["mode"], ws[1].cwin, ws[1].text.winfo_manager())
ws[2].open_settings(); pump(); ws[2]._close_settings()
ws[2].writing_area_dialog(ws[2].win); pump()
app.save(manual=True); app.save(); r.destroy()
a2=dn.App(); pump(); print("reloaded modes:",[w.n["bg"]["mode"] for w in a2.notes]); 
print("OK")
