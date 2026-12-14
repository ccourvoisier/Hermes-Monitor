import unittest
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
