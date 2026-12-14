"""Headless Qt smoke test for three modes; no network or timer processing."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from monitor import Monitor
class UiSmoke(unittest.TestCase):
    def test_modes(self):
        app=QApplication.instance() or QApplication([])
        with patch("monitor.read",return_value={}),patch("monitor.write"),patch("monitor.QSystemTrayIcon.show"):
            w=Monitor()
            try:
                self.assertEqual(w.mode,"hyper")
                self.assertEqual(w.width(),150)
                w.set_mode("normal")
                self.assertGreaterEqual(w.width(),460)
                w.set_mode("panel")
                self.assertEqual(w.height(),620)
                w.select("error")
                self.assertEqual(w.filter,"error")
            finally:
                w.timer.stop();w.release_timer.stop();w.tray.hide();w.exiting=True;w.close()
    def test_update_status_inline(self):
        app=QApplication.instance() or QApplication([])
        with patch("monitor.read",return_value={}),patch("monitor.write"),patch("monitor.QSystemTrayIcon.show"):
            w=Monitor()
            try:
                w.dialog_open=True
                status,check,install=QLabel(),QPushButton(),QPushButton()
                w.settings_update_widgets=(status,check,install)
                w.update_busy=True;w.sync_update_widgets()
                self.assertIn("cours",status.text())
                self.assertFalse(check.isEnabled())
                self.assertFalse(install.isEnabled())
                w.next_poll=float("inf")
                w.update_manual=True
                w.q.put(("update",(("v9.0.0","abcdef"),True)))
                with patch("monitor.QMessageBox.information") as info,patch.object(w,"open_update") as open_update:
                    w.tick()
                    info.assert_not_called();open_update.assert_not_called()
                self.assertIn("v9.0.0",status.text())
                self.assertTrue(install.isEnabled())
                w.q.put(("update_error",("Git indisponible",True)))
                w.tick()
                self.assertIn("Git indisponible",status.text())
                self.assertFalse(install.isEnabled())
            finally:
                w.timer.stop();w.release_timer.stop();w.tray.hide();w.exiting=True;w.close()
