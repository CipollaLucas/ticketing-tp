"""Tests of the pure helpers of the H5 browser UAT (no browser, no network)."""
import unittest

import h5_browser_uat_helpers as helpers


class RequestLogTests(unittest.TestCase):
    def test_counts_only_the_requested_path_and_method(self):
        log = helpers.RequestLog()
        log.record("GET", "http://127.0.0.1:5173/api/v1/me/recommendations")
        log.record("GET", "http://127.0.0.1:5173/api/v1/me/recommendations?limit=5")
        log.record("PUT", "http://127.0.0.1:5173/api/v1/me/preferences")
        log.record("GET", "http://127.0.0.1:5173/api/v1/me/preferences")
        self.assertEqual(log.count(helpers.RECOMMENDATIONS_PATH), 2)
        self.assertEqual(log.count(helpers.PREFERENCES_PATH, "GET"), 1)
        self.assertEqual(log.count(helpers.PREFERENCES_PATH, "put"), 1)
        self.assertEqual(log.count("/api/v1/me/tickets"), 0)

    def test_counts_the_chat_posts(self):
        log = helpers.RequestLog()
        log.record("POST", "http://127.0.0.1:5173/api/v1/me/chat")
        log.record("POST", "http://127.0.0.1:5173/api/v1/me/chat")
        log.record("GET", "http://127.0.0.1:5173/api/v1/me/recommendations")
        self.assertEqual(helpers.CHAT_PATH, "/api/v1/me/chat")
        self.assertEqual(log.count(helpers.CHAT_PATH, "POST"), 2)
        self.assertEqual(log.count(helpers.CHAT_PATH, "GET"), 0)

    def test_ignores_requests_that_are_not_api_calls(self):
        log = helpers.RequestLog()
        log.record("GET", "http://127.0.0.1:5173/src/main.tsx")
        log.record("GET", "http://127.0.0.1:5173/@vite/client")
        self.assertEqual(log.entries, [])

    def test_a_path_that_only_starts_the_same_is_not_a_match(self):
        log = helpers.RequestLog()
        log.record("GET", "http://x/api/v1/me/recommendations-extra")
        self.assertEqual(log.count(helpers.RECOMMENDATIONS_PATH), 0)

    def test_keeps_the_query_and_lowercases_header_names(self):
        log = helpers.RequestLog()
        log.record("GET", "http://x/api/v1/me/recommendations?limit=5", {"If-None-Match": '"abc"'})
        entry = log.matching(helpers.RECOMMENDATIONS_PATH)[0]
        self.assertEqual(entry.query, "limit=5")
        self.assertTrue(helpers.sent_conditional(entry))

    def test_a_plain_request_is_not_conditional(self):
        log = helpers.RequestLog()
        log.record("GET", "http://x/api/v1/me/recommendations", {"Authorization": "Bearer t"})
        self.assertFalse(helpers.sent_conditional(log.entries[0]))

    def test_clear_forgets_everything(self):
        log = helpers.RequestLog()
        log.record("GET", "http://x/api/v1/me/recommendations")
        log.clear()
        self.assertEqual(log.count(helpers.RECOMMENDATIONS_PATH), 0)


class OutlineClippedTests(unittest.TestCase):
    CARD = {"left": 4.0, "top": 4.0, "right": 234.0, "bottom": 150.0}

    def test_a_ring_inside_the_container_is_not_clipped(self):
        container = {"left": 0.0, "top": 0.0, "right": 300.0, "bottom": 200.0}
        self.assertEqual(helpers.outline_clipped(self.CARD, container, 4.0),
                         {"left": 0.0, "top": 0.0, "right": 0.0, "bottom": 0.0})

    def test_a_ring_wider_than_the_padding_is_cut_by_the_difference(self):
        container = {"left": 0.0, "top": 0.0, "right": 300.0, "bottom": 154.0}
        clipped = helpers.outline_clipped(self.CARD, container, 6.0)
        self.assertEqual(clipped["left"], 2.0)
        self.assertEqual(clipped["top"], 2.0)
        self.assertEqual(clipped["bottom"], 2.0)
        self.assertEqual(clipped["right"], 0.0)


class LoopbackBaseTests(unittest.TestCase):
    def test_accepts_the_vite_default_and_other_loopback_ports(self):
        for value in ("http://127.0.0.1:5173", "http://127.0.0.1:5174", "http://127.0.0.1:5173/"):
            self.assertEqual(helpers.loopback_base(value), value.rstrip("/"))

    def test_refuses_userinfo_and_look_alike_hosts(self):
        for value in (
            "http://127.0.0.1:5173@evil.com",
            "http://127.0.0.1:x@evil.com/",
            "http://127.0.0.1.evil.com:5173",
            "http://evil.com#@127.0.0.1:5173",
            "http://user:pw@127.0.0.1:5173",
            "http://127.0.0.1:5173\\@evil.com",
        ):
            with self.assertRaises(ValueError, msg=value):
                helpers.loopback_base(value)

    def test_refuses_other_hosts_schemes_and_shapes(self):
        for value in (
            "http://[::1]:5173", "http://localhost:5173", "https://127.0.0.1:5173",
            "http://127.0.0.1", "http://127.0.0.1:0", "http://127.0.0.1:5173/app",
            "http://127.0.0.1:5173?x=1", "http://127.0.0.2:5173", "", "127.0.0.1:5173",
        ):
            with self.assertRaises(ValueError, msg=value):
                helpers.loopback_base(value)


if __name__ == "__main__":
    unittest.main()
