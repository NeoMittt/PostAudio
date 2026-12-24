"""Draft playback from H264 and WAV streams without a temporary video."""
import threading
import time
import subprocess as sp
import mmap
import numpy as np
from mixer import CLEAN
from video import FF,AUD,SPS

W,H=416,234
RATE=48000

def audio_args(path,data,start,end):
    args=[FF,"-v","error","-nostdin"]
    filters=[]
    inputs=[]
    for i,name in enumerate(data["labels"]):
        args+=["-ss",str(start),"-t",str(end-start),"-i",str(path/(name+".wav"))]
        fx=CLEAN if name=="mic" and data["clean"] else ""
        filters.append(f"[{i}:a]{fx}aresample={RATE},aformat=sample_fmts=flt:channel_layouts=stereo[a{i}]")
        inputs.append(f"[a{i}]")
    filters.append("".join(inputs)+f"amerge=inputs={len(inputs)}[out]")
    return args+["-filter_complex",";".join(filters),"-map","[out]","-f","f32le","pipe:1"]

def mix(raw,levels):
    block=np.frombuffer(raw,dtype="<f4").reshape(-1,len(levels),2)
    result=np.zeros((len(block),2),dtype="float32")
    for i,g in enumerate(levels):
        if g:result+=block[:,i,:]*g
    return np.clip(result,-.95,.95)

def locate(f,frame,stop):
    # Recorder inserts AUDs and repeats SPS at each independently decodable GOP.
    if frame<=0:return 0,0
    with mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as buf:
        pos=-1
        offset=index=0
        for n in range(frame+1):
            if stop.is_set():break
            pos=buf.find(AUD,pos+1)
            if pos<0:break
            if buf.find(SPS,pos,pos+100)>=0:offset,index=pos,n
    return offset,index

class Player(threading.Thread):
    def __init__(self,path,data,start,end,levels,play):
        super().__init__(daemon=True)
        self.path,self.data,self.start_at,self.end=path,data,start,end
        self.levels=levels
        self.playing=play
        self.position=start
        self.picture=None
        self.error=None
        self.stop=threading.Event()
        self.children=[]

    def close(self):
        self.stop.set()
        for p in self.children:
            if p.poll() is None:p.kill()

    def spawn(self,args,stdin=sp.DEVNULL):
        p=sp.Popen(args,stdin=stdin,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
        self.children.append(p)
        if self.stop.is_set():p.kill()
        return p

    def sound(self,p):
        try:
            import sounddevice as sd
            with sd.OutputStream(samplerate=RATE,channels=2,dtype="float32",latency="low") as stream:
                count=0
                while not self.stop.is_set():
                    raw=p.stdout.read(960*8*len(self.levels))
                    if not raw:break
                    block=mix(raw,self.levels)
                    stream.write(block)
                    count+=len(block)
                    self.position=min(self.end,self.start_at+max(0,count/RATE-stream.latency))
                if self.stop.is_set():stream.abort()
                elif not count:raise RuntimeError("Нет данных")
        except Exception:
            if not self.stop.is_set():self.error="Нет звука. Проверьте выход Windows и sounddevice."

    def run(self):
        audio=None
        try:
            fps=int(self.data.get("fps",60))
            frame=round(self.start_at*fps)-int(self.data["offset"])
            with (self.path/"video.h264").open("rb") as f:
                offset,key=locate(f,frame,self.stop)
                if self.stop.is_set():return
                f.seek(offset)
                vf=f"trim=start_frame={max(0,frame-key)},setpts=PTS-STARTPTS,fps=25,scale={W}:{H}:flags=area"
                args=[FF,"-v","error","-f","h264","-framerate",str(fps),"-i","pipe:0","-vf",vf,"-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
                video=self.spawn(args,f)
                if self.playing:
                    sound=self.spawn(audio_args(self.path,self.data,self.start_at,self.end))
                n=0
                while not self.stop.is_set():
                    rgb=video.stdout.read(W*H*3)
                    if len(rgb)!=W*H*3:break
                    if not n:
                        self.picture=rgb
                        if not self.playing:return
                        audio=threading.Thread(target=self.sound,args=(sound,),daemon=True)
                        audio.start()
                        clock=time.monotonic()
                    due=self.start_at+max(0,-frame/fps)+n/25
                    if due>=self.end:break
                    while self.position<due and not self.stop.wait(.005):
                        if not audio.is_alive():
                            self.position=min(self.end,self.start_at+time.monotonic()-clock)
                    self.picture=rgb
                    n+=1
                if self.picture is None and not self.stop.is_set():self.error="Не удалось показать кадр"
                if audio:
                    audio.join()
                    if not self.stop.is_set():self.position=self.end
        except Exception:
            if not self.stop.is_set():self.error="Не удалось открыть видео"
        finally:
            self.close()
            if audio:audio.join()
            for p in self.children:
                p.wait()
                p.stdout.close()
