"""Headless Qt smoke test for three modes; no network or timer processing."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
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
