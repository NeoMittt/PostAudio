"""Non-blocking filmstrip for the selected H264 draft."""
import subprocess as sp
import threading
from video import FF

WIDTH,HEIGHT=800,46

class Strip(threading.Thread):
    def __init__(self,path,data):
        super().__init__(daemon=True)
        self.path=path
        self.duration=data["frames"]/20
        self.rate=int(data.get("fps",60))
        self.offset=int(data["offset"])
        self.proc=None
        self.cancelled=False
        self.rgb=None

    def cancel(self):
        self.cancelled=True
        if self.proc and self.proc.poll() is None:self.proc.kill()

    def run(self):
        # Decode only keyframes when there are enough for ten thumbnails.
        args=[FF,"-nostdin","-v","error","-threads","2","-framerate",str(self.rate)]
        if self.duration>=20:args+=["-skip_frame","nokey"]
        interval=10/self.duration
        vf=(f"setpts=PTS+({self.offset})/({self.rate}*TB),"
            f"fps={interval}:start_time=0:round=up,scale=80:46:flags=fast_bilinear,"
            "tpad=stop_mode=clone:stop=10,tile=10x1")
        args+=["-i",str(self.path/"video.h264"),"-vf",vf,"-frames:v","1",
               "-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
        if self.cancelled:return
        try:
            self.proc=sp.Popen(args,stdout=sp.PIPE,stderr=sp.DEVNULL,
                               creationflags=sp.CREATE_NO_WINDOW|sp.BELOW_NORMAL_PRIORITY_CLASS)
            if self.cancelled:self.cancel()
            raw,_=self.proc.communicate()
            if len(raw)==WIDTH*HEIGHT*3:self.rgb=raw
        except OSError:pass
