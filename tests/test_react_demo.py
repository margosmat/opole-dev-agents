import unittest

from react_demo.core import execute, fixture_model, run_agent


class ReActTests(unittest.TestCase):
    def test_tool_observation_reaches_the_next_model_call(self):
        calls = []

        def model(messages):
            calls.append([dict(message) for message in messages])
            if len(calls) == 1:
                return {"action": "read", "args": {"key": "demo"}}
            self.assertIn('"value": 42', messages[-1]["content"])
            self.assertEqual(messages[-2]["role"], "assistant")
            return {"action": "finish", "answer": "42"}

        self.assertEqual(run_agent("Read", model, {"read": lambda key: {"value": 42}}, emit=lambda _: None), "42")
        self.assertEqual(len(calls), 2)

    def test_unknown_tool_and_bad_arguments_do_not_execute(self):
        self.assertIn("error", execute({"action": "eval", "args": {}}, {}))
        self.assertIn("error", execute({"action": ["eval"], "args": {}}, {}))
        self.assertIn("error", execute({"action": "read", "args": {"wrong": 1}}, {"read": lambda key: key}))

    def test_run_stops_at_budget(self):
        with self.assertRaises(RuntimeError):
            run_agent("Loop", lambda _: {"action": "unknown", "args": {}}, max_steps=2, emit=lambda _: None)

    def test_scripted_example_uses_real_fixture_data(self):
        self.assertIn("Z-1001", run_agent("Status", fixture_model, emit=lambda _: None))

    def test_empty_final_is_rejected(self):
        with self.assertRaises(ValueError):
            run_agent("Task", lambda _: {"action": "finish", "answer": ""})
