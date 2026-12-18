"""Desktop settings for outgoing Slack alerts."""
import queue
import threading

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from credentials import PREFIX, protect
from slack_alerts import DEFAULT_EVENTS, EVENTS, HOOK, TEST_MESSAGE, post


class SlackSettings(QWidget):
    def __init__(self, opts, error="", monitor_queue=None):
        super().__init__()
        self.monitor_queue = monitor_queue
        self.options = opts
        self.saved = opts.get("hook", "")
        self.hosts = {}
        self.events = {}
        self.layout_main = layout = QVBoxLayout(self)
        layout.setSpacing(9)
        self.enabled = QCheckBox("Envoyer les alertes sur Slack depuis ce PC")
        self.enabled.setChecked(opts.get("enabled", False))
        layout.addWidget(self.enabled)
        self.note("Le PC doit rester éveillé et connecté. Sans service autonome, garde le widget ouvert. Seuls le nom affiché et le type d’incident sont envoyés.")
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setMaxLength(512)
        self.edit.setAccessibleName("URL du webhook Slack")
        row.addWidget(self.edit, 1)
        self.remove = QPushButton("Effacer")
        self.remove.clicked.connect(self.clear_hook)
        row.addWidget(self.remove)
        layout.addLayout(row)
        self.hint()
        row = QHBoxLayout()
        self.test = QPushButton("Envoyer un test")
        self.test.setObjectName("testSlack")
        self.test.setAutoDefault(False)
        self.remove.setAutoDefault(False)
        self.test.clicked.connect(self.send_test)
        row.addWidget(self.test)
        help_link = QLabel('<a style="color:#a9d8ff" href="https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/">Créer un webhook Slack</a>')
        help_link.setOpenExternalLinks(True)
        row.addWidget(help_link)
        row.addStretch()
        layout.addLayout(row)
        self.status = self.note(error or "Le test envoie immédiatement un message au canal choisi.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(QLabel("Machines surveillées"))
        self.machine_list = QVBoxLayout()
        layout.addLayout(self.machine_list)
        self.empty = self.note("Active la surveillance locale ou ajoute un collecteur dans Général.")
        self.empty.setVisible(True)
        layout.addWidget(QLabel("Événements"))
        for key, (title, _) in EVENTS.items():
            box = QCheckBox("Collecteur inaccessible ou collecte locale impossible" if key=="offline" else title)
            box.setChecked(key in opts.get("events", DEFAULT_EVENTS))
            layout.addWidget(box)
            self.events[key] = box
        row = QHBoxLayout()
        row.addWidget(QLabel("Délai avant alerte"))
        self.delay = QSpinBox()
        self.delay.setRange(0, 3600)
        self.delay.setSuffix(" s")
        self.delay.setSpecialValueText("Immédiat")
        self.delay.setValue(opts.get("delay", 60))
        row.addWidget(self.delay)
        row.addWidget(QLabel("Intervalle des rappels"))
        self.reminder = QSpinBox()
        self.reminder.setRange(0, 1440)
        self.reminder.setSpecialValueText("Désactivé")
        self.reminder.setSuffix(" min")
        self.reminder.setValue(opts.get("reminder", 0))
        row.addWidget(self.reminder)
        row.addStretch()
        layout.addLayout(row)
        self.recovery = QCheckBox("Signaler le retour à la normale")
        self.recovery.setChecked(opts.get("recovery", True))
        layout.addWidget(self.recovery)
        layout.addStretch()
        self.results = queue.Queue()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.finish_test)

    def note(self, text):
        label = QLabel(text)
        label.setObjectName("muted")
        label.setWordWrap(True)
        self.layout_main.addWidget(label)
        return label

    def sync_hosts(self, names):
        if list(self.hosts) == names:
            return
        selected = {h: box.isChecked() for h, box in self.hosts.items()}
        for box in self.hosts.values():
            self.machine_list.removeWidget(box)
            box.hide()
            box.deleteLater()
        self.hosts.clear()
        for name in names:
            box = QCheckBox("PC local" if name == "LOCAL" else name.replace("&", "&&"))
            box.setChecked(selected.get(name, name in self.options.get("hosts", names)))
            self.machine_list.addWidget(box)
            self.hosts[name] = box
        self.empty.setVisible(not names)

    def hint(self):
        self.edit.setPlaceholderText("Webhook enregistré · saisir pour remplacer" if self.saved
                                     else "https://hooks.slack.com/services/…")

    def clear_hook(self):
        self.saved = ""
        self.edit.clear()
        self.enabled.setChecked(False)
        self.hint()
        self.status.setText("Enregistre les paramètres pour supprimer le webhook.")

    def hook(self):
        value = self.edit.text().strip()
        if not value:
            return self.saved if self.saved.startswith(PREFIX) else ""
        if not HOOK.fullmatch(value):
            raise ValueError("URL invalide. Utilise un webhook entrant de hooks.slack.com.")
        try:
            return protect(value)
        except (OSError, ValueError):
            raise ValueError("Chiffrement Windows impossible. Webhook non enregistré.") from None

    def settings(self):
        hook = self.hook()
        events = [k for k, box in self.events.items() if box.isChecked()]
        hosts = [k for k, box in self.hosts.items() if box.isChecked()]
        enabled = self.enabled.isChecked()
        if enabled and not (hook and hosts and events):
            raise ValueError("Renseigne un webhook et sélectionne au moins une machine et un événement.")
        return dict(enabled=enabled, hook=hook, hosts=hosts, events=events,
                    delay=self.delay.value(), reminder=self.reminder.value(), recovery=self.recovery.isChecked())

    def send_test(self):
        try:
            hook = self.hook()
            if not hook:
                raise ValueError("Saisis d’abord l’URL du webhook Slack.")
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.test.setEnabled(False)
        self.edit.setEnabled(False)
        self.remove.setEnabled(False)
        self.status.setText("Test en cours…")
        self.timer.start(100)
        results, monitor_queue = self.results, self.monitor_queue
        def worker():
            outcome = post(hook, TEST_MESSAGE)
            if monitor_queue is not None:
                monitor_queue.put(("slack_test", not outcome[0]))
            results.put(outcome)
        threading.Thread(target=worker, daemon=True).start()

    def finish_test(self):
        try:
            error, wait = self.results.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self.status.setText(error or "Test accepté par Slack. Vérifie la notification sur ton téléphone.")
        self.edit.setEnabled(True)
        self.remove.setEnabled(True)
        QTimer.singleShot(min(3600,wait)*1000, self, lambda: self.test.setEnabled(True))
