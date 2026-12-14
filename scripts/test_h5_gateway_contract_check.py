"""Regression tests for the static Gateway contract check (no running services needed).

The check must pass on the real Gateway configuration and must FAIL on deliberately
broken copies, so a change that weakens the caching policy cannot go unnoticed.
"""
import unittest

import h5_gateway_contract_check as contract

GOOD = contract.CONF.read_text(encoding="utf-8")


def mutate(old: str, new: str, text: str = GOOD, count: int = 1) -> str:
    assert old in text, f"mutation anchor not found: {old!r}"
    return text.replace(old, new, count)


class GatewayContractCheckTests(unittest.TestCase):
    def assert_fails(self, text: str, fragment: str) -> None:
        with self.assertRaises(AssertionError) as raised:
            contract.check(text)
        self.assertIn(fragment, str(raised.exception))

    def test_real_configuration_passes(self):
        contract.check(GOOD)

    def test_recommendation_routes_are_owned_by_recommendations(self):
        line = "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004; }"
        self.assertIn(line, GOOD)
        self.assertIn(
            "location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004; }", GOOD
        )
        self.assert_fails(
            mutate(line, "location = /api/v1/me/recommendations { proxy_pass http://h4-ticketing:8003; }"),
            "/api/v1/me/recommendations",
        )

    def test_missing_preferences_route_fails(self):
        text = mutate("location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004; }", "")
        self.assert_fails(text, "/api/v1/me/preferences")

    def test_cache_directive_outside_public_events_locations_fails(self):
        text = mutate(
            "location = /api/v1/me/tickets { proxy_pass http://h4-ticketing:8003; }",
            "location = /api/v1/me/tickets { proxy_cache public_events; proxy_pass http://h4-ticketing:8003; }",
        )
        self.assert_fails(text, "outside the public Events locations")

    def test_cache_directive_on_recommendations_route_fails(self):
        text = mutate(
            "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004; }",
            "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004;"
            " proxy_cache_valid 200 1m; }",
        )
        self.assert_fails(text, "outside the public Events locations")

    def test_cache_directive_at_server_level_fails(self):
        text = mutate("    server_tokens off;\n", "    server_tokens off;\n    proxy_cache public_events;\n")
        self.assert_fails(text, "outside the public Events locations")

    def test_cache_directive_in_orders_regex_location_fails(self):
        text = mutate(
            "location ~ ^/api/v1/events/[^/]+/orders/?$ {\n",
            "location ~ ^/api/v1/events/[^/]+/orders/?$ {\n        proxy_cache public_events;\n",
        )
        self.assert_fails(text, "outside the public Events locations")

    def test_commented_out_directive_is_not_a_directive(self):
        text = mutate("    server_tokens off;\n", "    server_tokens off;\n    # proxy_cache public_events;\n")
        contract.check(text)

    def test_missing_bypass_on_authorization_fails(self):
        self.assert_fails(
            mutate("proxy_cache_bypass $http_authorization;", "", count=1), "proxy_cache_bypass"
        )

    def test_missing_no_cache_on_authorization_fails(self):
        self.assert_fails(mutate("proxy_no_cache $http_authorization;", "", count=1), "proxy_no_cache")

    def test_bypass_on_another_variable_fails(self):
        text = mutate("proxy_cache_bypass $http_authorization;", "proxy_cache_bypass $http_cookie;")
        self.assert_fails(text, "proxy_cache_bypass")

    def test_catalog_only_protection_fails(self):
        # The detail location must be protected as well as the catalog one.
        text = GOOD
        marker = "proxy_no_cache $http_authorization;"
        last = text.rindex(marker)
        text = text[:last] + text[last + len(marker):]
        self.assert_fails(text, "proxy_no_cache")

    def test_background_update_fails(self):
        text = mutate("proxy_cache_revalidate on;", "proxy_cache_revalidate on;\n        proxy_cache_background_update on;")
        self.assert_fails(text, "proxy_cache_background_update")

    def test_proxy_cache_valid_fails(self):
        text = mutate("proxy_cache_revalidate on;", "proxy_cache_revalidate on;\n        proxy_cache_valid 200 5m;")
        self.assert_fails(text, "proxy_cache_valid")

    def test_custom_cache_key_fails(self):
        text = mutate("proxy_cache_revalidate on;", "proxy_cache_revalidate on;\n        proxy_cache_key $request_uri;")
        self.assert_fails(text, "proxy_cache_key")

    def test_post_caching_fails(self):
        text = mutate("proxy_cache_revalidate on;", "proxy_cache_revalidate on;\n        proxy_cache_methods GET HEAD POST;")
        self.assert_fails(text, "proxy_cache_methods")

    def test_missing_cache_status_header_fails(self):
        text = mutate("add_header X-Cache-Status $upstream_cache_status always;", "", count=1)
        self.assert_fails(text, "X-Cache-Status")

    def test_cache_status_header_without_always_fails(self):
        text = mutate("add_header X-Cache-Status $upstream_cache_status always;", "add_header X-Cache-Status $upstream_cache_status;")
        self.assert_fails(text, "X-Cache-Status")

    def test_missing_request_id_hide_header_fails(self):
        text = mutate("proxy_hide_header X-Request-ID;", "", count=1)
        self.assert_fails(text, "proxy_hide_header X-Request-ID")

    def test_missing_request_id_header_on_a_hit_fails(self):
        text = mutate("add_header X-Request-ID $request_id always;", "", count=1)
        self.assert_fails(text, "add_header X-Request-ID $request_id always")

    def test_request_id_header_without_always_fails(self):
        text = mutate("add_header X-Request-ID $request_id always;", "add_header X-Request-ID $request_id;", count=1)
        self.assert_fails(text, "add_header X-Request-ID $request_id always")

    def test_both_cached_locations_replace_the_request_id(self):
        for header in contract.PUBLIC_EVENTS_LOCATIONS:
            _, locations = contract._parse(GOOD)
            self.assertIn("proxy_hide_header X-Request-ID", locations[header])
            self.assertIn("add_header X-Request-ID $request_id always", locations[header])

    def test_upstreams_still_receive_the_gateway_request_id(self):
        self.assertIn("proxy_set_header X-Request-ID $request_id;", GOOD)

    def test_missing_stale_policy_fails(self):
        text = mutate("proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;", "")
        self.assert_fails(text, "proxy_cache_use_stale")

    def test_missing_cache_path_fails(self):
        start = GOOD.index("proxy_cache_path")
        end = GOOD.index(";", start) + 1
        self.assert_fails(GOOD[:start] + GOOD[end:], "proxy_cache_path")

    def test_cache_path_inside_server_fails(self):
        start = GOOD.index("proxy_cache_path")
        end = GOOD.index(";", start) + 1
        directive = GOOD[start:end]
        text = GOOD[:start] + GOOD[end:]
        text = mutate("    server_tokens off;\n", f"    server_tokens off;\n    {directive}\n", text)
        self.assert_fails(text, "proxy_cache_path")

    def test_internal_routes_must_stay_not_found(self):
        text = mutate('return 404 \'{"detail":"Not found"}\';', 'return 200 \'{"detail":"Not found"}\';')
        self.assert_fails(text, "/api/v1/internal/")

    def test_fallback_must_stay_service_unavailable(self):
        text = mutate("return 503", "return 200")
        self.assert_fails(text, "503")

    def test_recommendations_route_must_forward_authorization(self):
        text = mutate(
            "location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004; }",
            "location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004;"
            " proxy_set_header Authorization \"\"; }",
        )
        self.assert_fails(text, "Authorization")

    def test_legacy_upstream_fails(self):
        text = mutate("proxy_pass http://h5-recommendations:8004; }", "proxy_pass http://backend:8000; }")
        with self.assertRaises(AssertionError):
            contract.check(text)


# The chat location (stage-ii-event-chat design D12), as the configuration writes it.
CHAT_BLOCK = (
    "    location = /api/v1/me/chat {\n"
    "        proxy_pass http://h5-recommendations:8004;\n"
    "        proxy_buffering off;\n"
    "        proxy_read_timeout 35s;\n"
    "        client_max_body_size 16k;\n"
    "    }\n"
)


class ChatLocationTests(unittest.TestCase):
    """Only the chat location may stream unbuffered and wait longer than the global 5 s."""

    def assert_fails(self, text: str, fragment: str) -> None:
        with self.assertRaises(AssertionError) as raised:
            contract.check(text)
        self.assertIn(fragment, str(raised.exception))

    def test_the_chat_location_is_declared_as_designed(self):
        self.assertIn(CHAT_BLOCK, GOOD)
        _, locations = contract._parse(GOOD)
        self.assertEqual(
            locations[contract.CHAT_LOCATION],
            [
                "proxy_pass http://h5-recommendations:8004",
                "proxy_buffering off",
                "proxy_read_timeout 35s",
                "client_max_body_size 16k",
            ],
        )

    def test_the_chat_route_is_owned_by_recommendations(self):
        self.assertEqual(
            contract.EXACT_ROUTE_OWNERS["= /api/v1/me/chat"], "http://h5-recommendations:8004"
        )
        text = mutate(
            "location = /api/v1/me/chat {\n        proxy_pass http://h5-recommendations:8004;",
            "location = /api/v1/me/chat {\n        proxy_pass http://h4-ticketing:8003;",
        )
        self.assert_fails(text, "/api/v1/me/chat")

    def test_a_missing_chat_location_fails(self):
        self.assert_fails(mutate(CHAT_BLOCK, ""), "/api/v1/me/chat")

    def test_the_chat_location_must_not_buffer(self):
        self.assert_fails(mutate("        proxy_buffering off;\n", ""), "proxy_buffering off")

    def test_the_chat_location_must_not_turn_buffering_back_on(self):
        text = mutate("        proxy_buffering off;\n", "        proxy_buffering on;\n")
        self.assert_fails(text, "proxy_buffering off")

    def test_the_chat_location_must_wait_at_least_35_seconds(self):
        self.assert_fails(mutate("proxy_read_timeout 35s;", "proxy_read_timeout 30s;"), "35")

    def test_the_chat_location_without_its_own_read_timeout_fails(self):
        # It would inherit the global 5 s and cut a reply the service still considers on time.
        self.assert_fails(mutate("        proxy_read_timeout 35s;\n", ""), "proxy_read_timeout")

    def test_longer_chat_read_timeouts_in_any_unit_pass(self):
        for value in ("35", "36s", "1m", "1m30s", "35000ms", "1h"):
            with self.subTest(value=value):
                contract.check(mutate("proxy_read_timeout 35s;", f"proxy_read_timeout {value};"))

    def test_shorter_chat_read_timeouts_in_any_unit_fail(self):
        for value in ("34", "34s", "34999ms", "0s"):
            with self.subTest(value=value):
                text = mutate("proxy_read_timeout 35s;", f"proxy_read_timeout {value};")
                self.assert_fails(text, "35")

    def test_an_unreadable_chat_read_timeout_fails(self):
        for value in ("35x", "soon", "s35"):
            with self.subTest(value=value):
                text = mutate("proxy_read_timeout 35s;", f"proxy_read_timeout {value};")
                self.assert_fails(text, "proxy_read_timeout")

    def test_the_chat_location_keeps_its_16k_body_limit(self):
        self.assert_fails(mutate("        client_max_body_size 16k;\n", ""), "client_max_body_size 16k")
        text = mutate("client_max_body_size 16k;", "client_max_body_size 10m;")
        self.assert_fails(text, "client_max_body_size 16k")

    def test_a_cache_directive_in_the_chat_location_fails(self):
        text = mutate(
            "        proxy_buffering off;\n",
            "        proxy_buffering off;\n        proxy_cache public_events;\n",
        )
        self.assert_fails(text, "outside the public Events locations")

    def test_the_chat_location_must_forward_authorization(self):
        text = mutate(
            "        client_max_body_size 16k;\n",
            "        client_max_body_size 16k;\n        proxy_set_header Authorization \"\";\n",
        )
        self.assert_fails(text, "Authorization")

    def test_buffering_off_in_another_location_fails(self):
        text = mutate(
            "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004; }",
            "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004;"
            " proxy_buffering off; }",
        )
        self.assert_fails(text, "proxy_buffering off")

    def test_buffering_off_in_capitals_in_another_location_fails(self):
        text = mutate(
            "location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004; }",
            "location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004;"
            " proxy_buffering OFF; }",
        )
        self.assert_fails(text, "proxy_buffering off")

    def test_a_chat_read_timeout_without_a_value_fails(self):
        self.assert_fails(mutate("proxy_read_timeout 35s;", "proxy_read_timeout;"), "proxy_read_timeout")

    def test_buffering_off_at_server_level_fails(self):
        text = mutate("    server_tokens off;\n", "    server_tokens off;\n    proxy_buffering off;\n")
        self.assert_fails(text, "proxy_buffering off")

    def test_a_read_timeout_in_another_location_fails(self):
        text = mutate(
            "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004; }",
            "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004;"
            " proxy_read_timeout 60s; }",
        )
        self.assert_fails(text, "proxy_read_timeout")

    def test_a_read_timeout_in_a_cached_location_fails(self):
        text = mutate("proxy_cache_revalidate on;", "proxy_cache_revalidate on;\n        proxy_read_timeout 35s;")
        self.assert_fails(text, "proxy_read_timeout")

    def test_the_global_read_timeout_stays_5_seconds(self):
        self.assertIn("    proxy_read_timeout 5s;\n", GOOD)
        text = mutate("    proxy_read_timeout 5s;\n", "    proxy_read_timeout 35s;\n")
        self.assert_fails(text, "proxy_read_timeout 5s")
        self.assert_fails(mutate("    proxy_read_timeout 5s;\n", ""), "proxy_read_timeout 5s")

    def test_a_read_timeout_at_http_level_fails(self):
        text = mutate("server {\n", "proxy_read_timeout 60s;\nserver {\n")
        self.assert_fails(text, "proxy_read_timeout")


if __name__ == "__main__":
    unittest.main()
