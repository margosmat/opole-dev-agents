import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent
from google.adk.cli.fast_api import get_fast_api_app
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from opentelemetry import trace

import complaints.agent as complaints
from complaints.agent import ComplaintAgent, reply_instruction


class ReportedUsageModel(BaseLlm):
    async def generate_content_async(self, llm_request, stream=False):
        yield LlmResponse(
            content=types.Content(role="model", parts=[
                types.Part(text='{"sentences":["Przykro mi, że etui dotarło z rysą.","Opisuje Pan rozczarowanie stanem produktu.","Rozumiemy Pana irytację związaną z tą sytuacją."]}'),
            ]),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=123, candidates_token_count=17, total_token_count=140,
            ),
            finish_reason=types.FinishReason.STOP,
            model_version="test-bielik",
        )


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.logs = tempfile.TemporaryDirectory()
        self.addCleanup(self.logs.cleanup)
        log_patch = patch("complaints.tools.HANDOFF_LOG", Path(self.logs.name) / "handoffs.jsonl")
        log_patch.start()
        self.addCleanup(log_patch.stop)
        writer = LlmAgent(
            name="bielik_reply", model=ReportedUsageModel(model="test-bielik"),
            instruction=reply_instruction, include_contents="none",
        )
        root = ComplaintAgent(
            name="complaints", mode="local", basal_url="http://basal.test",
            writer=writer, sub_agents=[writer],
        )
        self.root_patch = patch.object(complaints, "root_agent", root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.client = TestClient(get_fast_api_app(
            agents_dir=str(Path(__file__).resolve().parents[1]), web=True,
            use_local_storage=False, auto_create_session=True,
        ))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.session_id = str(uuid4())
        self.result = {
            "model": "test-basal",
            "answers": {
                "frustration": {"type": "score", "probabilities": {"0": 0.01, "1": 0.01, "2": 0.08, "3": 0.90}},
                "urgency": {"type": "score", "probabilities": {"0": 0.08, "1": 0.9, "2": 0.01, "3": 0.01}},
            },
            "usage": {"input_tokens": 88, "output_tokens": 0, "questions": 2, "latency_ms": 6.5},
        }

    def run_complaint(self, *, status=200):
        async_client = httpx.AsyncClient
        transport = httpx.MockTransport(lambda request: httpx.Response(status, json=self.result))
        with patch("demo_support.httpx.AsyncClient", side_effect=lambda **kwargs: async_client(
            transport=transport, **kwargs,
        )):
            response = self.client.post("/run_sse", json={
                "appName": "complaints", "userId": "demo", "sessionId": self.session_id,
                "streaming": True,
                "newMessage": {
                    "role": "user", "parts": [{
                        "text": "/klient K-002 Z-2001 To jest skandal! Nowe etui ma rysę.",
                    }],
                },
            })
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        trace.get_tracer_provider().force_flush()
        response = self.client.get(f"/dev/apps/complaints/debug/trace/session/{self.session_id}")
        self.assertEqual(response.status_code, 200)
        return events, response.json()

    def test_model_events_and_usage_are_available_in_session_and_traces(self):
        events, spans = self.run_complaint()
        model_event, = [event for event in events if event["author"] == "bielik_reply"]
        invocation_id = model_event["invocationId"]
        self.assertTrue(invocation_id)
        self.assertTrue(all(event["invocationId"] == invocation_id for event in events))
        visible_reply = next(
            event for event in reversed(events)
            if event["author"] == "complaints" and event.get("content")
        )
        self.assertEqual(visible_reply["invocationId"], invocation_id)
        self.assertEqual(model_event["usageMetadata"]["promptTokenCount"], 123)
        self.assertEqual(model_event["usageMetadata"]["candidatesTokenCount"], 17)
        self.assertTrue(model_event["customMetadata"]["internal_model"])
        self.assertIn("etui", model_event["content"]["parts"][0]["text"])
        self.assertIn("etui", model_event["customMetadata"]["model_response"]["parts"][0]["text"])
        history = self.client.get(
            f"/apps/complaints/users/demo/sessions/{self.session_id}",
        ).json()["events"]
        self.assertIn(model_event["id"], [event["id"] for event in history])
        details = self.client.get(f"/dev/apps/complaints/debug/trace/{model_event['id']}")
        self.assertEqual(details.status_code, 200)
        self.assertEqual(details.json()["gcp.vertex.agent.invocation_id"], visible_reply["invocationId"])
        self.assertEqual(details.json()["gen_ai.usage.input_tokens"], 123)
        self.assertEqual(details.json()["gen_ai.usage.output_tokens"], 17)
        basal, = [span for span in spans if span["name"] == "basal.decide"]
        attributes = basal["attributes"]
        self.assertEqual(attributes["gen_ai.response.model"], "test-basal")
        self.assertEqual(attributes["gen_ai.usage.input_tokens"], 88)
        self.assertEqual(attributes["gen_ai.usage.output_tokens"], 0)
        self.assertEqual(json.loads(attributes["basal.answers"]), self.result["answers"])
        self.assertEqual(json.loads(attributes["basal.usage"])["latency_ms"], 6.5)
        self.assertGreater(attributes["basal.duration_ms"], 0)
        self.assertIsNotNone(basal["parent_span_id"])
        tool, = [span for span in spans if span["name"] == "execute_tool forward_complaint"]
        self.assertEqual(tool["attributes"]["gen_ai.operation.name"], "execute_tool")
        self.assertEqual(tool["attributes"]["complaint.flag"], "request_photo")
        self.assertEqual(tool["attributes"]["complaint.status"], "accepted")
        receipt = next(event["actions"]["stateDelta"]["complaint_handoff"] for event in events if event.get("actions", {}).get("stateDelta", {}).get("complaint_handoff"))
        self.assertEqual(receipt["customer_reply"], visible_reply["content"]["parts"][0]["text"])
        self.assertEqual(receipt["status"], "accepted")
        self.assertEqual(json.loads(tool["attributes"]["complaint.response"]), receipt)
        self.assertEqual(json.loads(tool["attributes"]["complaint.request"])["customer_reply"], receipt["customer_reply"])
        self.assertTrue(any(event.get("actions", {}).get("stateDelta", {}).get("complaint_draft_source") == "bielik" for event in events))

    def test_missing_token_counts_are_left_unknown(self):
        self.result.pop("usage")
        _, spans = self.run_complaint()
        basal, = [span for span in spans if span["name"] == "basal.decide"]
        self.assertNotIn("gen_ai.usage.input_tokens", basal["attributes"])
        self.assertNotIn("gen_ai.usage.output_tokens", basal["attributes"])

    def test_failed_basal_request_keeps_timing_and_status(self):
        events, spans = self.run_complaint(status=503)
        self.assertFalse(any(event["author"] == "bielik_reply" for event in events))
        self.assertFalse(any(part.get("functionCall") for event in events for part in (event.get("content") or {}).get("parts", [])))
        basal, = [span for span in spans if span["name"] == "basal.decide"]
        self.assertEqual(basal["attributes"]["http.response.status_code"], 503)
        self.assertEqual(basal["attributes"]["error.type"], "HTTPStatusError")
        self.assertGreater(basal["attributes"]["basal.duration_ms"], 0)
        self.assertNotIn("gen_ai.usage.input_tokens", basal["attributes"])

    def test_failed_handoff_is_traced_as_an_error_with_its_response(self):
        with patch("complaints.tools.HANDOFF_LOG", Path(self.logs.name)):
            events, spans = self.run_complaint()
        tool, = [span for span in spans if span["name"] == "execute_tool forward_complaint"]
        self.assertEqual(tool["attributes"]["complaint.status"], "error")
        self.assertEqual(tool["attributes"]["error.type"], "IsADirectoryError")
        response = next(
            part["functionResponse"]
            for event in events for part in (event.get("content") or {}).get("parts", [])
            if part.get("functionResponse")
        )
        self.assertEqual(response["response"]["status"], "error")
        self.assertNotIn("ticket_id", response["response"])
