import ctypes
import math
import os
import re
from pathlib import Path
from tkinter import colorchooser
import win32con
import win32gui
import tkinter as tk
from tkinter import ttk

BG="#181818"
PANEL="#242424"
INK="#f0efec"
DIM="#bcbab7"
ACCENT="#ff6525"
DARK="#101010"

DEFAULT=ACCENT
SETTINGS=Path(os.environ["LOCALAPPDATA"])/"PostAudio"/"accent.txt"
COLORS=[DEFAULT,"#ffc431","#b8e348","#35d9a3","#36d7ed","#5ba5ff",
        "#6366ff","#aa79ff","#e566ff","#ff5997","#ff4545","#ededed"]

def blend(a,b,f):
    return "#"+"".join(f"{round(int(a[i:i+2],16)*(1-f)+int(b[i:i+2],16)*f):02x}" for i in (1,3,5))

def luminance(color):
    channels=[int(color[i:i+2],16)/255 for i in (1,3,5)]
    return sum(k*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4)
               for x,k in zip(channels,(.2126,.7152,.0722)))

def palette(color):
    global ACCENT,ON,BRIGHT,HOVER,DOTS
    ACCENT=color
    ON="#ffffff" if luminance(color)<.18 else "#090909"
    BRIGHT=color
    while luminance(BRIGHT)<.265:BRIGHT=blend(BRIGHT,"#ffffff",.12)
    HOVER=blend(color,ON,.09)
    DOTS=blend(color,ON,.28)

def read_color():
    try:value=SETTINGS.read_text(encoding="ascii").strip()
    except (OSError,ValueError):return DEFAULT
    return value if re.fullmatch("#[0-9a-fA-F]{6}",value) else DEFAULT

palette(DEFAULT)

def theme(root,color=None):
    first=not hasattr(root,"_skins")
    if not first and color is None:return
    palette(color or read_color())
    root.configure(bg=BG)
    root.option_add("*Font","{Segoe UI} 10")
    for prop,value in dict(background=PANEL,foreground=INK,troughColor=DARK,activeBackground=BRIGHT,
                           sliderRelief="flat",relief="flat",borderWidth=0,sliderLength=17,width=10).items():
        root.option_add("*Scale."+prop,value)
    root.option_add("*Scale.sliderRelief","raised")
    root.option_add("*Scale.background",PANEL)
    root.option_add("*TCombobox*Listbox.background","#333333")
    root.option_add("*TCombobox*Listbox.foreground",INK)
    root.option_add("*TCombobox*Listbox.selectBackground",ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground",ON)
    s=ttk.Style(root)
    if first:s.theme_use("clam")
    s.configure(".",background=PANEL,foreground=INK,font=("Segoe UI",10),borderwidth=0,
                bordercolor=PANEL,lightcolor=PANEL,darkcolor=PANEL,focuscolor=PANEL)
    s.configure("Outer.TFrame",background=BG)
    s.configure("Outer.TLabel",background=BG,foreground=DIM)
    s.configure("Outer.TCheckbutton",background=BG)
    s.map("Outer.TCheckbutton",background=[("active",BG)])
    s.layout("TNotebook.Tab",[("Notebook.padding",{"sticky":"nsew","children":[("Notebook.label",{"sticky":"nsew"})]})])
    s.configure("TNotebook",background=BG,borderwidth=0,tabmargins=(0,0,0,8))
    s.configure("TNotebook.Tab",padding=(10,9),background=BG,foreground=DIM,font=("Segoe UI Semibold",10))
    s.map("TNotebook.Tab",background=[("selected",INK),("active","#353535")],
          foreground=[("selected",BRIGHT),("active",INK)],padding=[("selected",(10,9))])
    for item in ("TEntry","TCombobox"):
        s.configure(item,fieldbackground="#343434",padding=6,background="#343434",foreground=INK,
                    bordercolor="#343434",lightcolor="#343434",darkcolor="#343434",
                    arrowcolor=INK,insertcolor=INK,selectbackground="#444444",selectforeground=INK)
        s.map(item,fieldbackground=[("disabled","#292929"),("readonly","#343434")],
              foreground=[("disabled","#aaa8a5"),("readonly",INK)],bordercolor=[("focus",BRIGHT)],
              arrowcolor=[("disabled","#888888")],background=[("active","#414141")])
    s.configure("TCheckbutton",indicatorbackground=DARK,indicatorforeground=ON,indicatorsize=15,padding=2)
    s.map("TCheckbutton",background=[("active",PANEL)],foreground=[("disabled","#aaa8a5")],
          indicatorbackground=[("selected",BRIGHT),("active","#555555")])
    if first:root._skins=[]
    for name,base,hover,fg in (("TButton","#3a3a3a","#505050",INK),("Primary.TButton",ACCENT,HOVER,ON),
                               ("Light.TButton",INK,"#ffffff",DARK)):
        imgs=[]
        for color in (base,hover,"#303030"):
            image=tk.PhotoImage(width=28,height=28) if first else root._skins[("TButton","Primary.TButton","Light.TButton").index(name)*3+len(imgs)]
            image.put(BG if name!="TButton" else PANEL,to=(0,0,28,28))
            for y in range(28):
                edge=round(13-math.sqrt(169-min(12.5,abs(13.5-y))**2))
                image.put(color,to=(edge,y,28-edge,y+1))
            imgs.append(image)
        if first:root._skins.extend(imgs)
        el=name+"Face"
        if first:s.element_create(el,"image",imgs[0],("disabled",imgs[2]),("active",imgs[1]),border=10,sticky="nsew")
        s.layout(name,[(el,dict(sticky="nsew",children=[("Button.label",dict(sticky="nsew"))]))])
        s.configure(name,foreground=fg,padding=(10,4),anchor="center",font=("Segoe UI Semibold",10))
        s.map(name,background=[("disabled","#303030"),("active",hover),("!disabled",base)],foreground=[("disabled","#888888"),("active",fg)])
    import app_icon
    app_icon.apply(root,BRIGHT,SETTINGS)
    def repaint(w):
        if isinstance(w,Fader):w.draw()
        if isinstance(w,Dashboard):w.last=None
        if isinstance(w,tk.Scale):w.configure(activebackground=BRIGHT)
        if isinstance(w,ttk.Combobox):
            pop=w.tk.call("ttk::combobox::PopdownWindow",w)
            w.tk.call(str(pop)+".f.l","configure","-selectbackground",ACCENT,"-selectforeground",ON)
        for child in w.winfo_children():repaint(child)
    if not first:repaint(root)

class Dashboard(tk.Canvas):
    def __init__(self,parent):
        super().__init__(parent,width=242,height=600,bg=BG,highlightthickness=0)
        self.last=None
        self.bind("<Configure>",lambda e:setattr(self,"last",None))

    def update_panel(self,seconds,total,quality,levels,active,manual):
        height=max(self.winfo_height(),570)
        bars=tuple(round(max(0,min(1,(v+65)/65))*100) for v in levels)
        key=seconds,total,quality,bars,active,manual,height
        if self.last==key:return
        self.last=key
        self.delete("all")
        def card(x,y,w,h,fill):
            self.create_polygon(x+20,y,x+w-20,y,x+w,y,x+w,y+20,x+w,y+h-20,x+w,y+h,
                               x+w-20,y+h,x+20,y+h,x,y+h,x,y+h-20,x,y+20,x,y,smooth=True,fill=fill)
        def title(x,y,value,size,color=INK,anchor="center",weight="normal"):
            self.create_text(x,y,text=value,fill=color,font=("Segoe UI",size,weight),anchor=anchor)
        for i,n in enumerate((8,19,31,16,24)):
            self.create_line(5+i*6,25-n/2,5+i*6,25+n/2,width=4,capstyle="round",fill=BRIGHT)
        title(45,23,"PostAudio",21,INK,"w","bold")
        card(0,61,240,240,ACCENT)
        for i in range(48):
            angle=math.pi*2*i/48
            x,y=120+97*math.sin(angle),181-97*math.cos(angle)
            r=4 if i%4==0 else 2.6
            self.create_oval(x-r,y-r,x+r,y+r,fill=ON if i<48*seconds/total else DOTS,outline="")
        title(120,139,"БУФЕР",9,ON,"center","bold")
        title(120,180,f"{seconds//60:02}:{seconds%60:02}",31,ON,"center","bold")
        title(120,221,f"из {total//60:02}:{total%60:02}",11,ON)
        card(0,315,240,height-379,DARK)
        title(19,341,"УРОВЕНЬ ЗВУКА",9,DIM,"w","bold")
        for i,name in enumerate(("ПК","Голос","Discord")):
            x=47+i*73
            bottom=height-113
            self.create_line(x,381,x,bottom,fill="#292929",width=25,capstyle="round")
            if bars[i]:
                self.create_line(x,bottom,x,bottom-(bottom-381)*bars[i]/100,fill=BRIGHT,width=25,capstyle="round")
            title(x,bottom+30,name,10,DIM)
        card(0,height-49,240,48,"#303030")
        self.create_oval(17,height-31,29,height-19,fill=BRIGHT if active else "#797979",outline="")
        title(40,height-26,quality,11,INK,"w","bold")

class Fader(tk.Canvas):
    def __init__(self,master,var,maximum=200,width=250,command=None):
        super().__init__(master,height=35,width=width,highlightthickness=0,bg=PANEL,cursor="hand2")
        self.maximum=maximum
        self.command=command
        self.var=var
        self.bind("<Configure>",self.draw)
        self.bind("<Button-1>",self.move)
        self.bind("<B1-Motion>",self.move)
        self.var.trace_add("write",self.draw)
    def move(self,event):
        self.var.set(max(0,min(self.maximum,round(self.maximum*(event.x-9)/max(1,self.winfo_width()-74)))))
        if self.command:self.command()
    def draw(self,*args):
        w=self.winfo_width()
        if w<80:return
        self.delete("all")
        x=9+(w-74)*self.var.get()/self.maximum
        self.create_line(9,17,w-65,17,fill=DARK,width=7,capstyle="round")
        self.create_line(9,17,x,17,fill=BRIGHT,width=7,capstyle="round")
        self.create_oval(x-7,10,x+7,24,outline="",fill=INK)
        self.create_text(w-4,17,anchor="e",text=str(self.var.get())+"%",fill=INK,font=("Segoe UI",10))


class TitleBar(tk.Frame):
    def __init__(self,app):
        self.root=root=app.root
        root.overrideredirect(True)
        super().__init__(root,bg="#202020",height=38)
        self.pack(fill="x")
        self.pack_propagate(False)
        self.dialog=None
        self.brand=tk.Label(self,text="  PostAudio",font=("Segoe UI",10,"bold"),fg=INK,bg=self["bg"])
        self.brand.pack(side="left",padx=(9,0))
        sub=tk.Label(self,text="  /  Replay",fg="#aeaeae",bg=self["bg"])
        sub.pack(side="left")
        for w in (self,self.brand,sub):
            w.bind("<ButtonPress-1>",self.grab_window)
            w.bind("<B1-Motion>",self.drag_window)
        for label,action,hover in [("×",app.close,"#c43737"),("—",self.minimize,"#383838")]:
            button=tk.Button(self,text=label,command=action,fg=INK,bg=self["bg"],bd=0,relief="flat",
                             font=("Segoe UI",14),activebackground=hover,activeforeground="white",width=4)
            button.pack(side="right",fill="y")
            button.bind("<Enter>",lambda e,c=hover:e.widget.configure(bg=c))
            button.bind("<Leave>",lambda e:e.widget.configure(bg=self["bg"]))
        self.pick=tk.Button(self,text="  Цвет темы",compound="left",command=self.open_picker,bd=0,relief="flat",
                            fg=INK,bg=self["bg"],activebackground="#353535",activeforeground=INK,cursor="hand2")
        self.pick.pack(side="right",padx=14)
        self.refresh()
        root.bind("<Map>",self.map,add="+")

    def refresh(self):
        self.dot=tk.PhotoImage(width=16,height=16)
        for y in range(16):
            edge=round(8-math.sqrt(64-(y-7.5)**2))
            self.dot.put(BRIGHT,to=(edge,y,16-edge,y+1))
        self.pick.configure(image=self.dot)
        self.brand.configure(fg=BRIGHT,image=self.root._logo,compound="left")

    def map(self,event):
        if event.widget!=self.root:return
        hwnd=win32gui.GetAncestor(self.root.winfo_id(),2)
        style=win32gui.GetWindowLong(hwnd,win32con.GWL_EXSTYLE)
        style=(style & ~win32con.WS_EX_TOOLWINDOW)|win32con.WS_EX_APPWINDOW
        win32gui.SetWindowLong(hwnd,win32con.GWL_EXSTYLE,style)
        win32gui.SetWindowLong(hwnd,win32con.GWL_STYLE,win32gui.GetWindowLong(hwnd,win32con.GWL_STYLE)|win32con.WS_MINIMIZEBOX)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd),33,ctypes.byref(ctypes.c_int(2)),4)

    def minimize(self):
        hwnd=win32gui.GetAncestor(self.root.winfo_id(),2)
        win32gui.ShowWindow(hwnd,win32con.SW_MINIMIZE)

    def grab_window(self,event):
        self.hwnd=win32gui.GetAncestor(self.root.winfo_id(),2)
        x,y,*_=win32gui.GetWindowRect(self.hwnd)
        self.dx,self.dy=event.x_root-x,event.y_root-y

    def drag_window(self,event):
        win32gui.SetWindowPos(self.hwnd,0,event.x_root-self.dx,event.y_root-self.dy,0,0,
                              win32con.SWP_NOSIZE|win32con.SWP_NOZORDER|win32con.SWP_NOACTIVATE)

    def open_picker(self):
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.lift()
            return
        w=self.dialog=tk.Toplevel(self.root)
        w.title("Цвет темы")
        w.transient(self.root)
        w.resizable(False,False)
        w.configure(bg=PANEL)
        def dark(event):
            if event.widget!=w:return
            hwnd=ctypes.c_void_p(win32gui.GetAncestor(w.winfo_id(),2))
            for attr,value in [(20,1),(35,0x242424),(36,0xf0efec)]:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,attr,ctypes.byref(ctypes.c_int(value)),4)
        w.bind("<Map>",dark)
        box=ttk.Frame(w,padding=18)
        box.pack()
        value=tk.StringVar(w,value=ACCENT.upper())
        status=ttk.Label(box,text="Выберите оттенок или введите HEX")
        status.grid(row=0,columnspan=6,sticky="w",pady=(0,10))
        def apply(value_in):
            col="#"+value_in.strip().lstrip("#").lower()
            if not re.fullmatch("#[0-9a-f]{6}",col):
                status.configure(text="Введите шесть цифр HEX, например #FF6525")
                return
            theme(self.root,col)
            self.refresh()
            self.root.event_generate("<<AccentChanged>>")
            value.set(col.upper())
            preview.configure(bg=col)
            try:
                SETTINGS.parent.mkdir(parents=True,exist_ok=True)
                SETTINGS.write_text(col,encoding="ascii")
                status.configure(text="Цвет сохранён")
            except OSError:status.configure(text="Цвет изменён только до закрытия")
        def choose():
            col=colorchooser.askcolor(color=ACCENT,parent=w,title="Свой оттенок")[1]
            if col:apply(col)
        for i,col in enumerate(COLORS):
            swatch=tk.Button(box,bg=col,activebackground=col,relief="flat",width=4,height=2,
                             cursor="hand2",command=lambda color=col:apply(color))
            swatch.grid(row=i//6+1,column=i%6,padx=4,pady=4,sticky="ew")
        preview=tk.Frame(box,bg=ACCENT,width=34,height=30)
        preview.grid(row=3,column=0,pady=12)
        entry=ttk.Entry(box,textvariable=value,width=11)
        entry.grid(row=3,column=1,columnspan=3,sticky="ew")
        entry.bind("<Return>",lambda e:apply(value.get()))
        ttk.Button(box,text="Применить",command=lambda:apply(value.get())).grid(row=3,column=4,columnspan=2,padx=(6,0))
        ttk.Button(box,text="Свой цвет…",command=choose).grid(row=4,columnspan=3,sticky="ew",padx=3)
        ttk.Button(box,text="Сбросить",command=lambda:apply(DEFAULT)).grid(row=4,column=3,columnspan=3,sticky="ew",padx=3)
        w.bind("<Escape>",lambda e:w.destroy())
        w.update_idletasks()
        left=self.root.winfo_rootx()+self.root.winfo_width()-w.winfo_reqwidth()-30
        top=self.root.winfo_rooty()+44
        w.geometry(f"+{max(0,left)}+{max(0,top)}")
