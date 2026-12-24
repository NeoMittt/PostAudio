"""Disk-backed recording projects. Only an explicit export produces MP4."""
import json
import weakref
import struct
import subprocess as sp
import tkinter as tk
from tkinter import ttk,messagebox
from uuid import uuid4
from playback import Player,W,H
import theme as ui
from theme import Fader
from filmstrip import Strip
from pathlib import Path
import export
from mixer import graph,NAMES
from video import FF

TITLES={"audio":"Game","mic":"Microphone","discord":"Discord","mix":"Mix"}

def write_json(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
    tmp.replace(path)

def commit(rec):
    path=rec.directory
    data=dict(fps=rec.cfg.get("fps",60),resolution=rec.cfg.get("resolution","1080p"),labels=rec.cfg["labels"],offset=rec.offset,frames=rec.frames,
              clean=rec.cfg.get("clean",True),gains=[100]*len(rec.files),
              mute=[False]*len(rec.files))
    write_json(path/"draft.json",data)
    rec.report("Черновик сохранён • "+path.name)

def read(path):
    data=json.loads((path/"draft.json").read_text(encoding="utf8"))
    labels=data["labels"]
    if not labels or len(labels)>3 or any(n not in TITLES for n in labels):
        raise ValueError("Неверные дорожки")
    if len(data["gains"])!=len(labels) or len(data["mute"])!=len(labels):
        raise ValueError("Неверные уровни")
    return data

def bounds(data):
    duration=data["frames"]/20
    start=float(data.get("cut_in",0))
    end=float(data.get("cut_out",duration))
    if not 0<=start<end<=duration:raise ValueError("Неверные границы")
    return start,end

def render(path,data,preview=None,destination=None):
    start,end=bounds(data)
    cut=start>0 or end<data["frames"]/20
    fps=int(data.get("fps",60))
    audio_only=preview is not None
    args=[FF,"-nostdin","-v","error","-n"]
    if not audio_only:
        args+=["-framerate",str(int(data.get("fps",60))),"-i",str(path/"video.h264")]
    streams=[]
    for i,label in enumerate(data["labels"]):
        if audio_only:args+=["-ss",str(float(preview)),"-t","12"]
        elif cut:args+=["-ss",str(start),"-t",str(end-start)]
        args+=["-i",str(path/(label+".wav"))]
        gain=0 if data["mute"][i] else data["gains"][i]/100
        streams.append((f"{i+int(not audio_only)}:a:0",TITLES[label],gain))
    args+=["-filter_complex",graph(streams,data["clean"])]
    if audio_only:
        args+=["-map","[out]","-c:a","pcm_s16le","-f","wav","pipe:1"]
        wav=bytearray(sp.run(args,check=True,capture_output=True,creationflags=sp.CREATE_NO_WINDOW).stdout)
        # FFmpeg cannot seek back to write final RIFF lengths on stdout.
        pos=wav.index(b"data",12)
        struct.pack_into("<I",wav,4,len(wav)-8)
        struct.pack_into("<I",wav,pos+4,len(wav)-pos-8)
        return bytes(wav)
    target=destination or export.folder/(path.name+"_"+uuid4().hex[:6]+".mp4")
    partial=target.with_suffix(".part.mp4")
    args+=["-map","0:v:0","-map","[out]"]
    if cut:
        first=round(start*fps)-int(data["offset"])
        count=max(1,round((end-start)*fps))
        vf=(f"trim=start_frame={max(0,first)},setpts=PTS-STARTPTS,"
            f"tpad=start={max(0,-first)}:start_mode=clone:stop_mode=clone:stop={count},"
            f"trim=end_frame={count},setpts=N/({fps}*TB)")
        args+=["-vf",vf,"-c:v","libx264","-crf","17","-preset","veryfast","-threads:v","4","-t",str(end-start)]
    else:
        args+=["-c:v","copy","-bsf:v",f"setts=ts=(N+({int(data['offset'])}))*DURATION","-avoid_negative_ts","disabled"]
    args+=[
           "-c:a","aac","-b:a","320k","-metadata:s:a:0","handler_name=Mix",
           "-movflags","+faststart",str(partial)]
    try:
        sp.run(args,check=True,stderr=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
        partial.rename(target)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    return target

def stamp(t):
    ds=round(t*10)
    return f"{ds//600:02}:{ds//10%60:02}.{ds%10}"

def recycle(path):
    from win32com.shell import shell,shellcon
    import re
    parent=(export.folder/"Drafts").resolve()
    if (path.is_symlink() or path.is_junction() or path.resolve().parent!=parent
            or not re.fullmatch(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_[a-f0-9]{6}",path.name)
            or not (path/"draft.json").is_file()):
        raise ValueError("Не удалось проверить папку черновика")
    code,aborted=shell.SHFileOperation((0,shellcon.FO_DELETE,str(path.resolve()),None,
                                      shellcon.FOF_ALLOWUNDO|shellcon.FOF_WANTNUKEWARNING,None,None))
    if code or aborted or path.exists():raise OSError("Удаление не выполнено")

class Drafts:
    def __init__(self,tabs,app):
        self.app=weakref.proxy(app)
        self.box=b=ttk.Frame(tabs,padding=10)
        tabs.add(b,text="Черновики")
        self.tabs=tabs
        self.path=self.player=self.image=self.pending=None
        self.busy=self.visible=False
        self.position=0
        top=ttk.Frame(b)
        top.pack(fill="x")
        self.select=ttk.Combobox(top,state="readonly",width=42)
        self.select.pack(side="left",fill="x",expand=True)
        self.remove=ttk.Button(top,text="Удалить черновик",command=self.delete)
        self.remove.pack(side="right",padx=(8,0))
        self.select.bind("<<ComboboxSelected>>",self.load)
        self.info=ttk.Label(b,text="Удерживайте Esc, чтобы сохранить первый черновик.")
        self.info.pack(anchor="w",pady=4)
        body=ttk.Frame(b)
        body.pack(fill="x")
        self.screen=tk.Canvas(body,width=W,height=H,background="#101010",highlightthickness=0)
        self.screen.pack(side="left")
        self.screen.create_text(W/2,H/2,text="Просмотр видео",fill="#aaaaaa")
        self.screen.bind("<Button-1>",lambda e:self.toggle())
        side=ttk.Frame(body)
        side.pack(side="left",padx=(14,0),fill="both",expand=True)
        ttk.Label(side,text="Звуковые дорожки",font=("Segoe UI",12,"bold")).pack(anchor="w")
        self.rows=ttk.Frame(side)
        self.rows.pack(fill="x")
        self.clean=tk.BooleanVar()
        ttk.Checkbutton(side,text="Уменьшить шум микрофона",variable=self.clean,command=self.filter).pack(anchor="w",pady=6)
        self.range_text=ttk.Label(side,foreground=ui.BRIGHT)
        app.root.bind("<<AccentChanged>>",lambda e:self.range_text.configure(foreground=ui.BRIGHT),add="+")
        self.range_text.pack(anchor="w")
        self.strip=self.thumbs=self.shadow=self.drag=None
        self.line=tk.Canvas(b,height=68,background="#242424",highlightthickness=0,cursor="hand2")
        self.line.pack(fill="x")
        self.line.bind("<Configure>",lambda e:self.draw())
        self.line.bind("<Button-1>",self.press)
        self.line.bind("<Motion>",self.hover)
        self.line.bind("<ButtonRelease-1>",self.release)
        self.line.bind("<B1-Motion>",self.seek)
        bar=ttk.Frame(b)
        bar.pack(fill="x")
        self.play=ttk.Button(bar,text="Смотреть",command=self.toggle)
        self.play.pack(side="left")
        self.clock=ttk.Label(bar,text="00:00.0")
        self.clock.pack(side="left",padx=8)
        for title,which in [("Удалить до курсора","cut_in"),("Удалить после курсора","cut_out"),("Сбросить","reset")]:
            ttk.Button(bar,text=title,command=lambda k=which:self.mark(k)).pack(side="left",padx=2)
        self.build=ttk.Button(bar,text="Собрать видео",command=self.run,style="Primary.TButton")
        self.build.pack(side="right")
        self.reload()
        tabs.bind("<<NotebookTabChanged>>",self.switch,add="+")
        b.bind("<Destroy>",self.destroy,add="+")

    def destroy(self,event):
        if event.widget==self.box:
            if self.player:self.player.close()
            if self.strip:self.strip.cancel()

    def switch(self,event=None):
        visible=self.tabs.select()==str(self.box)
        if visible==self.visible:return
        self.visible=visible
        if visible:
            self.app.dashboard.pack_forget()
            self.tabs.configure(width=810)
            self.reload()
            self.get_strip()
            self.start(False)
        else:
            self.pause()
            self.tabs.configure(width=546)
            self.app.dashboard.pack(side="left",fill="y",padx=(0,22),before=self.tabs.master)

    def delete(self):
        if not self.path or self.busy:return
        path=self.path
        self.pause()
        if not messagebox.askyesno("Удаление черновика",
            f"Переместить в корзину черновик {path.name}?\n\nВидео и звуковые дорожки будут удалены из проекта. Готовые MP4 останутся.",parent=self.box,default="no"):return
        if self.strip:
            self.strip.cancel()
            self.strip=None
        try:recycle(path)
        except Exception as exc:
            self.info.configure(text=f"Черновик не удалён • {exc}")
            return
        self.path=None
        self.select.set("")
        self.screen.delete("all")
        self.line.delete("all")
        self.range_text.configure(text="")
        self.clock.configure(text="00:00.0")
        for w in self.rows.winfo_children():w.destroy()
        self.info.configure(text="Черновиков нет. Удерживайте Esc во время захвата.")
        self.reload()

    def reload(self,newest=False):
        paths=sorted((export.folder/"Drafts").glob("*/draft.json"),reverse=True)
        self.paths={p.parent.name:p.parent for p in paths}
        self.select.configure(values=list(self.paths))
        for button in (self.remove,self.build,self.play):
            button.state(["!disabled"] if self.paths and not self.busy else ["disabled"])
        if self.paths and (not self.path or self.path.name not in self.paths or (newest and not self.busy and not self.visible)):
            self.select.current(0)
            self.load()

    def load(self,event=None):
        if self.busy:
            self.select.set(self.path.name)
            return
        self.pause()
        if self.strip:self.strip.cancel()
        self.strip=self.thumbs=self.shadow=self.drag=None
        self.line.delete("all")
        self.path=None
        self.screen.delete("all")
        for w in self.rows.winfo_children():w.destroy()
        try:
            path=self.paths[self.select.get()]
            self.data=d=read(path)
            self.duration=d["frames"]/20
            self.position=bounds(d)[0]
            self.controls=[]
            for i,label in enumerate(d["labels"]):
                gain=tk.IntVar(value=d["gains"][i])
                mute=tk.BooleanVar(value=d["mute"][i])
                self.controls.append((gain,mute))
                ttk.Label(self.rows,text=NAMES[TITLES[label]]).grid(row=i,column=0,sticky="w")
                scale=Fader(self.rows,gain,maximum=400,width=158,command=self.adjust)
                scale.grid(row=i,column=1)
                scale.bind("<ButtonRelease-1>",self.persist)
                scale.bind("<KeyRelease>",self.persist)
                ttk.Checkbutton(self.rows,text="Без звука",variable=mute,command=self.persist).grid(row=i,column=2)
            self.clean.set(d["clean"])
            self.path=path
            self.info.configure(text=f'{stamp(self.duration)}   •   {d.get("resolution","1080p")}   {d.get("fps",60)} FPS     Поставьте курсор на кадр или потяните за жёлтые края')
            self.draw()
            if self.visible:
                self.get_strip()
                self.start(False)
        except Exception:self.info.configure(text="Не удалось открыть черновик")

    def levels(self):
        return [0 if m.get() else g.get()/100 for g,m in self.controls]

    def adjust(self,*args):
        if self.player:self.player.levels=self.levels()

    def persist(self,event=None):
        if not self.path:return
        self.adjust()
        self.data.update(gains=[g.get() for g,m in self.controls],mute=[m.get() for g,m in self.controls],clean=self.clean.get())
        try:write_json(self.path/"draft.json",self.data)
        except OSError:self.info.configure(text="Не удалось сохранить настройки")

    def filter(self):
        self.persist()
        if self.player and self.player.playing:self.start(True)

    def get_strip(self):
        if not self.path or self.strip:return
        self.strip=worker=Strip(self.path,self.data)
        worker.start()
        def poll():
            if worker is not self.strip:return
            if worker.is_alive():
                self.box.after(80,poll)
            elif worker.rgb:
                self.thumbs=tk.PhotoImage(data=b"P6\n800 46\n255\n"+worker.rgb,format="PPM")
                self.shadow=tk.PhotoImage(data=b"P6\n800 46\n255\n"+worker.rgb.translate(bytes(16+i//4 for i in range(256))),format="PPM")
                self.draw()
        poll()

    def px(self,t):
        return 11+max(1,self.line.winfo_width()-22)*t/self.duration

    def draw(self):
        if not self.path:return
        a,b=bounds(self.data)
        self.clock.configure(text=stamp(self.position))
        self.range_text.configure(text=f"{stamp(a)}   —   {stamp(b)}     •     {b-a:.2f} с")
        c=self.line
        c.delete("all")
        width=c.winfo_width()
        left,right=self.px(a),self.px(b)
        yellow="#ffca37"
        if self.thumbs:
            c.create_image(width/2,34,image=self.shadow)
            origin=round(width/2)-400
            lo,hi=max(0,round(left)-origin),min(800,round(right)-origin)
            key=(self.thumbs,lo,hi)
            if hi>lo:
                if getattr(self,"selected_key",None)!=key:
                    self.selected_key=key
                    self.selected=tk.PhotoImage(width=hi-lo,height=46)
                    self.selected.tk.call(self.selected,"copy",self.thumbs,"-from",lo,0,hi,46)
                c.create_image(origin+lo,11,image=self.selected,anchor="nw")
        else:
            c.create_rectangle(0,11,width,57,fill="#161616",outline="")
            c.create_rectangle(left,11,right,57,fill="#363636",outline="")
        c.create_rectangle(left,10,right,58,outline=yellow,width=2)
        for x in (left-5,right+5):
            c.create_rectangle(x-5,9,x+5,59,fill=yellow,outline="")
            c.create_line(x,28,x,40,fill="#644a04",width=2)
        x=self.px(self.position)
        c.create_line(x,8,x,65,fill="#ffffff",width=2)
        c.create_polygon(x-5,1,x+5,1,x,9,fill="white")

    def hit(self,event):
        a,b=bounds(self.data)
        if 9<=event.y<=59:
            if self.px(a)-11<=event.x<self.px(a):return "cut_in"
            if self.px(b)<event.x<=self.px(b)+11:return "cut_out"
        return "cursor"

    def hover(self,event):
        if self.path:self.line.configure(cursor="hand2" if self.hit(event)=="cursor" else "sb_h_double_arrow")

    def press(self,event):
        if not self.path:return
        self.drag=self.hit(event)
        a,b=bounds(self.data)
        self.grab=0 if self.drag=="cursor" else event.x-self.px(a if self.drag=="cut_in" else b)
        self.seek(event)

    def seek(self,event):
        if not self.path or not self.drag:return
        self.pause()
        fps=self.data.get("fps",60)
        t=(event.x-self.grab-11)/max(1,self.line.winfo_width()-22)*self.duration
        t=max(0,min(self.duration,round(t*fps)/fps))
        if self.drag=="cut_in":
            t=max(0,min(t,bounds(self.data)[1]-1/fps))
            self.data["cut_in"]=t
        elif self.drag=="cut_out":
            t=min(self.duration,max(t,bounds(self.data)[0]+1/fps))
            self.data["cut_out"]=t
        self.position=t
        self.draw()
        self.pending=self.box.after(70,lambda:self.start(False))

    def release(self,event):
        if self.drag in ("cut_in","cut_out"):self.persist()
        self.drag=None

    def mark(self,which):
        if not self.path:return
        self.pause()
        a,b=bounds(self.data)
        if which=="reset":a,b=0,self.duration
        elif which=="cut_in":a=self.position
        else:b=self.position
        if b-a+1e-8<1/self.data.get("fps",60):
            self.info.configure(text="Конец должен быть позже начала хотя бы на один кадр.")
            return
        self.data.update(cut_in=a,cut_out=b)
        self.persist()
        self.draw()
        self.info.configure(text="Границы сохранены. Исходный клип остаётся целым.")
        self.start(False)

    def pause(self):
        if self.pending:self.box.after_cancel(self.pending)
        self.pending=None
        if self.player:self.player.close()
        self.player=None
        self.play.configure(text="Смотреть")

    def toggle(self):
        if self.player and self.player.playing:self.pause()
        else:self.start(True)

    def start(self,play):
        self.pause()
        if not self.path or not self.visible:return
        a,b=bounds(self.data)
        if play and not a<=self.position<b-.01:self.position=a
        pos=min(self.position,max(0,self.duration-.08))
        self.player=p=Player(self.path,self.data.copy(),pos,b,self.levels(),play)
        self.play.configure(text="Пауза" if play else "Смотреть")
        p.start()
        self.poll(p)

    def poll(self,p):
        if p is not self.player:return
        rgb=p.picture
        if rgb is not None and rgb is not getattr(self,"previous",None):
            self.previous=rgb
            self.image=tk.PhotoImage(data=f"P6\n{W} {H}\n255\n".encode()+rgb,format="PPM")
            self.screen.delete("all")
            self.screen.create_image(0,0,anchor="nw",image=self.image)
        if p.playing:
            self.position=p.position
            self.draw()
        if p.is_alive():self.box.after(25,lambda:self.poll(p))
        else:
            if p.error:self.info.configure(text=p.error)
            self.pause()

    def run(self):
        if not self.path or self.busy:return
        self.pause()
        self.persist()
        try:tg=self.app.credentials() if self.app.auto.get() else None
        except ValueError as exc:
            self.info.configure(text=str(exc))
            return
        self.busy=True
        self.build.state(["disabled"])
        self.remove.state(["disabled"])
        self.info.configure(text="Сборка MP4…")
        job=export.encoding.submit(render,self.path,self.data.copy())
        def poll():
            if not job.done():
                self.box.after(100,poll)
                return
            self.busy=False
            self.build.state(["!disabled"])
            self.remove.state(["!disabled"])
            try:
                result=job.result()
                self.info.configure(text="Готово • "+result.name)
                self.app.events.put("Сохранено • "+result.name)
                if tg:export.sending.submit(export.send,result,*tg,self.app.events.put)
            except Exception:self.info.configure(text="Ошибка обработки. Проверьте исходники и FFmpeg.")
        poll()
