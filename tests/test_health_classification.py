import unittest
from unittest.mock import patch, Mock
from datetime import datetime, timezone
from core import classify, platform_summary
from viewmodel import rows,counts
class HealthClassificationTests(unittest.TestCase):
    def test_degraded_gateway(self):
        p=platform_summary({"platforms":{"slack":{"state":"fatal","error_code":"missing_slack_app_token","error_message":"SECRET"}}},"default",False)
        self.assertEqual(p,[{"name":"slack","state":"fatal","error_code":"missing_slack_app_token","needs_attention":False}])
        self.assertEqual(classify("degraded",[],True,0,p),"warning")
        self.assertEqual(classify("degraded",[{"enabled":True,"overdue":False,"last_status":"failed"}],True,0,p),"error")
    def test_no_runtime(self):
        self.assertEqual(classify("unknown",[],True,None,[],True),"idle")
        self.assertEqual(classify("unknown",[],True,None,[],False),"unknown")
        self.assertEqual(classify("stopped",[],True,None,[],True),"error")
    def test_older_collector(self):
        a={"name":"default","gateway":"degraded","level":"error","jobs":[]}
        r=rows({"PC":{"data":{"agents":[a]}}},{})
        self.assertEqual(counts(r)["warning"],1)
    def test_offline_never_idle(self):
        a={"name":"p","level":"idle"}
        r=rows({"VM":{"error":"offline"}},{"VM":{"agents":[a]}})
        self.assertEqual(counts(r)["warning"],1)
    def test_platform_from_previous_pid(self):
        rt={"pid":42,"platforms":{"slack":{"writer_pid":41,"state":"fatal"},"other":{"writer_pid":42,"state":"fatal"}}}
        p=platform_summary(rt,"default",False)
        self.assertEqual([x["name"] for x in p],["other"])
        self.assertEqual(classify("running",[],True,0,p),"warning")
        del rt["platforms"]["other"]
        self.assertEqual(classify("running",[],True,0,platform_summary(rt,"default",False)),"ok")
    def test_legacy_platform_timestamp(self):
        born=1765480000
        proc=Mock();proc.create_time.return_value=born
        timestamp=lambda n:datetime.fromtimestamp(n,timezone.utc).isoformat()
        rt={"pid":42,"platforms":{"old":{"state":"fatal","updated_at":timestamp(born-60)},"new":{"state":"fatal","updated_at":timestamp(born+60)},"unknown":{"state":"fatal"}}}
        with patch("core.psutil.Process",return_value=proc):
            self.assertEqual([p["name"] for p in platform_summary(rt,"default",False)],["new","unknown"])
    def test_gateway_still_degraded_without_platforms(self):
        self.assertEqual(classify("degraded",[],True,0,[]),"warning")
