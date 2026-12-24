"""Windows icon variants and project launcher."""
import ctypes
import os
from pathlib import Path
import struct
import subprocess
import sys
import tkinter as tk
from video import FF

BASE=Path(__file__).resolve().parent
ASSETS=BASE/"assets" if (BASE/"assets"/"PostAudio.ico").is_file() else BASE
ORIGINAL=ASSETS/"PostAudio.ico"
LINK=BASE/"PostAudio.lnk"
DEFAULT="#ff6525"

def prepare(color,settings):
    if color==DEFAULT or not FF:return ORIGINAL
    target=settings.parent/("Replay-"+color[1:]+".ico")
    if target.is_file():return target
    target.parent.mkdir(parents=True,exist_ok=True)
    # Map the orange emblem to the accent and preserve the neutral background.
    r,g,b=[int(color[i:i+2],16)/255 for i in (1,3,5)]
    tint=f"colorchannelmixer=rr={r}:rg=0:rb={1-r}:gr={g}:gg=0:gb={1-g}:br={b}:bg=0:bb={1-b}"
    sizes=(16,24,32,48,64,128,256)
    chain="format=rgba,"+tint+",split=7"+"".join(f"[i{i}]" for i in sizes)
    args=[FF,"-loglevel","error","-nostdin","-i",str(ASSETS/"icon-base.png")]
    maps=[]
    for i in sizes:
        chain+=f";[i{i}]scale={i}:{i}:flags=lanczos[o{i}]"
        maps.extend(["-map",f"[o{i}]"])
    tmp=target.with_suffix(f".{os.getpid()}.ico")
    try:
        subprocess.run(args+["-filter_complex",chain,*maps,"-c:v","png","-pix_fmt","rgba","-y",str(tmp)],
                       creationflags=subprocess.CREATE_NO_WINDOW,check=True,timeout=5,capture_output=True)
        tmp.replace(target)
    finally:tmp.unlink(missing_ok=True)
    return target

def launcher(icon):
    from win32com.client import Dispatch
    exe=Path(sys.executable).with_name("pythonw.exe")
    shell=Dispatch("WScript.Shell")
    link=shell.CreateShortcut(str(LINK))
    if LINK.exists() and link.Description!="PostAudio Replay":return
    dest=str(icon)+",0"
    if link.IconLocation==dest and link.WorkingDirectory==str(BASE) and link.TargetPath==str(exe):return
    link.TargetPath=str(exe)
    link.Arguments='"'+str(BASE/"app.py")+'"'
    link.Description="PostAudio Replay"
    link.WorkingDirectory=str(BASE)
    link.IconLocation=dest
    link.Save()
    ctypes.windll.shell32.SHChangeNotify(0x2000,0x5,ctypes.c_wchar_p(str(LINK)),None)

def apply(root,color,settings):
    try:icon=prepare(color,settings)
    except (OSError,subprocess.SubprocessError):icon=ORIGINAL
    try:
        data=icon.read_bytes()
        for i in range(struct.unpack_from("<H",data,4)[0]):
            pos=6+i*16
            if data[pos]==24:
                size,offset=struct.unpack_from("<II",data,pos+8)
                root._logo=tk.PhotoImage(master=root,data=data[offset:offset+size],format="png")
                break
        root.iconbitmap(default=str(icon))
        root.iconbitmap(str(icon))
    except (OSError,tk.TclError,struct.error):
        root._logo=tk.PhotoImage(master=root,file=str(ASSETS/"logo.png"))
        root.iconphoto(True,root._logo)
    if getattr(root,"_postaudio_launcher",False):
        try:launcher(icon)
        except Exception:pass
