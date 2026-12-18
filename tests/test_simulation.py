"""Simulated time, Windows notifications and Slack. No network or real credentials."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from incident_dialog import IncidentDialog, delivery_label
from incidents import DAY, IncidentStore
from monitor import Monitor
from simulation import SCENARIOS, Simulation, slack_block
from simulation_dialog import SimulationDialog
from slack_alerts import EVENTS, SlackAlerts

VM = "VM-HERMES"


def settings():
    return dict(local=True, hosts=[dict(name=VM, require_console=True)], notifications=True,
                slack=dict(enabled=True, hook="dpapi:v1:test", hosts=[VM,"LOCAL"],
                           events=list(EVENTS), delay=60, recovery=True, reminder=1))


class Inline:
    def __init__(self, target, daemon):
        self.start = target


class Exercise(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.journal = IncidentStore(self.path / "log.sqlite3")
        self.addCleanup(self.journal.db.close)
        self.cfg = settings()
        self.notify = Mock()
        self.run_test = Simulation(self.journal, self.notify)
        self.clock = self.enterContext(patch("time.monotonic",return_value=0))
        self.send = self.enterContext(patch("slack_alerts.post",return_value=("",1)))
        self.enterContext(patch("slack_alerts.threading.Thread",Inline))

    def advance(self, now):
        self.clock.return_value = now
        self.run_test.tick(self.cfg)
        self.run_test.tick(self.cfg)

    def test_every_event_uses_real_detection_and_tagged_messages(self):
        self.cfg["slack"]["delay"] = 0
        with patch("slack_alerts.read") as read, patch("slack_alerts.write") as write:
            for host in (VM, "LOCAL"):
                for event in SCENARIOS:
                    with self.subTest(host=host, event=event):
                        self.clock.return_value = 0
                        self.send.reset_mock()
                        self.notify.reset_mock()
                        run = self.run_test
                        run.start(self.cfg, host, event, 90, True, True)
                        self.advance(1)
                        self.assertTrue(run.active)
                        self.assertEqual(run.remaining, 89)
                        self.assertIn("Alerte", run.description)
                        self.advance(80)
                        self.assertEqual(self.send.call_count, 1)
                        self.advance(90)
                        self.assertFalse(run.running)
                        self.assertIn("Résolu", run.description)
                        self.assertEqual(self.send.call_count, 2)
                        self.assertEqual(self.notify.call_count, 2)
                        self.assertTrue(all(c.args[0].startswith("[TEST]") for c in self.notify.call_args_list))
                        for i, label in enumerate(("Alerte", "Résolu")):
                            text = self.send.call_args_list[i].args[1]
                            self.assertTrue(text.startswith("[TEST] Hermes Monitor\n" + label))
                        latest = self.journal.history("deliveries")[0]
                        self.assertEqual(latest["kind"], "[TEST] Résolution")
                        self.assertEqual(latest["event"], event)
                        self.assertEqual(delivery_label(latest), "Collecte locale rétablie"
                                         if host == "LOCAL" and event == "offline" else EVENTS[event][1])
            read.assert_not_called()
            write.assert_not_called()
        self.assertFalse(self.journal.history("incidents"))
        self.assertFalse(self.journal.active)
        self.assertEqual(self.journal.availability(VM,DAY), (None,0))
        self.assertNotIn("dpapi:",str(list(self.journal.db.iterdump())))

    def test_delayed_alert_and_manual_recovery(self):
        run = self.run_test
        run.start(self.cfg, VM, "offline", 150, True)
        self.advance(59)
        self.send.assert_not_called()
        self.advance(60)
        self.assertEqual(self.send.call_count, 1)
        self.advance(62)
        run.stop(self.cfg)
        self.advance(63)
        self.assertEqual(self.send.call_count, 2)
        self.assertFalse(run.running)
        self.assertFalse(run.failure)

    def test_early_stop_and_sleep_through_delay(self):
        run = self.run_test
        run.start(self.cfg, VM, "offline", 90, True)
        run.stop(self.cfg)
        self.assertFalse(run.running)
        run.start(self.cfg, VM, "offline", 90, True)
        self.advance(120)
        self.assertFalse(run.running)
        self.send.assert_not_called()

    def test_response_pending_when_stopped(self):
        run = self.run_test
        self.cfg["slack"]["delay"] = 0
        run.start(self.cfg, VM, "dns", 90, True)
        self.assertTrue(run.sender.inflight)
        run.stop(self.cfg)
        self.assertFalse(run.active)
        self.assertTrue(run.running)
        self.advance(2)
        self.assertEqual(self.send.call_count, 2)
        self.assertFalse(run.running)

    def test_no_resolution_on_failure_or_when_disabled(self):
        self.send.return_value = ("Slack inaccessible.",60)
        run = self.run_test
        run.start(self.cfg, VM, "internet", 90, True)
        self.advance(60)
        self.advance(90)
        self.assertEqual(self.send.call_count, 1)
        self.assertIn("inaccessible",run.failure)
        self.assertFalse(self.journal.history("deliveries")[0]["ok"])
        self.send.return_value = ("",1)
        self.cfg["slack"]["recovery"] = False
        run.start(self.cfg, VM, "internet", 90, True)
        self.advance(150)
        self.advance(180)
        self.assertEqual(self.send.call_count, 2)
        self.assertFalse(run.running)

    def test_no_retargeting_or_sending_after_mute(self):
        run = self.run_test
        for change in ("hook","events","enabled","hosts","maintenance"):
            self.cfg = settings()
            self.clock.return_value = 0
            run.start(self.cfg, VM, "offline", 90, True)
            if change == "maintenance":
                self.journal.maintenance(VM, 20)
            else:
                self.cfg["slack"][change] = dict(hook="dpapi:v1:other",events=[],enabled=False,hosts=[])[change]
            self.advance(60)
            self.advance(90)
            self.assertTrue(run.failure)
        self.send.assert_not_called()

    def test_validation_opt_in_and_concurrency(self):
        run = self.run_test
        for args in (("other","dns",90),(VM,"invalid",90),(VM,"offline",2),(VM,"dns",8000)):
            with self.assertRaises(ValueError):
                run.start(self.cfg,*args)
        with self.assertRaises(ValueError):
            run.start(self.cfg,VM,"offline",60,True)
        self.journal.maintenance(VM,5)
        self.assertTrue(slack_block(self.cfg,self.journal,VM,"offline",90))
        run.start(self.cfg,VM,"offline",90)
        with self.assertRaises(ValueError):
            run.start(self.cfg,"LOCAL","proxy",90)
        self.advance(100)
        self.send.assert_not_called()
        self.notify.assert_not_called()

    def test_same_real_incident_is_independent(self):
        real = SlackAlerts(self.path/"slack.json",self.journal)
        error = {VM:{"error":"confidential"}}
        self.cfg["slack"]["delay"] = 0
        self.run_test.start(self.cfg,VM,"offline",90,True)
        self.journal.observe(error,self.cfg)
        real.observe(error,self.cfg)
        real.finish()
        saved = real.path.read_bytes()
        self.journal.acknowledge(self.journal.active[VM,"offline"]["id"])
        self.advance(1)
        self.advance(90)
        self.assertEqual(self.send.call_count,3)
        self.assertNotIn("[TEST]",self.send.call_args_list[1].args[1])
        self.assertIn((VM,"offline"),self.journal.acked)
        self.assertEqual(saved,real.path.read_bytes())
        self.assertTrue(real.sent)
        ok = {VM:{"data":{"agents":[]}}}
        self.journal.observe(ok,self.cfg)
        real.observe(ok,self.cfg)
        real.finish()
        self.assertFalse(self.journal.active)
        self.assertFalse(real.sent)
        self.assertNotIn("[TEST]",self.send.call_args.args[1])


class SimulationUI(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch("monitor.DATA",Path(tmp.name)))
        self.enterContext(patch("monitor.QSystemTrayIcon.show"))
        self.enterContext(patch("monitor.QTimer.singleShot"))
        self.enterContext(patch("monitor.read",return_value={}))
        self.enterContext(patch("monitor.write"))
        self.send = self.enterContext(patch("slack_alerts.post",return_value=("",1)))
        self.w = Monitor()
        self.w.timer.stop()
        self.w.release_timer.stop()
        self.w.cfg.update(settings())
        self.w.next_poll = float("inf")
        self.w.exiting = True
        self.addCleanup(self.w.close)

    def test_confirmation_then_close_and_reopen(self):
        self.enterContext(patch("slack_alerts.threading.Thread",Inline))
        clock = self.enterContext(patch("time.monotonic",return_value=0))
        dlg = SimulationDialog(self.w,self.w,VM)
        self.assertEqual(dlg.machine.currentData(),VM)
        self.assertFalse(dlg.slack.isChecked())
        dlg.seconds.setValue(30)
        self.assertFalse(dlg.slack.isEnabled())
        dlg.seconds.setValue(90)
        dlg.slack.click()
        with patch.object(self.w,"message",return_value=QMessageBox.StandardButton.No) as confirm:
            dlg.action.click()
            self.assertFalse(self.w.simulation.running)
            confirm.return_value = QMessageBox.StandardButton.Yes
            dlg.action.click()
        self.assertTrue(self.w.simulation.running)
        dlg.reject()
        self.assertFalse(dlg.timer.isActive())
        self.w.set_mode("panel")
        self.assertTrue(any(b.text().startswith("[TEST]") for b in self.w.findChildren(QPushButton)))
        clock.return_value = 60
        self.w.tick()
        self.w.tick()
        self.assertEqual(self.send.call_count,1)
        reopened = SimulationDialog(self.w,self.w,"LOCAL")
        self.assertEqual(reopened.machine.currentData(),VM)
        self.assertFalse(reopened.machine.isEnabled())
        clock.return_value = 90
        self.w.tick()
        self.w.tick()
        reopened.refresh()
        self.assertFalse(reopened.slack.isChecked())
        self.assertIn("Rétabli",reopened.status.text())
        self.assertEqual(self.send.call_count,2)
        self.assertFalse(self.w.records)
        reopened.reject()

    def test_incident_dialog_passes_selected_host(self):
        dlg = IncidentDialog(self.w,self.w.journal,["LOCAL",VM])
        dlg.filter.setCurrentIndex(2)
        with patch.object(self.w,"open_simulation") as show:
            dlg.simulate.click()
            show.assert_called_once_with(VM,dlg)
        dlg.reject()
        self.send.assert_not_called()
