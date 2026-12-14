import unittest
from unittest.mock import patch
import remote_update as u
from core import remote_update
class RemoteUpdateTests(unittest.TestCase):
    def test_refuses_concurrent(self):
        with patch.object(u,"update_status",return_value={"state":"running"}),patch.object(u,"scheduled") as run:
            self.assertFalse(u.request_update());run.assert_not_called()
    def test_fixed_task_only(self):
        with patch.object(u,"update_status",return_value={"state":"idle"}),patch.object(u,"set_status"),patch.object(u,"scheduled") as run:
            self.assertTrue(u.request_update());run.assert_called_once_with("/Run","/TN","HermesMonitorCollectorUpdate")
    def test_requires_https(self):
        with self.assertRaises(ValueError):remote_update("http://localhost:8765","token","0"*64)
