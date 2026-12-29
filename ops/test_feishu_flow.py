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
            c.save_usage(dict(month=c.quota_month(),last_ok=c.time.time()-3600,calls=0))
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

    def test_merge_events_from_legacy_state(self):
        now = 1800000000
        c.save_usage(dict(month=c.quota_month(), last_ok=now, calls=0, seen={"docs": 1}))
        data = dict(allow=48, events={"docs": 2}, bound=True)
        with patch.object(c, "portal_budget", return_value=data) as lease, \
             patch.object(c, "collect_round", return_value=0) as run, \
             patch.object(c.time, "time", return_value=now + 600) as clock:
            self.assertEqual(c.main([]), 0)
            lease.assert_not_called()
            self.assertEqual(c.load_usage()["seen"], {"docs": 1})
            data["events"]["docs"] = 4
            clock.return_value = now + 3600
            self.assertEqual(c.main([]), 0)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(c.load_usage()["seen"], {"docs": 4})
            clock.return_value = now + 7200
            self.assertEqual(c.main([]), 0)
            self.assertEqual(run.call_count, 1)

    def test_failure_cooldown_and_recovery(self):
        now = 1800000000
        data = dict(allow=48, events={"chats": 17}, bound=True)
        with patch.object(c, "portal_budget", return_value=data) as lease, \
             patch.object(c, "collect_round", side_effect=[1, 0]) as run, \
             patch.object(c.time, "time", return_value=now) as clock:
            self.assertEqual(c.main([]), 1)
            clock.return_value = now + 3600
            self.assertEqual(c.main([]), 1)
            self.assertEqual(lease.call_count, 1)
            self.assertNotIn("seen", c.load_usage())
            clock.return_value = now + 7200
            self.assertEqual(c.main([]), 0)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(c.load_usage()["seen"], {"chats": 17})
            self.assertFalse(c.load_usage()["incomplete"])

    def test_local_ceiling_does_not_reserve_or_fall_back(self):
        usage = dict(month=c.quota_month(), calls=c.LOCAL_MONTHLY_LIMIT)
        c.save_usage(usage)
        with patch.object(c, "portal_budget") as lease, patch.object(c, "collect_round") as run:
            self.assertEqual(c.main([]), 1)
            self.assertEqual(c.main(["--retry-quota"]), 1)
            run.assert_not_called()
            lease.assert_not_called()
        usage["calls"] -= 1
        with patch.object(c, "portal_budget", return_value={"allow": 48}):
            self.assertEqual(c.schedule(usage, 1800000000, False)[0], 1)

    def test_abort_after_request_keeps_attempt_and_count(self):
        def interrupt(st, meter):
            def interrupted():
                usage = c.load_usage()
                self.assertEqual(usage["calls"], 1)
                self.assertTrue(usage["incomplete"])
                raise KeyboardInterrupt
            meter.request(interrupted)
        with patch.object(c, "portal_budget", return_value={}), \
             patch.object(c, "collect_round", side_effect=interrupt) as run:
            with self.assertRaises(KeyboardInterrupt):
                c.main([])
            self.assertEqual(c.main([]), 1)
            self.assertEqual(run.call_count, 1)

    def test_event_does_not_reset_all_document_timestamps(self):
        now = 1800000000
        docs = {"new": {"checked": now - 50, "fmt": c.DOC_FMT},
                "old": {"checked": now - 8000, "fmt": c.DOC_FMT},
                "denied": {"checked": now - 8000, "fmt": c.DOC_FMT, "error": "403"}}
        self.assertEqual(list(c._due_documents(docs, docs, now)), [])
        self.assertEqual([t for t,_ in c._due_documents(docs, docs, now, True)], ["old"])
        st = {"my_docs_at": now - 8000, "docs": docs}
        c.save_state(st)
        with patch.object(c, "portal_budget", return_value={"allow": 48, "events": {"docs": 2}}), \
             patch.object(c, "collect_round", return_value=0) as run:
            c.main([])
            self.assertEqual(run.call_args.args[0]["docs"], docs)
            self.assertEqual(run.call_args.args[0]["my_docs_at"], now - 8000)

    def test_no_broadcast_repoll_of_inactive_chats(self):
        now = 1800000000
        meter = c.Meter({})
        meter.events = {"chats": 9}
        st = {"chats": {k: {"idle": 3, "polled": now - 3600} for k in ("a", "b")},
              "p2p": {"a": "A", "b": "B"}, "active_p2p": ["b"], "calendar_checked": now - 3600}
        with patch.object(c.time, "time", return_value=now), patch.object(c.fu, "api_get", return_value={}), \
             patch.object(c.fu, "paginate", return_value=[]), patch.object(c, "discover_p2p"), \
             patch.object(c, "collect_calendar") as calendar, patch.object(c, "collect_docs"), \
             patch.object(c, "collect_minutes"), patch.object(c, "collect_chat", return_value=1) as chat:
            self.assertEqual(c.collect_round(st, meter), 0)
            self.assertEqual([x.args[0] for x in chat.call_args_list], ["b"])
            calendar.assert_not_called()

    def test_duplicated_transcript_links_only_one_attempt(self):
        with patch.object(c, "scan_links", return_value=[("duplicate", self.root)] * 100), \
             patch.object(c.fu, "api_get_text", side_effect=c.fu.FeishuError("2091003 pending")) as get:
            c.collect_minutes({}, self.root, now=1800000000)
            self.assertEqual(get.call_count, 1)

    def test_portal_outage_does_not_double_next_reservation(self):
        with patch.object(c, "portal_budget", side_effect=TimeoutError()) as lease:
            self.assertEqual(c.main([]), 1)
            self.assertEqual(c.main([]), 1)
            self.assertEqual(lease.call_count, 1)
            self.assertFalse(c.load_usage().get("yielded"))
