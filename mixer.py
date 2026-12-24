"""Non-destructive MP4 mixer. Shared filters for the default mix and exports."""
import os
import re
import subprocess as sp
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path
from uuid import uuid4
import export
from video import FF

NAMES={"Game":"Игра / компьютер","Microphone":"Микрофон","Discord":"Discord","Mix":"Общий звук"}
CLEAN="highpass=f=85,afftdn=nr=10:nf=-48,agate=threshold=0.003:ratio=2:attack=5:release=180,"

def graph(streams,clean=True):
    filters=[]
    tags=[]
    for i,(source,name,gain) in enumerate(streams):
        fx=CLEAN if clean and name=="Microphone" else ""
        filters.append(f"[{source}]{fx}volume={float(gain):.5f}[s{i}]")
        tags.append(f"[s{i}]")
    filters.append("".join(tags)+f"amix=inputs={len(tags)}:normalize=0:duration=longest,alimiter=limit=0.95:latency=1[out]")
    return ";".join(filters)

def tracks(path):
    result=sp.run([FF,"-hide_banner","-nostdin","-i",str(path)],stderr=sp.PIPE,
                  creationflags=sp.CREATE_NO_WINDOW,timeout=15)
    info=result.stderr.decode("utf8","replace").split("Stream #0:")[1:]
    items=[]
    for block in info:
        if "Audio:" not in block.splitlines()[0]:continue
        tag=re.search(r"handler_name\s*:\s*([^\r\n]+)",block)
        name=tag[1].strip() if tag else ""
        i=len(items)
        items.append((i,name if name in NAMES else f"Дорожка {i+1}"))
    if not items:raise ValueError("Нет звуковых дорожек")
    return [(i,n) for i,n in items if len(items)==1 or n!="Mix"] or items

def remix(path,settings,clean,preview=False):
    output=path.with_name(path.stem+("_preview_" if preview else "_mix_")+uuid4().hex[:6]+".mp4")
    streams=[(f"0:a:{i}",name,gain) for i,name,gain in settings]
    cmd=[FF,"-nostdin","-v","error","-i",str(path)]
    if preview:cmd+=["-t","12"]
    cmd+=["-filter_complex",graph(streams,clean),"-map","0:v:0","-map","[out]",
          "-c:v","copy","-c:a","aac","-b:a","320k","-metadata:s:a:0","handler_name=Mix",
          "-movflags","+faststart","-n",str(output)]
    sp.run(cmd,check=True,stderr=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
    return output

class Mixer:
    def __init__(self,tabs):
        box=self.box=ttk.Frame(tabs,padding=12)
        tabs.add(box,text="Микшер")
        ttk.Button(box,text="Открыть клип MP4",command=self.choose).pack(anchor="w")
        self.status=ttk.Label(box,text="Выберите исходный клип. Оригинал останется без изменений.",wraplength=490)
        self.status.pack(anchor="w",pady=6)
        self.rows=ttk.Frame(box)
        self.rows.pack(fill="x")
        self.clean=tk.BooleanVar(value=True)
        ttk.Checkbutton(box,text="Уменьшить шипение микрофона",variable=self.clean).pack(anchor="w",pady=6)
        self.buttons=ttk.Frame(box)
        self.buttons.pack(anchor="w")
        for title,preview in [("Проверить первые 12 с",True),("Сохранить копию MP4",False)]:
            ttk.Button(self.buttons,text=title,command=lambda p=preview:self.save(p)).pack(side="left")
        self.path=None
        self.busy=False

    def choose(self):
        if self.busy:return
        path=filedialog.askopenfilename(initialdir=str(export.folder),filetypes=[("PostAudio","*.mp4")])
        if not path:return
        try:items=tracks(Path(path))
        except Exception:
            self.status.configure(text="Не удалось прочитать дорожки. Проверьте файл и FFmpeg.")
            return
        self.path=Path(path)
        self.status.configure(text=self.path.name)
        for child in self.rows.winfo_children():child.destroy()
        self.controls=[]
        for row,(i,name) in enumerate(items):
            gain=tk.IntVar(value=100)
            mute=tk.BooleanVar()
            self.controls.append((i,name,gain,mute))
            ttk.Label(self.rows,text=NAMES.get(name,name)).grid(row=row,column=0,sticky="w")
            tk.Scale(self.rows,from_=0,to=400,orient="horizontal",variable=gain,length=245,
                     highlightthickness=0).grid(row=row,column=1)
            ttk.Checkbutton(self.rows,text="Без звука",variable=mute).grid(row=row,column=2)

    def save(self,preview):
        if not self.path or self.busy:return
        settings=[(i,n,0 if m.get() else g.get()/100) for i,n,g,m in self.controls]
        self.busy=True
        self.status.configure(text="Подготовка копии…")
        job=export.encoding.submit(remix,self.path,settings,self.clean.get(),preview)
        def poll():
            if not job.done():
                self.box.after(150,poll)
                return
            self.busy=False
            try:
                out=job.result()
                self.status.configure(text="Готово • "+out.name)
                if preview:os.startfile(out)
            except Exception:self.status.configure(text="Ошибка экспорта или открытия. Исходник сохранён.")
        poll()
