from collections import deque
from queue import SimpleQueue
from statistics import median
from capture import Source, RATE, check, ole
from export import Recording, save_clip, encoding
import time
import threading
import numpy as np

N=RATE//20
clip_slots=threading.BoundedSemaphore(3)

class Timeline:
    def __init__(self,origin,mic=False):
        self.origin=origin
        self.queue=deque()
        self.end=None
        self.mic=mic
        self.errors=[]
        self.correction=0

    def put(self,stamp,data):
        pos=round((stamp-self.origin)*RATE)
        if self.end is not None:
            delta=pos-self.end
            if self.mic and abs(delta)<RATE//200:
                # Adjacent mic packets are continuous. QPC jitter must not
                # insert silence or overwrite the preceding packet.
                pos=self.end
                self.errors.append(delta)
                if len(self.errors)>=100:
                    drift=round(median(self.errors))
                    self.errors.clear()
                    self.correction=max(-48,min(48,drift)) if abs(drift)>4 else 0
                if self.correction and len(data)>2:
                    step=1 if self.correction>0 else -1
                    n=len(data)
                    xp=np.arange(n)
                    grid=np.linspace(0,n-1,n+step)
                    data=np.column_stack([np.interp(grid,xp,y) for y in data.T])
                    self.correction-=step
            elif abs(delta)<=2:
                pos=self.end
            elif self.mic:
                # Preserve a real dropout instead of shifting all later audio.
                self.errors.clear()
                self.correction=0
        self.end=pos+len(data)
        self.queue.append((pos,data))

    def read(self,start):
        out=np.zeros((N,2),np.float32)
        while self.queue:
            pos,data=self.queue[0]
            if pos>=start+N:break
            lo=max(pos,start)
            hi=min(pos+len(data),start+N)
            if hi>lo:
                out[lo-start:hi-start]=data[lo-pos:hi-pos]
            if pos+len(data)>start+N:break
            self.queue.popleft()
        return out

def render(lines,start,gains,split,levels=None):
    tracks=[line.read(start)*gain for line,gain in zip(lines,gains)]
    if levels is not None:
        for i,x in enumerate(tracks):
            peak=float(np.abs(x).max())
            levels[i]=max(levels[i]-3,20*np.log10(max(peak,0.1)/32768))
    if not split:
        tracks=[sum(tracks)]
    return tuple(np.clip(x,-32768,32767).astype('<i2').tobytes() for x in tracks)

def tail(ring, count):
    from itertools import islice
    return tuple(reversed(list(islice(reversed(ring), count))))

def snapshot(ring,name):
    return tail(ring,600) if name=="last30" else tuple(ring)

class Session(threading.Thread):
    def __init__(self,cfg,report):
        super().__init__()
        self.cfg,self.report=cfg,report
        self.levels=[-100.0]*len(cfg.get("devices",[]))
        self.commands=SimpleQueue()
        self.manual=None
        self.video=None
        self.active=False
        self.seconds=0
        self.ring=deque(maxlen=cfg["duration"]*20)

    def command(self,name):
        self.commands.put((time.perf_counter(),name))

    def toggle(self):
        if self.manual:
            rec,self.manual=self.manual,None
            rec.close()
        else:
            self.manual=Recording(self.cfg,self.report)

    def run(self):
        sources=[]
        try:
            check(ole.CoInitializeEx(None,0))
            for device,mic in self.cfg["devices"]:
                sources.append(Source(device,mic))
            for source in sources:source.start()
            if self.cfg.get("video"):
                from video import Video
                self.video=Video(self.cfg,self.report)
                self.video.start()
            origin=time.perf_counter()
            lines=[Timeline(origin,mic) for _,mic in self.cfg["devices"]]
            self.active=True
            pos=0
            pending=None
            while True:
                for source,line in zip(sources,lines):
                    for packet in source.packets():line.put(*packet)
                # Wait for both drivers before committing a shared 50 ms interval.
                limit=(time.perf_counter()-origin-.12)*RATE
                while pos+N<=limit:
                    block=render(lines,pos,self.cfg["gains"],self.cfg["split"],self.levels)
                    self.ring.append(block)
                    self.seconds=len(self.ring)//20
                    if self.manual:
                        if self.video:
                            end=origin+(pos+N)/RATE
                            start=end-(self.manual.frames+1)/20
                            self.manual.add_video(self.video.take(start,end,self.manual.cursor))
                        self.manual.write(block)
                        if self.manual.frames>=20*3600*4:
                            self.toggle()
                            self.toggle()
                    pos+=N
                    while pending or not self.commands.empty():
                        if not pending:pending=self.commands.get()
                        if pending[0]>origin+pos/RATE:break
                        name=pending[1]
                        pending=None
                        if isinstance(name,tuple) and name[0]=="test":
                            from quality_check import submit
                            end=origin+pos/RATE
                            submit(name[1],tail(self.ring,100),self.video.take(end-5,end),self.cfg,self.video.backend)
                            continue
                        if name=="stop":return
                        if name=="manual":self.toggle()
                        if name in ("clip","last30"):
                            if clip_slots.acquire(blocking=False):
                                blocks=snapshot(self.ring,name)
                                end=origin+pos/RATE
                                packet=self.video.take(end-len(blocks)/20,end) if self.video else None
                                task=encoding.submit(save_clip,blocks,self.cfg,self.report,packet)
                                task.add_done_callback(lambda _:clip_slots.release())
                                self.report("Сохраняю клип…")
                            else:self.report("Очередь заполнена, повторите сохранение позже")
                time.sleep(.015)
        except Exception as exc:
            self.report("Захват остановлен • "+str(exc))
        finally:
            self.active=False
            if self.video:self.video.close()
            for source in sources:
                try:source.close()
                except Exception:pass
            ole.CoUninitialize()
            self.ring.clear()
            if self.manual:
                try:self.toggle()
                except Exception as exc:self.report(str(exc))
