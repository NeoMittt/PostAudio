import theme as ui
"""Hold-to-save settings and non-activating Windows notifications."""
import json
import os
import time
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path
import win32con
import win32gui
import winsound

DEFAULT=Path(os.environ["WINDIR"])/"Media"/"Windows Notify Messaging.wav"
LOCAL=Path(__file__).with_name("assets")/"saved.wav"

class Feedback:
    def __init__(self,tabs,path,report):
        self.path,self.report=path,report
        self.last=None
        self.popup=None
        try:
            data=json.loads(path.read_text(encoding="utf8"))
            if not isinstance(data,dict):data={}
        except (OSError,ValueError):data={}
        self.delay=tk.StringVar(value=data.get("delay","1"))
        self.sound=tk.BooleanVar(value=data.get("sound",True))
        self.message=tk.BooleanVar(value=data.get("message",True))
        self.wav=data.get("wav","")
        box=ttk.Frame(tabs,padding=14)
        tabs.add(box,text="Уведомления")
        ttk.Label(box,text="Удержание Esc для сохранения клипа, сек.").pack(anchor="w")
        hold=ttk.Combobox(box,textvariable=self.delay,values=["0.3","0.5","0.75","1","1.5","2","3"],state="readonly",width=10)
        hold.pack(anchor="w",pady=8)
        hold.bind("<<ComboboxSelected>>",self.persist)
        for label,var in (("Звук после сохранения",self.sound),("Показывать сообщение поверх окон",self.message)):
            ttk.Checkbutton(box,text=label,variable=var,command=self.persist).pack(anchor="w",pady=4)
        self.filename=ttk.Label(box,wraplength=450)
        self.filename.pack(anchor="w",pady=(16,6))
        self.refresh()
        bar=ttk.Frame(box)
        bar.pack(anchor="w")
        for label,action in (("Выбрать WAV",self.choose),("По умолчанию",self.reset),("Проверить звук",self.play)):
            ttk.Button(bar,text=label,command=action).pack(side="left")
        ttk.Label(box,text="Короткое нажатие Esc не сохраняет клип. Для следующего\nклипа отпустите клавишу и зажмите её снова.").pack(anchor="w",pady=15)

    def persist(self,event=None):
        data=dict(delay=self.delay.get(),sound=self.sound.get(),message=self.message.get(),wav=self.wav)
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            self.path.write_text(json.dumps(data),encoding="utf8")
        except OSError:self.report("Не удалось записать настройки уведомлений")
        self.refresh()

    def refresh(self):
        self.filename.configure(text=Path(self.wav).name if self.wav else "Стандартный звук сохранения")

    def choose(self):
        path=filedialog.askopenfilename(filetypes=[("WAV","*.wav")])
        if path:
            self.wav=path
            self.persist()

    def reset(self):
        self.wav=""
        self.persist()

    def play(self):
        path=Path(self.wav) if self.wav else LOCAL if LOCAL.exists() else DEFAULT
        try:
            winsound.PlaySound(str(path),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
        except RuntimeError:self.report("Звук недоступен. Выберите другой WAV.")

    def saved(self,root,name,draft=False):
        # One notification per recording, including multi-file audio exports.
        key=(draft,Path(name).stem[:26] if Path(name).suffix!=".mp4" else name)
        if self.last==key:return
        self.last=key
        if self.sound.get():self.play()
        if not self.message.get():return
        if self.popup and self.popup.winfo_exists():self.popup.destroy()
        w=self.popup=tk.Toplevel(root)
        w.withdraw()
        w.overrideredirect(True)
        w.configure(bg="#181818")
        tk.Label(w,text="Черновик сохранён" if draft else "Запись сохранена",fg=ui.BRIGHT,bg="#181818",font=("Segoe UI",13,"bold")).pack(anchor="w",padx=18,pady=(12,2))
        tk.Label(w,text=name,fg="white",bg="#181818",font=("Segoe UI",10)).pack(padx=18,pady=(0,14))
        w.update_idletasks()
        hwnd=win32gui.GetAncestor(w.winfo_id(),2)
        style=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(hwnd,win32con.GWL_EXSTYLE,style|0x08000000|win32con.WS_EX_TOOLWINDOW|win32con.WS_EX_TRANSPARENT)
        width,height=w.winfo_reqwidth(),w.winfo_reqheight()
        x=w.winfo_screenwidth()-width-22
        w.geometry(f"{width}x{height}+{x}+24")
        w.deiconify()
        win32gui.SetWindowPos(hwnd,win32con.HWND_TOPMOST,x,24,width,height,win32con.SWP_NOACTIVATE|win32con.SWP_SHOWWINDOW)
        w.after(2400,w.destroy)
