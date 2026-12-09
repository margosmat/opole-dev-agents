import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from opentelemetry import trace

from meetup_ui.server import create_app


class MeetupUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.logs = tempfile.TemporaryDirectory()
        cls.log_patch = patch("complaints.tools.HANDOFF_LOG", Path(cls.logs.name) / "handoffs.jsonl")
        cls.log_patch.start()
        cls.client = TestClient(create_app(use_local_storage=False))
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        cls.log_patch.stop()
        cls.logs.cleanup()

    def test_pages_and_native_adk_share_one_app(self):
        config = self.client.get("/meetup/api/config").json()
        self.assertEqual(set(config["workflows"]), {
            "complaints", "office", "jobs", "complaints_llm_only", "office_llm_only", "jobs_llm_only",
        })
        self.assertTrue(set(config["workflows"]).issubset(self.client.get("/list-apps").json()))
        self.assertNotIn("meetup_ui", self.client.get("/list-apps").json())
        for app in config["workflows"]:
            response = self.client.get(f"/meetup/{app}")
            self.assertEqual(response.status_code, 200)
            self.assertIn('id="graph"', response.text)
            self.assertIn('id="inspector"', response.text)
        self.assertEqual(self.client.get("/meetup/unknown").status_code, 404)
        self.assertEqual(self.client.get("/meetup/assets/app.js").status_code, 200)
        progress = self.client.get("/meetup/assets/progress.mjs")
        self.assertEqual(progress.status_code, 200)
        self.assertIn("javascript", progress.headers["content-type"])
        self.assertEqual(self.client.get("/dev-ui/").status_code, 200)

    def test_office_exposes_a_long_example_in_the_interface(self):
        from office.agent import CASES

        config = self.client.get("/meetup/api/config").json()
        example = next(
            item for item in config["workflows"]["office"]["examples"]
            if item["label"] == "Rozbudowane zgłoszenie"
        )
        self.assertEqual(example["text"], CASES["usterka"]["additional_examples"][0]["text"])
        self.assertGreater(len(example["text"].split("\n\n")), 1)

    def test_llm_only_apps_stream_native_tool_events_and_spans(self):
        workflows = self.client.get("/meetup/api/config").json()["workflows"]
        for app, tool, state_key in (
            ("complaints_llm_only", "forward_complaint", "complaint_reply_ready"),
            ("office_llm_only", "select_office_case", "office_case"),
            ("jobs_llm_only", "assess_skill_transfer", "job_cvs_ready"),
        ):
            with self.subTest(app=app):
                session = self.client.post(f"/apps/{app}/users/clone-ui-test/sessions", json={}).json()
                response = self.client.post("/run_sse", json={
                    "appName": app, "userId": "clone-ui-test", "sessionId": session["id"],
                    "streaming": True,
                    "newMessage": {"role": "user", "parts": [{"text": workflows[app]["examples"][0]["text"]}]},
                })
                self.assertEqual(response.status_code, 200)
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                self.assertFalse(any(event.get("errorCode") for event in events), events)
                self.assertTrue(any(
                    part.get("functionCall", {}).get("name") == tool
                    for event in events for part in event.get("content", {}).get("parts", [])
                ))
                base = f"/apps/{app}/users/clone-ui-test/sessions/{session['id']}"
                history = self.client.get(base).json()
                self.assertTrue(history["state"][state_key])
                spans = self.client.get(f"/meetup/api/execution/{session['id']}").json()["spans"]
                self.assertTrue(any(span["attributes"].get("gen_ai.tool.name") == tool for span in spans))
                self.assertTrue(any(span["name"].startswith("generate_content") for span in spans))
                self.assertFalse(any(span["name"] == "basal.decide" for span in spans))
                self.assertFalse(any(node["kind"] == "Basal" for node in workflows[app]["nodes"]))
                for event in events:
                    for filename in event.get("actions", {}).get("artifactDelta", {}):
                        self.assertEqual(self.client.get(base + "/artifacts/" + filename).status_code, 200)

    def test_live_spans_include_running_calls_and_remain_scoped_to_session(self):
        session_id = str(uuid4())
        tracer = trace.get_tracer("test-meetup-ui")
        with tracer.start_as_current_span(
            "invoke_agent test",
            attributes={"gen_ai.conversation.id": session_id},
        ):
            with tracer.start_as_current_span("basal.decide") as span:
                response = self.client.get(f"/meetup/api/execution/{session_id}").json()
                self.assertTrue(any(entry["name"] == "basal.decide" and entry["status"] == "running" for entry in response["spans"]))
                self.assertEqual(self.client.get("/meetup/api/execution/another-session").json(), {"spans": []})
                span.set_attribute("gen_ai.usage.input_tokens", 25)
                span.set_attribute("gen_ai.usage.output_tokens", 0)
        response = self.client.get(f"/meetup/api/execution/{session_id}").json()
        basal, = [entry for entry in response["spans"] if entry["name"] == "basal.decide"]
        self.assertEqual(basal["status"], "ok")
        self.assertEqual(basal["attributes"]["gen_ai.usage.output_tokens"], 0)
        self.assertGreater(basal["duration_ms"], 0)

    def test_fixture_workflows_stream_and_expose_downloadable_documents(self):
        examples = self.client.get("/meetup/api/config").json()["workflows"]
        for app, messages in (
            ("complaints", [examples["complaints"]["examples"][0]["text"]]),
            ("office", ["Latarnia przy przejściu na Wrocławskiej nie działa.", "Przy Wrocławskiej 18, obok przystanku."]),
            ("office", [
                next(item["text"] for item in examples["office"]["examples"] if item["label"] == "Rozbudowane zgłoszenie"),
                "Przy Wrocławskiej 18, obok przystanku.",
            ]),
            ("jobs", ["Szukaj nowych ofert IT."]),
        ):
            session = self.client.post(f"/apps/{app}/users/ui-test/sessions", json={}).json()
            for message in messages:
                response = self.client.post("/run_sse", json={
                    "appName": app, "userId": "ui-test", "sessionId": session["id"],
                    "streaming": True,
                    "newMessage": {"role": "user", "parts": [{"text": message}]},
                })
                self.assertEqual(response.status_code, 200)
                events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
                self.assertFalse(any(event.get("errorCode") for event in events), events)
            base = f"/apps/{app}/users/ui-test/sessions/{session['id']}"
            history = self.client.get(base).json()
            self.assertTrue(history["events"])
            spans = self.client.get(f"/meetup/api/execution/{session['id']}").json()["spans"]
            self.assertTrue(any(span["name"].startswith("invoke_agent") for span in spans))
            if app == "office":
                filename = "szkic-usterka.docx"
                self.assertTrue(history["state"]["office_case"]["ready"])
                self.assertTrue(history["state"]["office_case"]["complete"])
                span_names = {span["name"] for span in spans}
                self.assertTrue({
                    "invoke_node office_input", "invoke_node office_route", "invoke_node office_collect",
                    "invoke_agent office_draft", "invoke_node office_document",
                }.issubset(span_names))
                self.assertTrue(all(
                    event["content"]["role"] == "model" for event in events
                    if event.get("content") and any(part.get("text") for part in event["content"].get("parts", []))
                ))
            elif app == "jobs":
                self.assertEqual({cv["offer_id"] for cv in history["state"]["job_cvs"]}, {"dotnet-data", "java-82", "java-80"})
                self.assertEqual(len(history["state"]["job_ranking"]), 7)
                self.assertIn("Przygotowano 3 CV", history["state"]["job_summary"]["text"])
                # ADK may resend the final event in SSE. The UI replaces it by ID.
                unique_events = {event["id"]: event for event in events}
                stage_events = [
                    event for event in unique_events.values() if event.get("actions", {}).get("stateDelta")
                ]
                self.assertEqual(
                    [event["author"] for event in stage_events],
                    ["scan_offers", "rank_offers", "jobs", "summarize_run"],
                )
                self.assertEqual(len({event["invocationId"] for event in stage_events}), 1)
                agent_names = {span["attributes"].get("gen_ai.agent.name") for span in spans}
                self.assertTrue({"scan_offers", "rank_offers", "summarize_run"}.issubset(agent_names))
                self.assertEqual(len({name for name in agent_names if name and name.startswith("tailor_cv_")}), 3)
                self.assertIn("invoke_node tailor_cvs", {span["name"] for span in spans})
            else:
                self.assertEqual(history["state"]["complaint_triage"]["order_id"], "Z-1001")
                self.assertEqual(history["state"]["complaint_handoff"]["flag"], "priority_delivery_review")
                self.assertTrue(any(span["attributes"].get("gen_ai.tool.name") == "forward_complaint" for span in spans))
                continue
            filenames = [filename] if app == "office" else [cv["filename"] for cv in history["state"]["job_cvs"]]
            for filename in filenames:
                response = self.client.get(base + "/artifacts/" + filename)
                self.assertEqual(response.status_code, 200)
                self.assertIn("data", response.json()["inlineData"])
