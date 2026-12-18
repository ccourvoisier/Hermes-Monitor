"""Hermes Monitor desktop UI. Monitoring and remote administration."""
import os, sys, json, time, threading, queue, subprocess
from pathlib import Path
from supervision import DEFAULT, fetch_all, ServiceView
from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QIcon, QFont
from PySide6.QtWidgets import (QApplication,QWidget,QFrame,QLabel,QPushButton,QHBoxLayout,QVBoxLayout,
    QScrollArea,QDialog,QFormLayout,QSpinBox,QDoubleSpinBox,QCheckBox,QLineEdit,QListWidget,
    QTabWidget,QInputDialog,QMessageBox,QSystemTrayIcon,QMenu,QDialogButtonBox)
from core import DATA, read, write, remote_update, TokenRejected
from credentials import AdminTokens, PREFIX, protect_config
from admin_dialog import AdminDialog
from slack_alerts import SlackAlerts, observations, EVENTS
from incidents import IncidentStore
from incident_dialog import IncidentDialog
from simulation import Simulation, title as scenario_title
from simulation_dialog import SimulationDialog
import connectivity
from slack_settings import SlackSettings
from updater import check_update as git_check
from version import VERSION
from viewmodel import LABELS,COLORS,rows,counts,health_state,local_date,console_checks,with_console_counts
from docking import Rect, top_position, horizontal_fraction

CONFIG=DATA/"settings.json"
STYLE="""
QWidget { font-family: Segoe UI; font-size: 12px; color: #e8edf4; }
QFrame#surface { background:#171d26; border:1px solid #38414e; border-radius:12px; }
QFrame#card { background:#202834; border:1px solid #303a47; border-radius:10px; }
QLabel#muted { color:#a3aebd; font-size:11px; }
QPushButton { background:transparent; color:#b7c3d3; border:1px solid transparent; border-radius:6px; padding:4px 7px; }
QPushButton:hover { background:#303b4b; color:white; }
QPushButton:checked { background:#344356; border:1px solid #8198b5; }
QPushButton#mini { padding:0; border:0; font-weight:600; }
QDialog,QMenu,QWidget#settingsPage { background:#171d26; }
QTabWidget::pane {border:1px solid #435063;}
QTabBar::tab {background:#202834; padding:7px 14px;}
QTabBar::tab:selected {background:#305e86;color:white;}
QPushButton:disabled {color:#8393a8;}
QPushButton#testSlack {background:#305e86;color:white;}
QLineEdit,QSpinBox,QDoubleSpinBox,QListWidget { background:#202834; border:1px solid #435063; padding:4px; }
QScrollArea { background:transparent; border:none; }
QScrollBar:vertical { background:#171d26; width:7px; }
QScrollBar::handle:vertical { background:#526174; border-radius:3px; min-height:20px; }
"""
def label(text="",muted=False,color=None):
    w=QLabel(str(text))
    w.setTextFormat(Qt.TextFormat.PlainText)
    if muted:w.setObjectName("muted")
    if color:w.setStyleSheet("color:"+color)
    return w
def button(text,fn,tip=None):
    w=QPushButton(text);w.clicked.connect(lambda checked=False:fn())
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if tip:w.setToolTip(tip)
    return w
def frame(name="card",horizontal=False):
    f=QFrame();f.setObjectName(name)
    l=QHBoxLayout(f) if horizontal else QVBoxLayout(f)
    l.setContentsMargins(9,7,9,7);l.setSpacing(5)
    return f,l
def icon():
    p=QPixmap(48,48);p.fill(Qt.GlobalColor.transparent)
    q=QPainter(p);q.setRenderHint(QPainter.RenderHint.Antialiasing);q.setBrush(QColor("#26384a"));q.setPen(Qt.PenStyle.NoPen)
    q.drawRoundedRect(2,2,44,44,9,9);q.setPen(QPen(QColor("#a9d8c6"),3))
    q.drawRoundedRect(12,15,24,20,5,5);q.drawLine(24,8,24,15);q.drawPoint(19,24);q.drawPoint(29,24);q.end()
    return QIcon(p)
class Monitor(QWidget):
    def __init__(self):
        super().__init__()
        saved=read(CONFIG,{}) or {}
        self.cfg={**DEFAULT,**saved}
        self.service=ServiceView(DATA)
        self.journal=IncidentStore(DATA/"incidents.sqlite3")
        self.slack=SlackAlerts(DATA/"slack-delivery.json", self.journal)
        self.simulation=Simulation(self.journal, self.notify)
        if not self.service.enabled:self.slack.configure(self.cfg.get("slack",{}))
        self.admin_tokens=AdminTokens(DATA/"admin-tokens")
        if self.cfg["mode"] in ("mini","compact","detail"):
            self.cfg["mode"]={"mini":"hyper","compact":"normal","detail":"panel"}[self.cfg["mode"]]
            if (self.cfg["mini_width"],self.cfg["mini_height"])==(420,48):
                self.cfg.update(mini_width=150,mini_height=24)
        if self.cfg["mode"] not in ("hyper","normal","panel"):self.cfg["mode"]="hyper"
        self.mode=self.cfg["mode"];self.temporary=False;self.filter="all";self.host_filter="all";self.expanded=set()
        self.console_seen={};self.remote_pending=set();self.remote_results={};self.records={};self.cache={};self.previous={};self.last="—";self.q=queue.Queue();self.busy=False
        self.update=None;self.update_busy=False;self.update_manual=False;self.update_error=None;self.update_checked=False;self.settings_update_widgets=None;self.next_poll=0;self.drag=None;self.drag_moved=False;self.exiting=False;self.dialog_open=False
        self.setWindowTitle("Hermes Monitor "+VERSION);self.setWindowIcon(icon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.layout_root=QVBoxLayout(self);self.layout_root.setContentsMargins(0,0,0,0)
        self.set_flags()
        import re
        m=re.fullmatch(r"([+-]\d+)([+-]\d+)",str(self.cfg["position"]))
        if m:self.move(int(m[1]),int(m[2]))
        self.tray=QSystemTrayIcon(icon(),self);self.tray.setToolTip("Hermes Monitor "+VERSION)
        menu=QMenu(self)
        menu.addAction("Afficher / masquer",self.toggle_visibility)
        for k,t in (("hyper","Hyperréduit"),("normal","Bandeau texte"),("panel","Panneau permanent")):
            menu.addAction(t,lambda k=k:self.set_mode(k))
        menu.addSeparator();menu.addAction("Ancrer en haut automatiquement",self.enable_dock);menu.addAction("Actualiser",self.refresh);menu.addAction("Paramètres",self.settings)
        menu.addAction("Incidents et maintenance",self.open_incidents)
        menu.addAction("Simuler un incident",lambda:self.open_simulation())
        menu.addAction("Mise à jour",lambda:self.check_update(True));menu.addAction("Quitter",self.quit_app)
        self.tray.setContextMenu(menu);self.tray.activated.connect(lambda reason:self.toggle_visibility() if reason==QSystemTrayIcon.ActivationReason.Trigger else None);self.tray.show()
        self.hover_timer=QTimer(self);self.hover_timer.setSingleShot(True);self.hover_timer.timeout.connect(self.hover_expand)
        self.collapse_timer=QTimer(self);self.collapse_timer.setSingleShot(True);self.collapse_timer.timeout.connect(self.collapse)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(200)
        self.release_timer=QTimer(self);self.release_timer.timeout.connect(self.check_update);self.release_timer.start(6*3600*1000)
        if any(h.get("token") and not h["token"].startswith(PREFIX) for h in self.cfg["hosts"]):
            self.save_credentials()
        QTimer.singleShot(1000,self.check_update)
        self.render()
        if not any(s.availableGeometry().contains(self.pos()) for s in QApplication.screens()):
            self.move(QApplication.primaryScreen().availableGeometry().topLeft()+QPoint(40,40))
        if not self.cfg["dock_screen"]:
            screen=QApplication.screenAt(self.pos()) or QApplication.primaryScreen()
            if screen:self.cfg["dock_screen"]=screen.name()
        app=QApplication.instance()
        for screen in app.screens():self.watch_screen(screen)
        app.screenAdded.connect(self.watch_screen)
        app.screenRemoved.connect(lambda _:QTimer.singleShot(0,self,self.dock_top))
        QTimer.singleShot(0,self,self.dock_top)
    def watch_screen(self,screen):
        screen.availableGeometryChanged.connect(lambda _:self.dock_top())
    def enable_dock(self):
        screen=QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        if screen:self.cfg["dock_screen"]=screen.name()
        self.cfg["auto_dock"]=True;self.dock_top();self.save()
    def dock_top(self):
        if not self.cfg["auto_dock"] or self.dialog_open or self.drag is not None or self.exiting:return
        screen=next((s for s in QApplication.screens() if s.name()==self.cfg["dock_screen"]),None) or QApplication.primaryScreen()
        if screen is None:return
        q=screen.availableGeometry()
        target=top_position(Rect(q.x(),q.y(),q.width(),q.height()),self.width(),self.cfg["dock_fraction"])
        if (self.x(),self.y())!=target:self.move(*target)
    def set_flags(self):
        flags=Qt.WindowType.FramelessWindowHint|Qt.WindowType.Tool
        if self.cfg["always_on_top"]:flags|=Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags);self.setWindowOpacity(float(self.cfg["opacity"]))
    def save(self):
        self.cfg["position"]=f"{self.x():+d}{self.y():+d}"
        self.save_credentials()
    def save_credentials(self):
        try:
            self.cfg["hosts"]=[protect_config(host) for host in self.cfg["hosts"]]
            write(CONFIG,self.cfg)
        except (OSError, ValueError):
            self.notify("Hermes Monitor","Enregistrement impossible. Vérifie le profil Windows.")
    def toggle_visibility(self):
        if self.isVisible():self.save();self.hide()
        else:self.show();self.dock_top();self.raise_()
    def closeEvent(self,event):
        if self.exiting:
            self.timer.stop()
            self.journal.db.close()
            event.accept()
        else:self.save();self.hide();event.ignore()
    def quit_app(self, *, update_confirmed=False):
        if not update_confirmed and self.simulation.running and self.message("Simulation en cours",
                "Quitter interrompra le test et les envois restants. Quitter maintenant ?",
                QMessageBox.Icon.Question)!=QMessageBox.StandardButton.Yes:return
        self.save();self.exiting=True;self.tray.hide();QApplication.quit()
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.drag=event.globalPosition().toPoint()-self.pos();self.drag_moved=False
    def mouseMoveEvent(self,event):
        if self.drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            target=event.globalPosition().toPoint()-self.drag
            if (target-self.pos()).manhattanLength()>0:
                self.drag_moved=True;self.move(target)
    def mouseReleaseEvent(self,event):
        if self.drag is not None:
            self.drag=None
            if self.drag_moved and self.cfg["auto_dock"]:
                screen=QApplication.screenAt(event.globalPosition().toPoint()) or QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
                if screen:
                    q=screen.availableGeometry()
                    self.cfg["dock_screen"]=screen.name()
                    self.cfg["dock_fraction"]=horizontal_fraction(Rect(q.x(),q.y(),q.width(),q.height()),self.x()+self.width()/2)
                self.dock_top()
            self.drag_moved=False;self.save()
    def enterEvent(self,event):
        self.collapse_timer.stop()
        if self.mode=="hyper" and self.cfg["hover"]:self.hover_timer.start(350)
        super().enterEvent(event)
    def leaveEvent(self,event):
        self.hover_timer.stop()
        if self.temporary and self.cfg["collapse"]:self.collapse_timer.start(650)
        super().leaveEvent(event)
    def hover_expand(self):
        if self.mode=="hyper" and self.underMouse():
            self.mode="normal";self.temporary=True;self.render()
    def collapse(self):
        if self.temporary and not self.underMouse() and not self.dialog_open:
            self.mode=self.cfg["mode"];self.temporary=False;self.render()
    def set_mode(self,mode):
        self.mode=mode;self.cfg["mode"]=mode;self.temporary=False;self.save();self.render()
    def select(self,k):
        self.filter=k if self.filter!=k else "all";self.mode="panel";self.temporary=self.cfg["mode"]!="panel";self.render()
    def host_select(self,h):
        self.host_filter=h if self.host_filter!=h else "all";self.render()
    def toggle_agent(self,key):
        if key in self.expanded:self.expanded.remove(key)
        else:self.expanded.add(key)
        self.render()
    def clear(self):
        while self.layout_root.count():
            item=self.layout_root.takeAt(0)
            if item.widget():item.widget().hide();item.widget().deleteLater()
    def render(self):
        scroll_pos=self.agent_scroll.verticalScrollBar().value() if getattr(self,"agent_scroll",None) is not None else 0
        old_size=self.size()
        self.agent_scroll=None;self.clear()
        items=rows(self.records,self.cache);checks=console_checks(self.records,self.cfg);nums=with_console_counts(items,checks)
        expected=int(bool(self.cfg["local"]))+len(self.cfg["hosts"])
        health=health_state(self.records,expected);connected=sum("data" in r for r in self.records.values())
        if self.service.stale:health="error"
        surface,l=frame("surface",self.mode!="panel");self.layout_root.addWidget(surface)
        if self.mode=="hyper":
            l.setContentsMargins(4,1,4,1);l.setSpacing(2)
            brand=button("T" if self.simulation.running else "",lambda:self.set_mode("panel"),
                         "[TEST] Simulation en cours" if self.simulation.running else "Hermes Monitor")
            if not self.simulation.running:brand.setIcon(icon())
            brand.setObjectName("mini");brand.setFixedWidth(20);l.addWidget(brand)
            for k,name in LABELS.items():
                if k=="idle":continue
                b=button(str(nums[k]),lambda k=k:self.select(k),name+" : "+str(nums[k])+" (agents + anomalies console)");b.setObjectName("mini")
                b.setStyleSheet("color:"+(COLORS[k] if nums[k] else "#59616d")+";font-size:"+str(self.cfg["mini_font"])+"px;")
                b.setMinimumWidth(15);l.addWidget(b,1)
            dot=button("●",lambda:self.set_mode("panel"),f"Hôtes connectés : {connected}/{expected} · contrôle {self.last}")
            dot.setObjectName("mini");dot.setStyleSheet("color:"+COLORS[health]);dot.setFixedWidth(15);l.addWidget(dot)
            self.setFixedSize(max(110,int(self.cfg["mini_width"])),max(20,int(self.cfg["mini_height"])))
            if self.size()!=old_size and self.isVisible():self.dock_top()
            return
        if self.mode=="normal":
            l.setContentsMargins(7,3,7,3)
            b=button("[TEST]" if self.simulation.running else "H",lambda:self.set_mode("panel"));l.addWidget(b)
            for k,name in LABELS.items():
                if k=="idle":continue
                b=button(f"{nums[k]} {name.lower()}",lambda k=k:self.select(k));b.setStyleSheet("color:"+(COLORS[k] if nums[k] else "#59616d"));l.addWidget(b)
            l.addWidget(label(f"● {connected}/{expected}",color=COLORS[health]));l.addWidget(label(self.last,True))
            l.addWidget(button("⌄",lambda:self.set_mode("panel")));l.addWidget(button("−",lambda:self.set_mode("hyper")))
            self.setFixedSize(max(460,surface.sizeHint().width()),38)
            if self.size()!=old_size and self.isVisible():self.dock_top()
            return
        header=QHBoxLayout();header.addWidget(label("HERMES MONITOR  v"+VERSION,color="#a9d8c6"));header.addStretch()
        count=len(self.journal.active)
        ib=button(f"Incidents ({count})" if count else "Incidents",self.open_incidents,"Historique, disponibilité et maintenance")
        if count:ib.setStyleSheet("color:"+COLORS["warning"])
        header.addWidget(ib)
        for text,fn,tip in (("↻",self.refresh,"Actualiser"),("⚙",self.settings,"Paramètres"),("⌃",lambda:self.set_mode("normal"),"Bandeau"),("−",lambda:self.set_mode("hyper"),"Hyperréduit")):
            header.addWidget(button(text,fn,tip))
        l.addLayout(header)
        if self.simulation.running:
            run=self.simulation
            text=scenario_title(run.host,run.event) if run.active else "Rétabli · envoi en cours"
            test=button(f"[TEST] {run.host[:22]} · {text}",self.open_simulation,"Voir ou rétablir la simulation")
            test.setStyleSheet("background:#293647;color:#ffabae;")
            l.addWidget(test)
        filters=QHBoxLayout()
        for k,name in LABELS.items():
            b=button(f"{nums[k]}  {name if k!='idle' else 'N/S'}",lambda k=k:self.select(k));b.setToolTip(name+" — agents et anomalies console");b.setCheckable(True);b.setChecked(self.filter==k);b.setStyleSheet("color:"+COLORS[k]);filters.addWidget(b)
        l.addLayout(filters)
        if self.service.enabled:
            l.addWidget(label(self.service.label(),color=COLORS["error" if self.service.stale else "ok"]))
        if self.slack.error:
            warning=label("Slack · "+self.slack.error,color=COLORS["warning"])
            warning.setWordWrap(True);l.addWidget(warning)
        if self.update:l.addWidget(button("Nouvelle version "+self.update[0]+" — Mettre à jour",self.open_update))
        l.addWidget(label(f"INFRASTRUCTURE · {connected}/{expected} hôtes connectés",True))
        for h,r in self.records.items():
            d=r.get("data") or self.cache.get(h,{})
            stale="error" in r
            line=f"{h} · {'Hors ligne' if stale else 'Connecté'}"
            if d and not stale:line+=f" · CPU {d.get('cpu','?')}% · RAM {d.get('ram','?')}%"
            if not stale and not d.get("hermes_found"):line+=" · Aucun profil détecté"
            if not stale and d.get("proxy") in ("error","unreachable"):line+=" · Service HTTP local inaccessible"
            b=button(line,lambda h=h:self.host_select(h));b.setCheckable(True);b.setChecked(self.host_filter==h);b.setStyleSheet("color:"+COLORS["error" if stale else "ok"])
            if stale:b.setToolTip(r["error"])
            l.addWidget(b)
            network=connectivity.summary(d) if not stale else ""
            paused=self.journal.muted(h)
            if paused or network:
                failed=any(d.get(k)=="error" for k in ("internet","dns"))
                note=("Maintenance  ·  " if paused else "")+network
                l.addWidget(label(note.rstrip(" ·"),color=COLORS["warning" if paused or failed else "ok"]))
            check=checks.get(h)
            if check:
                text=check["text"]
                seen=self.console_seen.get(h)
                if seen and seen[0]==check["state"]:text+=" · observé depuis "+seen[1]
                w=label("Console : "+text,color=COLORS[check["level"]]);w.setWordWrap(True);l.addWidget(w)
            if h!="LOCAL" and d:
                update_info=d.get("remote_update") or {}
                state=update_info.get("state","idle")
                text=("Service VM v" if d.get("service_mode") else "Collecteur v")+str(d.get("version","?"))
                if h in self.remote_pending:text+=" · Demande en cours"
                elif update_info.get("action")=="restart":
                    text+=" · "+{"success":"Tâche de redémarrage lancée","failed":"Échec du redémarrage"}.get(state,"Redémarrage en cours")
                elif state in ("queued","running"):text+=" · Mise à jour en cours"
                elif state=="success":text+=" · Dernière mise à jour terminée"
                elif state=="failed":text+=" · Échec de la dernière mise à jour"
                if h in self.remote_results:text+=" · "+self.remote_results[h]
                line_row=QHBoxLayout()
                w=label(text,True);w.setWordWrap(True);line_row.addWidget(w,1)
                if d.get("remote_update_enabled") and not stale:
                    if "diagnostics" in d.get("admin_capabilities",[]):
                        admin=button("Administrer",lambda h=h:self.administer(h))
                        admin.setEnabled(h not in self.remote_pending and state not in ("queued","running"))
                        line_row.addWidget(admin)
                    ub=button("Mettre à jour",lambda h=h:self.update_collector(h))
                    ub.setEnabled(h not in self.remote_pending and state not in ("queued","running"));line_row.addWidget(ub)
                else:
                    line_row.addWidget(label("Hors ligne" if stale else "MAJ distante non activée",True))
                l.addLayout(line_row)
        for h,check in checks.items():
            if h not in self.records:
                w=label(h+" · "+check["text"],color=COLORS[check["level"]]);w.setWordWrap(True);l.addWidget(w)
        head=QHBoxLayout();head.addWidget(label("AGENTS",True));head.addStretch()
        if self.filter!="all" or self.host_filter!="all":
            head.addWidget(button("Tous",self.clear_filters))
        l.addLayout(head)
        scroll=QScrollArea();scroll.setWidgetResizable(True);self.agent_scroll=scroll
        body=QWidget();body.setObjectName("settingsPage");bl=QVBoxLayout(body);bl.setContentsMargins(0,0,0,0);bl.setSpacing(5)
        shown=[r for r in items if (self.filter=="all" or r["level"]==self.filter) and (self.host_filter=="all" or r["host"]==self.host_filter)]
        for r in shown:
            a=r["agent"];key=(r["host"],a["name"]);color=COLORS[r["level"]]
            card,cl=frame();b=button(f"{a['name']}  ·  {LABELS[r['level']]}  {'⌃' if key in self.expanded else '⌄'}",lambda key=key:self.toggle_agent(key));b.setStyleSheet("color:"+color+";text-align:left;font-weight:600;");cl.addWidget(b)
            cl.addWidget(label(r["host"]+" · "+("Données obsolètes" if r["stale"] else "Gateway désactivé" if a["gateway"]=="disabled" else a["gateway"])+" · "+str(len(a["jobs"]))+" cron(s)",True))
            if key in self.expanded:
                if r["stale"]:cl.addWidget(label("Dernier instantané : "+str(r["checked_at"]),True))
                cl.addWidget(label("Gateway : "+a["gateway"]+(" (partagé)" if a["shared"] else "")))
                activity=("non détaillée (gateway partagé)" if a["shared"] else "inconnue") if a["active"] is None else str(a["active"])
                cl.addWidget(label("Activité : "+activity))
                if r["level"]=="idle":
                    w=label("Contrôles désactivés ou aucune tâche observée." if a["gateway"]=="disabled" else "Aucun gateway ni cron observé. Profil potentiellement utilisé à la demande ; disponibilité non vérifiée.",True);w.setWordWrap(True);cl.addWidget(w)
                for platform in a.get("platforms",[]):
                    issue=platform.get("needs_attention") or platform.get("state") in ("fatal","error","failed","degraded")
                    line=platform["name"]+" · "+platform["state"]
                    if platform.get("error_code"):line+=" · "+platform["error_code"]
                    w=label(line,color=COLORS["warning"] if issue else "#c4cfdd");w.setWordWrap(True);cl.addWidget(w)
                if not a["cron_readable"]:cl.addWidget(label("Cron illisible",color=COLORS["warning"]))
                for j in a["jobs"]:
                    err=j["enabled"] and (j["overdue"] or j["last_status"] in ("failed","error","delivery_failed","timeout"))
                    cl.addWidget(label(j["name"]+" · "+("En retard" if j["overdue"] else j["state"]),color=COLORS["error"] if err and not r["stale"] else "#c4cfdd"))
                    w=label("Dernier : "+local_date(j["last_run_at"])+" "+j["last_status"]+"\nProchain : "+local_date(j["next_run_at"]),True);w.setWordWrap(True);cl.addWidget(w)
            bl.addWidget(card)
        if not shown:bl.addWidget(label("Aucun agent correspondant." if self.records else "Collecte en cours…",True))
        bl.addStretch();scroll.setWidget(body);l.addWidget(scroll,1)
        QTimer.singleShot(0,lambda s=scroll,p=scroll_pos:s.verticalScrollBar().setValue(p) if self.agent_scroll is s else None)
        l.addWidget(label("● Dernier contrôle "+self.last+" · "+str(connected)+"/"+str(expected)+" hôtes",color=COLORS[health]))
        self.setFixedSize(460,620)
        if self.size()!=old_size and self.isVisible():self.dock_top()
    def admin_login(self, host, refused=False):
        cached = self.admin_tokens.lookup(host)
        if cached and not refused:
            return cached, None
        dlg = QDialog(self)
        dlg.setWindowTitle("Accès administrateur — " + host["name"])
        layout = QVBoxLayout(dlg)
        if refused:
            layout.addWidget(label("Token refusé. Saisis le nouveau token.", color=COLORS["error"]))
        layout.addWidget(label("Token de mise à jour et d’administration"))
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setMaxLength(512)
        layout.addWidget(edit)
        remember = QCheckBox("Mémoriser sur ce PC")
        layout.addWidget(remember)
        hint = label("", True)
        def explain():
            hint.setText("Chiffré pour ton compte Windows, uniquement pour ce collecteur."
                         if remember.isChecked() else "Utilisé jusqu’à la fermeture d’Hermes Monitor.")
        remember.toggled.connect(explain)
        explain()
        layout.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok = bb.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(False)
        edit.textChanged.connect(lambda value: ok.setEnabled(bool(value.strip())))
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        layout.addWidget(bb)
        edit.setFocus()
        try:
            if self.exec_foreground(dlg) == QDialog.DialogCode.Accepted:
                return edit.text().strip(), remember.isChecked()
            return "", None
        finally:
            edit.clear()
            dlg.deleteLater()

    def forget_admin(self, host, parent=None):
        try:
            self.admin_tokens.forget(host)
        except OSError:
            self.message("Accès administrateur", "Impossible d’effacer le token sur ce PC.",
                         QMessageBox.Icon.Warning, parent)
            return False
        return True

    def remember_admin(self, host, token, persist, parent=None):
        if persist is None:
            return
        try:
            self.admin_tokens.remember(host, token, persist)
        except (ValueError, OSError):
            self.message("Accès administrateur", "Accès autorisé, mais la mémorisation sur ce PC a échoué.",
                         QMessageBox.Icon.Warning, parent)

    def administer(self, name):
        host = next((h for h in self.cfg["hosts"] if h["name"]==name), None)
        if not host or self.dialog_open or name in self.remote_pending:
            return
        refused = False
        while True:
            token, persist = self.admin_login(host, refused)
            if not token:
                return
            dlg = AdminDialog(self, host, token)
            dlg.authenticated.connect(lambda: self.remember_admin(host, dlg.token, persist, dlg))
            try:
                result = self.exec_foreground(dlg)
            finally:
                dlg.cleanup()
                dlg.deleteLater()
                self.refresh()
            if result != AdminDialog.AUTH_REFUSED or not self.forget_admin(host):
                return
            refused = True

    def update_collector(self,name):
        if name in self.remote_pending or self.dialog_open:return
        host=next((h for h in self.cfg["hosts"] if h["name"]==name),None)
        if not host:return
        if self.message("Mise à jour du collecteur","Mettre à jour "+name+" depuis GitHub et redémarrer son collecteur ? Les agents Hermes ne sont pas redémarrés.",QMessageBox.Icon.Question)!=QMessageBox.StandardButton.Yes:return
        token,persist=self.admin_login(host)
        if not token:return
        self.remote_pending.add(name);self.remote_results.pop(name,None);self.render()
        def worker():
            try:
                remote_update(host["url"],token,host["pin"])
                self.q.put(("collector_update",(host,"Demande acceptée",token,persist)))
            except TokenRejected:
                self.q.put(("collector_update",(host,"Token refusé. Relance la mise à jour pour le remplacer.",None,None)))
            except Exception as e:
                reason=str(e) if isinstance(e,ValueError) and str(e).startswith(("Collector HTTP ", "TLS fingerprint")) else "Vérifie la connexion et le token"
                self.q.put(("collector_update",(host,"Échec : "+reason,"",None)))
        threading.Thread(target=worker,daemon=True).start()
    def clear_filters(self):
        self.filter=self.host_filter="all";self.render()
    def refresh(self):
        self.next_poll=0
        self.service.refresh()
    def notify(self,title,msg):
        if self.cfg["notifications"] and self.tray.supportsMessages():self.tray.showMessage(title,msg,QSystemTrayIcon.MessageIcon.Information,5000)
    def open_simulation(self,host=None,parent=None):
        if self.dialog_open and parent is None:return
        dialog=SimulationDialog(self,parent or self,host)
        try:self.exec_foreground(dialog)
        finally:
            dialog.timer.stop()
            dialog.deleteLater()
            if not self.dialog_open:self.render()
    def open_incidents(self):
        if self.dialog_open:return
        hosts=(["LOCAL"] if self.cfg["local"] else [])+[h["name"] for h in self.cfg["hosts"]]
        dlg=IncidentDialog(self,self.journal,hosts)
        try:self.exec_foreground(dlg)
        finally:
            dlg.timer.stop()
            dlg.deleteLater()
            self.refresh()
            self.render()
    def alerts(self,managed=False):
        if managed:
            self.journal.reload()
        else:
            self.journal.observe(self.records,self.cfg)
            self.slack.observe(self.records,self.cfg)
        checks=console_checks(self.records,self.cfg)
        for host,check in checks.items():
            previous=self.console_seen.get(host)
            if not previous or previous[0]!=check["state"]:
                self.console_seen[host]=(check["state"],time.strftime("%d/%m %H:%M:%S"))
        self.console_seen={h:v for h,v in self.console_seen.items() if h in checks}
        # Retain problems during inconclusive readings. Only a positive observation resolves one.
        for host,event,problem,detail in observations(self.records,self.cfg):
            pair=(host,event)
            if event=="console" and not checks[host]["notify"]:continue
            if self.journal.muted(host):
                if not problem:self.previous.pop(pair,None)
                continue
            if problem:
                text=detail or EVENTS[event][0]
                if self.previous.get(pair)!=text and pair not in self.journal.acked:
                    self.notify("Hermes Monitor",host+" — "+text)
                self.previous[pair]=text
            elif self.previous.pop(pair,None):
                text="Collecte locale rétablie" if pair==("LOCAL","offline") else EVENTS[event][1]
                self.notify("Hermes Monitor",host+" — "+text)
        self.previous={pair:v for pair,v in self.previous.items() if pair in self.journal.active}
    def consume(self,records,when,managed):
        self.records=records
        self.last=time.strftime("%H:%M:%S",time.localtime(when))
        for h,r in records.items():
            if "data" in r:self.cache[h]=r["data"]
        self.cache={h:d for h,d in self.cache.items() if h in records}
        self.alerts(managed)
        if not self.dialog_open:self.render()

    def poll_service(self):
        view=self.service
        old=(view.enabled,view.stale,view.error)
        sample=view.poll()
        if old[0] and not view.enabled:
            self.slack=SlackAlerts(DATA/"slack-delivery.json",self.journal)
            self.journal.reload()
            self.journal.last.clear()
            self.next_poll=0
        if view.enabled:
            if view.stale and self.records:
                self.records={}
                self.last="—"
            if view.error!=self.slack.error and view.error:
                self.notify("Hermes Monitor",view.error)
            self.slack.error=view.error
            if sample:
                self.consume(sample["records"],sample["sampled"],True)
                return
        if old!=(view.enabled,view.stale,view.error) and not self.dialog_open:self.render()

    def tick(self):
        self.poll_service()
        if self.simulation.running:
            active=self.simulation.active
            self.simulation.tick(self.cfg)
            if not self.dialog_open and (active!=self.simulation.active or not self.simulation.running):
                self.render()
        prior=self.slack.error
        if self.slack.finish() and self.slack.error!=prior:
            if self.slack.error:self.notify("Hermes Monitor · Slack",self.slack.error)
            if not self.dialog_open:self.render()
        while True:
            try:kind,val=self.q.get_nowait()
            except queue.Empty:break
            if kind=="data":
                self.busy=False
                if not self.service.enabled:
                    self.next_poll=time.monotonic()+max(10,int(self.cfg["interval"]))
                    self.consume(val,time.time(),False)
            elif kind=="slack_test":
                self.journal.delivered([("LOCAL","test","Test")],val)
            elif kind=="collector_update":
                host,msg,token,persist=val
                name=host["name"]
                self.remote_pending.discard(name)
                if not any(self.admin_tokens.key(h)==self.admin_tokens.key(host) for h in self.cfg["hosts"]):
                    continue
                if token is None:
                    self.forget_admin(host)
                elif token:
                    self.remember_admin(host,token,persist)
                self.remote_results[name]=msg
                self.refresh()
                if not self.dialog_open:self.render()
            elif kind=="update":
                self.update_busy=False;old=self.update;self.update=val[0]
                self.update_checked=True;self.update_error=None
                manual=self.update_manual;self.update_manual=False
                self.sync_update_widgets()
                if not self.dialog_open:self.render()
                if self.update and self.update!=old:self.notify("Hermes Monitor","Version "+self.update[0]+" disponible")
                if manual and not self.dialog_open:
                    if self.update:self.open_update()
                    else:self.message("Mise à jour","Dernière version installée.")
            elif kind=="update_error":
                self.update_busy=False;self.update_error=val[0];self.update_checked=True
                manual=self.update_manual;self.update_manual=False
                self.sync_update_widgets()
                if manual and not self.dialog_open:self.message("Mise à jour",val[0],QMessageBox.Icon.Warning)
        if not self.service.enabled and not self.busy and time.monotonic()>=self.next_poll:
            self.busy=True;cfg=json.loads(json.dumps(self.cfg))
            def worker():
                try:r=fetch_all(cfg)
                except Exception as e:r={"LOCAL":{"error":type(e).__name__}}
                self.q.put(("data",r))
            threading.Thread(target=worker,daemon=True).start()
    def sync_update_widgets(self):
        if self.settings_update_widgets is None:return
        status,check,install=self.settings_update_widgets
        check.setEnabled(not self.update_busy)
        install.setEnabled(not self.update_busy and self.update is not None and not self.update_error)
        if self.update_busy:status.setText("Recherche sur GitHub en cours…")
        elif self.update_error:status.setText("Échec de la vérification : "+self.update_error)
        elif self.update:status.setText("Nouvelle version disponible : "+self.update[0])
        elif self.update_checked:status.setText("Dernière version installée.")
        else:status.setText("Version installée : "+VERSION)
    def check_update(self,manual=False):
        if manual and not self.dialog_open and self.update and not self.update_error and not self.update_busy:
            self.open_update();return
        if manual:self.update_manual=True
        if self.update_busy:
            self.sync_update_widgets();return
        self.update_busy=True;self.update_error=None
        self.sync_update_widgets()
        def worker():
            try:self.q.put(("update",(git_check(),manual)))
            except Exception as e:self.q.put(("update_error",(str(e),manual)))
        threading.Thread(target=worker,daemon=True).start()
    def exec_foreground(self,dialog):
        """Keep modal children above the frameless always-on-top monitor."""
        previous=self.dialog_open
        self.dialog_open=True
        self.hover_timer.stop();self.collapse_timer.stop()
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,bool(self.cfg["always_on_top"]))
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.show();dialog.raise_();dialog.activateWindow()
        def focus():
            if dialog.isVisible():
                dialog.raise_();dialog.activateWindow()
        QTimer.singleShot(0,dialog,focus)
        try:
            return dialog.exec()
        finally:
            self.dialog_open=previous
            if not previous and self.temporary and self.cfg["collapse"]:
                self.collapse_timer.start(650)
    def message(self,title,text,kind=QMessageBox.Icon.Information,parent=None):
        # Use a regular Qt dialog: QMessageBox may drop the topmost hint
        # while showing its native window, even after setWindowFlag().
        box=QDialog(parent if parent is not None else self)
        box.setWindowTitle(title);box.setMinimumWidth(320)
        layout=QVBoxLayout(box)
        body=label(text);body.setWordWrap(True);layout.addWidget(body)
        question=kind==QMessageBox.Icon.Question
        buttons=QDialogButtonBox((QDialogButtonBox.StandardButton.Yes|QDialogButtonBox.StandardButton.No) if question else QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(box.accept);buttons.rejected.connect(box.reject);layout.addWidget(buttons)
        default=buttons.button(QDialogButtonBox.StandardButton.No if question else QDialogButtonBox.StandardButton.Ok)
        default.setDefault(True);default.setFocus()
        accepted=self.exec_foreground(box)==QDialog.DialogCode.Accepted
        if question:return QMessageBox.StandardButton.Yes if accepted else QMessageBox.StandardButton.No
        return QMessageBox.StandardButton.Ok
    def input_text(self,parent,title,text,mode):
        dlg=QInputDialog(parent);dlg.setWindowTitle(title);dlg.setLabelText(text)
        dlg.setTextEchoMode(mode)
        accepted=self.exec_foreground(dlg)==QDialog.DialogCode.Accepted
        value=dlg.textValue()
        dlg.setTextValue("")
        dlg.deleteLater()
        return value,accepted
    def open_update(self):
        if not self.update or self.dialog_open:return
        warning="Le redémarrage interrompra la simulation en cours. " if self.simulation.running else ""
        if self.message("Mise à jour",warning+"Installer "+self.update[0]+" et redémarrer ?",QMessageBox.Icon.Question)!=QMessageBox.StandardButton.Yes:return
        try:
            self.save();root=Path(__file__).resolve().parent
            python=Path(sys.executable).with_name("python.exe")
            if not python.is_file():raise RuntimeError("Python console introuvable")
            subprocess.Popen([str(python),str(root/"updater.py"),"--wait-pid",str(os.getpid()),"--restart"],cwd=str(root),creationflags=getattr(subprocess,"CREATE_NEW_CONSOLE",0))
        except Exception as e:self.message("Mise à jour",str(e),QMessageBox.Icon.Warning);return
        self.quit_app(update_confirmed=True)
    def settings(self):
        if self.dialog_open:return
        self.dialog_open=True;self.collapse_timer.stop();self.hover_timer.stop()
        dlg=QDialog(self);dlg.setWindowTitle("Paramètres Hermes Monitor");dlg.setMinimumWidth(460)
        dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,bool(self.cfg["always_on_top"]))
        outer=QVBoxLayout(dlg)
        tabs=QTabWidget();outer.addWidget(tabs)
        general=QWidget()
        slack=SlackSettings(self.cfg.get("slack",{}),self.slack.error,self.q)
        for page,title in ((general,"Général"),(slack,"Notifications Slack")):
            page.setObjectName("settingsPage")
            scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(page)
            tabs.addTab(scroll,title)
        dlg.resize(560,min(720,self.screen().availableGeometry().height()-60))
        layout=QVBoxLayout(general)
        layout.addWidget(label(self.service.label(),color=COLORS["warning" if self.service.stale else "ok"]))
        form=QFormLayout();layout.addLayout(form);widgets={}
        layout.setSpacing(4);form.setVerticalSpacing(4)
        for k,t,lo,hi in (("mini_width","Largeur hyperréduite",110,1200),("mini_height","Hauteur hyperréduite",20,80),("mini_font","Taille police",8,22),("interval","Fréquence (secondes)",10,600),("proxy_port","Port HTTP /health (0 = désactivé)",0,65535)):
            w=QSpinBox();w.setRange(lo,hi);w.setValue(int(self.cfg[k]));form.addRow(t,w);widgets[k]=w
        w=QDoubleSpinBox();w.setRange(.4,1);w.setSingleStep(.05);w.setValue(float(self.cfg["opacity"]));form.addRow("Opacité",w);widgets["opacity"]=w
        w=QLineEdit(self.cfg["home"]);form.addRow("Répertoire Hermes local",w);widgets["home"]=w
        for k,t in (("local","Surveiller ce PC"),("check_internet","LOCAL : Internet (TCP 443 vers 1.1.1.1 ou 1.0.0.1)"),("check_dns","LOCAL : DNS (github.com ou slack.com)"),("require_local_console","LOCAL : exiger une console active et déverrouillée"),("local_console_notify","LOCAL : notifier les changements de console"),("auto_dock","Ancrage fixe en haut (déplacement horizontal libre)"),("always_on_top","Toujours au premier plan"),("notifications","Notifications Windows"),("hover","Déployer au survol"),("collapse","Réduction automatique")):
            w=QCheckBox(t);w.setChecked(self.cfg[k]);form.addRow(w);widgets[k]=w
        hosts=[dict(h) for h in self.cfg["hosts"]];lb=QListWidget();layout.addWidget(label("Collecteurs distants (HTTPS)",True));layout.addWidget(lb)
        lb.setMaximumHeight(78)
        def sync_machines():
            slack.sync_hosts((["LOCAL"] if widgets["local"].isChecked() else [])+[h["name"] for h in hosts])
        widgets["local"].toggled.connect(sync_machines)
        def draw():
            sync_machines()
            lb.clear()
            for h in hosts:lb.addItem(h["name"]+" — "+h["url"]+(" · console requise" if h.get("require_console") else ""))
        def add():
            values=[]
            for title,mode in (("Nom unique",QLineEdit.EchoMode.Normal),("URL HTTPS",QLineEdit.EchoMode.Normal),("Token",QLineEdit.EchoMode.Password),("Empreinte TLS SHA256",QLineEdit.EchoMode.Normal)):
                v,ok=self.input_text(dlg,"Collecteur",title,mode)
                if not ok or not v.strip():return
                values.append(v.strip())
            name,url,token,pin=values
            if name=="LOCAL" or "/" in name or any(h["name"]==name for h in hosts):
                self.message("Collecteur","Nom invalide ou déjà utilisé",QMessageBox.Icon.Warning,parent=dlg);return
            hosts.append(dict(name=name,url=url,token=token,pin=pin));draw()
        def edit_console():
            index=lb.currentRow()
            if index<0:return
            h=hosts[index]
            d=QDialog(dlg);d.setWindowTitle("Surveillance Windows — "+h["name"])
            v=QVBoxLayout(d)
            required=QCheckBox("Exiger la console active, le compte attendu et le bureau déverrouillé")
            required.setChecked(bool(h.get("require_console")));v.addWidget(required)
            notify=QCheckBox("Notifier les anomalies et le retour à la normale")
            notify.setChecked(h.get("console_notify",True));v.addWidget(notify)
            note=label("Compte attendu : compte Windows qui exécute le collecteur.",True);note.setWordWrap(True);v.addWidget(note)
            bb=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
            bb.accepted.connect(d.accept);bb.rejected.connect(d.reject);v.addWidget(bb)
            if self.exec_foreground(d)==QDialog.DialogCode.Accepted:
                h["require_console"]=required.isChecked();h["console_notify"]=notify.isChecked();draw();lb.setCurrentRow(index)
        def forget():
            index=lb.currentRow()
            if index<0:return
            h=hosts[index]
            if self.forget_admin(h,dlg):
                sync_forget()
        def sync_forget():
            i=lb.currentRow()
            forget_button.setEnabled(i>=0 and hosts[i]["name"] not in self.remote_pending
                                     and self.admin_tokens.contains(hosts[i]))
        forget_button=button("Oublier le token admin",forget,"Efface immédiatement l’accès administrateur sur ce PC. La supervision reste active.")
        forget_button.setEnabled(False)
        lb.currentRowChanged.connect(sync_forget)
        def remove():
            if lb.currentRow()>=0:hosts.pop(lb.currentRow());draw()
        draw();r=QHBoxLayout();r.addWidget(button("Ajouter",add));r.addWidget(button("Console Windows",edit_console));r.addWidget(forget_button);r.addWidget(button("Supprimer",remove));layout.addLayout(r)
        layout.addWidget(label("MISES À JOUR",True))
        status=label("",True);status.setWordWrap(True);layout.addWidget(status)
        update_row=QHBoxLayout()
        check=button("Vérifier les mises à jour",lambda:self.check_update(True));update_row.addWidget(check)
        install_requested=False
        def request_install():
            save_dialog(True)
        install=button("Mettre à jour et redémarrer",request_install);update_row.addWidget(install)
        layout.addLayout(update_row)
        self.settings_update_widgets=(status,check,install);self.sync_update_widgets()
        def save_dialog(install_after=False):
            nonlocal install_requested
            try:
                options=slack.settings()
            except ValueError as exc:
                tabs.setCurrentIndex(1)
                slack.status.setText(str(exc))
                return
            # Validate and persist all fields before enabling outbound delivery.
            updated=dict(self.cfg, slack=options, position=f"{self.x():+d}{self.y():+d}")
            for k,w in widgets.items():
                updated[k]=w.isChecked() if isinstance(w,QCheckBox) else w.text() if isinstance(w,QLineEdit) else w.value()
            try:
                updated["hosts"]=[protect_config(host) for host in hosts]
                write(CONFIG,updated)
            except (OSError,ValueError):
                self.message("Paramètres","Enregistrement impossible. Vérifie le profil Windows.",QMessageBox.Icon.Warning,dlg)
                return
            for old in self.cfg["hosts"]:
                if not any(self.admin_tokens.key(old)==self.admin_tokens.key(h) for h in hosts):
                    self.forget_admin(old,dlg)
            self.cfg=updated
            if not self.service.enabled:self.slack.configure(options)
            install_requested=install_after
            dlg.accept()
        bb=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText("Enregistrer")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        bb.accepted.connect(save_dialog);bb.rejected.connect(dlg.reject);outer.addWidget(bb)
        accepted=self.exec_foreground(dlg)==QDialog.DialogCode.Accepted
        slack.timer.stop();slack.edit.clear();dlg.deleteLater()
        self.settings_update_widgets=None;self.dialog_open=False
        # A manually requested result must not create a surprise modal after closing settings.
        self.update_manual=False
        if accepted:
            self.set_flags();self.show();self.refresh();self.render();self.dock_top()
        else:self.render()
        if install_requested and accepted:
            QTimer.singleShot(0,self.open_update)
        elif self.temporary and self.cfg["collapse"]:self.collapse_timer.start(650)
def main():
    app=QApplication(sys.argv);app.setQuitOnLastWindowClosed(False);app.setStyleSheet(STYLE)
    w=Monitor();w.show();return app.exec()
if __name__=="__main__":raise SystemExit(main())
