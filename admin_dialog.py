"""Non-blocking administration of one pinned collector."""
import queue
import threading
import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from connectivity import summary
from core import remote_admin, TokenRejected
from viewmodel import CONSOLE_STATES, local_date

CHECKS = {
    "check_gateway": "Gateway Hermes",
    "check_slack": "Alertes de la plateforme Slack",
    "check_cron": "Tâches planifiées Hermes (cron)",
    "check_proxy": "Proxy COSMA",
    "check_internet": "Accès Internet (TCP 443 vers 1.1.1.1 ou 1.0.0.1)",
    "check_dns": "Résolution DNS (github.com ou slack.com)",
    "check_session": "Session Windows",
    "require_console": "Exiger une console active, déverrouillée et du bon compte",
}
EVENTS = {"config": "Configuration", "restore": "Restauration", "refresh": "Contrôle manuel",
          "restart": "Redémarrage", "start": "Démarrage", "poll": "Contrôle périodique",
          "update": "Mise à jour"}


def send_request(results, host, token, action, payload, instance):
    def call(operation, data=None):
        return remote_admin(host["url"], token, host["pin"], operation, data)
    try:
        result = call(action, payload)
        if action == "restart":
            if result.get("accepted") is not True:
                raise ValueError("Redémarrage refusé.")
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                time.sleep(2)
                try:
                    result = call("diagnostics")
                except TokenRejected:
                    raise
                except (OSError, ValueError):
                    continue
                if result.get("instance") and result["instance"] != instance and result.get("checked_at"):
                    break
            else:
                raise ValueError("Retour du collecteur non confirmé. Recharge le diagnostic.")
        results.put((action, result, None))
    except TokenRejected:
        results.put((action, None, TokenRejected))
    except ValueError as exc:
        # Never echo arbitrary exception text (e.g. invalid HTTP header containing a token).
        message = str(exc)
        if not message.startswith(("Token d’administration", "Administration désactivée",
                "Configuration modifiée", "Vérifie le dossier", "Opération impossible",
                "Fonction indisponible", "Retour du collecteur", "Redémarrage refusé")):
            message = "Empreinte TLS incorrecte." if message=="TLS fingerprint mismatch" else "Réponse ou paramètres invalides."
        results.put((action, None, message))
    except Exception:
        results.put((action, None, "Collecteur inaccessible. Vérifie la connexion et recharge."))


class AdminDialog(QDialog):
    authenticated = Signal()
    AUTH_REFUSED = 401

    def __init__(self, owner, host, token):
        super().__init__(owner)
        self.owner, self.host, self.token = owner, host, token
        self.results = queue.Queue()
        self.data = {}
        self.setWindowTitle("Administration du collecteur — " + host["name"])
        self.resize(550, 560)
        self.setStyleSheet("""
            QCheckBox::indicator:checked {background:#48a889;border:2px solid #b1f1dc;border-radius:3px;}
            QCheckBox::indicator:unchecked {background:#202834;border:1px solid #8290a8;border-radius:3px;}
            QCheckBox::indicator:disabled {background:#414b59;border:1px solid #657181;}
            QTabWidget::pane {border:1px solid #435063;}
            QTabBar::tab, QComboBox, QPlainTextEdit, QComboBox QAbstractItemView
                {background:#202834; color:#e8edf4; padding:6px;}
            QTabBar::tab:selected, QPushButton#apply {background:#305e86;color:white;}
            QPushButton:disabled, QCheckBox:disabled {color:#8393a8;}
        """)
        layout = QVBoxLayout(self)
        self.summary = QLabel(host["url"])
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        config = QWidget()
        form = QFormLayout(config)
        self.tabs.addTab(config, "Configuration")
        self.home = QLineEdit()
        form.addRow("Hermes Home", self.home)
        self.interval = QSpinBox()
        self.interval.setRange(10, 90)
        self.interval.setSuffix(" s")
        form.addRow("Intervalle de collecte", self.interval)
        self.checks = {}
        for key, text in CHECKS.items():
            box = QCheckBox(text)
            form.addRow(box)
            self.checks[key] = box
        self.checks["check_session"].toggled.connect(self.session_changed)
        self.checks["check_gateway"].toggled.connect(self.checks["check_slack"].setEnabled)
        self.level = QComboBox()
        self.level.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        form.addRow("Journal des contrôles", self.level)
        self.policy = QLabel()
        self.policy.setWordWrap(True)
        self.policy.setObjectName("muted")
        form.addRow(self.policy)
        buttons = QHBoxLayout()
        self.restore = QPushButton("Restaurer la précédente")
        self.restore.clicked.connect(lambda: self.confirm("restore"))
        buttons.addWidget(self.restore)
        self.apply = QPushButton("Appliquer au collecteur")
        self.apply.setObjectName("apply")
        self.apply.clicked.connect(self.save)
        buttons.addWidget(self.apply)
        form.addRow(buttons)
        diagnostic = QWidget()
        self.tabs.addTab(diagnostic, "Diagnostic et maintenance")
        actions = QVBoxLayout(diagnostic)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        actions.addWidget(self.details)
        self.events = QPlainTextEdit()
        self.events.setReadOnly(True)
        actions.addWidget(self.events)
        row = QHBoxLayout()
        self.force = QPushButton("Forcer un contrôle")
        self.force.clicked.connect(lambda: self.request("refresh"))
        self.restart = QPushButton("Redémarrer le collecteur")
        self.restart.clicked.connect(lambda: self.confirm("restart"))
        row.addWidget(self.force)
        if hasattr(owner, "open_simulation"):
            simulate = QPushButton("Simuler un incident")
            simulate.clicked.connect(lambda: owner.open_simulation(host["name"], self))
            row.addWidget(simulate)
        row.addWidget(self.restart)
        actions.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.reload = QPushButton("Recharger")
        self.reload.clicked.connect(lambda: self.request("diagnostics"))
        footer.addWidget(self.reload)
        footer.addStretch()
        close = QPushButton("Fermer")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        layout.addLayout(footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.receive)
        self.finished.connect(self.cleanup)
        self.request("diagnostics")

    def cleanup(self):
        self.timer.stop()
        self.token = ""

    def session_changed(self, enabled):
        self.checks["require_console"].setEnabled(enabled)
        if not enabled:
            self.checks["require_console"].setChecked(False)

    def save(self):
        settings = {key: box.isChecked() for key, box in self.checks.items() if key in self.data["settings"]}
        settings.update(home=self.home.text().strip(), interval=self.interval.value(),
                        log_level=self.level.currentText())
        self.request("config", {"settings": settings, "revision": self.data["revision"]})

    def confirm(self, action):
        question = ("Remplacer les réglages actuels par la configuration précédente ?" if action=="restore"
                    else "Redémarrer uniquement le collecteur ? La surveillance sera brièvement interrompue.")
        if self.owner.message(self.windowTitle(), question, QMessageBox.Icon.Question,
                              parent=self) == QMessageBox.StandardButton.Yes:
            self.request(action, {"revision": self.data["revision"]} if action=="restore" else None)

    def request(self, action, payload=None):
        if self.timer.isActive():
            return
        self.tabs.setEnabled(False)
        self.reload.setEnabled(False)
        self.status.setText("Vérification du redémarrage…" if action=="restart" else "Communication en cours…")
        self.timer.start(100)
        threading.Thread(target=send_request, daemon=True,
                         args=(self.results, self.host, self.token, action, payload,
                               self.data.get("instance"))).start()

    def receive(self):
        try:
            action, result, error = self.results.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self.reload.setEnabled(True)
        if error is TokenRejected:
            self.done(self.AUTH_REFUSED)
            return
        if error:
            self.status.setText(error)
            self.tabs.setEnabled(bool(self.data))
            return
        try:
            self.populate(result, action)
        except (KeyError, TypeError, ValueError, AttributeError):
            self.status.setText("Diagnostic incompatible. Vérifie la version du collecteur.")
            return
        if not self.data:
            self.authenticated.emit()
        self.data = result
        self.tabs.setEnabled(True)
        self.status.setText({"config":"Configuration appliquée.", "restore":"Configuration restaurée.",
                             "refresh":"Contrôle terminé.", "restart":"Collecteur redémarré et vérifié.",
                             "diagnostics":"Configuration chargée."}[action])
        self.owner.refresh()

    def populate(self, result, action):
        s = result["settings"]
        mode = "Service Windows" if result.get("service_mode") else "Session Windows"
        self.summary.setText(f'{mode}  ·  {result["host"]}  ·  v{result["version"]}  ·  {result["account"]}')
        if action != "refresh" or result["revision"] != self.data.get("revision"):
            self.home.setText(s["home"])
            self.interval.setValue(s["interval"])
            for key, box in self.checks.items():
                box.setVisible(key in s)
                box.setChecked(s.get(key,False))
            self.session_changed(s["check_session"])
            self.checks["check_slack"].setEnabled(s["check_gateway"])
            self.level.setCurrentText(s["log_level"])
        self.checks["check_proxy"].setText(f'Proxy COSMA sur le port local {result["proxy_port"]}')
        notes = []
        if "check_dns" not in s:
            notes.append("Contrôles réseau disponibles avec le collecteur 0.5.6.")
        if self.host.get("require_console"):
            notes.append("Ce PC exige aussi la console dans Paramètres → Console Windows.")
        self.policy.setText(" ".join(notes))
        self.restore.setEnabled(result["can_restore"])
        session = CONSOLE_STATES.get(result["session"], CONSOLE_STATES["unknown"])[1]
        proxy = {"ok":"opérationnel", "disabled":"désactivé", "error":"erreur", "unreachable":"inaccessible"}.get(result["proxy"], "inconnu")
        self.details.setText(f'Dernier contrôle le {local_date(result["checked_at"])}  ·  {result["profiles"]} profil(s)\n'
                             f'{session}\nProxy HTTP  ·  {proxy}     En service depuis {result["uptime"]} s'
                             + ("\n" + summary(result) if summary(result) else "")
                             + ("" if result["log_ok"] else "\nÉcriture du journal impossible."))
        self.events.setPlainText("\n".join(
            f'{local_date(e["at"])}  {e["level"]}  {EVENTS.get(e["action"], "Opération")}  {e["peer"]}  ({e["status"]})'
            for e in reversed(result["events"])))
