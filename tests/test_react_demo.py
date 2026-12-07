import json
import unittest
from unittest.mock import patch

from react_demo.core import ORDERS, act, fixture_model, ollama_model, run_agent


class ReActTests(unittest.TestCase):
    def test_tool_observation_reaches_the_next_model_call(self):
        calls = []

        def model(messages):
            calls.append([dict(message) for message in messages])
            if len(calls) == 1:
                return {"reason": "Potrzebuję wartości.", "action": "read", "args": {"key": "demo"}, "answer": ""}
            self.assertIn('"value": 42', messages[-1]["content"])
            self.assertEqual(messages[-2]["role"], "assistant")
            self.assertEqual(json.loads(messages[-2]["content"])["reason"], "Potrzebuję wartości.")
            return {"reason": "Mam odczytaną wartość.", "action": "finish", "args": {}, "answer": "42"}

        trace = []
        self.assertEqual(run_agent("Read", model, {"read": lambda key: {"value": 42}}, emit=trace.append), "42")
        self.assertEqual(len(calls), 2)
        self.assertEqual([line.split(":", 1)[0] for line in trace], ["Reason", "Act", "Observe", "Reason"])

    def test_model_corrects_tool_arguments_using_the_error_observation(self):
        calls = []
        tool_keys = []

        def read(key):
            tool_keys.append(key)
            return {"value": 42}

        def model(messages):
            calls.append([dict(message) for message in messages])
            if len(calls) == 1:
                return {"reason": "Potrzebuję wartości.", "action": "read", "args": {"wrong": "demo"}, "answer": ""}
            observation = json.loads(messages[-1]["content"].split(": ", 1)[1])
            if "error" in observation:
                return {"reason": "Poprawię nazwę argumentu po błędzie narzędzia.", "action": "read", "args": {"key": "demo"}, "answer": ""}
            return {"reason": "Narzędzie zwróciło wartość.", "action": "finish", "args": {}, "answer": str(observation["value"])}

        self.assertEqual(run_agent("Read", model, {"read": read}, emit=lambda _: None), "42")
        self.assertEqual(len(calls), 3)
        self.assertEqual(tool_keys, ["demo"])
        self.assertIn('"error"', calls[-1][-3]["content"])

    def test_unknown_tool_and_bad_arguments_do_not_execute(self):
        self.assertIn("error", act({"action": "eval", "args": {}}, {}))
        self.assertIn("error", act({"action": ["eval"], "args": {}}, {}))
        self.assertIn("error", act({"action": "read", "args": {"wrong": 1}}, {"read": lambda key: key}))

    def test_tool_io_failure_becomes_an_observation(self):
        def unavailable():
            raise OSError("Source unavailable")

        self.assertEqual(act({"action": "read", "args": {}}, {"read": unavailable}), {"error": "Source unavailable"})

    def test_run_stops_at_budget(self):
        calls = []

        def model(messages):
            calls.append(len(messages))
            return {"reason": "Ponowię odczyt.", "action": "unknown", "args": {}, "answer": ""}

        with self.assertRaises(RuntimeError):
            run_agent("Loop", model, max_steps=2, emit=lambda _: None)
        self.assertEqual(calls, [2, 4])

    def test_scripted_example_uses_real_fixture_data(self):
        answer = run_agent("Status", fixture_model, emit=lambda _: None)
        self.assertEqual(answer, f"Zamówienie Z-1001: status {ORDERS['Z-1001']['status']}.")

    def test_finish_can_answer_without_a_tool_call(self):
        trace = []
        step = {"reason": "Mogę odpowiedzieć bez danych zewnętrznych.", "action": "finish", "args": {}, "answer": "Cześć!"}
        self.assertEqual(run_agent("Cześć", lambda _: step, tools={}, emit=trace.append), "Cześć!")
        self.assertEqual(trace, ["Reason: " + step["reason"]])

    def test_invalid_reason_is_rejected_before_act(self):
        tool_calls = []
        for summary in (None, "", " ", 7, "x" * 241):
            with self.subTest(reason=summary), self.assertRaises(ValueError):
                step = {"reason": summary, "action": "read", "args": {}, "answer": ""}
                run_agent("Read", lambda _: step, {"read": lambda: tool_calls.append(True)}, emit=lambda _: None)
        self.assertEqual(tool_calls, [])

    def test_empty_final_is_rejected(self):
        with self.assertRaises(ValueError):
            run_agent("Task", lambda _: {"reason": "Kończę zadanie.", "action": "finish", "args": {}, "answer": ""})

    def test_malformed_model_decisions_are_rejected(self):
        base = {"reason": "Wybieram kolejny krok.", "action": "read", "args": {}, "answer": ""}
        invalid = [None, [], {**base, "action": []}, {**base, "args": []}, {**base, "answer": None}]
        invalid.append({**base, "action": "finish", "args": {"key": "demo"}, "answer": "42"})
        for step in invalid:
            with self.subTest(step=step), self.assertRaises(ValueError):
                run_agent("Read", lambda _: step, emit=lambda _: None)

    def test_nonpositive_step_limit_is_rejected(self):
        for limit in (0, -1):
            with self.subTest(max_steps=limit), self.assertRaises(ValueError):
                run_agent("Status", fixture_model, max_steps=limit, emit=lambda _: None)

    def test_ollama_adapter_requests_the_react_contract_and_passes_history(self):
        step = {"reason": "Mam wynik z narzędzia.", "action": "finish", "args": {}, "answer": "42"}
        history = [{"role": "user", "content": 'Observe (dane narzędzia): {"value": 42}'}]
        response = {"message": {"content": json.dumps(step)}}
        with patch("react_demo.core.urlopen") as request:
            request.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
            self.assertEqual(ollama_model(history), step)
        payload = json.loads(request.call_args.args[0].data)
        self.assertEqual(payload["messages"], history)
        self.assertIn("reason", payload["format"]["required"])
