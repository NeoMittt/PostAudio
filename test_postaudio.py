import unittest
import time
import tempfile
import os
import wave
from pathlib import Path
from unittest.mock import patch
import numpy as np
import export
from engine import Timeline, render, Session, N, RATE
from app import App, tk

class Tests(unittest.TestCase):
    def setUp(self):
        import gc
        self.addCleanup(gc.collect)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        windows=patch("app.open_windows",return_value={"Test window":(os.getpid(),1)})
        valid=patch("app.valid_window",return_value=True)
        windows.start()
        valid.start()
        self.addCleanup(windows.stop)
        self.addCleanup(valid.stop)
        settings=patch("app.prefs",self.folder/"sources.json")
        settings.start()
        self.addCleanup(settings.stop)
        p=patch.object(export,"folder",self.folder)
        p.start()
        self.addCleanup(p.stop)

    def test_discord_mix(self):
        import subprocess
        from video import FF
        from mixer import tracks,remix
        path=self.folder/"sample_audio.h264"
        subprocess.run([FF,"-v","error","-f","lavfi","-i","color=s=160x90:r=60",
                        "-frames:v","60","-c:v","libx264","-bf","0",str(path)],check=True)
        raw=path.read_bytes()
        path.unlink()
        cfg=dict(labels=["audio","mic","discord"],video=True,rate=48000,telegram=None)
        export.save_clip([(bytes(9600),)*3]*20,cfg,print,([raw],0,60))
        export.encoding.submit(lambda:None).result()
        import drafts
        path=next((self.folder/"Drafts").iterdir())
        self.assertEqual(len(list(path.glob("*.wav"))),3)
        self.assertTrue((path/"video.h264").exists())
        data=drafts.read(path)
        data.update(gains=[100,100,50],mute=[False,True,False])
        drafts.write_json(path/"draft.json",data)
        self.assertEqual(drafts.read(path),data)
        root=tk.Tk()
        root.withdraw()
        app=App(root)
        self.assertEqual(app.drafts.path,path)
        self.assertTrue(app.drafts.controls[1][1].get())
        self.assertEqual(app.drafts.controls[2][0].get(),50)
        from filmstrip import Strip
        strip=Strip(path,data)
        strip.run()
        self.assertTrue(strip.rgb)
        app.drafts.position=.25
        app.drafts.mark("cut_in")
        app.drafts.position=.75
        app.drafts.mark("cut_out")
        self.assertEqual(drafts.bounds(drafts.read(path)),(.25,.75))
        app.drafts.mark("reset")
        self.assertEqual(drafts.bounds(drafts.read(path)),(0,1))
        root.destroy()
        self.assertTrue(drafts.render(path,data,0).startswith(b"RIFF"))
        self.assertFalse(list(self.folder.rglob("*.mp4")))
        copy=drafts.render(path,data)
        self.assertEqual(tracks(copy),[(0,"Mix")])
        self.assertTrue((path/"mic.wav").exists())
        import playback
        levels=np.array([[.1,.2,.3,.4,.5,.6]],dtype="<f4")
        np.testing.assert_allclose(playback.mix(levels.tobytes(),[1,0,.5]),[[.35,.5]])
        data.update(cut_in=.25,cut_out=.75)
        output=drafts.render(path,data)
        result=subprocess.run([FF,"-hide_banner","-i",str(output),"-f","null","-"],capture_output=True,check=True)
        self.assertIn(b"Duration: 00:00:00.50",result.stderr)
        self.assertIn(b"frame=   30",result.stderr)
        self.assertTrue((path/"video.h264").exists())

    def test_feedback(self):
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        a=App(root)
        f=a.feedback
        f.delay.set("1.5")
        f.message.set(False)
        f.sound.set(True)
        f.persist()
        with patch.object(f,"play") as play:
            f.saved(root,"2026-12-24_12-00-00_123456_audio.wav")
            f.saved(root,"2026-12-24_12-00-00_123456_mic.wav")
            play.assert_called_once()
            self.assertIsNone(f.popup)
            f.sound.set(False)
            f.message.set(True)
            f.saved(root,"another.mp4")
            play.assert_called_once()
            self.assertTrue(f.popup.winfo_exists())
        self.assertEqual(App(root).feedback.delay.get(),"1.5")

    def test_hold(self):
        from unittest.mock import Mock
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        a=App(root)
        a.session=Mock(active=True)
        a.handle_escape(False,0)
        a.handle_escape(True,1)
        a.handle_escape(True,1.99)
        a.session.command.assert_not_called()
        a.handle_escape(False,2)
        a.handle_escape(True,3)
        a.handle_escape(True,4)
        a.handle_escape(True,8)
        a.session.command.assert_called_once_with("last30")

    def test_mic_check(self):
        import mic_test
        from unittest.mock import Mock
        src=Mock()
        messages=[]
        with patch.object(mic_test,"Source",return_value=src),patch.object(mic_test,"playback") as play:
            for value in (0,12000):
                src.packets.return_value=[(0,np.full((480,2),value,dtype=np.int16))]
                with patch.object(mic_test.time,"monotonic",side_effect=[0,3.1]):
                    job=mic_test.MicCheck("test",.5,messages.append)
                    job.start()
                    job.join()
                if value==0:play.assert_not_called()
            play.assert_called_once()
            self.assertEqual(np.frombuffer(play.call_args.args[0],"<i2")[0],6000)
            self.assertEqual(src.close.call_count,2)

    def test_accent(self):
        import theme
        from tkinter import ttk
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with patch.object(theme,"SETTINGS",self.folder/"accent.txt"):
            theme.theme(root)
            for col in [*theme.COLORS,"#000000","#ffffff","#012abc"]:
                theme.theme(root,col)
                self.assertEqual(theme.ACCENT,col)
                self.assertGreaterEqual(theme.luminance(theme.BRIGHT),.265)
                self.assertEqual(ttk.Style(root).lookup("Primary.TButton","foreground"),theme.ON)
            theme.SETTINGS.write_text("#012abc")
            self.assertEqual(theme.read_color(),"#012abc")
            theme.SETTINGS.write_text("invalid")
            self.assertEqual(theme.read_color(),theme.DEFAULT)

    def test_icon_color(self):
        import app_icon,theme,win32gui
        root=tk.Tk()
        self.addCleanup(root.destroy)
        with patch.object(theme,"SETTINGS",self.folder/"accent.txt"),patch.object(app_icon,"LINK",self.folder/"PostAudio.lnk"):
            app=App(root)
            root.update_idletasks()
            h=win32gui.GetAncestor(root.winfo_id(),2)
            icons=[]
            for color,channel in [("#ff6525",0),("#00aaff",2),("#55dd88",1)]:
                theme.theme(root,color)
                app.titlebar.refresh()
                rgb=root._logo.get(12,4)
                self.assertEqual(rgb[channel],max(rgb))
                icon=app_icon.prepare(color,theme.SETTINGS)
                app_icon.launcher(icon)
                self.assertTrue(app_icon.LINK.exists())
                self.assertIn(str(icon).encode("utf-16le"),app_icon.LINK.read_bytes())
                icons.append(win32gui.SendMessage(h,127,1,0))
            self.assertNotIn(0,icons)
            self.assertNotEqual(icons[0],icons[1])

    def test_mic_packet_jitter(self):
        mic=Timeline(0,mic=True)
        expected=np.arange(480,dtype=np.int16)+1
        packet=np.column_stack((expected,expected))
        for i in range(3000):
            jitter=28 if i%12==5 else 0
            mic.put((480*i+jitter)/RATE,packet)
            if i%5==4:
                block=mic.read((i-4)*480)
                np.testing.assert_array_equal(block,np.tile(packet,(5,1)))
        self.assertEqual(mic.end,30*RATE)
        mic.put(30.01,packet)
        self.assertEqual(mic.end,30*RATE+960)

    def test_mic_drift(self):
        mic=Timeline(0,mic=True)
        packet=np.full((480,2),600,np.int16)
        for i in range(3000):
            mic.put(i*.010001,packet)
            if i%5==4:
                self.assertTrue(np.all(mic.read((i-4)*480)==600))
        self.assertLess(abs(mic.end-3000*.010001*RATE),12)

    def test_video_capture_modes(self):
        from video import capture_modes,arguments
        with patch("video.win32gui.GetClientRect",return_value=(0,0,1920,1080)):
            self.assertEqual(list(capture_modes(42,"1080p")),["WGC","GDI direct","GDI"])
            self.assertEqual(list(capture_modes(42,"720p")),["WGC","GDI"])
        for mode in ["WGC","GDI direct","GDI"]:
            command=arguments(42,mode)
            self.assertNotIn("desktop",command)
            self.assertIn("hwnd=42"," ".join(command))
        self.assertNotIn("-vf",arguments(42,"GDI direct"))
        self.assertIn("lanczos"," ".join(arguments(42,"GDI")))
        self.assertIn("fast_bilinear"," ".join(arguments(42,"GDI",quality="Экономный")))
        with self.assertRaises(ValueError):arguments(42,"DXGI")

    def test_alignment(self):
        a,b=Timeline(0),Timeline(0)
        for line,delay in [(a,816),(b,0)]:
            data=np.zeros((N,2),np.int16)
            data[1200-delay]=16000
            line.put(delay/RATE,data)
        parts=render([a,b],0,[1,.5],True)
        for raw,peak in zip(parts,[16000,8000]):
            x=np.frombuffer(raw,"<i2").reshape(-1,2)
            self.assertEqual(x[:,0].argmax(),1200)
            self.assertEqual(x.max(),peak)

    def test_buffer(self):
        for length in (30,60,180,300):
            s=Session(dict(duration=length),print)
            s.ring.extend(range(length*20+7))
            self.assertEqual((s.ring[0],len(s.ring)),(7,length*20))

    def test_formats(self):
        for fmt in ("mp3","flac","wav"):
            cfg=dict(labels=["mix"],fmt=fmt,rate=44100,kbps=192,telegram=None)
            r=export.Recording(cfg,print)
            for i in range(40):r.write((bytes(N*4),))
            path,w=r.files[0]
            w.close()
            export.finish(path,cfg,print)
            data=path.with_suffix("."+fmt).read_bytes()
            self.assertEqual(data[:3],dict(mp3=b'ID3',flac=b'fLa',wav=b'RIF')[fmt])
            if fmt=="flac":self.assertEqual(int.from_bytes(data[18:21],"big")>>4,44100)
            if fmt=="wav":
                with wave.open(str(path)) as f:self.assertEqual(f.getnframes(),88200)

    def test_delivery(self):
        path=self.folder/"silent.wav"
        with wave.open(str(path),"wb") as w:
            w.setparams((2,2,48000,0,"NONE",""))
            w.writeframes(bytes(192000))
        results=[]
        def mock(url,**kw):
            self.assertTrue(url.endswith("/sendDocument"))
            self.assertEqual(kw["files"]["document"][1].read(),path.read_bytes())
            self.assertEqual(kw["data"]["chat_id"],"42")
            return type("Reply",(),dict(status_code=200,json=lambda self:{"ok":True}))()
        with patch("export.requests.post",side_effect=mock):
            export.send(path,"fake","42",results.append)
        self.assertIn("Доставлено",results[-1])
        with patch("export.requests.post",side_effect=TimeoutError):
            export.send(path,"fake","42",results.append)
        self.assertIn("на ПК",results[-1])
        self.assertTrue(path.exists())

    def test_split_escape(self):
        from engine import snapshot
        cfg=dict(labels=["audio","mic"],fmt="wav",rate=48000,kbps=192,telegram=None)
        blocks=[(bytes(N*4),bytes(N*4))]*20+[(b"ABCD"*N,b"EFGH"*N)]*600
        export.save_clip(snapshot(blocks,"last30"),cfg,print)
        for label,first in [("audio",b"ABCD"),("mic",b"EFGH")]:
            with wave.open(str(next(self.folder.glob("*_"+label+".wav")))) as w:
                self.assertEqual(w.getnframes(),30*RATE)
                self.assertEqual(w.readframes(1),first)

    def test_window_and_video_options(self):
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        a=App(root)
        a.mode.set("Приложение")
        with patch("app.open_windows",return_value={"First":(os.getpid(),41),"Second":(os.getpid(),42)}):
            a.refresh()
            a.proc.set("Second")
            a.resolution.set("720p")
            a.fps.set("30")
            cfg=a.config()
            self.assertEqual((cfg["hwnd"],cfg["resolution"],cfg["fps"]),(42,"720p",30))
            a.remember()
            a.fps.set("60")
            a.resolution.set("1080p")
            with patch.object(a,"toggle") as start:
                a.startup()
                start.assert_not_called()
            self.assertEqual((a.fps.get(),a.resolution.get()),("30","720p"))

    def test_startup(self):
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        a=App(root)
        with patch.object(a,"toggle") as start:
            a.startup()
            start.assert_called_once()
            a.mode.set("Приложение")
            key=next(k for k,p in a.procs.items() if p==os.getpid())
            a.procs={key:os.getpid()}
            a.proc.set(key)
            a.remember()
            a.mode.set("Системный звук")
            a.proc.set("Выберите окно")
            a.startup()
            self.assertEqual(start.call_count,2)
            self.assertEqual(a.proc.get(),key)
            self.assertTrue(a.config()["split"])

    def test_game_start(self):
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        a=App(root)
        a.mode.set("Приложение")
        a.proc.set(next(k for k,p in a.procs.items() if p==os.getpid()))
        with patch.object(a,"toggle") as start, patch("app.win32gui.GetForegroundWindow",return_value=1), patch("app.win32process.GetWindowThreadProcessId",return_value=(1,os.getpid())):
            a.check_game()
            start.assert_not_called()
            a.game_start.set(True)
            a.check_game()
            a.check_game()
            start.assert_called_once()

    def test_own_process(self):
        root=tk.Tk()
        root.withdraw()
        a=App(root)
        self.assertIsNone(a.session)
        a.mode.set("Приложение")
        a.proc.set(next(k for k,p in a.procs.items() if p==os.getpid()))
        a.media.set("Только звук")
        a.mic.set("Выключен")
        a.toggle(save=False)
        s=a.session
        try:
            for i in range(100):
                if s.active or not s.is_alive():break
                time.sleep(.05)
            self.assertTrue(s.active)
            time.sleep(.35)
            self.assertGreater(len(s.ring),0)
            self.assertFalse(list(self.folder.iterdir()))
            a.action("manual")
            time.sleep(1.1)
            a.feedback.delay.set("1")
            a.handle_escape(False,0)
            a.handle_escape(True,1)
            a.handle_escape(False,1.4)
            a.handle_escape(True,2)
            a.handle_escape(True,3.1)
            a.handle_escape(True,4.5)
            self.assertIs(a.session,s)
            time.sleep(.8)
            a.action("manual")
        finally:
            a.toggle()
            s.join(10)
            root.destroy()
        for i in range(100):
            if len(list(self.folder.glob("*.wav")))==2:break
            time.sleep(.05)
        sizes=[]
        for path in self.folder.glob("*.wav"):
            with wave.open(str(path)) as f:sizes.append(f.getnframes())
        self.assertEqual(len(sizes),2)
        self.assertGreater(max(sizes),min(sizes))
        self.assertGreater(min(sizes),RATE*.9)

class StreamTests(unittest.TestCase):
    def test_gpu_profile(self):
        from video import arguments, CQP
        for fps in (30,60,120):
            for backend in ("WGC","DXGI"):
                args=arguments(None,backend,fps=fps,quality=CQP)
                for flag,value in [("-g",str(2*fps)),("-rc","constqp"),("-qp","19"),("-c:v","h264_nvenc")]:
                    self.assertEqual(args[args.index(flag)+1],value)
                self.assertNotIn("hwdownload"," ".join(args))
                self.assertNotIn("-maxrate",args)
        self.assertIn("vbr",arguments(None,"WGC"))

    def test_split_frames(self):
        from video import AUD, SPS, AccessUnits
        for step in (1, 4, 5, 17, 4096, 65536):
            frames = [AUD + SPS + b"x" * (524288 if step >= 4096 else 73), AUD + b"abc"]
            stream = b"header" + b"".join(frames) + AUD
            parser = AccessUnits()
            self.assertEqual([f for i in range(0,len(stream),step)
                              for f in parser.feed(stream[i:i+step])], frames)

    def test_recent_audio(self):
        from collections import deque
        from engine import tail, snapshot
        ring = deque(range(6000))
        self.assertEqual(tail(ring,100),tuple(range(5900,6000)))
        self.assertEqual(snapshot(ring,"last30"),tuple(range(5400,6000)))

if __name__=="__main__":unittest.main(verbosity=2)

