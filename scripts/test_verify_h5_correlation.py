"""Pure-helper tests of verify_h5_correlation.py (no Docker, no network)."""
import unittest

import verify_h5_correlation as corr

TRACE = "d47e170478ae6d1fb8633a5754725887"
OTHER = "0123456789abcdef0123456789abcdef"

GATEWAY = f"request_id={TRACE} method=GET path=/api/v1/me/recommendations status=200 request_time=0.095 upstream_time=0.095"
APP = f"request_id={TRACE} method=GET path=/api/v1/events status=200 duration_ms=11.12"


def full_logs() -> dict[str, list[str]]:
    return {
        "h5-gateway": [GATEWAY],
        "h5-recommendations": [APP],
        "h3-identity": [APP],
        "h3-events": [APP],
        "h4-ticketing": [APP, APP],
    }


class ExtractTraceIdTests(unittest.TestCase):
    def test_reads_the_single_id_of_a_label(self):
        text = f"PASS: x\nH5_RECOMMENDATIONS_TRACE_ID={TRACE}\nPASS: all\n"
        self.assertEqual(corr.extract_trace_id(text, "RECOMMENDATIONS"), TRACE)

    def test_labels_do_not_mix(self):
        text = f"H5_PUBLISH_TRACE_ID={OTHER}\nH5_RECOMMENDATIONS_TRACE_ID={TRACE}\n"
        self.assertEqual(corr.extract_trace_id(text, "PUBLISH"), OTHER)
        self.assertEqual(corr.extract_trace_id(text, "RECOMMENDATIONS"), TRACE)

    def test_missing_id_is_an_error_naming_the_label(self):
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.extract_trace_id("PASS: nothing\n", "RECOMMENDATIONS")
        self.assertIn("recommendations", str(ctx.exception))

    def test_two_ids_are_an_error(self):
        text = f"H5_RECOMMENDATIONS_TRACE_ID={TRACE}\nH5_RECOMMENDATIONS_TRACE_ID={OTHER}\n"
        with self.assertRaises(corr.CorrelationError):
            corr.extract_trace_id(text, "RECOMMENDATIONS")

    def test_a_malformed_id_is_not_an_id(self):
        for bad in ("abc", TRACE[:-1], TRACE.upper(), TRACE + "0"):
            with self.subTest(bad=bad):
                with self.assertRaises(corr.CorrelationError):
                    corr.extract_trace_id(f"H5_RECOMMENDATIONS_TRACE_ID={bad}\n", "RECOMMENDATIONS")


class CheckTraceTests(unittest.TestCase):
    def test_all_services_present_passes_with_one_line_each(self):
        lines = corr.check_trace("recommendations", TRACE, full_logs(), corr.RECOMMENDATIONS_SERVICES)
        self.assertEqual(len(lines), 5)
        for service in corr.RECOMMENDATIONS_SERVICES:
            self.assertTrue(any(service in line for line in lines), service)
        self.assertTrue(all(line.startswith("PASS:") for line in lines))

    def test_the_recommendations_services_are_the_five_required(self):
        self.assertEqual(
            set(corr.RECOMMENDATIONS_SERVICES),
            {"h5-gateway", "h5-recommendations", "h3-identity", "h3-events", "h4-ticketing"},
        )

    def test_stage_i_services_are_unchanged(self):
        self.assertEqual(
            corr.STAGE_I_SERVICES, ("h5-gateway", "h3-identity", "h3-events", "h4-ticketing")
        )

    def test_each_missing_service_fails_naming_it(self):
        for service in corr.RECOMMENDATIONS_SERVICES:
            with self.subTest(service=service):
                logs = full_logs()
                logs[service] = [line.replace(TRACE, OTHER) for line in logs[service]]
                with self.assertRaises(corr.CorrelationError) as ctx:
                    corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)
                self.assertIn(service, str(ctx.exception))
                self.assertIn("Missing end-to-end recommendations correlation", str(ctx.exception))

    def test_a_service_absent_from_the_log_mapping_fails_naming_it(self):
        logs = full_logs()
        del logs["h5-recommendations"]
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)
        self.assertIn("h5-recommendations", str(ctx.exception))

    def test_missing_events_explains_the_cold_catalog_copy(self):
        logs = full_logs()
        logs["h3-events"] = []
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)
        message = str(ctx.exception)
        self.assertIn("h3-events", message)
        self.assertIn("rec:v1:catalog", message)
        self.assertIn("H5_TRACE_COLD_WAIT_SECONDS", message)

    def test_other_missing_services_get_no_catalog_hint(self):
        logs = full_logs()
        logs["h4-ticketing"] = []
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)
        self.assertNotIn("rec:v1:catalog", str(ctx.exception))

    def test_a_gateway_line_needs_request_time(self):
        logs = full_logs()
        logs["h5-gateway"] = [f"request_id={TRACE} method=GET status=200"]
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)
        self.assertIn("No duration", str(ctx.exception))
        self.assertIn("h5-gateway", str(ctx.exception))

    def test_an_app_line_needs_duration_ms_not_request_time(self):
        logs = full_logs()
        logs["h5-recommendations"] = [f"request_id={TRACE} method=GET request_time=0.5"]
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)
        self.assertIn("No duration", str(ctx.exception))
        self.assertIn("h5-recommendations", str(ctx.exception))

    def test_one_line_with_duration_is_enough_among_several(self):
        logs = full_logs()
        logs["h4-ticketing"] = [f"request_id={TRACE} method=GET", APP]
        corr.check_trace("recommendations", TRACE, logs, corr.RECOMMENDATIONS_SERVICES)

    def test_stage_i_check_works_on_four_services_without_recommendations(self):
        logs = full_logs()
        del logs["h5-recommendations"]
        lines = corr.check_trace("purchase", TRACE, logs, corr.STAGE_I_SERVICES)
        self.assertEqual(len(lines), 4)
        self.assertIn("emits correlated purchase request and duration", lines[0])

    def test_a_bogus_id_fails(self):
        with self.assertRaises(corr.CorrelationError):
            corr.check_trace("recommendations", OTHER, full_logs(), corr.RECOMMENDATIONS_SERVICES)


MARKER = "chatmark0123456789abcdef01234567"


class ChatTests(unittest.TestCase):
    """The chat request (stage-ii-event-chat task 2.8): correlated in four logs, its text in none."""

    def test_the_chat_services_are_the_four_of_the_spec(self):
        self.assertEqual(
            corr.CHAT_SERVICES, ("h5-gateway", "h5-recommendations", "h3-identity", "h4-ticketing")
        )

    def test_the_chat_trace_is_read_beside_the_recommendations_one(self):
        text = f"H5_RECOMMENDATIONS_TRACE_ID={OTHER}\nH5_CHAT_TRACE_ID={TRACE}\n"
        self.assertEqual(corr.extract_trace_id(text, "CHAT"), TRACE)
        self.assertEqual(corr.extract_trace_id(text, "RECOMMENDATIONS"), OTHER)

    def test_a_chat_correlation_needs_no_events_line(self):
        logs = full_logs()
        logs["h3-events"] = []
        lines = corr.check_trace("chat", TRACE, logs, corr.CHAT_SERVICES)
        self.assertEqual(len(lines), 4)

    def test_each_missing_chat_service_fails_naming_it(self):
        for service in corr.CHAT_SERVICES:
            with self.subTest(service=service):
                logs = full_logs()
                logs[service] = []
                with self.assertRaises(corr.CorrelationError) as ctx:
                    corr.check_trace("chat", TRACE, logs, corr.CHAT_SERVICES)
                self.assertIn(service, str(ctx.exception))
                self.assertNotIn("rec:v1:catalog", str(ctx.exception))

    def test_the_marker_is_read_from_the_smoke_log(self):
        self.assertEqual(corr.extract_chat_marker(f"PASS: x\nH5_CHAT_MARKER={MARKER}\n"), MARKER)

    def test_a_missing_or_repeated_or_malformed_marker_is_an_error(self):
        for text in (
            "PASS: nothing\n",
            f"H5_CHAT_MARKER={MARKER}\nH5_CHAT_MARKER={MARKER}\n",
            "H5_CHAT_MARKER=chatmark0123\n",
            f"H5_CHAT_MARKER={MARKER.upper()}\n",
            f"H5_CHAT_MARKER={MARKER}0\n",
        ):
            with self.subTest(text=text):
                with self.assertRaises(corr.CorrelationError) as ctx:
                    corr.extract_chat_marker(text)
                self.assertIn("chat marker", str(ctx.exception))

    def test_logs_without_the_text_pass_with_one_line_per_service(self):
        lines = corr.check_text_absent("chat message", MARKER, full_logs(), corr.RECOMMENDATIONS_SERVICES)
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(line.startswith("PASS:") for line in lines))

    def test_the_marker_in_any_log_fails_naming_the_service_without_the_line(self):
        for service in corr.RECOMMENDATIONS_SERVICES:
            with self.subTest(service=service):
                logs = full_logs()
                secret_line = f"debug body message='quiero jazz {MARKER}' token=abc"
                logs[service] = [*logs[service], secret_line]
                with self.assertRaises(corr.CorrelationError) as ctx:
                    corr.check_text_absent("chat message", MARKER, logs, corr.RECOMMENDATIONS_SERVICES)
                self.assertIn(service, str(ctx.exception))
                self.assertIn("chat message", str(ctx.exception))
                self.assertNotIn("token=abc", str(ctx.exception))

    def test_the_fixed_answer_in_a_log_fails(self):
        logs = full_logs()
        logs["h5-recommendations"].append(f"chat answer={corr.CHAT_ANSWER} en este momento")
        with self.assertRaises(corr.CorrelationError) as ctx:
            corr.check_text_absent("chat answer", corr.CHAT_ANSWER, logs, corr.CHAT_SERVICES)
        self.assertIn("h5-recommendations", str(ctx.exception))

    def test_the_fixed_answer_is_the_disabled_fallback_text(self):
        self.assertTrue(corr.CHAT_ANSWER.startswith("No pude preparar una respuesta"))

    def test_an_empty_needle_is_refused(self):
        with self.assertRaises(ValueError):
            corr.check_text_absent("chat message", "", full_logs(), corr.CHAT_SERVICES)


if __name__ == "__main__":
    unittest.main()
