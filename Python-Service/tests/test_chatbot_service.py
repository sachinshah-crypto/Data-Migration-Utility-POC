import os
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.services.chatbot_service import (
    ChatField,
    ChatRequest,
    _local_ollama_url,
    answer,
    build_system_message,
    generate_answer,
    retrieve_knowledge,
    sanitize_field_metadata,
    sanitize_mapping_suggestions,
)
from app.services.mapping_suggestions import fast_mapping_stage


class ChatbotServiceTests(unittest.TestCase):
    def test_retrieves_relevant_migration_order_guidance(self):
        chunks = retrieve_knowledge("what objects should I migrate first?")

        self.assertTrue(chunks)
        self.assertTrue(any("migrate" in chunk["text"].lower() for chunk in chunks))

    def test_retrieves_online_crm_best_practices_as_internal_context(self):
        chunks = retrieve_knowledge("automation validation best practices")
        best_practices = next(chunk for chunk in chunks if chunk["title"] == "Automation and validation best practices")

        self.assertIn("Salesforce upsert by external ID", best_practices["text"])
        self.assertIn("HubSpot object APIs", best_practices["text"])

    def test_retrieves_salesforce_object_flow_and_integration_guidance(self):
        chunks = retrieve_knowledge("Salesforce Flow integration required fields")
        salesforce = next(chunk for chunk in chunks if chunk["title"].startswith("Salesforce migration"))

        self.assertIn("Contact-to-Contact", salesforce["text"])
        self.assertIn("Opportunity-to-Opportunity", salesforce["text"])
        self.assertIn("Salesforce Flow", salesforce["text"])
        self.assertIn("integration identity", salesforce["text"])

    def test_field_metadata_is_allowlisted(self):
        fields = [ChatField.model_validate({
            "name": "AccountId",
            "label": "Account",
            "type": "reference",
            "referenceTo": ["Account"],
            "secret": "must not pass through",
            "sample": "record value",
        })]

        result = sanitize_field_metadata(fields)

        self.assertEqual(result[0]["name"], "AccountId")
        self.assertNotIn("secret", result[0])
        self.assertNotIn("sample", result[0])

    def test_system_prompt_excludes_record_values_and_has_advisory_boundary(self):
        prompt = build_system_message(
            [{"source": "Guide", "text": "Map parent objects before child objects."}],
            {"status": "failed", "errors": [{"message": "INVALID_FIELD"}]},
            [],
        )

        self.assertIn("Map parent objects", prompt)
        self.assertIn("never claim to have changed mappings", prompt.lower())
        self.assertIn("Never cite or list source titles or URLs", prompt)
        self.assertNotIn("sourceRecords", prompt)
        self.assertNotIn("[Guide]", prompt)

    def test_rejects_non_local_ollama_endpoint(self):
        with patch.dict(os.environ, {"OLLAMA_BASE_URL": "https://example.com/api"}):
            with self.assertRaises(HTTPException) as raised:
                _local_ollama_url()

        self.assertEqual(raised.exception.status_code, 503)

    def test_chat_request_requires_source_and_target_fields_together(self):
        with self.assertRaises(ValueError):
            ChatRequest(message="suggest a mapping", sourceFields=[ChatField(name="Email")])

    def test_mapping_suggestions_are_bounded_and_normalized(self):
        suggestions = sanitize_mapping_suggestions([
            {"sourceField": "Email", "targetField": "email", "confidence": 1.24},
            {"sourceField": "Phone", "targetField": "phone", "confidence": -0.5},
            {"sourceField": "bad", "targetField": "ignored", "confidence": "unknown"},
        ])

        self.assertEqual(suggestions, [
            {"sourceField": "Email", "targetField": "email", "confidence": 1.0},
            {"sourceField": "Phone", "targetField": "phone", "confidence": 0.0},
        ])

    def test_fast_mapping_stage_reuses_exact_token_and_fuzzy_matching(self):
        suggestions, unmapped, targets = fast_mapping_stage(
            [
                {"name": "FirstName", "type": "string"},
                {"name": "CustomerBillingCity", "type": "string"},
                {"name": "PhoneNubmer", "type": "string"},
                {"name": "CustomThing", "type": "string"},
            ],
            [
                {"name": "first_name", "type": "string"},
                {"name": "BillingCity", "type": "string"},
                {"name": "PhoneNumber", "type": "string"},
                {"name": "Id", "type": "string"},
            ],
        )

        self.assertEqual(
            [(item["sourceField"], item["targetField"]) for item in suggestions],
            [
                ("FirstName", "first_name"),
                ("CustomerBillingCity", "BillingCity"),
                ("PhoneNubmer", "PhoneNumber"),
            ],
        )
        self.assertEqual(unmapped, [{"name": "CustomThing", "type": "string"}])
        self.assertNotIn("Id", [field["name"] for field in targets])

    def test_fast_mapping_stage_uses_labels_and_respects_existing_field_pairs(self):
        suggestions, unmapped, _ = fast_mapping_stage(
            [
                {"name": "AccountName", "label": "Account Name", "type": "string"},
                {"name": "BillingCity", "label": "Billing City", "type": "string"},
                {"name": "Phone", "label": "Phone", "type": "string"},
            ],
            [
                {"name": "name", "label": "Account Name", "type": "string"},
                {"name": "city", "label": "Billing City", "type": "string"},
                {"name": "phone", "label": "Phone", "type": "string"},
            ],
            [{"sourceField": "BillingCity", "targetField": "city"}],
        )

        self.assertEqual(
            [(item["sourceField"], item["targetField"]) for item in suggestions],
            [("AccountName", "name"), ("Phone", "phone")],
        )
        self.assertEqual(unmapped, [])

    def test_fast_mapping_stage_limits_candidates_to_required_targets_when_requested(self):
        suggestions, _, _ = fast_mapping_stage(
            [
                {"name": "Email", "type": "string"},
                {"name": "FirstName", "type": "string"},
            ],
            [
                {"name": "email", "type": "string", "required": False},
                {"name": "firstname", "type": "string", "required": True},
            ],
            required_targets_only=True,
        )

        self.assertEqual(
            [(item["sourceField"], item["targetField"]) for item in suggestions],
            [("FirstName", "firstname")],
        )


class ChatbotAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_cross_object_mapping_is_rejected_without_a_documented_reason(self):
        request = ChatRequest(
            message="Should I map Account data to Contact data?",
            pageKey="mapping",
            sourceObject="Account",
            targetObject="Contact",
            sourceFields=[ChatField(name="Name", type="string")],
            targetFields=[ChatField(name="firstname", type="string")],
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            response = await answer(request)

        self.assertIn("Not by default", response["reply"])
        self.assertIn("different entities", response["reply"])
        self.assertEqual(response["mappingSuggestions"], [])
        generator.assert_not_awaited()

    async def test_grounded_common_question_uses_fast_local_answer_instead_of_ollama(self):
        request = ChatRequest(
            message="How can I verify this Salesforce connection safely?",
            pageKey="connections",
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            response = await answer(request)

        self.assertIn("Confirm the selected CRM and org", response["reply"])
        self.assertIn("production and sandbox", response["reply"])
        generator.assert_not_awaited()

    async def test_explicit_cross_object_pair_overrides_compatible_page_selection(self):
        request = ChatRequest(
            message="Should I map Account to Contact data?",
            pageKey="mapping",
            sourceObject="Contact",
            targetObject="Contact",
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            response = await answer(request)

        self.assertIn("Not by default", response["reply"])
        self.assertIn("different entities", response["reply"])
        self.assertEqual(response["requiredTargetFields"], [])
        generator.assert_not_awaited()

    async def test_explicit_contact_to_contact_pair_overrides_stale_page_selection(self):
        request = ChatRequest(
            message="How about mapping Contact to Contact data?",
            pageKey="mapping",
            sourceObject="Account",
            targetObject="Contact",
            sourceFields=[ChatField(name="AccountName", type="string")],
            targetFields=[ChatField(name="AccountId", type="reference", required=True)],
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            response = await answer(request)

        self.assertIn("Yes—Contact→Contact", response["reply"])
        self.assertIn("currently selects Account→Contact", response["reply"])
        self.assertEqual(response["mappingSuggestions"], [])
        self.assertEqual(response["requiredTargetFields"], [])
        generator.assert_not_awaited()

    async def test_opportunity_to_opportunity_is_a_valid_like_object_mapping(self):
        request = ChatRequest(
            message="Can I map Opportunity to Opportunity?",
            pageKey="mapping",
            sourceObject="Opportunity",
            targetObject="Opportunity",
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            response = await answer(request)

        self.assertIn("Yes—Opportunity→Opportunity", response["reply"])
        self.assertIn("stage/pipeline", response["reply"])
        generator.assert_not_awaited()

    async def test_model_cannot_reject_an_explicit_same_object_pair(self):
        request = ChatRequest(
            message="Can I map Contact to Contact fields and preserve the Account relationship?",
            pageKey="mapping",
            sourceObject="Account",
            targetObject="Contact",
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            generator.return_value = "Mapping Contact to Contact is not recommended as different entity types."
            response = await answer(request)

        self.assertIn("Yes—Contact→Contact", response["reply"])
        self.assertNotIn("not recommended", response["reply"])
        self.assertIn("currently selects Account→Contact", response["reply"])
        self.assertEqual(response["requiredTargetFields"], [])

    async def test_cross_object_mapping_with_a_stated_conversion_reason_is_reviewed(self):
        request = ChatRequest(
            message="Should we map Account to Contact because an approved legacy conversion turns individual accounts into contacts?",
            pageKey="mapping",
            sourceObject="Account",
            targetObject="Contact",
            sourceFields=[ChatField(name="Name", type="string")],
            targetFields=[ChatField(name="firstname", type="string")],
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            generator.return_value = "Confirm the approved transformation and validate a sample first."
            response = await answer(request)

        self.assertEqual(response["reply"], "Confirm the approved transformation and validate a sample first.")
        self.assertEqual(response["mappingSuggestions"], [])
        prompt = generator.await_args.args[0][0]["content"]
        self.assertIn('"objectCompatibility": "mismatch"', prompt)

    async def test_mapping_page_uses_selected_objects_and_existing_pairs_for_suggestions(self):
        mapping = [{"sourceField": "Email", "targetField": "email", "confidence": 0.9}]
        with patch("app.services.chatbot_service.fast_mapping_stage") as mapper, \
                patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            mapper.return_value = (mapping, [{"name": "Unmatched", "type": "string"}], [])
            generator.return_value = "Review the Email to email suggestion."
            request = ChatRequest(
                message="What should I check for this Account migration?",
                pageKey="mapping",
                sourceCrm="salesforce",
                targetCrm="hubspot",
                sourceObject="Account",
                targetObject="Company",
                sourceFields=[
                    ChatField(name="Email", type="email"),
                    ChatField(name="Phone", type="string"),
                ],
                targetFields=[
                    ChatField(name="email", type="email", required=True),
                    ChatField(name="phone", type="string"),
                    ChatField(name="name", type="string", required=True),
                ],
                mappings=[
                    {"sourceField": "Phone", "targetField": "phone"},
                ],
            )

            response = await answer(request)

        self.assertEqual(response["mappingSuggestions"], mapping)
        self.assertEqual(
            response["requiredTargetFields"],
            [
                {"name": "email", "label": "email", "mapped": False},
                {"name": "name", "label": "name", "mapped": False},
            ],
        )
        mapper.assert_called_once_with(
            [
                {"name": "Email", "label": "", "type": "email", "description": "", "required": False, "referenceTo": []},
                {"name": "Phone", "label": "", "type": "string", "description": "", "required": False, "referenceTo": []},
            ],
            [
                {"name": "email", "label": "", "type": "email", "description": "", "required": True, "referenceTo": []},
                {"name": "phone", "label": "", "type": "string", "description": "", "required": False, "referenceTo": []},
                {"name": "name", "label": "", "type": "string", "description": "", "required": True, "referenceTo": []},
            ],
            [{"sourceField": "Phone", "targetField": "phone"}],
            required_targets_only=True,
        )
        system_message = generator.await_args.args[0][0]["content"]
        self.assertIn("Optional field mapping suggestions", system_message)
        self.assertIn("Object Mapping", system_message)
        self.assertIn('"sourceObject": "Account"', system_message)
        self.assertIn('"targetObject": "Company"', system_message)
        self.assertIn('"unmappedRequiredTargetFields": ["email", "name"]', system_message)
        self.assertNotIn("sources", response)

    async def test_non_mapping_question_on_mapping_page_still_gets_contextual_suggestions(self):
        suggestions = [{"sourceField": "Phone", "targetField": "phone", "confidence": 1.0}]
        with patch("app.services.chatbot_service.fast_mapping_stage", return_value=(suggestions, [], [])) as mapper, \
                patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            generator.return_value = "Review the suggested Account fields."
            response = await answer(ChatRequest(
                message="What should I do next?",
                pageKey="mapping",
                sourceFields=[ChatField(name="Phone", type="string")],
                targetFields=[ChatField(name="phone", type="string", required=True)],
            ))

        self.assertEqual(response["mappingSuggestions"], suggestions)
        mapper.assert_called_once()

    async def test_prompt_limits_mapping_pairs_to_keep_ollama_context_small(self):
        request = ChatRequest(
            message="What should I check for this mapping?",
            pageKey="mapping",
            sourceObject="Account",
            targetObject="Company",
            sourceFields=[ChatField(name=f"Source{i}") for i in range(15)],
            targetFields=[ChatField(name=f"Target{i}", required=True) for i in range(15)],
            mappings=[
                {"sourceField": f"Source{i}", "targetField": f"Target{i}"}
                for i in range(15)
            ],
        )
        with patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            generator.return_value = "Review the required fields."
            await answer(request)

        prompt = generator.await_args.args[0][0]["content"]
        self.assertIn('"sourceField": "Source11"', prompt)
        self.assertNotIn('"sourceField": "Source12"', prompt)

    async def test_chat_returns_only_three_highest_confidence_mapping_capsules(self):
        suggestions = [
            {"sourceField": "FieldA", "targetField": "required_a", "confidence": 0.75},
            {"sourceField": "FieldB", "targetField": "required_b", "confidence": 1.0},
            {"sourceField": "FieldC", "targetField": "required_c", "confidence": 0.85},
            {"sourceField": "FieldD", "targetField": "required_d", "confidence": 0.7},
        ]
        with patch("app.services.chatbot_service.fast_mapping_stage", return_value=(suggestions, [], [])), \
                patch("app.services.chatbot_service.generate_answer", new_callable=AsyncMock) as generator:
            generator.return_value = "Review the mandatory fields."
            response = await answer(ChatRequest(
                message="How should I map these?",
                pageKey="mapping",
                sourceObject="Account",
                targetObject="Company",
                sourceFields=[ChatField(name=f"Field{letter}") for letter in "ABCD"],
                targetFields=[ChatField(name=f"required_{letter.lower()}", required=True) for letter in "ABCD"],
            ))

        self.assertEqual(
            [item["sourceField"] for item in response["mappingSuggestions"]],
            ["FieldB", "FieldC", "FieldA"],
        )

    async def test_generate_answer_uses_local_ollama_chat_endpoint(self):
        class FakeResponse:
            status_code = 200

            @staticmethod
            def json():
                return {"message": {"content": "Local answer"}}

        class FakeClient:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return None

            async def post(self, url, json):
                self.url = url
                self.payload = json
                return FakeResponse()

        client = FakeClient()
        with patch.dict(os.environ, {
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434/api",
        }, clear=True), patch("app.services.chatbot_service.httpx.AsyncClient", return_value=client):
            response = await generate_answer([{"role": "user", "content": "How do I validate?"}])

        self.assertEqual(response, "Local answer")
        self.assertEqual(client.url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(client.payload["model"], "llama3.2:latest")
        self.assertFalse(client.payload["stream"])
        self.assertEqual(client.payload["keep_alive"], "1h")
        self.assertEqual(client.payload["options"]["num_ctx"], 1536)
        self.assertEqual(client.payload["options"]["num_predict"], 32)

if __name__ == "__main__":
    unittest.main()
