"""Desktop operation history, acknowledgements and scheduled silence."""
from datetime import datetime
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QHBoxLayout, QHeaderView, QLabel, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from incidents import DAY
from slack_alerts import EVENTS

GREEN = "#9fd9c2"
RED = "#fb8188"
AMBER = "#efbe78"
MUTED = "#a3aebd"


def date(stamp):
    return datetime.fromtimestamp(stamp).strftime("%d/%m %H:%M:%S") if stamp is not None else "—"


def duration(seconds):
    seconds = max(0, int(seconds))
    minutes, s = divmod(seconds, 60)
    hours, m = divmod(minutes, 60)
    if hours:
        return f"{hours} h {m:02}"
    return f"{m} min {s:02} s" if minutes else f"{s} s"


def display(host):
    return "PC local" if host == "LOCAL" else host


def delivery_label(row):
    resolved = row["kind"] in ("Résolution", "[TEST] Résolution")
    if row["event"] == "offline" and row["host"] == "LOCAL":
        return "Collecte locale rétablie" if resolved else "Collecte locale impossible"
    if row["event"] in EVENTS:
        return EVENTS[row["event"]][int(resolved)]
    return "Test du webhook"


def table(headings, stretch):
    view = QTableWidget(0, len(headings))
    view.setHorizontalHeaderLabels(headings)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.verticalHeader().hide()
    view.setShowGrid(False)
    view.setAlternatingRowColors(True)
    view.setWordWrap(False)
    header = view.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setMaximumSectionSize(300)
    header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return view


def fill(view, rows):
    pos = view.verticalScrollBar().value()
    view.clearSelection()
    view.setRowCount(len(rows))
    for index, values in enumerate(rows):
        for col, value in enumerate(values):
            text, color = value if isinstance(value, tuple) else (value, None)
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            if color:
                item.setForeground(QColor(color))
            view.setItem(index, col, item)
    view.verticalScrollBar().setValue(pos)


class IncidentDialog(QDialog):
    def __init__(self, owner, journal, hosts):
        super().__init__(owner)
        self.journal = journal
        self.hosts = hosts
        self.setWindowTitle("Hermes Monitor · Incidents")
        self.resize(930, 525)
        self.setStyleSheet("""
            QDialog, QTabWidget::pane {background:#171d26;}
            QTableWidget {background:#1b222e; alternate-background-color:#202a38;
                border:none;selection-background-color:#305577;selection-color:white;}
            QTableWidget::item {padding:0 6px;}
            QCheckBox::indicator:checked {background:#48a889;border:2px solid #b1f1dc;border-radius:3px;}
            QCheckBox::indicator:unchecked {background:#202834;border:1px solid #8290a8;border-radius:3px;}
            QHeaderView::section {background:#263344;color:#c5d5e8;padding:8px;border:none;}
            QComboBox, QComboBox QAbstractItemView {background:#243042; padding:5px;}
            QPushButton#primary {background:#305e86;color:white;}
            QPushButton#primary:disabled {background:#243042;color:#97a9bb;}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(12)
        bar = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItem("Toutes les machines", None)
        for host in hosts:
            self.filter.addItem(display(host), host)
        bar.addWidget(self.filter)
        bar.addStretch()
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 1440)
        self.minutes.setValue(30)
        self.minutes.setSuffix(" min")
        bar.addWidget(self.minutes)
        self.pause = QPushButton("Activer la maintenance")
        self.pause.setStyleSheet("QPushButton {background:#243042;border:1px solid #435063;} QPushButton:hover {background:#305577;}")
        self.pause.clicked.connect(self.toggle)
        bar.addWidget(self.pause)
        layout.addLayout(bar)
        self.state = QLabel()
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.incidents = table(["Machine","Incident","Début","Fin","Durée","État"], 1)
        self.uptime = table(["Machine","Dispo. 24 h","Mesuré / 24 h","Dispo. 7 j","Mesuré / 7 j","Maintenance"], 0)
        self.slack = table(["Date","Machine","Type","Événement","Slack"], 3)
        self.only_open = QCheckBox("En cours uniquement")
        self.ack = QPushButton("Acquitter")
        self.ack.setObjectName("primary")
        self.ack.clicked.connect(self.acknowledge)
        self.ack.setToolTip("Arrête les rappels de cet incident jusqu’au rétablissement.")
        self.empty = {}
        for title, grid, hint in (
            ("Incidents", self.incidents, "Durée entre les constats, y compris les périodes sans mesure."),
            ("Disponibilité", self.uptime, "Accès au collecteur sur les périodes mesurées, maintenance incluse. Le PC local mesure sa collecte."),
            ("Envois Slack", self.slack, "Accepté indique que Slack a reçu le message. La réception sur le téléphone dépend de tes réglages.")):
            page = QWidget()
            box = QVBoxLayout(page)
            empty = QLabel()
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.empty[grid] = empty
            box.addWidget(empty, 1)
            box.addWidget(grid)
            foot = QHBoxLayout()
            note = QLabel(hint)
            note.setWordWrap(True)
            note.setObjectName("muted")
            foot.addWidget(note, 1)
            if grid is self.incidents:
                foot.addWidget(self.only_open)
                foot.addWidget(self.ack)
            box.addLayout(foot)
            self.tabs.addTab(page, title)
        footer = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        footer.addWidget(self.summary)
        footer.addStretch()
        self.simulator = getattr(owner, "simulation", None)
        if self.simulator:
            self.simulate = QPushButton("Simuler un incident")
            self.simulate.setObjectName("primary")
            self.simulate.clicked.connect(lambda: owner.open_simulation(self.filter.currentData(), self))
            footer.addWidget(self.simulate)
        close = QPushButton("Fermer")
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        layout.addLayout(footer)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        self.incidents.itemSelectionChanged.connect(self.sync_ack)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.only_open.toggled.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(5000)
        self.refresh()

    def selected(self):
        items = self.incidents.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def sync_ack(self):
        ident = self.selected()
        self.ack.setEnabled(any(row["id"] == ident and row["acknowledged"] is None
                                for row in self.journal.active.values()))

    def acknowledge(self):
        ident = self.selected()
        if ident is not None:
            self.journal.acknowledge(ident)
            self.refresh()

    def toggle(self):
        host = self.filter.currentData()
        targets = [host] if host else self.hosts
        minutes = 0 if all(self.journal.muted(h) for h in targets) else self.minutes.value()
        for h in targets:
            self.journal.maintenance(h, minutes)
        self.refresh()

    def refresh(self):
        stamp = int(time.time())
        if self.simulator:
            self.simulate.setText("Voir le test en cours" if self.simulator.running else "Simuler un incident")
        host = self.filter.currentData()
        hosts = [host] if host else self.hosts
        paused = [h for h in hosts if self.journal.muted(h)]
        all_paused = bool(hosts) and len(paused) == len(hosts)
        self.minutes.setEnabled(not all_paused)
        self.pause.setEnabled(bool(hosts))
        self.pause.setText("Terminer la maintenance" if all_paused else "Activer la maintenance")
        state = "Maintenance · " + "   ·   ".join(
            f"{display(h)} jusqu’au {date(self.journal.pauses[h])}" for h in paused) if paused else (
            "La maintenance suspend les alertes Windows et Slack pour la sélection. Les contrôles continuent.")
        self.state.setText(state)
        self.state.setStyleSheet("color:" + (AMBER if paused else MUTED))
        ident = self.selected()
        entries = self.journal.history("incidents", host)
        if self.only_open.isChecked():
            entries = [r for r in entries if r["ended"] is None]
        rows = []
        for r in entries:
            status = (("Résolu", GREEN) if r["reason"] == "Résolu" else ("Suivi arrêté", MUTED)) if r["ended"] is not None else (
                      ("Acquitté", AMBER) if r["acknowledged"] is not None else ("En cours", RED))
            rows.append([display(r["host"]), r["detail"], date(r["started"]), date(r["ended"]),
                         duration((r["ended"] or stamp)-r["started"]), status])
        fill(self.incidents, rows)
        for i, row in enumerate(entries):
            self.incidents.item(i, 0).setData(Qt.ItemDataRole.UserRole, row["id"])
            if row["acknowledged"] is not None:
                self.incidents.item(i, 5).setToolTip("Acquitté le "+date(row["acknowledged"]))
            if ident == row["id"]:
                self.incidents.selectRow(i)
        self.sync_ack()
        rows = []
        for h in hosts:
            values = [display(h)]
            for window in (DAY, 7*DAY):
                rate, covered = self.journal.availability(h, window, stamp)
                values.extend([("—", MUTED) if rate is None else
                               (f"{rate:.2%}".replace(".",","), GREEN if rate == 1 else AMBER),
                               duration(covered)])
            values.append(date(self.journal.pauses[h]) if h in paused else "—")
            rows.append(values)
        fill(self.uptime, rows)
        sends = self.journal.history("deliveries", host)
        for grid, data, hint in ((self.incidents, entries, "Aucun incident en cours." if self.only_open.isChecked() else "Aucun incident enregistré."),
                                 (self.uptime, hosts, "Aucune machine surveillée."),
                                 (self.slack, sends, "Aucun envoi Slack enregistré pour cette sélection.")):
            self.empty[grid].setText(hint)
            self.empty[grid].setVisible(not data)
            grid.setVisible(bool(data))
        fill(self.slack, [[date(r["at"]), display(r["host"]), r["kind"],
                           delivery_label(r),
                           ("Accepté", GREEN) if r["ok"] else ("Échec", RED)] for r in sends])
        count = sum(1 for h, _ in self.journal.active if not host or h == host)
        self.summary.setText(self.journal.error or f"{count} en cours   ·   Historique sur 90 jours, 500 dernières lignes par liste")
