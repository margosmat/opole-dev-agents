import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from google.adk.runners import InMemoryRunner
from google.genai import types

from complaints.agent import ComplaintAgent, SCENARIOS, parse_reply


class CustomerCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.logs = tempfile.TemporaryDirectory()
        self.addCleanup(self.logs.cleanup)
        self.log_path = Path(self.logs.name) / "handoffs.jsonl"
        log_patch = patch("complaints.tools.HANDOFF_LOG", self.log_path)
        log_patch.start()
        self.addCleanup(log_patch.stop)
        self.runner = InMemoryRunner(
            agent=ComplaintAgent(name="complaints", mode="fixture", basal_url="http://127.0.0.1:8001"),
            app_name="complaints",
        )
        self.session = await self.runner.session_service.create_session(app_name="complaints", user_id="demo")

    async def asyncTearDown(self):
        await self.runner.close()

    async def send(self, message):
        events = [
            event
            async for event in self.runner.run_async(
                user_id="demo",
                session_id=self.session.id,
                new_message=types.Content(role="user", parts=[types.Part(text=message)]),
            )
        ]
        self.last_events = events
        current = await self.runner.session_service.get_session(
            app_name="complaints", user_id="demo", session_id=self.session.id,
        )
        reply = " ".join(
            part.text for event in events if event.content for part in event.content.parts if part.text
        )
        return reply, current.state

    async def test_combined_customer_and_message_survives_order_clarification(self):
        message = SCENARIOS[0]["message"]
        reply, state = await self.send(f"/klient K-001 {message}")
        self.assertIn("numer zamówienia", reply)
        self.assertEqual(state["complaint_customer"], "K-001")
        self.assertEqual(state["complaint_pending"]["message"], message)
        reply, state = await self.send("Z-1001")
        self.assertEqual(state["complaint_triage"]["action"], "priority_delivery_review")
        self.assertEqual(state["complaint_handoff"]["flag"], "priority_delivery_review")
        self.assertEqual(state["complaint_handoff"]["customer_reply"], reply)

    async def test_combined_command_with_order_completes_in_one_turn(self):
        reply, state = await self.send(f"/KLIENT k-001 Z-1001 {SCENARIOS[0]['message']}")
        self.assertEqual(state["complaint_triage"]["order_id"], "Z-1001")
        self.assertIn("klawiatura", reply.casefold())
        self.assertEqual(state["complaint_handoff"]["status"], "accepted")

    async def test_customer_switch_discards_pending_complaint(self):
        await self.send(f"/klient K-001 {SCENARIOS[0]['message']}")
        reply, state = await self.send(f"/klient K-003 {SCENARIOS[2]['message']}")
        self.assertEqual(state["complaint_customer"], "K-003")
        self.assertEqual(state["complaint_triage"]["order_id"], "Z-3001")
        self.assertIsNone(state["complaint_pending"])
        self.assertEqual(state["complaint_handoff"]["flag"], "consultant_review")
        self.assertIn("monitor", reply.casefold())

    async def test_separate_command_and_invalid_customer_preserve_selection(self):
        reply, state = await self.send("/klient K-001")
        self.assertIn("Anna Nowak", reply)
        for command in ("/klient", "/klient K-999 Opis problemu"):
            reply, state = await self.send(command)
            self.assertIn("poprawny identyfikator", reply)
            self.assertEqual(state["complaint_customer"], "K-001")
        await self.send(f"Z-1001 {SCENARIOS[0]['message']}")
        reply, state = await self.send("/klient K-002")
        self.assertIn("Michał Wójcik", reply)
        self.assertIsNone(state["complaint_triage"])
        self.assertIsNone(state["complaint_handoff"])

    async def test_each_demo_calls_the_tool_once_with_the_selected_flag_and_three_sentence_reply(self):
        for scenario, flag in zip(SCENARIOS, ["priority_delivery_review", "request_photo", "consultant_review"], strict=True):
            reply, state = await self.send(f"/klient {scenario['customer_id']} {scenario['order_id']} {scenario['message']}")
            self.assertEqual(len(re.findall(r"[.!?]+(?:\s|$)", reply)), 3)
            self.assertNotIn("Następny krok", reply)
            receipt = state["complaint_handoff"]
            self.assertEqual(receipt["flag"], flag)
            self.assertEqual(receipt["customer_reply"], reply)
            self.assertEqual(receipt["order_id"], scenario["order_id"])
            self.assertTrue(receipt["demo"])
            calls = [call for event in self.last_events for call in event.get_function_calls()]
            results = [result for event in self.last_events for result in event.get_function_responses()]
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(results), 1)
            self.assertEqual(calls[0].name, "forward_complaint")
            self.assertEqual(calls[0].id, results[0].id)
            self.assertEqual(results[0].response, receipt)
        records = [json.loads(line) for line in self.log_path.read_text().splitlines()]
        self.assertEqual(len(records), 3)
        self.assertEqual([record["flag"] for record in records], ["priority_delivery_review", "request_photo", "consultant_review"])
        self.assertEqual(records[-1], state["complaint_handoff"])

    async def test_handoff_failure_reports_error_and_keeps_the_customer_reply(self):
        with patch("complaints.tools.HANDOFF_LOG", Path(self.logs.name)):
            reply, state = await self.send(f"/klient K-001 Z-1001 {SCENARIOS[0]['message']}")
        self.assertEqual(state["complaint_handoff"]["status"], "error")
        self.assertNotIn("ticket_id", state["complaint_handoff"])
        self.assertEqual(state["complaint_handoff"]["customer_reply"], reply)
        self.assertFalse(self.log_path.exists())

    def test_reply_validation_requires_three_complete_sentences(self):
        for value in (["Jedno zdanie."], ["Jedno.", "Dwa. Trzy.", "Cztery."], ["Jedno.", 2, "Trzy."], ["Jedno.", "Dwa.", "Bez końca"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_reply(json.dumps({"sentences": value}))
