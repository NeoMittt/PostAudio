"""Capture only this test window. No microphone, desktop, or Telegram."""
import os,time,tkinter as tk,subprocess,tempfile
from pathlib import Path
from unittest.mock import patch
import export,video
from engine import snapshot

def test_video():
    root=tk.Tk()
    root.title("PostAudio • Тест видеобуфера")
    canvas=tk.Canvas(root,width=480,height=270,bg="#173249")
    canvas.pack()
    label=canvas.create_text(240,115,fill="white",font=("Segoe UI",24))
    bar=canvas.create_rectangle(0,220,1,240,fill="#18bf97")
    root.update()
    cfg=dict(quality=video.CQP,devices=[(os.getpid(),False)],duration=30,labels=["audio","mic"],video=True,rate=48000,kbps=192,telegram=None)
    v=video.Video(cfg,print)
    start=time.perf_counter()
    v.start()
    try:
        while v.is_alive() and time.perf_counter()-start<37:
            elapsed=time.perf_counter()-start
            canvas.itemconfigure(label,text=f"PostAudio   {elapsed:.2f}")
            canvas.coords(bar,0,220,480*(elapsed%1),240)
            root.update()
            if v.count>=1900:break
            time.sleep(.012)
        print(v.backend,v.count,flush=True)
        assert v.count>=1900
        end=time.perf_counter()-.15
        packet=v.take(end-30,end)
        print(len(packet[0]),packet[1],flush=True)
        assert len(packet[0])+packet[1]==1800
    finally:
        v.close()
        root.destroy()
    with tempfile.TemporaryDirectory() as td,patch.object(export,"folder",Path(td)):
        export.save_clip([(bytes(9600),bytes(9600))]*600,cfg,print,packet)
        export.encoding.submit(lambda:None).result()
        import drafts
        assert not list(Path(td).rglob("*.mp4"))
        draft=next((Path(td)/"Drafts").iterdir())
        path=drafts.render(draft,drafts.read(draft))
        print(path.stat().st_size)
        run=subprocess.run([video.FF,"-hide_banner","-i",str(path),"-map","0","-f","null","-"],capture_output=True)
        info=run.stderr.decode("utf8","replace")
        print(info[-2400:])
        assert run.returncode==0 and "1920x1080" in info and info.count("Audio: aac")==1
        assert "Duration: 00:00:30.00" in info and "60 fps" in info
        assert "frame= 1800" in info
if __name__=="__main__":test_video()
