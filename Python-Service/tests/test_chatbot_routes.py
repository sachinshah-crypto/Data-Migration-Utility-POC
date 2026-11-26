import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import chatbot_routes
from app.api.chatbot_routes import _selected_run_context
from app.api.dependencies.auth import get_current_user
from app.services.store import RunForbidden


class FakeRunStore:
    def __init__(self):
        self.closed = False

    def summary(self):
        return {
            "status": "failed",
            "counts": {"success": 2, "error": 1},
            "sourceCrm": "salesforce",
            "targetCrm": "hubspot",
            "participants": [{"name": "private name"}],
            "stopReason": {"message": "private raw detail"},
        }

    def load_queue(self):
        return [{
            "sourceObject": "Contact",
            "targetObject": "Contact",
            "sourceRecords": [{"Email": "private@example.test"}],
            "mappings": [{"sourceField": "Email", "targetField": "email", "type": "email"}],
        }]

    def failure_groups(self, _):
        return [{"jobIdx": 0, "message": "INVALID_FIELD: '<value>'", "count": 1}]

    def file_failure_total(self):
        return 0

    def close(self):
        self.closed = True


class ChatbotRouteTests(unittest.TestCase):
    def test_run_context_includes_only_aggregate_status_errors_and_mapping_metadata(self):
        store = FakeRunStore()
        with patch("app.api.chatbot_routes.RunAccess.open", return_value=store):
            context = _selected_run_context("user-1", "run-1")

        self.assertEqual(context["status"], "failed")
        self.assertEqual(context["stopReasonCode"], "")
        self.assertEqual(context["counts"], {"success": 2, "error": 1})
        self.assertEqual(context["jobs"][0]["mappings"][0]["sourceField"], "Email")
        self.assertNotIn("participants", context)
        self.assertNotIn("stopReason", context)
        self.assertNotIn("sourceRecords", str(context))
        self.assertTrue(store.closed)

    def test_run_context_caps_jobs_mappings_and_error_groups(self):
        store = FakeRunStore()
        store.load_queue = lambda: [
            {
                "sourceObject": "Contact",
                "targetObject": "Contact",
                "mappings": [
                    {"sourceField": f"Source{i}", "targetField": f"Target{i}"}
                    for i in range(20)
                ],
            }
            for _ in range(10)
        ]
        store.failure_groups = lambda _: [
            {"jobIdx": index, "message": f"ERROR_{index}", "count": 1}
            for index in range(10)
        ]
        with patch("app.api.chatbot_routes.RunAccess.open", return_value=store):
            context = _selected_run_context("user-1", "run-1")

        self.assertEqual(len(context["jobs"]), 8)
        self.assertEqual(len(context["jobs"][0]["mappings"]), 12)
        self.assertEqual(len(context["errors"]), 6)

    def test_inaccessible_run_is_reported_as_not_found(self):
        with patch("app.api.chatbot_routes.RunAccess.open", side_effect=RunForbidden("run-1")):
            with self.assertRaises(HTTPException) as raised:
                _selected_run_context("user-1", "run-1")

        self.assertEqual(raised.exception.status_code, 404)

    def test_chat_endpoint_returns_documented_response_shape(self):
        app = FastAPI()
        app.include_router(chatbot_routes.router)
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="user-1")
        with patch("app.api.chatbot_routes.answer", new_callable=AsyncMock) as answer:
            answer.return_value = {"reply": "Validate before migrating.", "mappingSuggestions": [], "requiredTargetFields": []}
            response = TestClient(app).post("/api/chat", json={"message": "How do I migrate?"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], "Validate before migrating.")
        self.assertNotIn("sources", response.json())

    def test_chat_endpoint_requires_authentication(self):
        app = FastAPI()
        app.include_router(chatbot_routes.router)

        response = TestClient(app).post("/api/chat", json={"message": "How do I migrate?"})

        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
