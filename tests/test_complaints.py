import unittest

from google.adk.runners import InMemoryRunner
from google.genai import types

from complaints.agent import ComplaintAgent, SCENARIOS


class CustomerCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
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
        self.assertIn("priorytetowe sprawdzenie dostawy", reply)

    async def test_combined_command_with_order_completes_in_one_turn(self):
        reply, state = await self.send(f"/KLIENT k-001 Z-1001 {SCENARIOS[0]['message']}")
        self.assertEqual(state["complaint_triage"]["order_id"], "Z-1001")
        self.assertIn("priorytetowe sprawdzenie dostawy", reply)

    async def test_customer_switch_discards_pending_complaint(self):
        await self.send(f"/klient K-001 {SCENARIOS[0]['message']}")
        reply, state = await self.send(f"/klient K-003 {SCENARIOS[2]['message']}")
        self.assertEqual(state["complaint_customer"], "K-003")
        self.assertEqual(state["complaint_triage"]["order_id"], "Z-3001")
        self.assertIsNone(state["complaint_pending"])
        self.assertIn("weryfikacja sprawy przez konsultanta", reply)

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
