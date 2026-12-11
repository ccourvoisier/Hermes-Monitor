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
    def test_connection(self):
        self.assertEqual(health_state({},2),"warning")
        self.assertEqual(health_state({"PC":{"error":"offline"}},1),"error")
if __name__=="__main__":unittest.main()
