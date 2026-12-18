"""Simulated collection, clock and Slack. No outgoing requests."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialog
from admin_dialog import AdminDialog
from administration import Collector, RequestError
from core import write
from connectivity import probe
from incident_dialog import IncidentDialog
from incidents import DAY, IncidentStore
from slack_alerts import SlackAlerts
from viewmodel import health_state

T = 1000 * DAY
OFFLINE = {"VM": {"error": "private text"}}
DNS = {"VM": {"data": {"internet": "ok", "dns": "error"}}}
OK = {"VM": {"data": {"internet": "ok", "dns": "ok"}}}
DISABLED = {"VM": {"data": {"agents": []}}}


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = dict(hosts=[{"name":"VM"}], interval=30)
        self.wall = self.enterContext(patch("time.time", return_value=T))
        self.start_store()

    def start_store(self):
        self.store = IncidentStore(self.root / "history.sqlite3")
        self.addCleanup(self.store.db.close)

    def sample(self, offset, records):
        self.wall.return_value = T + offset
        self.store.observe(records, self.cfg)

    def test_persistent_acknowledgement_and_resolution(self):
        self.sample(0, DNS)
        self.sample(30, DNS)
        pair = ("VM","dns")
        row = self.store.active[pair]
        self.assertEqual(row["started"], T)
        self.store.acknowledge(row["id"])
        self.store.maintenance("VM", 1)
        self.store.db.close()
        self.start_store()
        self.sample(60, OFFLINE)
        self.assertIn(pair, self.store.acked)
        self.assertTrue(self.store.muted("VM"))
        self.assertEqual(len(self.store.active), 2)
        self.sample(90, OK)
        self.assertFalse(self.store.muted("VM"))
        self.assertFalse(self.store.active)
        self.assertEqual(self.store.history("incidents")[-1]["ended"], T+90)
        self.sample(120, DNS)
        self.assertNotIn(pair, self.store.acked)
        self.assertNotEqual(self.store.active[pair]["id"], row["id"])
        self.assertNotIn("private text", str(list(self.store.db.iterdump())))

    def test_coverage_excludes_gaps_and_restart(self):
        self.sample(0, OK)
        self.assertEqual(self.store.availability("VM", DAY), (None, 0))
        self.sample(30, OFFLINE)
        self.sample(60, OFFLINE)
        self.sample(90, OK)
        self.sample(450, OK)
        self.assertEqual(self.store.availability("VM", DAY), (1/3, 90))
        self.assertEqual(self.store.availability("VM", 75, T+90), (0.2, 75))
        self.store.db.close()
        self.start_store()
        self.sample(480, OK)
        self.sample(510, OK)
        self.assertEqual(self.store.availability("VM", DAY), (0.5, 120))
        self.sample(2*DAY, OK)
        self.assertEqual(self.store.availability("VM", DAY), (None, 0))
        self.assertEqual(self.store.availability("VM", 7*DAY), (0.5, 120))

    def test_removed_host_and_retention(self):
        self.sample(0, OFFLINE)
        self.store.delivered([("VM","offline","Alerte")], True)
        self.cfg["hosts"] = []
        self.sample(30, {})
        self.assertEqual(self.store.history("incidents")[0]["reason"], "Suivi arrêté")
        self.sample(91*DAY, {})
        for table in ("incidents","deliveries"):
            self.assertFalse(self.store.history(table))

    def test_disk_unavailable(self):
        store = IncidentStore(self.root / "history.sqlite3" / "invalid")
        self.addCleanup(store.db.close)
        self.assertTrue(store.error)
        store.observe(OFFLINE, self.cfg)
        self.assertIn(("VM","offline"), store.active)

    def test_windows_maintenance_and_unknown_state(self):
        from monitor import Monitor
        from types import SimpleNamespace
        from unittest.mock import Mock
        widget = SimpleNamespace(cfg=self.cfg, journal=self.store, records=DNS, console_seen={},
                                 previous={}, notify=Mock(), slack=Mock())
        self.store.maintenance("VM", 1)
        Monitor.alerts(widget)
        widget.notify.assert_not_called()
        self.wall.return_value = T + 61
        Monitor.alerts(widget)
        widget.notify.assert_called_once()
        widget.records = OFFLINE
        Monitor.alerts(widget)
        self.assertIn(("VM","dns"), widget.previous)
        self.assertEqual(widget.notify.call_count, 2)
        widget.records = OK
        Monitor.alerts(widget)
        self.assertFalse(widget.previous)
        self.assertEqual(widget.notify.call_count, 4)

    def test_dialog_host_selection(self):
        app = QApplication.instance() or QApplication([])
        self.sample(0, DNS)
        dlg = IncidentDialog(None, self.store, ["LOCAL","VM"])
        self.addCleanup(dlg.close)
        dlg.timer.stop()
        dlg.filter.setCurrentIndex(2)
        dlg.incidents.selectRow(0)
        dlg.refresh()
        self.assertTrue(dlg.ack.isEnabled())
        dlg.ack.click()
        self.assertFalse(dlg.ack.isEnabled())
        self.assertIn(("VM","dns"), self.store.acked)
        dlg.pause.click()
        self.assertTrue(self.store.muted("VM"))
        self.assertFalse(self.store.muted("LOCAL"))
        dlg.pause.click()
        self.assertFalse(self.store.muted("VM"))
        self.sample(30, OK)
        dlg.only_open.click()
        self.assertEqual(dlg.incidents.rowCount(), 0)
        self.assertEqual(dlg.uptime.item(0,1).text(), "100,00%")

    def test_reminders_maintenance_acknowledgement_and_history(self):
        class Inline:
            def __init__(self, target, daemon):
                self.start = target
        self.enterContext(patch("slack_alerts.threading.Thread", Inline))
        send = self.enterContext(patch("slack_alerts.post", return_value=("",1)))
        clock = self.enterContext(patch("time.monotonic", return_value=0))
        self.cfg["slack"] = dict(enabled=True, hook="dpapi:v1:test", delay=0, reminder=1,
                                 events=["dns"], hosts=["VM"])
        path = self.root / "slack.json"
        sender = SlackAlerts(path, self.store)

        def step(offset, data=DNS):
            clock.return_value = offset
            self.sample(offset, data)
            sender.observe(data, self.cfg)
            sender.finish()

        self.store.maintenance("VM", 1)
        step(0)
        self.assertTrue(self.store.active)
        self.assertFalse(send.called)
        step(60)
        sender = SlackAlerts(path, self.store)
        step(90)
        self.assertEqual(send.call_count, 1)
        step(120)
        self.assertIn("Rappel", send.call_args.args[1])
        self.store.acknowledge(self.store.active["VM","dns"]["id"])
        step(180)
        self.assertEqual(send.call_count, 2)
        step(210, OK)
        step(240)
        step(270, DISABLED)
        self.assertFalse(sender.sent)
        send.return_value = ("private text", 30)
        step(300)
        rows = self.store.history("deliveries")
        self.assertEqual([r["kind"] for r in rows], ["Alerte","Alerte","Résolution","Rappel","Alerte"])
        self.assertFalse(rows[0]["ok"])
        self.assertNotIn("private text", str(list(self.store.db.iterdump())))


class ConnectivityTests(unittest.TestCase):
    def test_both_probes_are_opt_in_and_independent(self):
        with patch("connectivity.socket.getaddrinfo") as lookup, patch("connectivity.socket.socket") as sock:
            self.assertEqual(probe(), {})
            lookup.assert_not_called()
            sock.assert_not_called()
            tcp = sock.return_value.__enter__.return_value.connect
            tcp.side_effect = [OSError(), None]
            lookup.side_effect = OSError()
            self.assertEqual(probe(True, True), DNS["VM"]["data"])
            self.assertEqual(tcp.call_count, 2)
            self.assertEqual(lookup.call_count, 2)
            tcp.side_effect = OSError()
            lookup.side_effect = [OSError(), [object()]]
            self.assertEqual(probe(True, True), dict(internet="error",dns="ok"))
            self.assertEqual(health_state(DNS, 1), "error")

    def test_legacy_widget_preserves_new_settings_and_restore_defaults(self):
        with tempfile.TemporaryDirectory() as d, patch("administration.snapshot",return_value={"agents":[]}), \
                patch("administration.connectivity.probe",return_value={"dns":"ok"}):
            conf = Path(d)/"config.json"
            service = Collector(conf, dict(home=d, check_dns=True))
            legacy = {k:v for k,v in service.settings.items() if k not in ("check_dns","check_internet")}
            service.stored["previous_settings"] = legacy
            write(conf, service.stored)
            service.apply("config", dict(revision=service.revision, settings=legacy))
            self.assertTrue(service.settings["check_dns"])
            self.assertEqual(service.diagnostics()["dns"], "ok")
            with self.assertRaises(RequestError):
                service.apply("config", dict(revision=service.revision, settings=dict(legacy,check_dns="url")))
            service.stored["previous_settings"] = legacy
            write(conf, service.stored)
            service.apply("restore", dict(revision=service.revision))
            self.assertFalse(service.settings["check_dns"])

    def test_legacy_collector_does_not_receive_unsupported_fields(self):
        app = QApplication.instance() or QApplication([])
        owner = QDialog()
        with tempfile.TemporaryDirectory() as d, patch.object(AdminDialog, "request") as send:
            service = Collector(Path(d)/"config.json",dict(home=d))
            dlg = AdminDialog(owner,dict(name="VM",url="https://test"),"dummy")
            dlg.data = service.diagnostics()
            for field in ("check_dns", "check_internet"):
                dlg.data["settings"].pop(field)
            dlg.populate(dlg.data,"diagnostics")
            self.assertTrue(dlg.checks["check_dns"].isHidden())
            dlg.apply.click()
            self.assertEqual(send.call_args.args[1]["settings"], dlg.data["settings"])
            dlg.reject()
