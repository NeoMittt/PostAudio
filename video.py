"""Replay buffer of compressed H.264 access units. No disk writes until save."""
import os
import ctypes
import subprocess as sp
import threading
import time
from collections import deque
from pathlib import Path
import shutil
import win32gui
import win32process

FF = str(Path(__file__).with_name("ffmpeg.exe"))
if not Path(FF).exists():
    FF = shutil.which("ffmpeg")
AUD = bytes.fromhex("0000000109")
SPS = bytes.fromhex("0000000167")


class AccessUnits:
    """Scan only new bytes and the possible split H.264 delimiter."""
    def __init__(self):
        self.buffer = bytearray()
        self.offset = 0

    def feed(self, chunk):
        buf = self.buffer
        buf.extend(chunk)
        start = 0
        frames = []
        while (end := buf.find(AUD, self.offset)) >= 0:
            if end > start + len(AUD) and buf.startswith(AUD, start):
                frames.append(bytes(memoryview(buf)[start:end]))
            start = end
            self.offset = end + len(AUD)
        self.offset = max(self.offset, len(buf) - len(AUD) + 1) - start
        if start:
            del buf[:start]
        return frames


SIZES={"480p":(854,480),"720p":(1280,720),"1080p":(1920,1080),"1440p":(2560,1440),"2160p":(3840,2160)}
RATES=(24,30,48,60,90,120)

def open_windows():
    import ctypes
    candidates={}
    def visit(hwnd,_):
        try:
            if not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindowLong(hwnd,-20)&0x80:return True
            pid=win32process.GetWindowThreadProcessId(hwnd)[1]
            title=win32gui.GetWindowText(hwnd).strip()
            if pid==os.getpid() or not title or win32gui.GetClassName(hwnd) in ("Progman","WorkerW","Shell_TrayWnd"):return True
            cloaked=ctypes.c_int()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd),14,ctypes.byref(cloaked),4)
            if cloaked.value:return True
            label=title
            count=1
            while label in candidates:
                count+=1
                label=f"{title}  ({count})"
            candidates[label]=(pid,hwnd)
        except Exception:pass
        return True
    win32gui.EnumWindows(visit,None)
    return candidates

def valid_window(hwnd,pid):
    try:return bool(hwnd and win32gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1]==pid)
    except Exception:return False

def window(pid):
    candidates=[]
    def visit(hwnd,_):
        if win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1]==pid:
            _,_,w,h=win32gui.GetClientRect(hwnd)
            if w>32 and h>32:candidates.append((w*h,hwnd))
        return True
    win32gui.EnumWindows(visit,None)
    return max(candidates)[1] if candidates else None

def capture_modes(hwnd,resolution):
    # Never switch from a selected window to desktop capture.
    yield "WGC"
    user=ctypes.windll.user32
    desktop=user.GetSystemMetrics(0),user.GetSystemMetrics(1)
    if not hwnd and user.GetSystemMetrics(80)==1 and desktop==SIZES[resolution]:
        yield "DXGI"
    native=win32gui.GetClientRect(hwnd)[2:] if hwnd else desktop
    if native==SIZES[resolution]:
        yield "GDI direct"
    yield "GDI"

PROFILES={"Экономный":(9,26,"p2"),"Высокий":(24,19,"p4"),"Максимальный":(42,16,"p5")}
CQP = "CQP 19"
PROFILES[CQP] = (24,19,"p4")

def bitrate_for(resolution,fps,quality):
    base=PROFILES[quality][0]
    return max(2,round(base*(SIZES[resolution][1]/1080)**1.65*(fps/60)**.55))

def arguments(hwnd,modern,resolution="1080p",fps=60,quality="Высокий"):

    width,height=SIZES[resolution]
    rate=bitrate_for(resolution,fps,quality)
    _,cq,preset=PROFILES[quality]
    scaling="fast_bilinear" if quality=="Экономный" else "lanczos"
    control=["-rc","vbr","-cq",str(cq),"-b:v",f"{rate}M","-maxrate",f"{round(rate*1.5)}M","-bufsize",f"{rate}M"]
    if quality==CQP:
        control=["-rc","constqp","-qp",str(cq)]
    elif quality!="Экономный":control+=["-spatial-aq","1","-aq-strength","7"]
    mode=("WGC" if modern else "GDI") if isinstance(modern,bool) else modern
    if mode=="WGC":
        target=f"hwnd={hwnd}" if hwnd else "monitor_idx=0"
        src=["-filter_complex",f"gfxcapture={target}:width={width}:height={height}:resize_mode=scale_aspect:max_framerate={fps}"]
    elif mode=="DXGI":
        if hwnd:raise ValueError("DXGI доступен только для экрана")
        src=["-filter_complex",f"ddagrab=output_idx=0:framerate={fps}:output_fmt=bgra:video_size={width}x{height}"]
    else:
        src=["-filter_threads","2","-f","gdigrab","-framerate",str(fps)]
        if not hwnd:
            user=ctypes.windll.user32
            src+=["-video_size",f"{user.GetSystemMetrics(0)}x{user.GetSystemMetrics(1)}"]
        src+=["-i",f"hwnd={hwnd}" if hwnd else "desktop"]
        if mode!="GDI direct":
            src+=["-vf",f"scale={width}:{height}:flags={scaling}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=nv12"]
    return [FF,"-nostdin","-loglevel","error",*src,"-c:v","h264_nvenc","-preset",preset,
            "-tune","ll","-bf","0","-g",str(fps*2),"-aud","1","-delay","0","-r",str(fps),
            "-fps_mode","cfr",*control,
            "-flush_packets","1","-f","h264","pipe:1"]

class Video(threading.Thread):
    def __init__(self,cfg,report):
        super().__init__(daemon=True)
        self.report=report
        self.pid=cfg["devices"][0][0] if isinstance(cfg["devices"][0][0],int) else None
        self.fps=cfg.get("fps",60)
        self.quality=cfg.get("quality","Высокий")
        self.resolution=cfg.get("resolution","1080p")
        self.hwnd=cfg.get("hwnd")
        self.frames=deque(maxlen=(cfg["duration"]+3)*self.fps)
        self.lock=threading.Lock()
        self.done=threading.Event()
        self.process=None
        self.origin=None
        self.count=0
        self.backend="Запуск видео"

    def run(self):
        try:
            hwnd=self.hwnd
            if self.pid and not hwnd:
                while not self.done.is_set():
                    hwnd=window(self.pid)
                    if hwnd:break
                    self.backend="Ожидание окна игры"
                    self.done.wait(.4)
            for mode in capture_modes(hwnd,self.resolution):
                if self.done.is_set():return
                if hwnd and not valid_window(hwnd,self.pid):raise ValueError("Окно закрыто")
                proc=sp.Popen(arguments(hwnd,mode,self.resolution,self.fps,self.quality),stdout=sp.PIPE,stderr=sp.DEVNULL,
                              creationflags=sp.CREATE_NO_WINDOW,bufsize=0)
                self.process=proc
                if self.done.is_set():
                    proc.kill()
                parser=AccessUnits()
                with proc:
                    while chunk:=proc.stdout.read(65536):
                        for part in parser.feed(chunk):
                            now=time.perf_counter()
                            with self.lock:
                                # The following AUD arrives one frame after this frame.
                                estimate=now-(self.count+1)/self.fps
                                self.origin=estimate if self.origin is None else min(self.origin,estimate)
                                self.frames.append((self.count,part.find(SPS,0,105)>=0,part))
                                self.count+=1
                            self.backend="NVENC / "+mode
                if self.count:break
        except Exception as exc:
            self.report("Ошибка видео • "+str(exc))
        if not self.done.is_set():
            self.backend="Нет видео"
            self.report("Нет видео. Проверьте FFmpeg, NVENC и окно игры. Звук доступен.")

    def close(self):
        self.done.set()
        p=self.process
        if p and p.poll() is None:p.kill()
        self.join(3)

    def take(self,start,end,cursor=None):
        with self.lock:
            if self.origin is None:return [],0,cursor
            first=round((start-self.origin)*self.fps)
            stop=round((end-self.origin)*self.fps)
            lo=first if cursor is None else cursor
            data=[]
            for i,key,raw in reversed(self.frames):
                if i>=stop:continue
                if cursor is not None and i<lo:break
                data.append(raw)
                if cursor is None and key and i<=lo:break
            if not data:return [],0,cursor
            data.reverse()
            if cursor is None and SPS not in data[0][:100]:return [],0,cursor
            last=min(stop,self.count)
            return data,last-len(data)-first,last

