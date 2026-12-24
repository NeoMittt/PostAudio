"""Five-second local capture test. Never submits clips to Telegram."""
import os
import time
import wave
import tempfile
import subprocess as sp
from pathlib import Path
from uuid import uuid4
import tkinter as tk
from tkinter import ttk
import numpy as np
import export
from video import FF,SIZES

def create_sample(blocks,packet,cfg,backend):
    from drafts import render
    chunks,offset,_=packet
    if not chunks or len(blocks)<100:raise ValueError("Буфер ещё не заполнен. Повторите тест.")
    folder=export.folder/"Tests"
    folder.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path=Path(tmp)
        with (path/"video.h264").open("wb") as f:f.writelines(chunks)
        levels=[]
        for i,name in enumerate(cfg["labels"]):
            with wave.open(str(path/(name+".wav")),"wb") as f:
                f.setparams((2,2,48000,0,"NONE",""))
                raw=b"".join(block[i] for block in blocks)
                f.writeframes(raw)
                peak=np.abs(np.frombuffer(raw,"<i2").astype(np.int32)).max()
                levels.append(f"{dict(audio='ПК',mic='Голос',discord='Discord')[name]} "+(f"{20*np.log10(peak/32768):.0f} дБ" if peak>2 else "тишина"))
        data=dict(labels=cfg["labels"],frames=len(blocks),offset=offset,fps=cfg["fps"],
                  clean=cfg.get("clean",True),gains=[100]*len(levels),mute=[False]*len(levels))
        result=render(path,data,destination=folder/("Test_"+uuid4().hex[:8]+".mp4"))
    def decode(*options):
        return sp.check_output([FF,"-nostdin","-v","error","-i",str(result),"-an",*options],
                               creationflags=sp.CREATE_NO_WINDOW,stderr=sp.PIPE,timeout=60)
    raw=decode("-vf","scale=128:72:flags=fast_bilinear,format=gray","-f","rawvideo","pipe:1")
    frames=np.frombuffer(raw,np.uint8).reshape(-1,128*72)
    if len(frames)<2:raise ValueError("Нет видеокадров")
    repeats=np.mean(np.all(frames[1:]==frames[:-1],axis=1))*100
    still=result.with_suffix(".png")
    decode("-ss","2","-frames:v","1",str(still))
    width,height=SIZES[cfg["resolution"]]
    bitrate=result.stat().st_size*8/5e6
    stats=f"{width} × {height}    •    {len(frames)/5:.1f} FPS    •    {bitrate:.1f} Мбит/с    •    {backend}"
    note=f"Совпало {repeats:.0f}% соседних миниатюр. Статичные сцены тоже дают повторы."
    if frames.std()<2:note="Почти одноцветная запись. Проверьте окно и режим игры."
    if len(frames)<cfg["fps"]*4.8:note="Не хватает кадров. Попробуйте снизить разрешение или FPS."
    return result,still,stats,note,"    •    ".join(levels)

def results(root,output):
    result,still,stats,note,levels=output
    w=tk.Toplevel(root)
    w.title("PostAudio • Проверка качества")
    w.resizable(False,False)
    box=ttk.Frame(w,padding=14)
    box.pack()
    ttk.Label(box,text=stats,font=("Segoe UI",11,"bold")).pack(anchor="w")
    image=tk.PhotoImage(file=str(still))
    w.thumb=image.subsample(max(1,round(image.width()/640)))
    ttk.Label(box,image=w.thumb).pack(pady=8)
    ttk.Label(box,text=note).pack(anchor="w")
    ttk.Label(box,text=levels).pack(anchor="w",pady=4)
    bar=ttk.Frame(box)
    bar.pack(fill="x")
    for title,path in [("Смотреть со звуком",result),("Кадр в оригинале",still),("Папка тестов",result.parent)]:
        ttk.Button(bar,text=title,command=lambda p=path:os.startfile(p)).pack(side="left",padx=3)

def begin(app):
    if app.testing:return
    if not app.media.get().startswith("Видео"):
        app.note.configure(text="Выберите режим «Видео MP4».")
        return
    standalone=app.session is None
    if standalone:app.toggle(save=False,testing=True)
    session=app.session
    if not session:return
    app.testing=True
    button=app.test_video
    button.state(["disabled"])
    started=time.monotonic()
    def complete(msg):
        app.testing=False
        button.configure(text="Тест записи • 5 с")
        button.state(["!disabled"])
        app.note.configure(text=msg)
    def check(future=None):
        if app.closing:return
        if future is not None and future.done():
            try:
                output=future.result()
                results(app.root,output)
                complete("Тест сохранён локально в папке Tests.")
            except Exception as exc:
                complete(str(exc) if isinstance(exc,ValueError) else "Тест не удался. Проверьте захват и FFmpeg.")
            return
        if future is None:
            if session is not app.session or not session.is_alive():
                complete("Тест остановлен")
                return
            elapsed=time.monotonic()-started
            if elapsed>15 or (session.video and session.video.backend=="Нет видео"):
                if standalone:app.toggle()
                complete("Нет видео. Проверьте выбранное окно или снизьте FPS.")
                return
            if elapsed>=5.4 and session.video and session.video.count>=session.cfg["fps"]*5:
                from concurrent.futures import Future
                future=Future()
                session.command(("test",future))
                if standalone:app.toggle()
                button.configure(text="Анализ…")
            else:button.configure(text=f"Идёт тест • {max(0,5-int(elapsed))} с")
        elif not session.is_alive() and not future.running():
            complete("Захват прервался")
            return
        app.root.after(150,lambda:check(future))
    app.root.after(150,check)

def submit(future,blocks,packet,cfg,backend):
    future.set_running_or_notify_cancel()
    def work():
        try:future.set_result(create_sample(blocks,packet,cfg,backend))
        except Exception as exc:future.set_exception(exc)
    export.encoding.submit(work)
