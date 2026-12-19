import unittest
from unittest.mock import patch
import test_feishu_budget as base
import collect_feishu as c

class BudgetFlow(unittest.TestCase):
    setUp=base.CollectorTests.setUp
    def test_idle_zero(self):
        with patch.object(c,'portal_budget',return_value={}),patch.object(c,'collect_round',return_value=0) as run:
            self.assertEqual(c.main([]),0)
            self.assertEqual(c.main([]),0)
            self.assertEqual(run.call_count,1)
    def test_event(self):
        grant=dict(allow=45,events={'chats':123},blocked=False,bound=True)
        with patch.object(c,'portal_budget',return_value=grant),patch.object(c,'collect_round',return_value=0) as run:
            c.save_usage(dict(month=c.quota_month(),last_ok=c.time.time(),calls=0))
            c.main([])
            self.assertEqual(run.call_args.args[1].events,{'chats':123})
            c.main([])
            self.assertEqual(run.call_count,1)
    def test_outage(self):
        with patch.object(c,'portal_budget',side_effect=TimeoutError()),patch.object(c,'collect_round') as run:
            self.assertEqual(c.main([]),1)
            run.assert_not_called()
            self.assertNotIn("blocked",c.load_usage())
    def test_circuit(self):
        with patch.object(c,'portal_budget',return_value={'blocked':True}) as lease,patch.object(c,'collect_round') as run:
            c.main([])
            c.main([])
            run.assert_not_called()
            self.assertEqual(lease.call_count,1)
            self.assertTrue(c.load_usage()['blocked'])
    def test_coordinated_never_bypasses(self):
        with patch.object(c,'portal_budget',return_value={}):
            with self.assertRaises(c.BudgetWait):c.schedule({'coordinated':True},500000,False)
    def test_budget_without_lost_event(self):
        with patch.object(c,'portal_budget',return_value=dict(allow=1,events={'docs':22})),patch.object(c,'collect_round',side_effect=c.BudgetWait()):
            self.assertEqual(c.main([]),1)
            self.assertNotIn('seen',c.load_usage())
            self.assertNotIn('blocked',c.load_usage())
        m=c.Meter({})
        m.left=1
        m.request(lambda:{})
        with self.assertRaises(c.BudgetWait):m.request(lambda:self.fail())
        self.assertEqual(m.usage['calls'],1)
