"""Pure-helper tests of verify_stage_ii_faults.py (no Docker, no network)."""
import json
import signal
import subprocess
import unittest

import verify_stage_ii_faults as faults


class ParseComposePsTests(unittest.TestCase):
    ROW_A = {"Name": "h5-gateway-uat-h5-redis-1", "Service": "h5-redis", "State": "running"}
    ROW_B = {"Name": "h5-gateway-uat-h3-events-1", "Service": "h3-events", "State": "running"}

    def test_reads_json_lines(self):
        text = json.dumps(self.ROW_A) + "\n" + json.dumps(self.ROW_B) + "\n"
        self.assertEqual(faults.parse_compose_ps(text), [self.ROW_A, self.ROW_B])

    def test_reads_a_json_array(self):
        text = json.dumps([self.ROW_A, self.ROW_B])
        self.assertEqual(faults.parse_compose_ps(text), [self.ROW_A, self.ROW_B])

    def test_empty_output_is_no_containers(self):
        self.assertEqual(faults.parse_compose_ps("\n"), [])

    def test_garbage_is_an_error(self):
        with self.assertRaises(faults.FaultError):
            faults.parse_compose_ps("not json")


class ProjectTests(unittest.TestCase):
    GOOD = {
        "H5_DISPOSABLE_UAT": "yes",
        "H3_INTERNAL_TOKEN": "a" * 32,
        "H4_SALES_TOKEN": "b" * 32,
        "H5_SIGNALS_TOKEN": "c" * 32,
        "H3_TEST_PASSWORD": "d" * 16,
        "DEMO_SEED_PASSWORD": "e" * 16,
    }

    def test_defaults_to_the_local_uat_project(self):
        self.assertEqual(faults.validate_environment(self.GOOD).project, "h5-gateway-uat")

    def test_the_ci_project_is_accepted(self):
        env = dict(self.GOOD, H5_PROJECT="h5-gateway-ci")
        self.assertEqual(faults.validate_environment(env).project, "h5-gateway-ci")

    def test_an_empty_value_means_the_default(self):
        env = dict(self.GOOD, H5_PROJECT="")
        self.assertEqual(faults.validate_environment(env).project, "h5-gateway-uat")

    def test_any_other_project_is_refused(self):
        for project in ("defensoria", "ticketing-tp", "h5-gateway-uat-2", "h5-gateway-"):
            with self.assertRaises(faults.FaultError) as raised:
                faults.validate_environment(dict(self.GOOD, H5_PROJECT=project))
            self.assertTrue(str(raised.exception).startswith("REFUSED"))

    def test_the_guard_follows_the_chosen_project(self):
        rows = [{"Name": "h5-gateway-ci-h5-redis-1", "Service": "h5-redis"}]
        with self.assertRaises(faults.FaultError):
            faults.container_name(rows, "h5-redis")
        self.assertEqual(
            faults.container_name(rows, "h5-redis", project="h5-gateway-ci"),
            "h5-gateway-ci-h5-redis-1",
        )


class ContainerNameTests(unittest.TestCase):
    ROWS = [
        {"Name": "h5-gateway-uat-h5-redis-1", "Service": "h5-redis"},
        {"Name": "h5-gateway-uat-h3-events-1", "Service": "h3-events"},
    ]

    def test_finds_the_exact_name_of_a_service(self):
        self.assertEqual(
            faults.container_name(self.ROWS, "h5-redis"), "h5-gateway-uat-h5-redis-1"
        )

    def test_missing_service_is_an_error(self):
        with self.assertRaises(faults.FaultError):
            faults.container_name(self.ROWS, "h5-recommendations")

    def test_refuses_a_container_outside_the_project(self):
        rows = [{"Name": "defensoria-db", "Service": "h5-redis"}]
        with self.assertRaises(faults.FaultError):
            faults.container_name(rows, "h5-redis")

    def test_only_two_services_may_be_stopped(self):
        faults.require_faultable("h5-redis")
        faults.require_faultable("h3-events")
        for service in ("h5-gateway", "h4-ticketing", "h3-identity", "h5-recommendations-db"):
            with self.assertRaises(faults.FaultError):
                faults.require_faultable(service)


class HealthTests(unittest.TestCase):
    def test_reads_the_status(self):
        self.assertEqual(faults.health_status("healthy\n"), "healthy")
        self.assertEqual(faults.health_status("starting"), "starting")

    def test_no_healthcheck_template_output(self):
        self.assertEqual(faults.health_status("<no value>\n"), "none")
        self.assertEqual(faults.health_status(""), "none")


class WaitTests(unittest.TestCase):
    def test_waits_until_just_past_the_shared_cache_lifetime(self):
        self.assertAlmostEqual(faults.seconds_until_expired(100.0, 110.0), 22.0)

    def test_no_wait_when_already_expired(self):
        self.assertEqual(faults.seconds_until_expired(100.0, 200.0), 0.0)

    def test_custom_lifetime_and_margin(self):
        self.assertAlmostEqual(
            faults.seconds_until_expired(0.0, 1.0, s_maxage=5, margin=1.0), 5.0
        )


class RedisCommandTests(unittest.TestCase):
    def test_allows_only_the_catalog_key(self):
        self.assertEqual(
            faults.redis_args("DEL", "rec:v1:catalog"),
            ["redis-cli", "DEL", "rec:v1:catalog"],
        )
        self.assertEqual(
            faults.redis_args("EXISTS", "rec:v1:catalog"),
            ["redis-cli", "EXISTS", "rec:v1:catalog"],
        )

    def test_refuses_anything_else(self):
        for command, key in (
            ("FLUSHALL", ""),
            ("FLUSHDB", ""),
            ("DEL", "rec:v1:popularity:90d"),
            ("DEL", "*"),
            ("KEYS", "rec:v1:catalog"),
        ):
            with self.assertRaises(faults.FaultError):
                faults.redis_args(command, key)


class LedgerTests(unittest.TestCase):
    def test_counts_and_exit_status(self):
        lines = []
        ledger = faults.Ledger(out=lines.append)
        self.assertTrue(ledger.check("one", True))
        self.assertFalse(ledger.check("two", False, "got 500"))
        self.assertEqual(lines[0], "PASS: one")
        self.assertEqual(lines[1], "FAIL: two (got 500)")
        self.assertEqual(ledger.passed, 1)
        self.assertEqual(ledger.failed, ["two"])
        self.assertEqual(ledger.exit_status(), 1)

    def test_summary_pass(self):
        lines = []
        ledger = faults.Ledger(out=lines.append)
        ledger.check("a", True)
        ledger.check("b", True)
        self.assertEqual(ledger.exit_status(), 0)
        self.assertEqual(ledger.summary(), "PASS: all 2 Stage II fault-injection checks")

    def test_summary_fail_names_the_failures(self):
        ledger = faults.Ledger(out=lambda _: None)
        ledger.check("a", True)
        ledger.check("b", False)
        self.assertEqual(
            ledger.summary(), "FAIL: 1 of 2 Stage II fault-injection check(s) failed"
        )

    def test_an_empty_ledger_is_not_a_pass(self):
        ledger = faults.Ledger(out=lambda _: None)
        self.assertEqual(ledger.exit_status(), 1)


class HeaderTests(unittest.TestCase):
    def test_lookup_is_case_insensitive(self):
        headers = {"x-cache-status": "STALE"}
        self.assertEqual(faults.header(headers, "X-Cache-Status"), "STALE")
        self.assertIsNone(faults.header(headers, "X-Recommendations-Cache"))

    def test_shows_only_the_named_headers_that_are_present(self):
        headers = {
            "x-cache-status": "STALE",
            "set-cookie": "never shown",
            "authorization": "never shown",
        }
        shown = faults.show_headers(headers, ("X-Cache-Status", "X-Recommendations-Cache"))
        self.assertEqual(shown, "X-Cache-Status=STALE X-Recommendations-Cache=<absent>")


class SummaryTests(unittest.TestCase):
    def test_summarizes_a_recommendation_body(self):
        body = {
            "items": [{"x": 1}, {"x": 2}],
            "degraded": True,
            "signals": {"semantic": "disabled", "history": "ok"},
        }
        self.assertEqual(
            faults.summarize_body(body),
            {"items": 2, "degraded": True, "signals": {"semantic": "disabled", "history": "ok"}},
        )

    def test_a_body_without_items_is_summarized_as_zero(self):
        self.assertEqual(
            faults.summarize_body({"detail": "x"}),
            {"items": 0, "degraded": None, "signals": {}},
        )

    def test_unnamed_signals_are_listed(self):
        summary = faults.summarize_body(
            {"items": [], "degraded": True, "signals": {"semantic": "ok", "history": "unavailable"}}
        )
        self.assertEqual(faults.unavailable_signals(summary), ["history"])


class EnvironmentTests(unittest.TestCase):
    GOOD = {
        "H5_DISPOSABLE_UAT": "yes",
        "H3_INTERNAL_TOKEN": "a" * 32,
        "H4_SALES_TOKEN": "b" * 32,
        "H5_SIGNALS_TOKEN": "c" * 32,
        "H3_TEST_PASSWORD": "d" * 16,
        "DEMO_SEED_PASSWORD": "e" * 16,
    }

    def test_accepts_the_disposable_environment(self):
        config = faults.validate_environment(self.GOOD)
        self.assertEqual(config.password, "e" * 16)
        self.assertEqual(config.gateway, "http://127.0.0.1:8091")

    def test_refuses_without_the_disposable_marker(self):
        env = dict(self.GOOD, H5_DISPOSABLE_UAT="no")
        with self.assertRaises(faults.FaultError) as raised:
            faults.validate_environment(env)
        self.assertTrue(str(raised.exception).startswith("REFUSED"))

    def test_refuses_each_missing_secret_without_echoing_values(self):
        for name in (
            "H3_INTERNAL_TOKEN",
            "H4_SALES_TOKEN",
            "H5_SIGNALS_TOKEN",
            "H3_TEST_PASSWORD",
            "DEMO_SEED_PASSWORD",
        ):
            env = {k: v for k, v in self.GOOD.items() if k != name}
            with self.assertRaises(faults.FaultError) as raised:
                faults.validate_environment(env)
            self.assertIn(name, str(raised.exception))

    def test_short_demo_password_is_refused(self):
        with self.assertRaises(faults.FaultError):
            faults.validate_environment(dict(self.GOOD, DEMO_SEED_PASSWORD="short"))

    def test_the_gateway_url_is_not_configurable(self):
        env = dict(self.GOOD, H5_GATEWAY_URL="http://example.com")
        self.assertEqual(faults.validate_environment(env).gateway, "http://127.0.0.1:8091")


class RestoreTests(unittest.TestCase):
    def test_restores_everything_that_was_stopped_in_reverse_order(self):
        events = []
        guard = faults.StopGuard(
            start=lambda name: events.append(("start", name)),
            wait_healthy=lambda name: events.append(("wait", name)),
            out=lambda _: None,
        )
        guard.stopped("redis-1")
        guard.stopped("events-1")
        self.assertEqual(guard.restore(), [])
        self.assertEqual(
            events,
            [("start", "events-1"), ("wait", "events-1"), ("start", "redis-1"), ("wait", "redis-1")],
        )
        self.assertEqual(guard.pending, [])

    def test_a_restored_container_is_not_restored_twice(self):
        starts = []
        guard = faults.StopGuard(start=starts.append, wait_healthy=lambda _: None, out=lambda _: None)
        guard.stopped("redis-1")
        guard.restarted("redis-1")
        guard.restore()
        self.assertEqual(starts, [])

    def test_keeps_going_when_one_restore_fails_and_reports_it(self):
        started = []

        def start(name):
            started.append(name)
            if name == "events-1":
                raise faults.FaultError("start failed")

        guard = faults.StopGuard(start=start, wait_healthy=lambda _: None, out=lambda _: None)
        guard.stopped("redis-1")
        guard.stopped("events-1")
        failures = guard.restore()
        self.assertEqual(started, ["events-1", "redis-1"])
        self.assertEqual(len(failures), 1)
        self.assertIn("events-1", failures[0])

    def test_a_timeout_or_os_error_does_not_stop_the_restore_loop(self):
        started = []

        def start(name):
            started.append(name)
            if name == "events-1":
                raise subprocess.TimeoutExpired(cmd="docker start", timeout=300)
            if name == "cache-1":
                raise OSError("docker not found")

        guard = faults.StopGuard(start=start, wait_healthy=lambda _: None, out=lambda _: None)
        for name in ("redis-1", "cache-1", "events-1"):
            guard.stopped(name)
        failures = guard.restore()
        self.assertEqual(started, ["events-1", "cache-1", "redis-1"])
        self.assertEqual(len(failures), 2)
        self.assertIn("events-1", failures[0])
        self.assertIn("cache-1", failures[1])
        self.assertEqual(guard.pending, ["cache-1", "events-1"])

    def test_interrupt_signals_are_ignored_during_the_restore_and_put_back_after(self):
        seen = {}

        def start(_name):
            seen["sigint"] = signal.getsignal(signal.SIGINT)
            seen["sigterm"] = signal.getsignal(signal.SIGTERM)

        before = (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM))
        guard = faults.StopGuard(start=start, wait_healthy=lambda _: None, out=lambda _: None)
        guard.stopped("redis-1")
        guard.restore()
        self.assertEqual(seen, {"sigint": signal.SIG_IGN, "sigterm": signal.SIG_IGN})
        self.assertEqual((signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)), before)


if __name__ == "__main__":
    unittest.main()
