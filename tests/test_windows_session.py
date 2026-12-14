import unittest
from windows_session import evaluate_console
from viewmodel import console_checks,with_console_counts
class ConsoleTests(unittest.TestCase):
    def test_console(self):
        self.assertEqual(evaluate_console(1,True,0,0,False,True),"ready")
        self.assertEqual(evaluate_console(1,True,0,0,True,True),"locked")
        self.assertEqual(evaluate_console(1,True,2,0,False,True),"not_console")
        self.assertEqual(evaluate_console(1,True,0,4,False,True),"inactive")
        self.assertEqual(evaluate_console(0xffffffff,None,None,None,None,None),"no_console")
        self.assertEqual(evaluate_console(1,False,0,0,None,None),"no_console")
        self.assertEqual(evaluate_console(1,True,0,0,False,False),"wrong_user")
        self.assertEqual(evaluate_console(1,True,0,0,None,True),"unknown")
        self.assertEqual(evaluate_console(1,True,0,0,False,None),"unknown")
    def test_checks_counts(self):
        cfg={"hosts":[{"name":"VM","require_console":True},{"name":"other"}]}
        records={"VM":{"data":{"console_session":{"state":"locked"}}},"other":{"data":{"console_session":{"state":"locked"}}}}
        checks=console_checks(records,cfg)
        self.assertEqual(set(checks),{"VM"})
        self.assertEqual(with_console_counts([{"level":"ok"}],checks)["error"],1)
        self.assertEqual(with_console_counts([{"level":"ok"}],checks)["ok"],1)
        self.assertEqual(console_checks({"VM":{"data":{}}},cfg)["VM"]["state"],"unsupported")
        self.assertEqual(console_checks({"VM":{"error":"offline"}},cfg)["VM"]["state"],"offline")
        self.assertEqual(with_console_counts([],console_checks({"VM":{"data":{"console_session":{"state":"ready"}}}},cfg))["ok"],0)
