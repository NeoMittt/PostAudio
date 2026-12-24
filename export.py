from pathlib import Path
import subprocess,os
def convert(src,dst,rate,kbps):
    dst.touch(exist_ok=False)
    script=Path(__file__).with_name("encode.ps1").read_text(encoding="utf-8-sig")
    env=dict(os.environ,POST_SRC=str(src.resolve()),POST_DST=str(dst.resolve()))
    env.pop("TELEGRAM_BOT_TOKEN",None)
    subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command","& {"+script+"\n} $env:POST_SRC $env:POST_DST "+str(int(rate))+" "+str(int(kbps))],env=env,creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS,capture_output=True,check=True,timeout=1800)
    if dst.stat().st_size<40:
        raise ValueError("Пустой файл")


import requests
import wave
import uuid
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import numpy as np

folder=Path.home()/"Music"/"PostAudio"
encoding=ThreadPoolExecutor(1)
sending=ThreadPoolExecutor(1)

def send(path,token,chat,report):
    try:
        if path.stat().st_size>50_000_000:
            report("Файл больше 50 МБ, оставлен на ПК")
            return
        with path.open('rb') as stream:
            response=requests.post(f"https://api.telegram.org/bot{token}/sendDocument",
                data={'chat_id':chat},files={'document':(path.name,stream)},
                timeout=(8,90),allow_redirects=False)
            if response.status_code==200 and response.json().get('ok'):
                report("Доставлено в Telegram • "+path.name)
                return
            report(f"Ошибка Telegram {response.status_code} • файл на ПК")
    except Exception:
        report("Нет подтверждения Telegram • файл на ПК")

def finish(path,cfg,report):
    if cfg["fmt"]!="wav":
        target=path.with_suffix("."+cfg["fmt"])
        tmp=target.with_name(target.stem+".part"+target.suffix)
        try:
            convert(path,tmp,cfg["rate"],cfg["kbps"])
            tmp.rename(target)
        except Exception:
            report("Сбой кодирования, сохранён WAV • "+path.name)
            return
        try:path.unlink(missing_ok=True)
        except OSError:report("Исходный WAV также остался на диске")
        path=target
    report("Сохранено • "+path.name)
    if cfg["telegram"]:
        sending.submit(send,path,*cfg["telegram"],report)

class Recording:
    def __init__(self,cfg,report):
        self.cfg,self.report=cfg,report
        self.files=[]
        self.frames=0
        self.video_file=None
        self.cursor=None
        self.offset=0
        folder.mkdir(parents=True,exist_ok=True)
        base=datetime.now().strftime("%Y-%m-%d_%H-%M-%S_")+uuid.uuid4().hex[:6]
        self.directory=folder/"Drafts"/base if cfg.get("video") else folder
        self.directory.mkdir(parents=True,exist_ok=True)
        try:
            for label in cfg["labels"]:
                path=self.directory/(label+".wav") if cfg.get("video") else folder/f"{base}_{label}.wav"
                w=wave.open(str(path),"wb")
                w.setparams((2,2,cfg["rate"],0,"NONE",""))
                self.files.append((path,w))
        except Exception:
            for _,w in self.files:w.close()
            raise

    def write(self,tracks):
        for (_,w),raw in zip(self.files,tracks):
            if self.cfg["rate"]==44100:
                # Every 50 ms block contains exactly 2205 output frames.
                x=np.frombuffer(raw,"<i2").reshape(-1,2)
                idx=np.arange(2205)*160/147
                raw=np.column_stack([np.interp(idx,np.arange(len(x)),y) for y in x.T]).round().astype("<i2").tobytes()
            w.writeframesraw(raw)
        self.frames+=1

    def add_video(self,packet):
        chunks,offset,cursor=packet
        if not chunks:return
        if not self.video_file:
            self.video_file=(self.directory/"video.h264").open("xb")
            self.offset=offset
        self.video_file.writelines(chunks)
        self.cursor=cursor

    def close(self):
        for path,w in self.files:w.close()
        if self.video_file:
            from drafts import commit
            self.video_file.close()
            commit(self)
            return
        if self.cfg.get("video"):
            self.report("Кадров нет • сохранение только звука без отправки")
            self.cfg={**self.cfg,"telegram":None}
            moved=[]
            for path,w in self.files:
                dest=folder/(self.directory.name+"_"+path.name)
                path.rename(dest)
                moved.append((dest,w))
            self.files=moved
            self.directory.rmdir()
        for path,w in self.files:
            if self.frames:
                encoding.submit(finish,path,self.cfg,self.report)
            else:
                path.unlink()

def save_clip(blocks,cfg,report,packet=None):
    try:
        rec=Recording(cfg,report)
        try:
            for block in blocks:rec.write(block)
            if packet:rec.add_video(packet)
        finally:
            rec.close()
    except Exception as e:
        report("Ошибка сохранения • "+str(e))
