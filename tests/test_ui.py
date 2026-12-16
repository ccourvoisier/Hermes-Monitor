"""Headless Qt smoke test for three modes; no network or timer processing."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QMessageBox, QDialog
from PySide6.QtCore import Qt, QTimer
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
                with patch.object(w,"message") as info,patch.object(w,"open_update") as open_update:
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
    def test_confirmation_above_permanent_panel(self):
        app=QApplication.instance() or QApplication([])
        with patch("monitor.read",return_value={}),patch("monitor.write"),patch("monitor.QSystemTrayIcon.show"):
            w=Monitor()
            try:
                w.set_mode("panel")
                w.update=("v9.0.0","abcdef")
                observed=[]
                def reject(box):
                    observed.append((bool(box.windowFlags() & Qt.WindowType.WindowStaysOnTopHint), box.windowModality(), w.dialog_open))
                    return QDialog.DialogCode.Rejected
                with patch.object(QDialog,"exec",reject),patch("monitor.subprocess.Popen") as popen:
                    w.open_update()
                    popen.assert_not_called()
                self.assertEqual(observed,[(True,Qt.WindowModality.ApplicationModal,True)])
                self.assertFalse(w.dialog_open)
                self.assertEqual(w.mode,"panel")
            finally:
                w.timer.stop();w.release_timer.stop();w.tray.hide();w.exiting=True;w.close()
    def test_auto_docking_and_manual_override(self):
        app=QApplication.instance() or QApplication([])
        from docking import Rect
        with patch("monitor.read",return_value={}),patch("monitor.write"),patch("monitor.QSystemTrayIcon.show"):
            w=Monitor()
            try:
                w.dock_top()
                area=w.screen().availableGeometry()
                self.assertEqual(w.y(),area.y())
                w.cfg["dock_fraction"]=.25
                w.dock_top()
                center=w.x()+w.width()//2
                self.assertEqual(center,area.x()+round(area.width()*.25))
                w.set_mode("normal");w.dock_top()
                self.assertEqual(w.y(),area.y())
                w.cfg["auto_dock"]=False
                w.move(area.x()+30,area.y()+40)
                w.dock_top()
                self.assertEqual(w.y(),area.y()+40)
                w.enable_dock()
                self.assertEqual(w.y(),area.y())
            finally:
                w.timer.stop();w.release_timer.stop();w.tray.hide();w.exiting=True;w.close()

class AdminUI(unittest.TestCase):
    def test_apply_and_session_dependencies(self):
        from admin_dialog import AdminDialog
        from administration import Collector
        from pathlib import Path
        import tempfile
        app=QApplication.instance() or QApplication([])
        owner=QDialog()
        with tempfile.TemporaryDirectory() as d, patch.object(AdminDialog,"request") as send:
            service=Collector(Path(d)/"config.json",dict(home=d))
            dlg=AdminDialog(owner,dict(name="Test",url="https://test"),"dummy")
            dlg.data=service.diagnostics()
            dlg.populate(dlg.data,"diagnostics")
            dlg.checks["require_console"].setChecked(True)
            dlg.checks["check_session"].click()
            self.assertFalse(dlg.checks["require_console"].isChecked())
            self.assertFalse(dlg.checks["require_console"].isEnabled())
            dlg.interval.setValue(30)
            dlg.apply.click()
            op,body=send.call_args.args
            self.assertEqual(op,"config")
            self.assertEqual(body["settings"]["interval"],30)
            self.assertEqual(body["revision"],service.revision)
            self.assertNotIn("token",body["settings"])
            dlg.reject()
            self.assertEqual(dlg.token,"")

    def test_legacy_collectors_hide_admin(self):
        app=QApplication.instance() or QApplication([])
        with patch("monitor.read",return_value={}),patch("monitor.write"),patch("monitor.QSystemTrayIcon.show"):
            w=Monitor()
            try:
                data=dict(version="0.5.3",agents=[],hermes_found=True,remote_update_enabled=True)
                w.records={"VM":{"data":data}}
                w.set_mode("panel")
                self.assertNotIn("Administrer",[b.text() for b in w.findChildren(QPushButton)])
                data["admin_capabilities"]=["diagnostics"]
                w.render()
                self.assertIn("Administrer",[b.text() for b in w.findChildren(QPushButton)])
            finally:
                w.timer.stop();w.release_timer.stop();w.tray.hide();w.exiting=True;w.close()
