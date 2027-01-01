import unittest
from unittest.mock import patch
import test_feishu_budget as base
import collect_feishu as c

class BudgetFlow(unittest.TestCase):
    setUp=base.CollectorTests.setUp

    def test_device_403_is_separate_and_never_bypasses_a_denied_budget(self):
        from urllib.error import HTTPError
        exc=HTTPError('https://example.invalid',403,'forbidden',{},None)
        with patch.object(c,'portal_budget',side_effect=exc),patch.object(c,'collect_round') as run:
            with self.assertLogs(c.log,'WARNING') as logs:
                self.assertEqual(c.main([]),1)
            run.assert_not_called()
            self.assertIn('AgentOS HTTP 403',' '.join(logs.output))
            self.assertNotIn('99991403',' '.join(logs.output))
            self.assertFalse(c.load_usage().get('blocked'))

    def test_grants_and_metadata_are_explicit_and_separate(self):
        import feishu_auth as auth
        from urllib.parse import urlsplit,parse_qs
        def grants(metadata=False):
            url=auth.authorize_url("fake","fake",metadata)
            return set(parse_qs(urlsplit(url).query)["scope"][0].split())
        self.assertEqual(grants(True)-grants(),{auth.METADATA})
        self.assertEqual(grants(),set(c.fu.SCOPES))
        self.assertNotIn("drive:drive",grants(True))
        due=[(str(i),{"kind":"docx"}) for i in range(8)]
        state={"docs_scope":"drive:drive:readonly"}
        with patch.object(c.fu,"api_post",return_value={"metas":[]}) as request:
            self.assertEqual(c._metadata(due,{},None,state,100),{})
            self.assertIsNone(c._modified_time("x","sheet",None,state,100))
            request.assert_not_called()
            state["docs_scope"]+=" "+auth.METADATA
            c._metadata(due,{},None,state,100)
            request.assert_called_once()
        self.assertIn("额度",c.why_unreadable("99991403 HTTP 429"))
        self.assertIn("用户授权",c.why_unreadable("99991679 HTTP 403"))
        self.assertIn("应用",c.why_unreadable("99991672 HTTP 403"))
        self.assertNotIn("额度",c.why_unreadable("HTTP 403"))

    def test_metadata_scope_failure_cached_separately_from_monthly_quota(self):
        st={}
        due=[(str(i),{'kind':'docx'}) for i in range(8)]
        with patch.object(c.fu,'api_post',side_effect=c.fu.FeishuError('99991679 unauthorized')) as post:
            c._metadata(due,{},None,st,100)
            self.assertEqual(post.call_count,1)
            self.assertEqual(c._metadata(due,{},None,st,111),{})
            self.assertIsNone(c._modified_time('sheet','sheet',None,st,113))
            self.assertEqual(post.call_count,1)
            self.assertFalse(st.get('blocked'))
            c._metadata(due,{},None,st,86600)
            self.assertEqual(post.call_count,2)
        with patch.object(c.fu,'api_post',side_effect=c.CollectionPaused()):
            with self.assertRaises(c.CollectionPaused):
                c._metadata(due,{},None,{},100)

    def test_aggregate_labels_and_previous_month_survive_restart(self):
        meter = c.Meter(dict(calls=0, month=c.quota_month()))
        meter.request(lambda *args: {}, 'GET', 'https://open.feishu.cn/open-apis/docx/v1/documents/private123?token=secret')
        self.assertEqual(meter.usage['by_route'], {'docx':1})
        c.save_usage(meter.usage)
        with patch.object(c, 'quota_month', return_value='2040-01'):
            state=c.load_usage()
        self.assertEqual(state['by_route'],{})
        self.assertEqual(state['history'][meter.usage['month']]['by_route'],{'docx':1})
        self.assertNotIn("private123",str(state))

    def test_idle_zero(self):
        with patch.object(c,'portal_budget',return_value={}),patch.object(c,'collect_round',return_value=0) as run:
            self.assertEqual(c.main([]),0)
            self.assertEqual(c.main([]),0)
            self.assertEqual(run.call_count,1)
    def test_event(self):
        grant=dict(allow=45,events={'chats':123},blocked=False,bound=True)
        with patch.object(c,'portal_budget',return_value=grant),patch.object(c,'collect_round',return_value=0) as run:
            c.save_usage(dict(month=c.quota_month(),last_ok=c.time.time()-7200,calls=0))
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
            clock.return_value = now + 7200
            self.assertEqual(c.main([]), 0)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(c.load_usage()["seen"], {"docs": 4})
            clock.return_value = now + 14400
            self.assertEqual(c.main([]), 0)
            self.assertEqual(run.call_count, 1)

    def test_failure_cooldown_and_recovery(self):
        now = 1800000000
        data = dict(allow=48, events={"chats": 17}, bound=True)
        with patch.object(c, "portal_budget", return_value=data) as lease, \
             patch.object(c, "collect_round", side_effect=[1, 0]) as run, \
             patch.object(c.time, "time", return_value=now) as clock:
            self.assertEqual(c.main([]), 1)
            clock.return_value = now + 7200
            self.assertEqual(c.main([]), 1)
            self.assertEqual(lease.call_count, 1)
            self.assertNotIn("seen", c.load_usage())
            clock.return_value = now + 14400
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

    def test_collector_intervals(self):
        self.assertEqual((c.EVENT_INTERVAL, c.ACTIVE_INTERVAL, c.IDLE_INTERVAL,
                          c.COLD_CHAT_INTERVAL, c.CALENDAR_INTERVAL),
                         tuple(h * 3600 for h in (2, 4, 12, 12, 12)))
        self.assertEqual(c.LOCAL_MONTHLY_LIMIT, 9000)

    def test_day_of_ten_minute_wakes(self):
        now = 1800000000
        lookups, reservations = [], []
        def portal(usage, poll):
            (lookups if poll else reservations).append((clock.return_value - now) // 3600)
            return {"bound": True, "allow": 0 if poll else 48, "events": {}}
        with patch.object(c.time, "time", return_value=now) as clock, \
             patch.object(c, "portal_budget", side_effect=portal), \
             patch.object(c, "collect_round", return_value=0) as run:
            for minute in range(0, 1440, 10):
                clock.return_value = now + minute * 60
                self.assertEqual(c.main([]), 0)
        self.assertEqual(reservations, [0, 8, 20])
        self.assertEqual(lookups, [2, 4, 6, 10, 12, 14, 16, 18, 22])
        self.assertEqual(run.call_count, 3)

    def test_month_changes_keep_last_success_events_and_budget_requirement(self):
        now = 1800000000
        c.save_usage(dict(month="2000-01", calls=8999, by_kind={"chats": 8999},
                          coordinated=True, seen={"docs": 15}, last_ok=now, idle_rounds=2))
        with patch.object(c.time, "time", return_value=now+600) as clock, \
             patch.object(c, "portal_budget", return_value={}) as lease, \
             patch.object(c, "collect_round") as run:
            self.assertEqual(c.main([]), 0)
            lease.assert_not_called()
            usage = c.load_usage()
            self.assertEqual((usage["month"], usage["calls"], usage["by_kind"]), (c.quota_month(), 0, {}))
            self.assertEqual(usage["seen"], {"docs": 15})
            self.assertEqual(usage["idle_rounds"], 2)
            clock.return_value = now + 7200
            self.assertEqual(c.main([]), 1)
            self.assertTrue(c.load_usage()["coordinated"])
            run.assert_not_called()

    def test_budget_reply_missing_allowance_does_not_spend_or_ack(self):
        for bad in ({"bound": True}, {"allow": True}, {"allow": -1}, {"allow": 0}, {"allow": "oops"}):
            with self.subTest(grant=bad), patch.object(c, "portal_budget", return_value=bad):
                with self.assertRaises(c.BudgetWait):
                    c.schedule({"coordinated": True}, 1800000000, False)

    def test_new_events_during_batch_wait_for_next_round(self):
        now = 1800000000
        lease = {"allow": 2, "events": {"chats": 7}}
        calls = []
        def chat(cid, title, kind, st, *args, http, **kwargs):
            http("GET", "/simulated")
            calls.append(cid)
            st["chats"].setdefault(cid, {})["last_ms"] = now * 1000
            return 1

        with patch.object(c.time, "time", return_value=now) as clock, \
             patch.object(c, "portal_budget", return_value=lease), \
             patch.object(c.fu, "api_get", return_value={}), \
             patch.object(c.fu, "http_json", return_value={}), \
             patch.object(c.fu, "paginate", return_value=[{"chat_id": x} for x in "abcde"]), \
             patch.object(c, "discover_p2p"), patch.object(c, "collect_chat", side_effect=chat), \
             patch.object(c, "collect_docs") as docs, patch.object(c, "collect_minutes"), \
             patch.object(c, "collect_calendar") as calendar:
            self.assertEqual(c.main([]), 1)
            self.assertNotIn("seen", c.load_usage())
            self.assertEqual(set(c.load_state()["chats"]), {"a", "b"})
            lease["events"] = {"chats": 8}
            clock.return_value += 14400
            self.assertEqual(c.main([]), 1)
            self.assertNotIn("seen", c.load_usage())
            clock.return_value += 14400
            self.assertEqual(c.main([]), 0)
            self.assertEqual(calls, list("abcde"))
            docs.assert_called_once()
            calendar.assert_called_once()
            self.assertEqual(c.load_usage()["seen"], {"chats": 7})
            clock.return_value += 7200
            lease["allow"] = 48
            self.assertEqual(c.main([]), 0)
            self.assertEqual(c.load_usage()["seen"], {"chats": 8})
            self.assertEqual(calls, list("abcde") * 2)
            calendar.assert_called_once()

    def test_exhausted_member_resumes_only_after_monthly_spread(self):
        # 2030-01-01 00:00 China time
        midnight = 1893427200
        c.save_usage(dict(month="2029-12", calls=9901, blocked=True, coordinated=True))
        with patch.object(c, "quota_month", return_value="2030-01"), \
             patch("secrets.randbelow", return_value=3600) as delay, \
             patch.object(c.time, "time", return_value=midnight) as clock, \
             patch.object(c, "portal_budget", return_value={"allow": 48}) as lease, \
             patch.object(c, "collect_round", return_value=0) as run:
            c.main([])
            clock.return_value += 3000
            c.main([])
            run.assert_not_called()
            lease.assert_not_called()
            delay.assert_called_once_with(7200)
            clock.return_value += 600
            self.assertEqual(c.main([]), 0)
            run.assert_called_once()
            self.assertEqual(c.load_usage()["calls"], 0)

    def test_resume_calendar_does_not_reload_finished_steps(self):
        now = 1800000000
        def take(*args, http, **kwargs):
            http("GET", "/simulated")
            return 0
        with patch.object(c.time, "time", return_value=now) as clock, \
             patch.object(c, "portal_budget", return_value={"allow": 2}), \
             patch.object(c.fu, "api_get", return_value={}), \
             patch.object(c.fu, "http_json", return_value={}), \
             patch.object(c.fu, "paginate", return_value=[]), \
             patch.object(c, "discover_p2p"), \
             patch.object(c, "collect_docs", side_effect=take) as docs, \
             patch.object(c, "collect_minutes", side_effect=take) as minutes, \
             patch.object(c, "collect_calendar", side_effect=take) as calendar:
            self.assertEqual(c.main([]), 1)
            self.assertNotIn("calendar_checked", c.load_state())
            clock.return_value += 14400
            self.assertEqual(c.main([]), 0)
            docs.assert_called_once()
            minutes.assert_called_once()
            self.assertEqual(calendar.call_count, 2)
            self.assertEqual(c.load_state()["calendar_checked"], clock.return_value)
            self.assertNotIn("collector_batch", c.load_state())
            self.assertEqual(c.load_usage()["calls"], 3)

    def test_grant_cannot_cross_midnight(self):
        meter = c.Meter({"month": "2029-12", "calls": 2})
        meter.left = 48
        with patch.object(c, "quota_month", return_value="2030-01"), self.assertRaises(c.BudgetWait):
            meter.request(lambda: self.fail("previous month's grant was spent"))
        self.assertEqual(meter.usage["calls"], 2)
