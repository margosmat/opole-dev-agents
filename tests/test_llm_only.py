import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types

from complaints.agent import SCENARIOS
from complaints_llm_only.agent import build_agent as complaints
from jobs.__main__ import run as jobs_cli
from jobs_llm_only.agent import build_agent as jobs
from office.agent import CASES
from office_llm_only.agent import build_agent as office


class LlmOnlyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.logs = self.stack.enter_context(tempfile.TemporaryDirectory())
        self.log_path = Path(self.logs) / "handoffs.jsonl"
        self.stack.enter_context(patch("complaints.tools.HANDOFF_LOG", self.log_path))
        for target in (
            "demo_support.ask_basal", "complaints.agent.assess_with_basal",
            "complaints.decisions.ask_basal", "office.agent.ask_basal", "jobs.matching.ask_basal",
        ):
            self.stack.enter_context(patch(target, side_effect=AssertionError("LLM-only called Basal")))
        self.set_mode("fixture")

    def set_mode(self, mode):
        for target in ("complaints.agent.model_mode", "office.agent.model_mode", "jobs.agent.model_mode"):
            self.stack.enter_context(patch(target, return_value=mode))

    async def runner(self, agent):
        runner = InMemoryRunner(agent=agent, app_name=agent.name)
        self.addAsyncCleanup(runner.close)
        session = await runner.session_service.create_session(app_name=agent.name, user_id="test")
        return runner, session

    async def send(self, runner, session, text):
        events = [event async for event in runner.run_async(
            user_id=session.user_id, session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text=text)]),
        )]
        self.assertFalse(any(event.error_code for event in events))
        current = await runner.session_service.get_session(
            app_name=runner.app_name, user_id=session.user_id, session_id=session.id,
        )
        return events, current.state

    def assert_tools(self, events, names):
        calls = [call for event in events for call in event.get_function_calls()]
        responses = [response for event in events for response in event.get_function_responses()]
        self.assertEqual({call.name for call in calls}, set(names))
        self.assertEqual({call.id for call in calls}, {response.id for response in responses})
        self.assertTrue(all(event.custom_metadata.get("internal_model") for event in events if event.get_function_calls()))

    async def test_fixture_complaints_keep_all_policy_paths_and_native_tools(self):
        runner, session = await self.runner(complaints())
        for scenario, flag in zip(SCENARIOS, ["priority_delivery_review", "request_photo", "consultant_review"], strict=True):
            events, state = await self.send(runner, session,
                f"/klient {scenario['customer_id']} {scenario['order_id']} {scenario['message']}")
            self.assert_tools(events, {"assess_complaint", "forward_complaint"})
            self.assertEqual(state["complaint_triage"]["action"], flag)
            self.assertEqual(state["complaint_triage"]["source"], "fixture")
            self.assertIsNone(state["complaint_triage"]["urgency"]["confidence"])
            self.assertEqual(state["complaint_handoff"]["customer_reply"], state["complaint_reply"])
        self.assertEqual(len(self.log_path.read_text().splitlines()), 3)

    async def test_complaint_pending_order_still_works(self):
        runner, session = await self.runner(complaints())
        events, state = await self.send(runner, session, "/klient K-001 " + SCENARIOS[0]["message"])
        self.assertFalse(any(event.get_function_calls() for event in events))
        self.assertTrue(state["complaint_pending"])
        events, state = await self.send(runner, session, "Z-1001")
        self.assert_tools(events, {"assess_complaint", "forward_complaint"})
        self.assertTrue(state["complaint_reply_ready"])

    async def test_office_routes_and_generates_both_documents(self):
        runner, session = await self.runner(office())
        events, state = await self.send(runner, session, CASES["usterka"]["additional_examples"][0]["text"])
        self.assert_tools(events, {"select_office_case"})
        self.assertEqual(state["office_route"]["source"], "fixture")
        self.assertEqual(state["office_case"]["key"], "usterka")
        self.assertTrue(any("wzor-usterka.docx" in event.actions.artifact_delta for event in events))
        events, state = await self.send(runner, session, "Wrocławska 18")
        self.assertTrue(state["office_case"]["complete"])
        self.assertTrue(any("szkic-usterka.docx" in event.actions.artifact_delta for event in events))

    async def test_office_ambiguous_request_and_manual_route(self):
        runner, session = await self.runner(office())
        _, state = await self.send(runner, session, "Potrzebuję pomocy.")
        self.assertTrue(state["office_route"]["needs_clarification"])
        self.assertNotIn("key", state["office_case"])
        events, state = await self.send(runner, session, "/sprawa sala")
        self.assertFalse(any(event.get_function_calls() for event in events))
        self.assertEqual(state["office_route"]["source"], "manual")

    async def test_jobs_keep_seven_offers_three_cvs_and_summary(self):
        runner, session = await self.runner(jobs())
        events, state = await self.send(runner, session, "Szukaj ofert")
        self.assert_tools(events, {"assess_skill_transfer"})
        self.assertEqual(len(state["job_ranking"]), 7)
        self.assertEqual({cv["offer_id"] for cv in state["job_cvs"]}, {"dotnet-data", "java-80", "java-82"})
        self.assertEqual(state["job_llm_matches"]["matches"], {"mariadb": "postgresql"})
        self.assertEqual(state["job_errors"], [])
        self.assertTrue(state["job_summary"]["text"])
        for cv in state["job_cvs"]:
            artifact = await runner.artifact_service.load_artifact(
                app_name=runner.app_name, user_id=session.user_id, session_id=session.id, filename=cv["filename"],
            )
            self.assertTrue(artifact.inline_data.data.startswith(b"PK"))

    async def test_jobs_cli_saves_all_clone_artifacts(self):
        out = Path(self.logs) / "jobs"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(await jobs_cli("fixture", 10, out, True, llm_only=True), 0)
        self.assertEqual(len(list(out.glob("*.docx"))), 3)
        self.assertTrue((out / "summary.txt").read_text().strip())

    def local_tools(self, *, behavior="normal", needs_review=False):
        self.set_mode("local")
        # Writers are independently covered by the existing workflow tests.
        for target in ("complaints.agent.bielik_agent", "office.agent.bielik_agent", "jobs.agent.bielik_agent"):
            self.stack.enter_context(patch(target, return_value=None))
        requests = []

        class ToolModel(BaseLlm):
            async def generate_content_async(model_self, llm_request, stream=False):
                tool = next(iter(llm_request.tools_dict))
                observed = [part.function_response for content in llm_request.contents for part in content.parts or [] if part.function_response]
                requests.append((tool, llm_request.model_copy(deep=True)))
                if observed and behavior == "error_after":
                    raise ValueError("Transport failed after committed tool")
                if behavior == "no_call" or (observed and behavior != "repeat"):
                    parts = [types.Part(text="Zapisano wynik.")]
                else:
                    payload = json.loads(llm_request.contents[0].parts[0].text.rsplit("\n", 1)[-1])
                    args = {
                        "assess_complaint": {"frustration": 3, "urgency": 3, "needs_review": needs_review, "reason": "Termin jutro."},
                        "select_office_case": {"case_key": "usterka", "needs_clarification": False, "reason": "Uszkodzona latarnia."},
                        "assess_skill_transfer": {"matches": {"mariadb": "postgresql"}, "reason": "Relacyjne bazy danych."},
                        "forward_complaint": payload,
                    }[tool]
                    if behavior == "invalid":
                        if tool == "assess_complaint":
                            args = {**args, "urgency": 99}
                        elif tool == "select_office_case":
                            args = {**args, "case_key": "paszport"}
                        elif tool == "assess_skill_transfer":
                            args = {**args, "matches": {"java": "c#"}}
                    parts = [types.Part(function_call=types.FunctionCall(name=tool, id=f"call-{len(requests)}", args=args))]
                yield LlmResponse(content=types.Content(role="model", parts=parts), finish_reason=types.FinishReason.STOP)

        self.stack.enter_context(patch("llm_tools.local_tool_model", side_effect=lambda: ToolModel(model="test-tools")))
        return requests

    async def test_local_native_decisions_observe_tool_results_without_basal(self):
        requests = self.local_tools()
        for builder, message, source_key in (
            (complaints, "/klient K-001 Z-1001 " + SCENARIOS[0]["message"], "complaint_llm_assessment"),
            (office, "Nie działa latarnia przy ulicy Wrocławskiej.", "office_route"),
            (jobs, "Szukaj ofert", "job_llm_matches"),
        ):
            runner, session = await self.runner(builder())
            _, state = await self.send(runner, session, message)
            self.assertEqual(state[source_key]["source"], "bielik")
        self.assertEqual(len(requests), 8)  # Four tools, each followed by Observe.
        for index in range(0, len(requests), 2):
            first, second = requests[index][1], requests[index + 1][1]
            self.assertEqual(len(first.contents), 1)
            self.assertTrue(any(part.function_response for content in second.contents for part in content.parts))

    async def test_repeated_handoff_and_failed_acknowledgement_are_idempotent(self):
        for behavior in ("repeat", "error_after"):
            with self.subTest(behavior=behavior):
                self.local_tools(behavior=behavior)
                runner, session = await self.runner(complaints())
                _, state = await self.send(runner, session, "/klient K-001 Z-1001 " + SCENARIOS[0]["message"])
                self.assertEqual(state["complaint_handoff"]["status"], "accepted")
        self.assertEqual(len(self.log_path.read_text().splitlines()), 2)

    async def test_missing_or_invalid_assessment_never_hands_off(self):
        for behavior in ("no_call", "invalid"):
            with self.subTest(behavior=behavior):
                self.local_tools(behavior=behavior)
                runner, session = await self.runner(complaints())
                with self.assertLogs("complaints.agent", level="WARNING"):
                    _, state = await self.send(runner, session, "/klient K-001 Z-1001 " + SCENARIOS[0]["message"])
                self.assertIsNone(state["complaint_triage"])
                self.assertIsNone(state["complaint_handoff"])
        self.assertFalse(self.log_path.exists())

    async def test_llm_uncertainty_routes_to_consultant_without_probability_claims(self):
        self.local_tools(needs_review=True)
        runner, session = await self.runner(complaints())
        _, state = await self.send(runner, session, "/klient K-001 Z-1001 " + SCENARIOS[0]["message"])
        self.assertEqual(state["complaint_triage"]["action"], "consultant_review")
        self.assertFalse(state["complaint_triage"]["urgency"]["probabilities"])

    async def test_invalid_office_route_and_skill_pair_require_retry(self):
        self.local_tools(behavior="invalid")
        runner, session = await self.runner(office())
        with self.assertLogs("office.agent", level="WARNING"):
            events, state = await self.send(runner, session, "Latarnia nie działa.")
        self.assertEqual(state["office_route"]["source"], "bielik_unavailable")
        self.assertFalse(any(event.actions.artifact_delta for event in events))
        runner, session = await self.runner(jobs())
        with self.assertLogs("jobs.agent", level="WARNING"):
            _, state = await self.send(runner, session, "Szukaj ofert")
        self.assertEqual([offer["id"] for offer in state["job_errors"]], ["backend-database"])
        self.assertEqual(len(state["job_cvs"]), 3)


if __name__ == "__main__":
    unittest.main()
