"""No connection to Slack. Exercise real DPAPI on Windows and stub delivery."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from monitor import Monitor
from slack_alerts import EVENTS, SlackAlerts, observations, post
from slack_settings import SlackSettings

URL = "https://hooks.slack.com" + "/services/TEST/TEST/never-a-real-credential"
HOOK = "dpapi:v1:test"
OFFLINE = {"VM": {"error": "sensitive network error"}}
OK = {"VM": {"data": {"proxy": "ok", "console_session": {"state": "ready"}}}}


class InlineThread:
    def __init__(self, target, daemon):
        self.target = target

    def start(self):
        self.target()


class Incidents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name)/"delivery.json"
        self.sender = SlackAlerts(self.file)
        self.options = dict(enabled=True, hook=HOOK, delay=0, events=list(EVENTS),
                            hosts=["VM"], recovery=True)
        self.cfg = dict(slack=self.options, hosts=[dict(name="VM", require_console=True)])
        self.post = self.enterContext(patch("slack_alerts.post", return_value=("",1)))
        self.clock = self.enterContext(patch("slack_alerts.time.monotonic",return_value=0))
        self.enterContext(patch("slack_alerts.threading.Thread", InlineThread))

    def observe(self, seconds, records):
        self.clock.return_value = seconds
        self.sender.observe(records,self.cfg)
        self.sender.finish()

    def test_confirm_then_recover_and_deduplicate_across_restart(self):
        self.options["delay"] = 60
        self.observe(0,OFFLINE)
        self.observe(30,OK)
        self.observe(60,OFFLINE)
        self.observe(90,OFFLINE)
        self.post.assert_not_called()
        self.observe(120,OFFLINE)
        self.assertIn("Collecteur inaccessible", self.post.call_args.args[1])
        self.assertNotIn("sensitive", self.post.call_args.args[1])
        self.assertNotIn(HOOK,self.file.read_text())
        self.sender = SlackAlerts(self.file)
        self.observe(150,OFFLINE)
        self.observe(220,OFFLINE)
        self.assertEqual(self.post.call_count,1)
        self.observe(250,OK)
        self.assertIn("Résolu",self.post.call_args.args[1])
        self.observe(280,OK)
        self.assertEqual(self.post.call_count,2)

    def test_offline_never_resolves_other_events(self):
        self.options["events"] = ["proxy","console"]
        self.observe(0,{"VM":{"data":{"proxy":"error","console_session":{"state":"locked"}}}})
        self.assertIn("verrouillée",self.post.call_args.args[1])
        self.observe(20,OFFLINE)
        self.observe(40,{"VM":{"data":{"proxy":"disabled","console_session":{"state":"unknown"}}}})
        self.assertEqual(self.post.call_count,1)
        self.observe(60,OK)
        self.assertEqual(self.post.call_args.args[1].count("Résolu"),2)

    def test_only_enabled_hosts_and_events(self):
        self.sender.observe(OFFLINE,{})
        self.options["enabled"] = False
        self.observe(0, OFFLINE)
        self.options["enabled"] = True
        self.observe(20, {"LOCAL":{"error":"secret"}})
        self.options["events"] = ["cron"]
        self.observe(40,OFFLINE)
        self.post.assert_not_called()

    def test_cron_gateway_and_no_details(self):
        job = dict(enabled=True, last_status="failed", overdue=False, name="CONFIDENTIAL")
        agent = dict(name="CONFIDENTIAL",gateway="stopped",jobs=[job],cron_readable=True)
        self.observe(0,{"VM":{"data":{"agents":[agent]}}})
        text = self.post.call_args.args[1]
        self.assertNotIn("CONFIDENTIAL",text)
        self.assertIn("Gateway arrêté",text)
        self.assertIn("Tâche Hermes",text)
        self.assertEqual(self.post.call_count,1)
        result=list(observations({"VM":{"data":{"agents":[dict(agent,gateway="degraded",jobs=[])]}}},self.cfg))
        self.assertIn(("VM","degraded",True,""),result)

    def test_failed_delivery_retries_only_after_cooldown(self):
        self.post.side_effect = [("Limite Slack", 80), ("",1)]
        self.observe(0,OFFLINE)
        self.assertTrue(self.sender.error)
        self.observe(60,OFFLINE)
        self.assertEqual(self.post.call_count,1)
        self.observe(90,OFFLINE)
        self.assertFalse(self.sender.error)
        self.observe(120,OFFLINE)
        self.assertEqual(self.post.call_count,2)

    def test_silent_resolution_allows_new_incident(self):
        self.options["recovery"]=False
        self.observe(0, OFFLINE)
        self.observe(30, OK)
        self.assertEqual(self.post.call_count,1)
        self.observe(60, OFFLINE)
        self.assertEqual(self.post.call_count,2)

    def test_configuration_change_discards_old_result(self):
        self.sender.observe(OFFLINE,self.cfg)
        self.options["hook"]=HOOK+"new"
        self.sender.configure(self.options)
        self.sender.finish()
        self.assertFalse(self.sender.sent)
        self.observe(10,OFFLINE)
        self.assertEqual(self.post.call_count,2)


class Delivery(unittest.TestCase):
    def test_only_exact_https_webhook_and_no_redirects(self):
        with patch("slack_alerts.http.client.HTTPSConnection") as https:
            for url in (URL.replace("https:", "http:"), URL+"?query", URL+"#secret",
                        URL.replace(".com",".com.other"),URL.replace(".com",".com@other"), URL+"\n"):
                with patch("slack_alerts.reveal",return_value=url):
                    self.assertTrue(post(HOOK,"test")[0])
            self.assertTrue(post(URL,"test")[0])
            https.assert_not_called()
            with patch("slack_alerts.reveal",return_value=URL):
                response=https.return_value.getresponse.return_value
                response.status=302
                self.assertIn("302",post(HOOK,"test")[0])
                https.assert_called_once_with("hooks.slack.com",timeout=7)
                response.status=429
                response.getheader.return_value="123"
                self.assertEqual(post(HOOK,"test")[1],123)
                response.status=200
                response.read.return_value=b"ok"
                self.assertFalse(post(HOOK,"test")[0])
                https.return_value.request.side_effect=OSError(URL)
                self.assertNotIn(URL,post(HOOK,"test")[0])


class Settings(unittest.TestCase):
    def setUp(self):
        self.app=QApplication.instance() or QApplication([])
        if os.name!="nt":
            self.enterContext(patch("credentials._transform", lambda raw, decrypt:raw[::-1]))

    def test_disabled_default_secret_reuse_and_delete(self):
        tab=SlackSettings({})
        tab.sync_hosts(["LOCAL","VM"])
        self.assertFalse(tab.settings()["enabled"])
        tab.enabled.setChecked(True)
        with self.assertRaises(ValueError):
            tab.settings()
        tab.edit.setText(URL)
        tab.hosts["LOCAL"].setChecked(False)
        result=tab.settings()
        self.assertNotIn(URL,json.dumps(result))
        self.assertEqual(result["hosts"],["VM"])
        tab=SlackSettings(result)
        tab.sync_hosts(["LOCAL","VM","new"])
        self.assertEqual(tab.settings(),result)
        self.assertEqual(tab.edit.text(),"")
        tab.clear_hook()
        self.assertFalse(tab.settings()["enabled"])
        self.assertFalse(tab.settings()["hook"])

    def test_test_button_is_explicit(self):
        with patch("slack_settings.post",return_value=("",1)) as send, \
             patch("slack_settings.threading.Thread",InlineThread):
            tab=SlackSettings({})
            tab.edit.setText(URL)
            send.assert_not_called()
            tab.test.click()
            tab.finish_test()
            self.assertIn("accepté",tab.status.text())
            send.assert_called_once()
            self.assertFalse(tab.enabled.isChecked())

    def test_save_from_widget(self):
        with patch("monitor.QSystemTrayIcon.show"),patch("monitor.QTimer.singleShot"), \
             patch("monitor.read",return_value={}),patch("monitor.write") as write:
            w=Monitor()
            w.timer.stop()
            w.release_timer.stop()
            try:
                def save(dialog):
                    tab=dialog.findChild(SlackSettings)
                    tab.enabled.setChecked(True)
                    tab.edit.setText(URL)
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                    return dialog.result()
                with patch.object(w,"exec_foreground",side_effect=save):
                    w.settings()
                write.assert_called_once()
                self.assertTrue(w.cfg["slack"]["enabled"])
                self.assertNotIn(URL,json.dumps(w.cfg))
            finally:
                w.exiting=True
                w.tray.hide()
                w.close()
