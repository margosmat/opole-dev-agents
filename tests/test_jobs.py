import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import httpx
from google.adk import Workflow
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types

from jobs.__main__ import run as run_cli
from jobs.agent import build_agent


class JobsWorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        mode = patch("jobs.agent.model_mode", return_value="fixture")
        mode.start()
        self.addCleanup(mode.stop)

    async def create_runner(self, agent):
        runner = InMemoryRunner(agent=agent, app_name="jobs")
        self.addAsyncCleanup(runner.close)
        session = await runner.session_service.create_session(app_name="jobs", user_id="test")
        return runner, session

    async def invoke(self, runner, session):
        events = [event async for event in runner.run_async(
            user_id=session.user_id, session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text="Szukaj nowych ofert IT")]),
        )]
        self.assertFalse(any(event.error_code for event in events))
        current = await runner.session_service.get_session(
            app_name="jobs", user_id=session.user_id, session_id=session.id,
        )
        return events, current.state

    async def document_xml(self, runner, session, filename):
        artifact = await runner.artifact_service.load_artifact(
            app_name="jobs", user_id=session.user_id, session_id=session.id, filename=filename,
        )
        with ZipFile(io.BytesIO(artifact.inline_data.data)) as archive:
            return archive.read("word/document.xml").decode()

    async def test_graph_passes_scan_and_ranking_to_cv_and_streams_stage_updates(self):
        agent = build_agent()
        self.assertIsInstance(agent, Workflow)
        runner, session = await self.create_runner(agent)
        events, state = await self.invoke(runner, session)
        self.assertEqual(state["job_scan"]["new_count"], 5)
        ranking = {row["id"]: (row["coverage"], row["accepted"]) for row in state["job_ranking"]}
        self.assertEqual(ranking, {
            "java-82": (82, True), "java-80": (80, True), "java-79": (79, False),
            "java-senior": (88, False), "backend-database": (73, False),
        })
        self.assertEqual(state["job_errors"], [])
        self.assertEqual(state["job_cv"]["offer_id"], "java-82")
        self.assertIn("Rozkład Opole", await self.document_xml(runner, session, state["job_cv"]["filename"]))
        stages = [event for event in events if event.actions.state_delta]
        self.assertEqual([event.author for event in stages], ["scan_offers", "rank_offers", "tailor_cv"])
        self.assertEqual(len({event.invocation_id for event in stages}), 1)
        self.assertTrue(all(event.invocation_id for event in stages))
        self.assertIn("cv-aleksandra-lis.docx", stages[-1].actions.artifact_delta)

    async def test_rejected_offers_finish_without_cv(self):
        runner, session = await self.create_runner(build_agent(seen_ids=["java-82", "java-80"]))
        events, state = await self.invoke(runner, session)
        self.assertEqual(len(state["job_ranking"]), 3)
        self.assertTrue(all(not row["accepted"] for row in state["job_ranking"]))
        self.assertIsNone(state["job_cv"])
        self.assertFalse(any(event.actions.artifact_delta for event in events))

    async def test_next_invocation_clears_previous_ranking_and_cv_when_scan_is_empty(self):
        runner, session = await self.create_runner(build_agent())
        _, state = await self.invoke(runner, session)
        self.assertIsNotNone(state["job_cv"])
        with patch("jobs.agent.fetch_offers", new=AsyncMock(return_value=([], []))):
            events, state = await self.invoke(runner, session)
        self.assertEqual(state["job_scan"]["new_count"], 0)
        self.assertEqual(state["job_ranking"], [])
        self.assertIsNone(state["job_cv"])
        self.assertFalse(any(event.actions.artifact_delta for event in events))

    async def test_local_model_path_receives_graph_state_and_preserves_model_events(self):
        prompts, requests = [], []
        responses = {
            "job_requirements": {"requirements": [
                {"skill": "C#", "weight": 80, "quote": "C#"},
                {"skill": "MariaDB", "weight": 20, "quote": "MariaDB"},
            ]},
            "cv_evidence": {"evidence_ids": ["work-opole"]},
        }

        class JobModel(BaseLlm):
            response_text: str

            async def generate_content_async(self, llm_request, stream=False):
                prompts.append(str(llm_request.config.system_instruction))
                yield LlmResponse(
                    content=types.Content(role="model", parts=[types.Part(text=self.response_text)]),
                    usage_metadata=types.GenerateContentResponseUsageMetadata(
                        prompt_token_count=40, candidates_token_count=10, total_token_count=50,
                    ),
                    finish_reason=types.FinishReason.STOP,
                    model_version="test-bielik",
                )

        def writer(name, instruction, **kwargs):
            return LlmAgent(
                name=name, instruction=instruction, include_contents="none",
                model=JobModel(model="test-bielik", response_text=json.dumps(responses[name])),
            )

        def decide(request):
            payload = json.loads(request.content)
            requests.append(payload)
            return httpx.Response(200, json={
                "model": "test-basal",
                "answers": {key: {"type": "noul", "noul": 0.9} for key in payload["questions"]},
            })

        offer = {
            "id": "live-test", "title": "Backend C#", "company": "Demo",
            "published_at": "2026-12-01T10:00:00+00:00", "location": "Polska",
            "source": "Remotive", "url": "https://remotive.com/remote-jobs/software-dev/demo",
            "description": "Wymagamy C# i MariaDB.",
        }
        async_client = httpx.AsyncClient
        with (
            patch("jobs.agent.model_mode", return_value="local"),
            patch("jobs.agent.bielik_agent", side_effect=writer),
            patch("jobs.agent.fetch_offers", new=AsyncMock(return_value=([offer], []))),
            patch("demo_support.httpx.AsyncClient", side_effect=lambda **kwargs: async_client(
                transport=httpx.MockTransport(decide), **kwargs,
            )),
        ):
            runner, session = await self.create_runner(build_agent(source="live"))
            events, state = await self.invoke(runner, session)
        self.assertEqual(state["job_errors"], [])
        self.assertEqual(state["job_ranking"][0]["coverage"], 88)
        self.assertEqual(state["job_cv"]["selection"], "bielik")
        self.assertEqual(state["job_cv"]["evidence"], ["work-opole"])
        self.assertEqual(len(prompts), 2)
        self.assertIn(offer["description"], prompts[0])
        self.assertIn("work-opole", prompts[1])
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(requests[0]["questions"]), 2)
        model_events = [event for event in events if event.author in responses]
        self.assertEqual([event.author for event in model_events], ["job_requirements", "cv_evidence"])
        self.assertTrue(all(event.usage_metadata.prompt_token_count == 40 for event in model_events))
        self.assertTrue(all(event.custom_metadata["model_response"] for event in model_events))
        self.assertEqual(len({event.invocation_id for event in model_events}), 1)
        xml = await self.document_xml(runner, session, state["job_cv"]["filename"])
        self.assertIn("Inżynierka oprogramowania", xml)
        self.assertNotIn("Rozkład Opole", xml)

    async def test_cli_writes_ranking_and_docx_then_skips_seen_offers(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            out = Path(directory)
            self.assertEqual(await run_cli("fixture", 10, out, replay=True), 0)
            report = json.loads((out / "ranking.json").read_text())
            self.assertEqual(report["job_scan"]["new_count"], 5)
            self.assertTrue((out / report["job_cv"]["filename"]).is_file())
            self.assertEqual(await run_cli("fixture", 10, out, replay=False), 0)
            report = json.loads((out / "ranking.json").read_text())
            self.assertEqual(report["job_scan"]["new_count"], 0)
            self.assertEqual(report["job_ranking"], [])
            self.assertIsNone(report["job_cv"])
