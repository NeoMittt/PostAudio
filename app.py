import os
import ctypes as c
import tkinter as tk
from tkinter import ttk, messagebox
from queue import SimpleQueue
from pathlib import Path
import psutil
import json
import time
import win32crypt
import win32gui, win32process
import export
from capture import devices,ole,check
from engine import Session

secret=Path(os.environ["LOCALAPPDATA"])/"PostAudio"/"bot.bin"
prefs=secret.with_name("sources.json")

def get_token():
    try:return win32crypt.CryptUnprotectData(secret.read_bytes(),None,None,None,0)[1].decode()
    except Exception:return os.getenv("TELEGRAM_BOT_TOKEN","")

from video import CQP,PROFILES,bitrate_for,SIZES,RATES,open_windows,valid_window
import theme as ui
from theme import theme,Fader,Dashboard,BG,INK
PICK="Выберите окно"

ALL_AUDIO="Все выходы Windows"
def discord_root():
    processes={}
    for item in psutil.process_iter(["name","ppid"]):
        if (item.info["name"] or "").lower() in ("discord.exe","discordptb.exe","discordcanary.exe"):
            processes[item.pid]=item.info["ppid"]
    roots=[pid for pid,parent in processes.items() if parent not in processes]
    if len(roots)!=1:raise ValueError("Запустите один клиент Discord и повторите запуск захвата")
    return roots[0]

class App:
    session=None
    closing=False
    def __init__(self,root):
        self.root=root
        root.title("PostAudio • Replay")
        root.resizable(False,False)
        theme(root)
        self.titlebar=ui.TitleBar(self)
        self.events=SimpleQueue()
        self.stopping=False
        self.inputs=[]
        shell=ttk.Frame(root,padding=(20,10,20,14),style="Outer.TFrame")
        shell.pack(fill="both")
        self.dashboard=Dashboard(shell)
        self.dashboard.pack(side="left",fill="y",padx=(0,22))
        box=ttk.Frame(shell,style="Outer.TFrame")
        box.pack(side="left",fill="both",expand=True)
        header=ttk.Frame(box,style="Outer.TFrame")
        header.pack(fill="x",pady=(3,15))
        self.state=ttk.Label(header,font=("Segoe UI",15,"bold"),style="Outer.TLabel",text="Захват выключен")
        self.state.pack(side="left")
        tabs=ttk.Notebook(box)
        tabs.pack(fill="x")
        tabs.configure(width=546)
        self.tabs=tabs
        a,b,t=[ttk.Frame(tabs,padding=12) for _ in range(3)]
        for group in (a,b,t):group.columnconfigure(1,weight=1)
        for tab,title in zip((a,b,t),("Источники","Запись","Telegram")):
            tabs.add(tab,text=title)
        def field(tab,row,title,values=None,value=None,mask=False):
            ttk.Label(tab,text=title).grid(row=row,column=0,sticky="w",padx=(0,14),pady=6)
            var=tk.StringVar(value=value if value is not None else values[0])
            if values:
                widget=ttk.Combobox(tab,textvariable=var,values=values,width=44,state="readonly")
            else:
                widget=ttk.Entry(tab,textvariable=var,show="*" if mask else "",width=46)
            widget.grid(row=row,column=1,sticky="ew",pady=2)
            self.inputs.append(widget)
            return var
        from drafts import Drafts
        self.drafts=Drafts(tabs,self)
        from mixer import Mixer
        self.mixer=Mixer(tabs)
        from feedback import Feedback
        self.feedback=Feedback(tabs,prefs.with_name("feedback.json"),self.events.put)
        tabs.insert(2,self.drafts.box)
        self.esc_since=None
        check(ole.CoInitializeEx(None,2))
        self.outputs,self.mics=devices(0),devices(1)
        self.mode=field(a,0,"Захват",["Системный звук","Приложение","Только микрофон"])
        self.out=field(a,1,"Выход",[ALL_AUDIO,*self.outputs])
        self.proc=field(a,2,"Окно",[PICK])
        self.processbox=self.inputs[-1]
        tools=ttk.Frame(a)
        tools.grid(row=3,column=1,sticky="ew",pady=3)
        self.mic_check=None
        self.test_mic=ttk.Button(tools,text="Проверить микрофон",command=self.check_mic)
        self.test_mic.pack(side="right")
        refresh=ttk.Button(tools,text="Обновить окна",command=self.refresh)
        refresh.pack(side="left")
        self.inputs.append(refresh)
        self.processbox.configure(postcommand=self.refresh)
        self.processbox.bind("<<ComboboxSelected>>",lambda e:self.mode.set("Приложение"))
        self.refresh()
        self.mic=field(a,4,"Микрофон",["Выключен",*self.mics])
        if self.mics:self.mic.set(next(iter(self.mics)))
        self.out.set(ALL_AUDIO)
        self.vol=[]
        for row,label in enumerate(("Звук ПК","Голос"),5):
            ttk.Label(a,text=label).grid(row=row,column=0,sticky="w")
            v=tk.IntVar(value=100)
            slider=Fader(a,v)
            slider.grid(row=row,column=1,sticky="ew")
            self.vol.append(v)
        self.layout=field(a,7,"Дорожки",["Отдельные дорожки","Общий звук"])
        self.layout_box=self.inputs[-1]
        self.discord=tk.BooleanVar()
        self.clean=tk.BooleanVar(value=True)
        for row,var,title in [(8,self.discord,"Discord отдельной дорожкой (запустите клиент заранее)"),
                              (9,self.clean,"Подавлять шум микрофона в общем звуке MP4")]:
            option=ttk.Checkbutton(a,text=title,variable=var)
            option.grid(row=row,columnspan=2,sticky="w",pady=3)
            self.inputs.append(option)
        self.meters=ttk.Label(box,text="Уровни звука",style="Outer.TLabel")
        self.meters.pack(anchor="w",pady=(6,0))
        self.testing=False
        self.media=field(b,0,"Режим",["Видео MP4","Только звук"])
        self.length=field(b,1,"Длина буфера",["30 секунд","1 минута","3 минуты","5 минут"])
        video_box=ttk.Frame(b)
        audio_box=ttk.Frame(b)
        for group in (video_box,audio_box):
            group.grid(row=2,column=0,columnspan=2,sticky="ew")
            group.columnconfigure(1,weight=1)
        self.resolution=field(video_box,0,"Разрешение",list(SIZES),"1080p")
        self.fps=field(video_box,1,"Кадров в секунду",[str(i) for i in RATES],"60")
        self.quality=field(video_box,2,"Профиль качества",list(PROFILES),"Высокий")
        self.estimate=ttk.Label(video_box,wraplength=500)
        self.estimate.grid(row=3,columnspan=2,sticky="w",pady=8)
        actions=ttk.Frame(video_box)
        actions.grid(row=4,columnspan=2,sticky="ew")
        from quality_check import begin
        self.test_video=ttk.Button(actions,text="Тест записи • 5 с",style="Primary.TButton",command=lambda:begin(self))
        self.test_video.pack(side="left")
        self.recommend=ttk.Button(actions,text="Подобрать настройки",command=self.recommended)
        self.recommend.pack(side="left",padx=6)
        self.inputs.append(self.recommend)
        ttk.Label(video_box,text="Тест снимает выбранное окно или экран и звук. Без отправки в Telegram.").grid(row=5,columnspan=2,sticky="w",pady=5)
        self.fmt=field(audio_box,0,"Формат звука",["WAV","MP3","FLAC"])
        self.rate=field(audio_box,1,"Частота, Гц",["48000","44100"])
        self.kbps=field(audio_box,2,"Битрейт MP3, кбит/с",["192","128","256","320"])
        def show_mode(*_):
            if self.media.get().startswith("Видео"):
                audio_box.grid_remove()
                video_box.grid()
            else:
                video_box.grid_remove()
                audio_box.grid()
        self.media.trace_add("write",show_mode)
        show_mode()
        self.hint=ttk.Label(b,wraplength=505,foreground=ui.BRIGHT)
        self.hint.grid(row=3,columnspan=2,sticky="w",pady=(8,0))
        for var in (self.quality,self.resolution,self.fps,self.mode,self.proc,self.length):
            var.trace_add("write",self.quality_info)
        self.quality_info()
        self.auto=tk.BooleanVar()
        auto=ttk.Checkbutton(t,text="Отправлять готовые MP4 и аудиозаписи в личный чат",variable=self.auto)
        auto.grid(row=0,columnspan=2,sticky="w",pady=10)
        self.inputs.append(auto)
        self.token=field(t,1,"Токен бота",value=get_token(),mask=True)
        self.chat=field(t,2,"Chat ID",value=os.getenv("TELEGRAM_CHAT_ID",""))
        def store():
            try:
                secret.parent.mkdir(parents=True,exist_ok=True)
                if self.token.get().strip():
                    secret.write_bytes(win32crypt.CryptProtectData(self.token.get().strip().encode(),"PostAudio",None,None,None,0))
                else:secret.unlink(missing_ok=True)
                self.events.put("Токен сохранён через DPAPI" if secret.exists() else "Токен удалён")
            except Exception:self.events.put("Не удалось сохранить токен")
        ttk.Button(t,text="Запомнить токен на этом ПК",command=store).grid(row=3,column=1,sticky="w",pady=8)
        ttk.Label(t,text="Чтобы удалить токен, сохраните пустое поле.\nПри ошибке отправки файл останется в папке записей.").grid(row=4,columnspan=2,sticky="w")
        test=ttk.Button(t,text="Отправить тестовый WAV (1 с тишины)",command=self.test_send)
        test.grid(row=5,columnspan=2,sticky="w",pady=10)
        self.inputs.append(test)
        bar=ttk.Frame(box,style="Outer.TFrame")
        bar.pack(fill="x",pady=12)
        self.power=ttk.Button(bar,text="Включить захват",style="Light.TButton",command=self.toggle)
        self.clip=ttk.Button(bar,text="В черновики",style="Primary.TButton",command=lambda:self.action("clip"),state="disabled")
        self.manual=ttk.Button(bar,text="Начать запись",command=lambda:self.action("manual"),state="disabled")
        for btn in (self.power,self.clip,self.manual):btn.pack(side="left",expand=True,fill="x",padx=3)
        def browse():
            export.folder.mkdir(parents=True,exist_ok=True)
            os.startfile(export.folder)
        ttk.Button(header,text="Папка записей",command=browse).pack(side="right")
        self.esc_enabled=tk.BooleanVar(value=True)
        self.game_start=tk.BooleanVar(value=False)
        self.launch=tk.BooleanVar(value=True)
        self.waiting=None
        self.esc_down=True
        self.watched=None
        for var,label in ((self.esc_enabled,"Удержание Esc сохраняет последние 30 секунд"),
                          (self.launch,"Включать буфер при запуске PostAudio"),
                          (self.game_start,"Автостарт при переходе в выбранное приложение")):
            option=ttk.Checkbutton(box,text=label,variable=var,style="Outer.TCheckbutton")
            option.pack(anchor="w",pady=(5,0))
            self.inputs.append(option)
        self.root.after(20,self.poll_escape)
        self.note=ttk.Label(box,style="Outer.TLabel",text="Выберите источники и включите захват.",wraplength=510)
        self.note.pack(anchor="w",pady=(10,0))
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.tick()

    def dimensions(self):
        if self.mode.get()=="Приложение":
            h=self.handles.get(self.proc.get())
            if h:
                try:return win32gui.GetClientRect(h)[2:]
                except win32gui.error:pass
        return c.windll.user32.GetSystemMetrics(0),c.windll.user32.GetSystemMetrics(1)

    def recommended(self):
        w,h=self.dimensions()
        possible=[key for key,(x,y) in SIZES.items() if x<=w and y<=h]
        self.resolution.set("1080p" if "1080p" in possible else possible[-1] if possible else "480p")
        self.fps.set("60")
        self.quality.set("Высокий")

    def quality_info(self,*_):
        res=self.resolution.get()
        rate=bitrate_for(res,int(self.fps.get()),self.quality.get())
        w,h=self.dimensions()
        sec=[30,60,180,300][self.inputs_duration()]
        text=f"Источник {w} × {h}   •   Цель {rate} Мбит/с   •   около {rate*sec/8:.0f} МБ за {sec} с"
        if self.quality.get()==CQP:
            text=f"Источник {w} × {h}   •   CQP 19   •   Размер зависит от движения в кадре. Возможен высокий расход памяти."
        if SIZES[res][0]>w or SIZES[res][1]>h:
            text+="\nРазрешение выше исходного. Увеличение не добавит деталей."
        elif int(self.fps.get())>60:
            text+="\nДля плавности игре нужно выдавать выбранную частоту кадров."
        elif rate*sec/8>49:text+="\nКлип может превысить лимит отправки 50 МБ."
        self.estimate.configure(text=text)

    def refresh(self):
        old=getattr(self,"handles",{}).get(self.proc.get())
        windows=open_windows()
        self.procs={k:v[0] for k,v in windows.items()}
        self.handles={k:v[1] for k,v in windows.items()}
        self.processbox.configure(values=sorted(windows,key=str.casefold))
        self.proc.set(next((k for k,h in self.handles.items() if h==old),PICK))

    def check_mic(self):
        from mic_test import MicCheck
        if self.mic_check:return
        device=self.mics.get(self.mic.get())
        gain=self.vol[1].get()/100
        if not device or not gain:
            self.note.configure(text="Выберите микрофон и установите громкость голоса выше нуля.")
            return
        if self.session and self.session.manual:
            self.note.configure(text="Завершите ручную запись перед проверкой микрофона.")
            return
        self.mic_check=MicCheck(device,gain,self.events.put)
        self.test_mic.configure(state="disabled")
        self.note.configure(text="Говорите 3 секунды. Затем вы услышите свой голос.")
        self.mic_check.start()

    def credentials(self):
        token,chat=self.token.get().strip(),self.chat.get().strip()
        import re
        if not re.fullmatch(r'[0-9]+:[a-zA-Z0-9_-]+',token) or not re.fullmatch('[1-9][0-9]*',chat):
            raise ValueError("Проверьте токен и положительный ID личного чата")
        return token,chat

    def test_send(self):
        try:
            token,chat=self.credentials()
            import wave,uuid
            export.folder.mkdir(parents=True,exist_ok=True)
            path=export.folder/("test_"+uuid.uuid4().hex[:8]+".wav")
            with wave.open(str(path),"wb") as f:
                f.setparams((2,2,48000,0,"NONE",""))
                f.writeframes(bytes(192000))
            self.note.configure(text="Отправка тестового файла…")
            export.sending.submit(export.send,path,token,chat,self.events.put)
        except (OSError,ValueError) as exc:
            messagebox.showwarning("Telegram",str(exc))

    def config(self,testing=False):
        dev,labels,gains=[],[],[]
        discord=discord_root() if self.discord.get() else None
        if discord and self.mode.get()=="Только микрофон":
            raise ValueError("Для Discord выберите системный звук или приложение")
        if self.mode.get()!="Только микрофон":
            if self.mode.get()=="Приложение":
                d=self.procs.get(self.proc.get())
                if not d or not valid_window(self.handles.get(self.proc.get()),d):raise ValueError("Выберите открытое окно")
                if discord and (d==discord or any(p.pid==discord for p in psutil.Process(d).parents())):
                    raise ValueError("Выберите игру вместо Discord")
            elif discord:
                d=("exclude",discord)
            elif self.out.get()==ALL_AUDIO:
                d=("exclude",os.getpid())
            else:d=self.outputs.get(self.out.get())
            if not d:raise ValueError("Выберите выход")
            dev.append((d,False))
            labels.append("audio")
            gains.append(self.vol[0].get()/100)
        if self.mic.get() in self.mics:
            dev.append((self.mics[self.mic.get()],True))
            labels.append("mic")
            gains.append(self.vol[1].get()/100)
        if discord:
            dev.append((discord,False))
            labels.append("discord")
            gains.append(1.0)
        if not dev:raise ValueError("Выберите микрофон")
        tg=None
        if self.auto.get() and not testing:
            tg=self.credentials()
        split=self.layout.get() in ("Отдельные дорожки","Отдельные файлы")
        video=self.media.get().startswith("Видео")
        if video:
            split=True
            from video import FF
            if not FF:raise ValueError("Для видео нужен ffmpeg.exe в папке PostAudio")
        if discord and not split:raise ValueError("Для Discord включите отдельные дорожки")
        hwnd=self.handles.get(self.proc.get()) if self.mode.get()=="Приложение" else None
        return dict(quality=self.quality.get(),video=video,hwnd=hwnd,fps=int(self.fps.get()),resolution=self.resolution.get(),discord=discord,clean=self.clean.get(),sources=labels,devices=dev,labels=labels if split or len(dev)==1 else ["mix"],split=split,gains=gains,
                    duration=[30,60,180,300][self.inputs_duration()],fmt=self.fmt.get().lower(),
                    rate=int(self.rate.get()),kbps=int(self.kbps.get()),telegram=tg)

    def inputs_duration(self):
        return ["30 секунд","1 минута","3 минуты","5 минут"].index(self.length.get())

    def remember(self):
        data=dict(quality=self.quality.get(),resolution=self.resolution.get(),fps=self.fps.get(),discord=self.discord.get(),clean=self.clean.get(),media=self.media.get(),mode=self.mode.get(),out=self.outputs.get(self.out.get()),mic=self.mics.get(self.mic.get()),
                  split=self.layout.get(),launch=self.launch.get(),esc=self.esc_enabled.get(),
                  fmt=self.fmt.get(),rate=self.rate.get(),kbps=self.kbps.get(),length=self.length.get(),
                  gains=[v.get() for v in self.vol])
        if self.mode.get()=="Приложение":
            data["game"]=psutil.Process(self.procs[self.proc.get()]).name()
        prefs.parent.mkdir(parents=True,exist_ok=True)
        tmp=prefs.with_suffix(".tmp")
        tmp.write_text(json.dumps(data),encoding="utf8")
        tmp.replace(prefs)

    def startup(self):
        if self.session or self.closing:return
        if prefs.exists():
            try:
                data=json.loads(prefs.read_text(encoding="utf8"))
                self.discord.set(data.get("discord",False))
                self.clean.set(data.get("clean",True))
                self.media.set("Только звук" if data.get("media")=="Только звук" else "Видео MP4")
                if data.get("quality") in PROFILES:self.quality.set(data["quality"])
                if data.get("resolution") in SIZES:self.resolution.set(data["resolution"])
                if str(data.get("fps")) in map(str,RATES):self.fps.set(str(data["fps"]))
                for key,var in (("mode",self.mode),("split",self.layout),("launch",self.launch),
                                ("esc",self.esc_enabled),("fmt",self.fmt),("rate",self.rate),
                                ("kbps",self.kbps),("length",self.length)):
                    var.set(data[key])
                if self.layout.get()=="Отдельные файлы":self.layout.set("Отдельные дорожки")
                if self.layout.get()=="Общий файл":self.layout.set("Общий звук")
                for v,g in zip(self.vol,data["gains"]):v.set(g)
                if self.mode.get()=="Системный звук" and data.get("out") and "discord" in data:
                    self.out.set(next(k for k,v in self.outputs.items() if v==data["out"]))
                self.mic.set(next(k for k,v in self.mics.items() if v==data["mic"]) if data["mic"] else "Выключен")
                if self.mode.get()=="Приложение":
                    self.find_game(data["game"])
                    return
            except (OSError,ValueError,TypeError,KeyError,StopIteration):
                self.note.configure(text="Проверьте устройства и настройки, затем включите захват.")
                return
        if self.launch.get():self.toggle()

    def find_game(self,name):
        self.waiting=None
        if self.closing or self.session or self.mode.get()!="Приложение":return
        matches=[]
        for k,pid in self.procs.items():
            try:
                if psutil.Process(pid).name().casefold()==name.casefold():matches.append(k)
            except psutil.Error:pass
        if len(matches)==1:
            self.proc.set(matches[0])
            if self.launch.get():self.toggle()
        elif len(matches)>1:
            self.note.configure(text="Несколько окон "+name+". Выберите нужный вручную.")
        elif self.launch.get():
            self.note.configure(text="Ожидание "+name+" • микрофон выключен")
            def retry():
                if self.launch.get() and self.proc.get()==PICK and self.mode.get()=="Приложение":
                    self.refresh()
                    self.find_game(name)
            self.waiting=self.root.after(2000,retry)

    def handle_escape(self,down,now=None):
        if now is None:now=time.monotonic()
        if not down or not self.session or not self.session.active or self.closing or not self.esc_enabled.get():
            self.esc_since=None
        elif not self.esc_down:
            self.esc_since=now
        elif self.esc_since is not None and now-self.esc_since>=float(self.feedback.delay.get()):
            self.esc_since=None
            self.action("last30")
        self.esc_down=down

    def poll_escape(self):
        if self.closing:return
        self.handle_escape(bool(c.windll.user32.GetAsyncKeyState(0x1B) & 0x8000))
        self.root.after(12 if self.session else 100,self.poll_escape)

    def check_game(self):
        if self.closing:return
        if self.session:
            if self.session.cfg.get("discord") and not self.stopping and not psutil.pid_exists(self.session.cfg["discord"]):
                self.toggle()
                self.events.put("Discord закрыт. Включите захват заново.")
                return
            if self.watched and (not self.watched.is_running() or not valid_window(self.session.cfg["hwnd"],self.watched.pid)):
                self.toggle()
                self.events.put("Приложение закрыто, захват остановлен")
            return
        if self.game_start.get() and self.mode.get()=="Приложение":
            pid=self.procs.get(self.proc.get())
            hwnd=win32gui.GetForegroundWindow()
            if pid and hwnd:
                try:foreground=win32process.GetWindowThreadProcessId(hwnd)[1]
                except win32gui.error:return
                if foreground==pid and self.handles.get(self.proc.get())==hwnd:
                    self.game_start.set(False)
                    self.toggle()

    def toggle(self,save=True,testing=False):
        if self.waiting:
            self.root.after_cancel(self.waiting)
            self.waiting=None
        if self.session:
            self.watched=None
            self.session.command("stop")
            self.power.configure(state="disabled")
            self.stopping=True
            return
        try:cfg=self.config(testing)
        except (ValueError,psutil.Error) as exc:
            messagebox.showwarning("Настройки",str(exc))
            return
        device=cfg["devices"][0][0]
        if isinstance(device,int):
            try:self.watched=psutil.Process(device)
            except psutil.NoSuchProcess:
                self.events.put("Обновите список окон")
                return
        if save:
            try:self.remember()
            except (OSError,psutil.Error):self.events.put("Не удалось сохранить настройки")
        self.game_start.set(False)
        for widget in self.inputs:widget.state(["disabled"])
        self.stopping=False
        self.session=Session(cfg,self.events.put)
        self.session.start()
        self.note.configure(text=("Удерживайте Esc для клипа 30 с" if self.esc_enabled.get() else "Захват включён")+("     Telegram включён" if cfg["telegram"] else ""))
        self.power.configure(text="Остановить всё")

    def action(self,name):
        if self.session and self.session.active:self.session.command(name)

    def close(self):
        self.closing=True
        if self.mic_check:self.mic_check.cancel.set()
        if self.session:self.toggle()

    def tick(self):
        while not self.events.empty():
            event=self.events.get()
            if event in ("clip","manual"):self.action(event)
            elif event.startswith("Черновик сохранён • "):
                self.drafts.reload(newest=True)
                self.note.configure(text=event if self.feedback.message.get() else "")
                if not self.closing:self.feedback.saved(self.root,event.split(" • ",1)[1],draft=True)
            elif event.startswith("Сохранено • "):
                self.note.configure(text=event if self.feedback.message.get() else "")
                if not self.closing:self.feedback.saved(self.root,event.split(" • ",1)[1])
            else:self.note.configure(text=event)
        self.check_game()
        s=self.session
        if s and not s.is_alive():
            self.stopping=True
            self.watched=None
            self.session=s=None
            self.power.configure(text="Включить захват",state="normal")
            for widget in self.inputs:widget.state(["!disabled"])
        if self.closing and not s:
            self.root.destroy()
            return
        self.hint.configure(text="Для изменения параметров нажмите «Остановить всё»." if s else "Нажмите «Включить захват», чтобы применить настройки.",foreground=ui.BRIGHT)
        if s:
            names={"audio":"Игра / ПК","mic":"Микрофон","discord":"Discord"}
            s.cfg["gains"]=[1.0 if name=="discord" else self.vol[int(name=="mic")].get()/100 for name in s.cfg["sources"]]
            levels=[names[name]+" "+(f"{db:.0f} дБ" if db>-85 else "тишина") for name,db in zip(s.cfg["sources"],s.levels)]
            self.meters.configure(text="    •    ".join(levels))
            status="Ручная запись" if s.manual else "Фоновая запись"
            if s.video:
                target="Окно" if s.video.pid else "Экран"
                status=f"{target} • {s.video.backend}" if not s.manual else "Запись MP4"
            if self.esc_since is not None:
                fraction=(time.monotonic()-self.esc_since)/float(self.feedback.delay.get())
                status=f"Esc  {min(100,int(100*fraction))}%"
            self.state.configure(text=f"● {status}   •   Буфер {s.seconds} / {s.cfg['duration']} с",foreground=ui.BRIGHT)
        else:
            self.meters.configure(text="С Discord системный захват включает все выходы Windows.")
            self.state.configure(text="Захват выключен",foreground=INK)
        for button in (self.clip,self.manual):button.configure(state="normal" if s and s.active else "disabled")
        self.clip.configure(text="В черновики" if self.media.get().startswith("Видео") else "Сохранить звук")
        self.manual.configure(text="Завершить запись" if s and s.manual else "Начать запись")
        if self.media.get().startswith("Видео"):
            self.layout.set("Отдельные дорожки")
            self.layout_box.state(["disabled"])
        elif not s:self.layout_box.state(["!disabled"])
        quality=self.resolution.get()+"   /   "+self.fps.get()+" FPS" if self.media.get().startswith("Видео") else self.fmt.get()+"   /   "+self.rate.get()+" Гц"
        level_map=dict(zip(s.cfg["sources"],s.levels)) if s else {}
        if self.mic_check:
            if self.mic_check.is_alive():
                level_map["mic"]=self.mic_check.level
                self.test_mic.configure(text=self.mic_check.stage)
            else:
                self.mic_check=None
                self.test_mic.configure(text="Проверить микрофон",state="normal")
        if self.dashboard.winfo_viewable() and self.root.state()=="normal":
            self.dashboard.update_panel(s.seconds if s else 0,s.cfg["duration"] if s else [30,60,180,300][self.inputs_duration()],quality,
                                    [level_map.get(n,-100) for n in ("audio","mic","discord")],bool(s and s.active),bool(s and s.manual))
        self.root.after(100 if self.root.state()=="normal" else 250,self.tick)

if __name__=="__main__":
    c.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PostAudio.Desktop.Replay")
    root=tk.Tk()
    root._postaudio_launcher=True
    app=App(root)
    root.after_idle(app.startup)
    root.mainloop()
    ole.CoUninitialize()
    export.encoding.shutdown()
    export.sending.shutdown()

