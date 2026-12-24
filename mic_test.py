"""Short, explicit microphone check. PCM stays in memory."""
import io
import threading
import time
import wave
import winsound
import numpy as np
from capture import Source, RATE, check, ole

def analyse(samples,gain):
    signal=samples.astype(np.float32)*gain
    peak=float(np.max(np.abs(signal),initial=0))
    db=20*np.log10(max(peak,0.1)/32768)
    return np.clip(signal,-32768,32767).astype("<i2").tobytes(),db

def playback(raw):
    buf=io.BytesIO()
    with wave.open(buf,"wb") as wav:
        wav.setparams((2,2,RATE,0,"NONE",""))
        wav.writeframes(raw)
    winsound.PlaySound(buf.getvalue(),winsound.SND_MEMORY|winsound.SND_NODEFAULT)

class MicCheck(threading.Thread):
    def __init__(self,device,gain,report):
        super().__init__(daemon=True)
        self.device,self.gain,self.report=device,gain,report
        self.level=-100
        self.cancel=threading.Event()
        self.stage="Подключение…"

    def run(self):
        try:
            check(ole.CoInitializeEx(None,0))
            try:
                source=Source(self.device,True)
                try:
                    source.start()
                    start=time.monotonic()
                    raw=bytearray()
                    peak=-100
                    while not self.cancel.wait(.012):
                        elapsed=time.monotonic()-start
                        self.stage=f"Говорите • {max(0,3-elapsed):.1f} с"
                        for _,samples in source.packets():
                            block,db=analyse(samples,self.gain)
                            raw.extend(block)
                            self.level=max(self.level-1,db)
                            peak=max(peak,db)
                        if elapsed>=3:break
                finally:source.close()
            finally:ole.CoUninitialize()
            if self.cancel.is_set():return
            if not raw or peak<-85:
                self.report("Нет сигнала. Проверьте выбранный микрофон и кнопку отключения звука.")
                return
            self.stage="Воспроизведение…"
            self.level=-100
            self.report("Проверка микрофона • воспроизведение через выход Windows")
            playback(raw)
            hint="Убавьте громкость голоса" if peak>=-1 else "Тихий сигнал" if peak<-35 else "Сигнал есть"
            self.report(f"{hint} • пик {peak:.1f} дБ")
        except Exception as exc:
            self.report("Ошибка проверки микрофона • "+str(exc))
