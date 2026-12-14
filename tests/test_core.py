import tempfile, unittest, json
from unittest.mock import patch, Mock
from pathlib import Path
from datetime import datetime, timedelta, timezone
from core import jobs, profile_dirs, remote, gateway, snapshot

class CoreTests(unittest.TestCase):
    def test_jobs_redact_and_overdue(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); (root/"cron").mkdir()
            past=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()
            (root/"cron"/"jobs.json").write_text(json.dumps({"jobs":[
                {"id":"a","name":"Test","prompt":"SECRET","enabled":True,"next_run_at":past},
                {"id":"b","enabled":False,"state":"paused","next_run_at":past}]}))
            result,valid=jobs(root)
            self.assertTrue(valid);self.assertTrue(result[0]["overdue"])
            self.assertFalse(result[1]["overdue"]);self.assertNotIn("prompt",result[0])
    def test_bad_cron(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"cron").mkdir();(root/"cron"/"jobs.json").write_text("{")
            self.assertEqual(jobs(root),([],False))
    def test_discovery(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/"profiles"/"test";p.mkdir(parents=True)
            (p/"config.yaml").touch()
            self.assertEqual([x[0] for x in profile_dirs(root)],["default","test"])
            self.assertEqual(gateway(p)[0],"unknown")
    def test_windows_gateway_birth_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            born=1765480000.25
            proc=Mock()
            proc.cmdline.return_value=["python.exe","-m","hermes_cli.main","gateway","run"]
            proc.is_running.return_value=True
            proc.status.return_value="running"
            proc.create_time.return_value=born
            (root/"gateway_state.json").write_text(json.dumps({"pid":42,"gateway_state":"running","active_agents":0}))
            with patch("core.psutil.Process",return_value=proc), patch("core.os.name","nt"):
                for stamp in (born,round(born*100)):
                    (root/"gateway.pid").write_text(json.dumps({"pid":42,"start_time":stamp}))
                    self.assertEqual(gateway(root)[0],"running")
                (root/"gateway.pid").write_text(json.dumps({"pid":42,"start_time":round((born-60)*100)}))
                self.assertEqual(gateway(root)[0],"stopped")
    def test_http_refused(self):
        with self.assertRaises(ValueError):remote("http://localhost:8765","token","0"*64)
    def test_missing_home(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(snapshot(Path(d)/"missing",0)["hermes_found"])
if __name__=="__main__":unittest.main()
