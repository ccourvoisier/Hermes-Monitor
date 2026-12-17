import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QLineEdit, QMessageBox, QPushButton, QListWidget
from admin_dialog import AdminDialog
from administration import Collector
from core import TokenRejected
from credentials import AdminTokens
from monitor import Monitor

VM = dict(name="Test", url="https://127.0.0.1:8765", pin="a"*64, token="test-reader")
SECRET = "dummy-token-never-write-plaintext"


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.cache = AdminTokens(self.directory)
        if os.name != "nt":
            # Use real user DPAPI on Windows, reversible stub on other platforms.
            self.enterContext(patch("credentials._transform", lambda raw, decrypt: raw[::-1]))

    def test_session_and_forget(self):
        self.cache.remember(VM, SECRET, False)
        self.assertEqual(self.cache.lookup(VM), SECRET)
        self.assertFalse(self.cache.path(VM).exists())
        self.assertIsNone(AdminTokens(self.directory).lookup(VM))
        self.cache.forget(VM)
        self.assertFalse(self.cache.contains(VM))

    def test_persistence_bound_to_collector(self):
        self.cache.remember(VM, SECRET, True)
        sealed = self.cache.path(VM).read_text()
        self.assertNotIn(SECRET, sealed)
        other = AdminTokens(self.directory)
        self.assertEqual(other.lookup(VM), SECRET)
        for change in (dict(url="https://other"), dict(name="other"), dict(pin="b"*64)):
            changed = dict(VM, **change)
            self.assertIsNone(other.lookup(changed))
            other.path(changed).write_text(sealed)
            self.assertIsNone(other.lookup(changed))
        other.forget(VM)
        self.assertIsNone(self.cache.lookup(VM))

    def test_corruption_and_no_plaintext_fallback(self):
        for value in (SECRET, "dpapi:v1:!"):
            self.cache.path(VM).write_text(value)
            self.assertIsNone(self.cache.lookup(VM))
        self.cache.forget(VM)
        with patch("credentials.protect", side_effect=OSError()), self.assertRaises(OSError):
            self.cache.remember(VM, SECRET, True)
        self.assertFalse(self.cache.path(VM).exists())
        self.assertEqual(self.cache.lookup(VM), SECRET)


class AccessUI(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.enterContext(patch("monitor.read", return_value={}))
        self.enterContext(patch("monitor.write"))
        self.enterContext(patch("monitor.fetch_all",return_value={}))
        self.enterContext(patch("monitor.QSystemTrayIcon.show"))
        self.enterContext(patch("monitor.QTimer.singleShot"))
        self.enterContext(patch("monitor.threading.Thread", side_effect=InlineThread))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = Monitor()
        self.w.admin_tokens = AdminTokens(Path(tmp.name)/"vault")
        self.w.cfg.update(hosts=[VM], local=False)
        self.w.timer.stop()
        self.w.release_timer.stop()
        self.w.next_poll = float("inf")
        self.addCleanup(self.close_widget)
        self.diagnostic = Collector(Path(tmp.name)/"collector.json",dict(home=tmp.name)).diagnostics()

    def close_widget(self):
        self.w.tray.hide()
        self.w.exiting = True
        self.w.close()

    def enter(self, dialog):
        if isinstance(dialog, AdminDialog):
            dialog.receive()
            return dialog.result()
        edit = dialog.findChild(QLineEdit)
        self.assertEqual(edit.echoMode(), QLineEdit.EchoMode.Password)
        edit.setText(SECRET)
        self.assertFalse(dialog.findChild(QCheckBox).isChecked())
        return QDialog.DialogCode.Accepted

    def test_update_then_admin_only_one_prompt(self):
        with patch.object(self.w,"exec_foreground",side_effect=self.enter) as dialogs, \
             patch.object(self.w,"message",return_value=QMessageBox.StandardButton.Yes), \
             patch("monitor.remote_update",return_value={"accepted":True}), \
             patch("admin_dialog.remote_admin",return_value=self.diagnostic) as request:
            self.w.update_collector("Test")
            self.w.tick()
            self.w.administer("Test")
            self.assertEqual(dialogs.call_count, 2)  # one prompt, one administration window
            request.assert_called_once_with(VM["url"],SECRET,VM["pin"],"diagnostics",None)
            self.assertNotIn(SECRET, repr(self.w.cfg))

    def test_opt_in_only_after_authentication(self):
        def remember(dialog):
            result = self.enter(dialog)
            if not isinstance(dialog,AdminDialog):
                dialog.findChild(QCheckBox).setChecked(True)
            return result
        if os.name!="nt":
            self.enterContext(patch("credentials._transform", lambda raw, decrypt: raw[::-1]))
        with patch.object(self.w,"exec_foreground",side_effect=remember), \
             patch("admin_dialog.remote_admin",side_effect=[OSError(), self.diagnostic]):
            self.w.administer("Test")
            self.assertFalse(self.w.admin_tokens.contains(VM))
            self.w.administer("Test")
            self.assertEqual(AdminTokens(self.w.admin_tokens.directory).lookup(VM), SECRET)
            self.assertEqual(self.w.admin_login(VM), (SECRET,None))

    def test_refused_admin_reprompts_and_remembers_replacement(self):
        self.w.admin_tokens.remember(VM,"old",False)
        with patch.object(self.w,"exec_foreground",side_effect=self.enter) as dialogs, \
             patch("admin_dialog.remote_admin",side_effect=[TokenRejected(), self.diagnostic]):
            self.w.administer("Test")
            self.assertEqual(dialogs.call_count, 3)
            self.assertEqual(self.w.admin_tokens.lookup(VM),SECRET)

    def test_failed_update_only_forgets_on_401(self):
        self.w.admin_tokens.remember(VM, SECRET, False)
        with patch.object(self.w,"message",return_value=QMessageBox.StandardButton.Yes), \
             patch("monitor.remote_update",side_effect=[OSError(), TokenRejected()]):
            for expected in [SECRET, None]:
                self.w.update_collector("Test")
                self.w.tick()
                self.assertEqual(self.w.admin_tokens.lookup(VM),expected)

    def test_forget_from_settings_without_removing_host(self):
        self.w.admin_tokens.remember(VM, SECRET, False)
        def forget(dlg):
            dlg.findChild(QListWidget).setCurrentRow(0)
            btn = next(b for b in dlg.findChildren(QPushButton) if b.text()=="Oublier le token admin")
            self.assertTrue(btn.isEnabled())
            btn.click()
            self.assertFalse(btn.isEnabled())
            return QDialog.DialogCode.Rejected
        with patch.object(self.w,"exec_foreground",side_effect=forget):
            self.w.settings()
        self.assertIsNone(self.w.admin_tokens.lookup(VM))
        self.assertEqual(self.w.cfg["hosts"],[VM])


class InlineThread:
    def __init__(self,target,args=(),daemon=None):
        self.target,self.args=target,args

    def start(self):
        self.target(*self.args)
