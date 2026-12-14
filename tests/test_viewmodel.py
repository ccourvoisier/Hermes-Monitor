import unittest
from viewmodel import rows,counts,health_state
class ViewTests(unittest.TestCase):
    def test_stale(self):
        a={"name":"one","level":"ok","active":0}
        d={"agents":[a],"hermes_found":True}
        result=rows({"VM":{"error":"offline"}},{"VM":d})
        self.assertEqual(counts(result)["warning"],1)
        self.assertTrue(result[0]["stale"])
    def test_unknown_activity(self):
        r=rows({"PC":{"data":{"agents":[{"name":"a","level":"ok","active":None}]}}},{})
        self.assertEqual(r[0]["level"],"warning")
    def test_shared_gateway_unknown_activity_is_not_warning(self):
        a={"name":"shared","level":"ok","active":None,"shared":True,"gateway":"running","cron_readable":True}
        records={"PC":{"data":{"agents":[a]}}}
        self.assertEqual(rows(records,{})[0]["level"],"ok")
        for field,value in (("level","warning"),("level","error"),("gateway","unknown"),("cron_readable",False)):
            changed={**a,field:value}
            expected="error" if value=="error" else "warning"
            self.assertEqual(rows({"PC":{"data":{"agents":[changed]}}},{})[0]["level"],expected)
        self.assertEqual(rows({"PC":{"error":"offline"}},{"PC":{"agents":[a]}})[0]["level"],"warning")
    def test_connection(self):
        self.assertEqual(health_state({},2),"warning")
        self.assertEqual(health_state({"PC":{"error":"offline"}},1),"error")
if __name__=="__main__":unittest.main()
