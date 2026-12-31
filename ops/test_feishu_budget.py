import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import collect_feishu as c


class CollectorTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        for mock in (patch.object(c.fu, "STATE_DIR", self.root),
                     patch.object(c.fu, "access_token", return_value="invalid"),
                     patch.object(c.fu._OPENER, "open", side_effect=AssertionError("network")),
                     patch.dict(c.os.environ, {"AGENTOS_RAW": str(self.root)})):
            mock.start()
            self.addCleanup(mock.stop)

    def test_stop_and_resume(self):
        calls = []
        def fake(method, url, **kwargs):
            calls.append(url.split("?")[0])
            if "/im/v1/messages?" in url:
                return {"code": 99991403}
            if "/im/v1/chats?" in url:
                return {"code": 0, "data": {"items": [{"chat_id": "a"}, {"chat_id": "b"}]}}
            return {"code": 0, "data": {}}
        with patch.object(c.fu, "http_json", fake):
            self.assertEqual(c.main([]), 1)
            self.assertEqual(sum(x.endswith("/im/v1/messages") for x in calls), 1)
            self.assertTrue(c.load_usage()["blocked"])
            n = len(calls)
            self.assertEqual(c.main([]), 1)
            self.assertEqual(len(calls), n)
            now = c.time.time()
            with patch.object(c, "quota_month", return_value="2000-01"), \
                 patch.object(c.time, "time", return_value=now) as clock:
                self.assertFalse(c.load_usage().get("blocked"))
                c.main([])
                self.assertEqual(len(calls), n)
                clock.return_value += c.ACTIVE_INTERVAL
                c.main([])
                self.assertGreater(len(calls), n)

    def test_stop_nested_calls(self):
        m = c.Meter({})
        with patch.object(c.fu, "http_bytes", side_effect=c.fu.FeishuError("99991403 quota")):
            with self.assertRaises(c.CollectionPaused):
                m.image("a", {})
        with patch.object(c.fu, "http_json", return_value={"code": "99991403"}):
            with self.assertRaises(c.CollectionPaused):
                c._modified_time("a", "docx", m.http)

    def test_normal_limit_not_monthly(self):
        m = c.Meter({})
        self.assertEqual(m.request(lambda: {"code": 99991400})["code"], 99991400)
        self.assertFalse(m.usage.get("blocked"))

    def test_batch_changed_missing_reordered(self):
        now = 1800000000
        tokens = [str(i).zfill(23) for i in range(178)]
        docs = {t: {"kind": "docx"} for t in tokens}
        (self.root / "saved").write_text("local", encoding="utf8")
        st = {"docs_scope": "", "my_docs": docs, "my_docs_at": now,
              "docs": {t: {"rev": "1", "fmt": c.DOC_FMT, "saved": "saved",
                           "verified_at": now - 4000, "fingerprint": [t, "docx", "100", "A"]}
                       for t in tokens}}
        stamps = {t: "100" for t in tokens}
        batches = []
        def query(path, params, data, http):
            batch = data["request_docs"]
            self.assertLessEqual(len(batch), 50)
            batches.append(len(batch))
            return {"metas": [dict(row, latest_modify_time=stamps[row["doc_token"]], title="A")
                              for row in reversed(batch) if row["doc_token"] in stamps]}
        with patch.object(c, "refresh_my_docs", return_value=""), patch.object(c.fu, "api_post", query), \
                patch.object(c, "_read_one", return_value=None) as read:
            c.collect_docs(st, self.root, now=now)
            self.assertEqual(batches, [50, 50, 50, 28])
            read.assert_not_called()
            c.collect_docs(st, self.root, now=now+600)
            self.assertEqual(len(batches), 4)
            stamps[tokens[10]] = "101"
            del stamps[tokens[3]]
            c.collect_docs(st, self.root, now=now+c.DOC_RECHECK_SEC)
            self.assertEqual(read.call_args_list[0].args[2], tokens[10])
            self.assertEqual(read.call_count, 1)
            c.collect_docs(st, self.root, now=now+2*c.DOC_RECHECK_SEC)
            self.assertEqual(read.call_count, 2)
            self.assertEqual(read.call_args_list[1].args[2], tokens[3])

    def test_unsupported_batch_fairness(self):
        now = 1800000000
        st = {"my_docs": {str(i): {"kind": "docx"} for i in range(33)}, "docs_scope": ""}
        with patch.object(c, "refresh_my_docs", return_value=""), \
                patch.object(c.fu, "api_post", side_effect=c.fu.FeishuError("403")), \
                patch.object(c, "_read_one", side_effect=c.fu.FeishuError("403")) as read:
            c.collect_docs(st, self.root, now=now)
            self.assertEqual(read.call_count, 25)
            c.collect_docs(st, self.root, now=now+600)
            self.assertEqual(len(set(x.args[2] for x in read.call_args_list)), 33)

    def test_paused_doc_keeps_checkpoint(self):
        st = {"docs_scope": "", "my_docs": {"a": {"kind":"docx"}},
              "docs": {"a": {"checked": 100, "rev": "1"}}}
        with patch.object(c, "refresh_my_docs", return_value=""), \
                patch.object(c, "_read_one", side_effect=c.CollectionPaused()):
            with self.assertRaises(c.CollectionPaused):
                c.collect_docs(st, self.root, now=1800000000)
        self.assertEqual(st["docs"]["a"], {"checked": 100, "rev":"1"})

    def test_idle_and_calendar(self):
        st = {"chats": {"a": {"idle":3,"polled":1800000000}}, "p2p":{},"calendar_checked":1800000000}
        with patch.object(c.fu, "api_get", return_value={}), patch.object(c, "discover_p2p"), \
                patch.object(c.fu, "paginate", return_value=[{"chat_id":"a"}]), \
                patch.object(c,"collect_docs"),patch.object(c,"collect_minutes"), \
                patch.object(c, "collect_calendar") as calendar, patch.object(c,"collect_chat", return_value=1) as chat:
            with patch.object(c.time,"time",return_value=1800000600):
                c.collect_round(st,c.Meter({}))
                chat.assert_not_called()
                calendar.assert_not_called()
            with patch.object(c.time,"time",return_value=1800000000+c.COLD_CHAT_INTERVAL):
                c.collect_round(st,c.Meter({}))
                self.assertEqual(st["chats"]["a"]["idle"],0)
                calendar.assert_called_once()
