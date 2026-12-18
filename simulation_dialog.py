"""Desktop controls and live feedback for isolated incident exercises."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QVBoxLayout)

from simulation import SCENARIOS, machines, slack_block, title


def caption(text="", style=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(True)
    if style:
        w.setStyleSheet(style)
    return w


class SimulationDialog(QDialog):
    def __init__(self, owner, parent, host=None):
        super().__init__(parent)
        self.owner = owner
        self.run = run = owner.simulation
        self.was_running = run.running
        self.setWindowTitle("Hermes Monitor · Simulation")
        self.resize(800, 475)
        self.setMinimumWidth(720)
        self.setStyleSheet("""
            QFrame#preview {background:#202a38; border-radius:10px;}
            QComboBox, QComboBox QAbstractItemView {background:#243042; color:#e8edf4; padding:6px;}
            QCheckBox::indicator:checked {background:#48a889;border:2px solid #b1f1dc;border-radius:3px;}
            QCheckBox::indicator:unchecked {background:#202834;border:1px solid #8290a8;border-radius:3px;}
            QCheckBox:disabled, QComboBox:disabled {color:#96a6b9;}
            QProgressBar {background:#364457;border:0;border-radius:3px;}
            QProgressBar::chunk {background:#84baf1;border-radius:3px;}
            QPushButton#main {background:#305e86;color:white;padding:8px 14px;}
            QPushButton#main:hover {background:#3973a6;}
            QPushButton#main:disabled {background:#243042;color:#97a9bb;}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(12)
        root.addWidget(caption("Simuler un incident", "font-size:19px;font-weight:600;"))
        root.addWidget(caption("Le widget continue la surveillance réelle. Ce test ne modifie ni la machine ni sa disponibilité.", "color:#b4c3d6;"))
        row = QHBoxLayout()
        row.setSpacing(20)
        root.addLayout(row, 1)
        options = QVBoxLayout()
        options.setSpacing(7)
        row.addLayout(options, 4)
        self.machine = QComboBox()
        for name in machines(owner.cfg):
            self.machine.addItem("PC local" if name == "LOCAL" else name, name)
        selected = run.host if run.running else host or run.host
        self.machine.setCurrentIndex(max(0, self.machine.findData(selected)))
        self.event = QComboBox()
        for key in SCENARIOS:
            self.event.addItem(title(self.machine.currentData(), key), key)
        self.event.setCurrentIndex(max(0, self.event.findData(run.event)))
        self.seconds = QSpinBox()
        self.seconds.setRange(10, 7200)
        self.seconds.setSuffix(" s")
        default = max(90, owner.cfg.get("slack", {}).get("delay", 60) + 30)
        self.seconds.setValue(getattr(run, "seconds", default))
        for name, control in (("Machine", self.machine), ("Incident", self.event), ("Durée avant rétablissement", self.seconds)):
            control.setAccessibleName(name)
            options.addWidget(caption(name, "color:#b4c3d6;"))
            options.addWidget(control)
        options.addSpacing(4)
        self.windows = QCheckBox("Notifications Windows [TEST]")
        self.slack = QCheckBox("Envoyer sur Slack [TEST]")
        options.addWidget(self.windows)
        options.addWidget(self.slack)
        self.hint = caption("", "color:#b4c3d6;")
        options.addWidget(self.hint)
        options.addStretch()
        panel = QFrame()
        panel.setObjectName("preview")
        row.addWidget(panel, 6)
        live = QVBoxLayout(panel)
        live.setContentsMargins(18, 16, 18, 16)
        live.setSpacing(10)
        self.status = caption()
        self.info = caption("", "font-size:15px; font-weight:600;")
        self.bar = QProgressBar()
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.lines = caption("", "color:#c6d6e8;")
        self.lines.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.real = caption()
        for item in (self.status, self.info, self.bar, self.lines):
            live.addWidget(item)
        live.addStretch()
        live.addWidget(self.real)
        buttons = QHBoxLayout()
        root.addLayout(buttons)
        self.note = caption("", "color:#a3aebd;")
        buttons.addWidget(self.note, 1)
        close = QPushButton("Fermer")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        self.action = QPushButton()
        self.action.setObjectName("main")
        self.action.clicked.connect(self.execute)
        buttons.addWidget(self.action)
        for btn in (close, self.action):
            btn.setAutoDefault(False)
        for signal in (self.machine.currentIndexChanged, self.event.currentIndexChanged,
                       self.seconds.valueChanged, self.windows.clicked, self.slack.clicked):
            signal.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(400)
        self.finished.connect(self.timer.stop)
        self.refresh()

    def execute(self):
        if self.run.running:
            self.run.stop(self.owner.cfg)
        else:
            host, event = self.machine.currentData(), self.event.currentData()
            if self.slack.isChecked():
                recovery = self.owner.cfg["slack"].get("recovery", True)
                what = "l’alerte et le retour à la normale" if recovery else "l’alerte seule"
                question = (f"{self.machine.currentText()} · {title(host, event)}\n\n"
                            f"Publier {what} dans le canal Slack configuré ? Les messages porteront la mention [TEST].")
                if self.owner.message("Confirmer l’envoi Slack", question, QMessageBox.Icon.Question,
                                      self) != QMessageBox.StandardButton.Yes:
                    return
            try:
                self.run.start(self.owner.cfg, host, event, self.seconds.value(),
                               self.slack.isChecked(), self.windows.isChecked())
            except ValueError as exc:
                self.owner.message("Simulation", str(exc), QMessageBox.Icon.Warning, self)
            self.slack.setChecked(False)
            self.windows.setChecked(False)
        self.refresh()

    def refresh(self):
        run, cfg = self.run, self.owner.cfg
        host, event = self.machine.currentData(), self.event.currentData()
        seconds = self.seconds.value()
        if self.event.itemText(0) != title(host, "offline"):
            self.event.setItemText(0, title(host, "offline"))
        for control in (self.machine, self.event, self.seconds):
            control.setEnabled(not run.running)
        reason = slack_block(cfg, run.journal, host, event, seconds)
        if not host:
            reason = "Ajoute une machine dans les paramètres."
        allow_windows = bool(host and cfg.get("notifications") and not run.journal.muted(host))
        self.windows.setEnabled(allow_windows and not run.running)
        self.slack.setEnabled(not reason and not run.running)
        if run.running:
            self.windows.setChecked(run.windows)
            self.slack.setChecked(run.sender is not None)
        else:
            if self.was_running or not allow_windows:
                self.windows.setChecked(False)
            if self.was_running or reason:
                self.slack.setChecked(False)
        self.was_running = run.running
        opts = cfg.get("slack", {})
        detail = "retour activé" if opts.get("recovery", True) else "retour désactivé"
        self.hint.setText(reason or f"Slack · délai de {opts.get('delay', 60)} s, {detail}. Aucun rappel de test.")
        self.action.setEnabled(bool(host) and (not run.running or run.active))
        self.action.setText(("Rétablir maintenant" if run.active else "Envoi en cours…") if run.running else "Lancer le test")
        self.note.setText("Tu peux fermer cette fenêtre. Laisse le widget en marche." if run.running else
                          "Retrouve les envois dans Incidents → Envois Slack.")
        count = sum(1 for h, e in run.journal.active if h == host)
        noun = "incident" if count == 1 else "incidents"
        self.real.setText(f"Surveillance réelle  ·  {count} {noun} en cours" if count else
                          "Surveillance réelle  ·  Aucun incident ouvert" if host else "Aucune machine sélectionnée")
        self.real.setStyleSheet("color:#fb8188;" if count else "color:#b4c3d6;")
        same = run.host and (host, event, seconds) == (run.host, run.event, run.seconds)
        if run.running or same:
            left = run.remaining
            state = (f"Rétablissement dans {left} s" if run.active else
                     "Rétabli · envoi en cours" if run.running else "Rétabli · vérifier Slack" if run.failure else "Rétabli")
            color = "#fb8188" if run.active else "#efbe78" if run.failure else "#9fd9c2"
            self.status.setText("[TEST]   " + state)
            self.info.setText(run.description)
            self.bar.setRange(0, run.seconds)
            self.bar.setValue(run.seconds - left)
            lines = "\n\n".join(stamp + "   " + text for stamp, text in run.log)
            if self.lines.text() != lines:
                self.lines.setText(lines)
        else:
            color = "#9bcaff"
            self.status.setText("APERÇU DU TEST")
            self.info.setText(self.machine.currentText() + "  ·  " + self.event.currentText() if host else "Choisis une machine")
            self.bar.setRange(0, seconds)
            self.bar.setValue(0)
            steps = ["Au démarrage   ·   Incident simulé"]
            if self.slack.isChecked():
                steps.append(f"Après {opts.get('delay', 60)} s   ·   Alerte Slack [TEST]")
            steps.append(f"Après {seconds} s   ·   Retour à la normale")
            if self.slack.isChecked() and opts.get("recovery", True):
                steps.append("Message de résolution si Slack a accepté l’alerte")
            self.lines.setText("\n\n".join(steps))
        self.status.setStyleSheet(f"color:{color};font-weight:600;")
