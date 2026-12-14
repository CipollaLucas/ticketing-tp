"""Pure-helper tests of verify_h5_frontend_openapi.py (no Docker, no network)."""
import unittest
from pathlib import Path

import verify_h5_frontend_openapi as contracts

REPO = Path(__file__).resolve().parents[1]

SOURCE = """
export async function fetchRecommendations(token) {
  return api(`/me/recommendations${query}`, { token });
}
export async function fetchPreferences(token) { return api('/me/preferences', { token }); }
export async function savePreferences(token, text) {
  return api('/me/preferences', { method: 'PUT', token, body: { text } });
}
"""

CHAT_SOURCE = """
export async function probeChat(token, signal) {
  const response = await fetch(apiUrl('/me/chat'), { method: 'POST', body: '{}', signal });
}
export function streamHelper() { return 1; }
export async function streamChat(token, request, options) {
  const response = await fetch(apiUrl('/me/chat'), { method: 'POST', body: JSON.stringify(request) });
}
"""


def live_schemas(**overrides):
    docs = {
        "h3-identity": {"paths": {}},
        "h3-events": {"paths": {}},
        "h4-ticketing": {"paths": {}},
        "h5-recommendations": {"paths": {
            "/api/v1/me/recommendations": {"get": {}},
            "/api/v1/me/preferences": {"get": {}, "put": {}},
            "/api/v1/me/chat": {"post": {}},
        }},
    }
    docs.update(overrides)
    return docs


class ProjectNameTests(unittest.TestCase):
    def test_accepts_the_ci_and_the_uat_projects(self):
        self.assertEqual(contracts.project_name({"H5_PROJECT": "h5-gateway-ci"}), "h5-gateway-ci")
        self.assertEqual(contracts.project_name({"H5_PROJECT": "h5-gateway-uat"}), "h5-gateway-uat")

    def test_refuses_any_other_project_or_none(self):
        for env in ({}, {"H5_PROJECT": "ticketing-tp"}, {"H5_PROJECT": "defensoria-1"}):
            with self.assertRaises(SystemExit):
                contracts.project_name(env)


class RecommendationsContractsTests(unittest.TestCase):
    def test_every_recommendations_method_is_owned_by_h5_recommendations(self):
        self.assertEqual(
            {(m, p, o) for _, m, p, o, _ in contracts.RECOMMENDATIONS_CONTRACTS},
            {("GET", "/api/v1/me/recommendations", "h5-recommendations"),
             ("GET", "/api/v1/me/preferences", "h5-recommendations"),
             ("PUT", "/api/v1/me/preferences", "h5-recommendations")},
        )

    def test_matching_schema_passes(self):
        self.assertEqual(
            contracts.check_contracts(SOURCE, contracts.RECOMMENDATIONS_CONTRACTS, live_schemas()), 3)

    def test_the_real_frontend_source_matches_the_declared_methods(self):
        source = (REPO / "frontend" / "src" / "recommendationsApi.ts").read_text(encoding="utf-8")
        self.assertEqual(
            contracts.check_contracts(source, contracts.RECOMMENDATIONS_CONTRACTS, live_schemas()), 3)

    def test_missing_verb_in_the_live_schema_fails(self):
        docs = live_schemas()
        del docs["h5-recommendations"]["paths"]["/api/v1/me/preferences"]["put"]
        with self.assertRaisesRegex(AssertionError, "OpenAPI method missing in h5-recommendations: PUT"):
            contracts.check_contracts(SOURCE, contracts.RECOMMENDATIONS_CONTRACTS, docs)

    def test_a_second_owner_of_the_same_verb_and_path_fails(self):
        docs = live_schemas(**{"h4-ticketing": {"paths": {"/api/v1/me/recommendations": {"get": {}}}}})
        with self.assertRaisesRegex(AssertionError, "Ambiguous owner"):
            contracts.check_contracts(SOURCE, contracts.RECOMMENDATIONS_CONTRACTS, docs)

    def test_a_changed_frontend_path_fails(self):
        with self.assertRaisesRegex(AssertionError, "React path changed: savePreferences"):
            contracts.check_contracts(
                SOURCE.replace("api('/me/preferences', { method: 'PUT'", "api('/me/prefs', { method: 'PUT'"),
                contracts.RECOMMENDATIONS_CONTRACTS, live_schemas())

    def test_a_missing_frontend_function_fails(self):
        with self.assertRaisesRegex(AssertionError, "Missing React API function: fetchPreferences"):
            contracts.check_contracts(
                SOURCE.replace("fetchPreferences", "loadPrefs"),
                contracts.RECOMMENDATIONS_CONTRACTS, live_schemas())


class ChatContractsTests(unittest.TestCase):
    def test_both_chat_functions_post_to_the_chat_route_of_h5_recommendations(self):
        self.assertEqual(
            {(f, m, p, o) for f, m, p, o, _ in contracts.CHAT_CONTRACTS},
            {("probeChat", "POST", "/api/v1/me/chat", "h5-recommendations"),
             ("streamChat", "POST", "/api/v1/me/chat", "h5-recommendations")},
        )

    def test_the_real_chat_source_matches_the_declared_operation(self):
        source = contracts.CHAT_SOURCE.read_text(encoding="utf-8")
        self.assertEqual(contracts.check_contracts(source, contracts.CHAT_CONTRACTS, live_schemas()), 2)

    def test_matching_schema_passes(self):
        self.assertEqual(contracts.check_contracts(CHAT_SOURCE, contracts.CHAT_CONTRACTS, live_schemas()), 2)

    def test_a_chat_route_missing_from_the_live_schema_fails(self):
        docs = live_schemas()
        del docs["h5-recommendations"]["paths"]["/api/v1/me/chat"]
        with self.assertRaisesRegex(AssertionError, "OpenAPI method missing in h5-recommendations: POST /api/v1/me/chat"):
            contracts.check_contracts(CHAT_SOURCE, contracts.CHAT_CONTRACTS, docs)

    def test_a_second_owner_of_the_chat_route_fails(self):
        docs = live_schemas(**{"h3-events": {"paths": {"/api/v1/me/chat": {"post": {}}}}})
        with self.assertRaisesRegex(AssertionError, "Ambiguous owner: POST /api/v1/me/chat"):
            contracts.check_contracts(CHAT_SOURCE, contracts.CHAT_CONTRACTS, docs)

    def test_a_changed_chat_path_fails(self):
        changed = CHAT_SOURCE.replace("apiUrl('/me/chat'), { method: 'POST', body: JSON", "apiUrl('/me/talk'), { method: 'POST', body: JSON")
        with self.assertRaisesRegex(AssertionError, "React path changed: streamChat"):
            contracts.check_contracts(changed, contracts.CHAT_CONTRACTS, live_schemas())


class GatewayTests(unittest.TestCase):
    def test_the_real_gateway_config_passes(self):
        text = (REPO / "gateway" / "three-service-preview.conf").read_text(encoding="utf-8")
        contracts.check_gateway(text)

    def test_losing_the_recommendations_route_fails(self):
        text = (REPO / "gateway" / "three-service-preview.conf").read_text(encoding="utf-8")
        broken = text.replace("location = /api/v1/me/preferences", "location = /api/v1/me/other")
        with self.assertRaisesRegex(AssertionError, "Gateway ownership rule missing"):
            contracts.check_gateway(broken)

    def test_losing_the_chat_route_fails(self):
        text = (REPO / "gateway" / "three-service-preview.conf").read_text(encoding="utf-8")
        broken = text.replace("location = /api/v1/me/chat", "location = /api/v1/me/talk")
        self.assertNotEqual(broken, text)
        with self.assertRaisesRegex(AssertionError, "Gateway ownership rule missing"):
            contracts.check_gateway(broken)

    def test_a_legacy_fallback_fails(self):
        text = (REPO / "gateway" / "three-service-preview.conf").read_text(encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "Legacy fallback"):
            contracts.check_gateway(text + "\nproxy_pass http://backend:8000;\n")


if __name__ == "__main__":
    unittest.main()
