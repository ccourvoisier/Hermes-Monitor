"""Windows desktop monitor. All polling and release checks run off the UI thread."""
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import threading, queue, json, time, subprocess, sys, os
from updater import check_update as git_check
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageDraw
import pystray
from core import DATA, HOME, read, write, snapshot, remote
from version import VERSION, REPO

BG="#151b25"; PANEL="#222c39"; FG="#e7edf5"; MUTED="#a2afbf"
COL={"ok":"#69d99a","active":"#f4c76a","error":"#ff7777","unknown":"#a2afbf"}
CONFIG=DATA/"settings.json"
DEFAULT=dict(mode="compact",position="+40+40",mini_width=420,mini_height=48,opacity=1.0,
             always_on_top=True,interval=30,local=True,home=str(HOME),proxy_port=0,hosts=[],notifications=True)
def release():
    return git_check()
def fetch_all(cfg):
    calls={}
    if cfg["local"]: calls["LOCAL"]=lambda:snapshot(Path(cfg["home"]),cfg["proxy_port"])
    for h in cfg["hosts"]:
        calls[h["name"]]=lambda h=h:remote(h["url"],h["token"],h["pin"])
    result={}
    if not calls:return result
    with ThreadPoolExecutor(max_workers=min(8,len(calls))) as pool:
        futures={k:pool.submit(v) for k,v in calls.items()}
        for name,f in futures.items():
            try: result[name]={"data":f.result()}
            except Exception as e: result[name]={"error":type(e).__name__+": "+str(e)[:160]}
    return result
class App:
    def __init__(self):
        self.cfg={**DEFAULT,**(read(CONFIG,{}) or {})}
        self.root=tk.Tk(); self.root.title("Hermes Monitor "+VERSION); self.root.configure(bg=BG)
        self.root.protocol("WM_DELETE_WINDOW",self.hide)
        self.root.geometry(self.cfg["position"])
        self.root.bind("<ButtonPress-1>",self.drag_start)
        self.root.bind("<B1-Motion>",self.drag)
        self.root.bind("<Escape>",lambda e:self.hide())
        self.q=queue.Queue(); self.data={}; self.previous={}; self.busy=False; self.update=None
        self.last="--:--:--"; self.poll_at=0; self.visible=True; self.stopped=False
        self.tray=None
        self.build_tray(); self.render()
        self.root.after(150,self.tick); self.root.after(1500,self.periodic_update)
    def save(self):
        self.cfg["position"]=f"{self.root.winfo_x():+d}{self.root.winfo_y():+d}"
        write(CONFIG,self.cfg)
    def drag_start(self,e):
        if hasattr(self,"drag_origin"):del self.drag_origin
        if isinstance(e.widget,(tk.Button,ttk.Button,tk.Entry,ttk.Entry,tk.Text,ttk.Treeview,tk.Scrollbar)):return
        self.drag_origin=(e.x_root-self.root.winfo_x(),e.y_root-self.root.winfo_y())
    def drag(self,e):
        if not hasattr(self,"drag_origin"):return
        x,y=self.drag_origin; self.root.geometry(f"{e.x_root-x:+d}{e.y_root-y:+d}")
    def build_tray(self):
        img=Image.new("RGB",(64,64),BG); d=ImageDraw.Draw(img)
        d.rounded_rectangle((7,7,57,57),radius=8,outline="#a9bafa",width=4)
        d.line((22,20,22,44),fill="#a9bafa",width=5); d.line((42,20,42,44),fill="#a9bafa",width=5)
        d.line((22,32,42,32),fill="#a9bafa",width=5)
        def action(name):return lambda icon,item:self.q.put(("action",name))
        menu=pystray.Menu(pystray.MenuItem("Afficher",action("show"),default=True),
            pystray.MenuItem("Paramètres",action("settings")),pystray.MenuItem("Actualiser",action("refresh")),
            pystray.MenuItem("Mise à jour",action("update")),pystray.MenuItem("Quitter",action("quit")))
        self.tray=pystray.Icon("HermesMonitor",img,"Hermes Monitor",menu)
        threading.Thread(target=self.tray.run,daemon=True).start()
    def notify(self,title,msg):
        if self.cfg["notifications"] and self.tray:
            def send():
                try:self.tray.notify(msg,title)
                except Exception:pass
            threading.Thread(target=send,daemon=True).start()
    def hide(self):self.save();self.root.withdraw();self.visible=False
    def show(self):self.root.deiconify();self.visible=True;self.root.lift()
    def quit(self):
        self.save();self.stopped=True
        if self.tray:self.tray.stop()
        self.root.destroy()
    def setmode(self,mode):
        self.cfg["mode"]=mode;self.save();self.render()
    def label(self,parent,text,color=FG,size=10,**kw):
        return tk.Label(parent,text=text,bg=BG,fg=color,font=("Segoe UI",size),**kw)
    def button(self,parent,text,command):
        return tk.Button(parent,text=text,command=command,bg=PANEL,fg=FG,activebackground="#38495c",
                         activeforeground=FG,relief="flat",padx=7,pady=3,bd=0)
    def render(self):
        if hasattr(self,"outer"):self.outer.destroy()
        mode=self.cfg["mode"]
        self.root.attributes("-topmost",bool(self.cfg["always_on_top"]))
        self.root.attributes("-alpha",float(self.cfg["opacity"]))
        self.root.overrideredirect(mode=="mini")
        self.root.resizable(mode=="detail",mode=="detail")
        if mode=="mini": self.root.geometry(f'{self.cfg["mini_width"]}x{self.cfg["mini_height"]}')
        elif mode=="compact": self.root.geometry("550x340")
        else:self.root.geometry("940x610")
        outer=tk.Frame(self.root,bg=BG,padx=8,pady=5);self.outer=outer;outer.pack(fill="both",expand=True)
        counts={k:0 for k in COL}; offline=0; connected=0
        for host,record in self.data.items():
            if "error" in record:offline+=1;continue
            connected+=1
            for a in record["data"]["agents"]:counts[a.get("level","unknown")]+=1
        head=tk.Frame(outer,bg=BG);head.pack(fill="x")
        self.label(head,"[H]" if mode=="mini" else "HERMES MONITOR  v"+VERSION,"#a9bafa",11).pack(side="left")
        if mode=="mini":
            for k,caption in (("ok","OK"),("active","actif"),("error","erreur"),("unknown","?")):
                self.label(head,f"● {counts[k]} {caption}",COL[k],9).pack(side="left",padx=4)
            self.label(head,f"VM×{offline}" if offline else self.last,COL["error"] if offline else MUTED,9).pack(side="left")
            self.button(head,"+",lambda:self.setmode("compact")).pack(side="right")
            return
        for text,cmd in (("⚙",self.settings),("↻",self.refresh),("−",lambda:self.setmode("mini")),
                         ("▣",lambda:self.setmode("detail" if mode=="compact" else "compact"))):
            self.button(head,text,cmd).pack(side="right",padx=2)
        stats=tk.Frame(outer,bg=BG);stats.pack(fill="x",pady=8)
        for k,caption in (("ok","OK"),("active","Actifs"),("error","Erreurs"),("unknown","Inconnus")):
            self.label(stats,f"● {counts[k]} {caption}",COL[k],10).pack(side="left",padx=6)
        self.label(stats,f"{offline} hôte(s) hors ligne",COL["error"] if offline else MUTED,9).pack(side="right")
        if self.update:
            self.button(outer,"Nouvelle version "+self.update[0]+" — Mettre à jour",self.open_update).pack(fill="x",pady=2)
        body=tk.Frame(outer,bg=BG);body.pack(fill="both",expand=True)
        style=ttk.Style(self.root);style.theme_use("clam")
        style.configure("Treeview",background=PANEL,fieldbackground=PANEL,foreground=FG,rowheight=25,borderwidth=0)
        style.configure("Treeview.Heading",background="#354254",foreground=FG)
        columns=("status","jobs","next") if mode=="detail" else ("status",)
        tree=ttk.Treeview(body,columns=columns,show="tree headings")
        tree.heading("#0",text="Machine / Profil / Tâche");tree.column("#0",width=280 if mode=="detail" else 260)
        tree.heading("status",text="État");tree.column("status",width=150)
        if mode=="detail":
            tree.heading("jobs",text="Dernière exécution / activité");tree.column("jobs",width=190)
            tree.heading("next",text="Prochaine exécution");tree.column("next",width=190)
        for k,c in COL.items():tree.tag_configure(k,foreground=c)
        scroll=ttk.Scrollbar(body,orient="vertical",command=tree.yview);tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y");tree.pack(side="left",fill="both",expand=True)
        for host,record in self.data.items():
            if "error" in record:
                tree.insert("","end",text=host,values=("Inaccessible",),tags=("error",))
                continue
            d=record["data"]; h=tree.insert("","end",text=host+" · "+d["host"],values=("Connecté",f'CPU {d["cpu"]}% · RAM {d["ram"]}%',f'Sessions {d["sessions"]}') if mode=="detail" else ("Connecté",),open=True)
            if not d["hermes_found"]:tree.insert(h,"end",text="Aucun profil détecté",tags=("unknown",))
            proxy=d.get("proxy","unknown")
            if proxy!="disabled":tree.insert(h,"end",text="Service HTTP local",values=(proxy,),tags=("ok" if proxy=="ok" else "error",))
            for a in d["agents"]:
                jobs=a["jobs"];level=a["level"]
                v=a["gateway"]+(" (partagé)" if a["shared"] else "")
                active="?" if a["active"] is None else str(a["active"])
                node=tree.insert(h,"end",text=a["name"],values=(v,f'{len(jobs)} cron(s) · activité {active}',a["version"]) if mode=="detail" else (v,),tags=(level,),open=mode=="detail")
                if mode=="detail":
                    if not a["cron_readable"]:tree.insert(node,"end",text="Cron illisible",tags=("unknown",))
                    for j in jobs:
                        err=j["enabled"] and (j["overdue"] or j["last_status"] in ("failed","error","delivery_failed","timeout"))
                        tag="error" if err else "active" if j["state"]=="running" else "unknown" if not j["enabled"] else "ok"
                        tree.insert(node,"end",text=j["name"],values=("En retard" if j["overdue"] else j["state"],j["last_run_at"]+" "+j["last_status"],j["next_run_at"]),tags=(tag,))
        self.label(outer,f"{connected} hôte(s) connecté(s) · Dernier contrôle {self.last}",MUTED,9).pack(anchor="w",pady=(5,0))
    def refresh(self):
        self.poll_at=0
    def tick(self):
        if self.stopped:return
        while True:
            try:kind,value=self.q.get_nowait()
            except queue.Empty:break
            if kind=="data":
                self.busy=False;self.data=value;self.last=time.strftime("%H:%M:%S");self.poll_at=time.monotonic()+max(10,int(self.cfg["interval"]))
                self.alerts();self.render()
            elif kind=="release":
                self.update=value;self.render()
                if value:self.notify("Hermes Monitor","Version "+value[0]+" disponible")
            elif kind=="release_current":
                messagebox.showinfo("Mise à jour","Tu utilises la dernière version de la branche main.")
            elif kind=="release_error":
                if value:messagebox.showerror("Mise à jour",str(value))
            elif kind=="action":
                if value=="quit":self.quit();return
                {"show":self.show,"settings":self.settings,"refresh":self.refresh,"update":lambda:self.check_update(True)}[value]()
        if not self.busy and time.monotonic()>=self.poll_at:
            self.busy=True;cfg=json.loads(json.dumps(self.cfg))
            def worker():
                try: result=fetch_all(cfg)
                except Exception as e: result={"LOCAL":{"error":type(e).__name__}}
                self.q.put(("data",result))
            threading.Thread(target=worker,daemon=True).start()
        self.root.after(200,self.tick)
    def alerts(self):
        current={}
        for host,record in self.data.items():
            if "error" in record:
                current[host]="Hôte inaccessible";continue
            d=record["data"]
            if d.get("proxy") in ("error","unreachable"):current[host+"/HTTP"]="Service HTTP local inaccessible"
            for a in d["agents"]:
                if a["level"]=="error":current[host+"/"+a["name"]]="Erreur gateway ou cron"
        for k,v in current.items():
            if self.previous.get(k)!=v:self.notify("Hermes Monitor : alerte",k+" — "+v)
        for k in self.previous.keys()-current.keys():
            host=k.split("/")[0]
            if host in self.data and "error" not in self.data[host]:
                self.notify("Hermes Monitor",k+" — alerte levée")
        self.previous=current
    def periodic_update(self):
        self.check_update();self.root.after(6*3600*1000,self.periodic_update)
    def check_update(self,manual=False):
        if self.update and manual:self.open_update();return
        def worker():
            try:
                result=release();self.q.put(("release",result))
                if manual and not result:self.q.put(("release_current", True))
            except Exception as e:
                if manual:self.q.put(("release_error",str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def open_update(self):
        if not self.update:
            self.check_update(True);return
        if not messagebox.askyesno("Mise à jour","Installer "+self.update[0]+" depuis GitHub et redémarrer Hermes Monitor ?"):
            return
        try:
            self.save()
            root=Path(__file__).resolve().parent
            python=Path(sys.executable).with_name("python.exe")
            if not python.is_file():raise RuntimeError("Python console introuvable")
            subprocess.Popen([str(python),str(root/"updater.py"),"--wait-pid",str(os.getpid()),"--restart"],
                             cwd=str(root),creationflags=subprocess.CREATE_NEW_CONSOLE)
        except Exception as e:
            messagebox.showerror("Mise à jour",str(e));return
        self.quit()
    def settings(self):
        win=tk.Toplevel(self.root);win.title("Paramètres Hermes Monitor");win.geometry("660x600");win.attributes("-topmost",True)
        frame=ttk.Frame(win,padding=12);frame.pack(fill="both",expand=True)
        vars={}
        fields=[("home","Répertoire Hermes local"),("proxy_port","Port HTTP /health (0 = désactivé)"),("interval","Fréquence en secondes"),("mini_width","Largeur hyperréduite"),("mini_height","Hauteur hyperréduite"),("opacity","Opacité (0.4 à 1)")]
        for i,(key,title) in enumerate(fields):
            ttk.Label(frame,text=title).grid(row=i,column=0,sticky="w",pady=3)
            v=tk.StringVar(value=str(self.cfg[key]));vars[key]=v;ttk.Entry(frame,textvariable=v).grid(row=i,column=1,sticky="ew",pady=3)
        frame.columnconfigure(1,weight=1)
        for i,(key,title) in enumerate((("local","Surveiller ce PC"),("always_on_top","Toujours au premier plan"),("notifications","Notifications Windows")),6):
            v=tk.BooleanVar(value=self.cfg[key]);vars[key]=v;ttk.Checkbutton(frame,text=title,variable=v).grid(row=i,column=0,columnspan=2,sticky="w")
        hosts=[dict(h) for h in self.cfg["hosts"]]
        ttk.Label(frame,text="Collecteurs distants (HTTPS)").grid(row=9,column=0,sticky="w",pady=7)
        lb=tk.Listbox(frame,height=6);lb.grid(row=10,column=0,columnspan=2,sticky="ew")
        def draw():
            lb.delete(0,"end")
            for h in hosts:lb.insert("end",h["name"]+" — "+h["url"])
        def add():
            name=simpledialog.askstring("Collecteur","Nom unique",parent=win)
            if not name:return
            if name=="LOCAL" or "/" in name or any(h["name"]==name for h in hosts):messagebox.showerror("Nom","Nom déjà utilisé ou invalide",parent=win);return
            url=simpledialog.askstring("Collecteur","URL HTTPS, ex. https://192.168.1.20:8765",parent=win)
            if not url:return
            token=simpledialog.askstring("Collecteur","Token",show="*",parent=win)
            if not token:return
            pin=simpledialog.askstring("Collecteur","Empreinte TLS SHA256",parent=win)
            if not pin:return
            hosts.append(dict(name=name,url=url,token=token,pin=pin));draw()
        def remove():
            if lb.curselection():hosts.pop(lb.curselection()[0]);draw()
        draw()
        ttk.Button(frame,text="Ajouter",command=add).grid(row=11,column=0,sticky="w",pady=4)
        ttk.Button(frame,text="Supprimer",command=remove).grid(row=11,column=1,sticky="w",pady=4)
        def save():
            try:
                new={k:v.get() for k,v in vars.items()}
                for k,low,high in (("proxy_port",0,65535),("interval",10,600),("mini_width",280,2000),("mini_height",35,200)):
                    new[k]=int(new[k])
                    if not low<=new[k]<=high:raise ValueError(k)
                new["opacity"]=float(new["opacity"])
                if not .4<=new["opacity"]<=1:raise ValueError("opacity")
            except ValueError as e:messagebox.showerror("Paramètres","Valeur invalide : "+str(e),parent=win);return
            self.cfg.update(new);self.cfg["hosts"]=hosts;self.save();win.destroy();self.refresh();self.render()
        ttk.Button(frame,text="Enregistrer",command=save).grid(row=12,column=0,sticky="w",pady=10)
        ttk.Button(frame,text="Vérifier les mises à jour",command=lambda:self.check_update(True)).grid(row=12,column=1,sticky="w")
    def run(self):self.root.mainloop()
if __name__=="__main__":App().run()
