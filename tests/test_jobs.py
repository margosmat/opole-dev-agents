import asyncio
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from docx import Document

import httpx
from google.adk import Workflow
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types

from jobs.__main__ import run as run_cli
from jobs.agent import build_agent
from jobs.sources import DATA_DIR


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
        self.assertEqual(state["job_scan"]["new_count"], 7)
        ranking = {row["id"]: (row["coverage"], row["accepted"]) for row in state["job_ranking"]}
        self.assertEqual(ranking, {
            "java-82": (82, True), "java-80": (80, True), "java-79": (79, False),
            "java-senior": (88, False), "backend-database": (73, False),
            "dotnet-data": (100, True), "platform-cloud": (55, False),
        })
        self.assertEqual(state["job_errors"], [])
        cvs = {cv["offer_id"]: cv for cv in state["job_cvs"]}
        self.assertEqual(set(cvs), {"dotnet-data", "java-82", "java-80"})
        self.assertEqual(len({cv["filename"] for cv in cvs.values()}), 3)
        for offer_id, cv in cvs.items():
            xml = await self.document_xml(runner, session, cv["filename"])
            self.assertIn(cv["company"], xml)
            self.assertIn(cv["title"], xml)
            artifact = await runner.artifact_service.load_artifact(
                app_name="jobs", user_id=session.user_id, session_id=session.id, filename=cv["filename"],
            )
            doc = Document(io.BytesIO(artifact.inline_data.data))
            paragraphs = [p.text for p in doc.paragraphs]
            profile = json.loads((DATA_DIR / "candidate.json").read_text())
            summary_index = paragraphs.index("Podsumowanie zawodowe")
            summary = paragraphs[summary_index + 1]
            self.assertEqual(summary, profile["summary"])
            self.assertIn(len(re.findall(r"[.!?](?:\s|$)", summary)), (2, 3))
            self.assertLess(summary_index, paragraphs.index("Posiadane umiejętności"))
            self.assertIn("Doświadczenie zawodowe", paragraphs)
            self.assertNotIn("Kompetencje dopasowane do oferty", paragraphs)
        self.assertIn("Rozkład Opole", await self.document_xml(runner, session, cvs["java-82"]["filename"]))
        stages = [event for event in events if event.actions.state_delta]
        self.assertEqual([event.author for event in stages], ["scan_offers", "rank_offers", "jobs", "summarize_run"])
        self.assertEqual(len({event.invocation_id for event in events}), 1)
        artifacts = {filename for event in events for filename in event.actions.artifact_delta}
        self.assertEqual(artifacts, {cv["filename"] for cv in cvs.values()})
        self.assertIn("Przygotowano 3 CV", state["job_summary"]["text"])

    async def test_rejected_offers_finish_without_cv(self):
        runner, session = await self.create_runner(build_agent(seen_ids=["java-82", "java-80", "dotnet-data"]))
        events, state = await self.invoke(runner, session)
        self.assertEqual(len(state["job_ranking"]), 4)
        self.assertTrue(all(not row["accepted"] for row in state["job_ranking"]))
        self.assertEqual(state["job_cvs"], [])
        self.assertFalse(any(event.actions.artifact_delta for event in events))

    async def test_next_invocation_clears_previous_ranking_and_cv_when_scan_is_empty(self):
        runner, session = await self.create_runner(build_agent())
        _, state = await self.invoke(runner, session)
        self.assertEqual(len(state["job_cvs"]), 3)
        with patch("jobs.agent.fetch_offers", new=AsyncMock(return_value=([], []))):
            events, state = await self.invoke(runner, session)
        self.assertEqual(state["job_scan"]["new_count"], 0)
        self.assertEqual(state["job_ranking"], [])
        self.assertEqual(state["job_cvs"], [])
        self.assertFalse(any(event.actions.artifact_delta for event in events))

    async def test_local_model_path_receives_graph_state_and_preserves_model_events(self):
        prompts, requests = [], []
        responses = {
            "job_requirements": {"requirements": [
                {"skill": "C#", "weight": 80, "quote": "C#"},
                {"skill": "MariaDB", "weight": 20, "quote": "MariaDB"},
            ]},
            "cv_evidence": {"evidence_ids": ["work-opole"], "skill_ids": ["c#"]},
            "job_summary": {"summary": "Oceniono jedną ofertę i przygotowano dopasowane CV."},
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
                model=JobModel(model="test-bielik", response_text=json.dumps(responses["cv_evidence" if name.startswith("cv_evidence_") else name])),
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
        self.assertEqual(state["job_cvs"][0]["selection"], "bielik")
        self.assertEqual(state["job_cvs"][0]["evidence"], ["work-opole"])
        self.assertEqual(len(prompts), 3)
        self.assertIn(offer["description"], prompts[0])
        self.assertIn("work-opole", prompts[1])
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(requests[0]["questions"]), 2)
        model_events = [event for event in events if event.author in responses or event.author.startswith("cv_evidence_")]
        self.assertEqual([event.author for event in model_events], ["job_requirements", model_events[1].author, "job_summary"])
        self.assertTrue(model_events[1].author.startswith("cv_evidence_"))
        self.assertEqual(model_events[1].custom_metadata["job_offer"]["id"], offer["id"])
        self.assertEqual(state["job_summary"]["source"], "bielik")
        self.assertTrue(all(event.usage_metadata.prompt_token_count == 40 for event in model_events))
        self.assertTrue(all(event.custom_metadata["model_response"] for event in model_events))
        self.assertEqual(len({event.invocation_id for event in model_events}), 1)
        xml = await self.document_xml(runner, session, state["job_cvs"][0]["filename"])
        self.assertIn("Inżynierka oprogramowania", xml)
        self.assertNotIn("Rozkład Opole", xml)

    async def test_cli_writes_ranking_and_docx_then_skips_seen_offers(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            out = Path(directory)
            self.assertEqual(await run_cli("fixture", 10, out, replay=True), 0)
            report = json.loads((out / "ranking.json").read_text())
            self.assertEqual(report["job_scan"]["new_count"], 7)
            self.assertEqual(len(report["job_cvs"]), 3)
            self.assertTrue(all((out / cv["filename"]).is_file() for cv in report["job_cvs"]))
            self.assertEqual((out / "summary.txt").read_text().strip(), report["job_summary"]["text"])
            self.assertEqual(await run_cli("fixture", 10, out, replay=False), 0)
            report = json.loads((out / "ranking.json").read_text())
            self.assertEqual(report["job_scan"]["new_count"], 0)
            self.assertEqual(report["job_ranking"], [])
            self.assertEqual(report["job_cvs"], [])

    async def test_three_cv_models_overlap_with_private_offer_context_before_summary(self):
        started, completed, prompts = set(), set(), []
        barrier = asyncio.Event()
        choices = {
            "dotnet-data": (["work-opole", "work-most"], ["sql", "c#", "postgresql"]),
            "java-82": (["project-rozklad", "work-most"], ["java", "c#"]),
            "java-80": (["project-kolejka", "work-opole"], ["rabbitmq", "rest"]),
        }

        class ConcurrentModel(BaseLlm):
            purpose: str

            async def generate_content_async(self, llm_request, stream=False):
                prompt = str(llm_request.config.system_instruction)
                data, _ = json.JSONDecoder().raw_decode(prompt[prompt.index("{"):])
                prompts.append((self.purpose, data))
                if self.purpose.startswith("cv_evidence_"):
                    offer_id = data["oferta"]["id"]
                    started.add(offer_id)
                    if len(started) == 3:
                        barrier.set()
                    await asyncio.wait_for(barrier.wait(), timeout=2)
                    evidence, skills = choices[offer_id]
                    response = {"evidence_ids": evidence, "skill_ids": skills}
                    completed.add(offer_id)
                else:
                    assert completed == set(choices), "Summary started before all CV calls finished"
                    assert {cv["offer_id"] for cv in data["cv"]} == set(choices)
                    response = {"summary": "Oceniono siedem ofert i przygotowano trzy CV."}
                yield LlmResponse(
                    content=types.Content(role="model", parts=[types.Part(text=json.dumps(response))]),
                    finish_reason=types.FinishReason.STOP,
                )

        def writer(name, instruction, **kwargs):
            return LlmAgent(name=name, instruction=instruction, include_contents="none", model=ConcurrentModel(model="test", purpose=name))

        async def basal(state, questions):
            return {"model": "test-basal", "answers": {key: {"type": "noul", "noul": 0.9} for key in questions}}

        with (
            patch("jobs.agent.model_mode", return_value="local"),
            patch("jobs.agent.bielik_agent", side_effect=writer),
            patch("jobs.matching.ask_basal", side_effect=basal),
        ):
            runner, session = await self.create_runner(build_agent())
            events, state = await self.invoke(runner, session)
        self.assertEqual(started, set(choices))
        self.assertEqual(state["job_summary"]["source"], "bielik")
        self.assertEqual([name for name, _ in prompts][-1], "job_summary")
        for cv in state["job_cvs"]:
            self.assertEqual(cv["selection"], "bielik")
            self.assertEqual(cv["evidence"], choices[cv["offer_id"]][0])
            xml = await self.document_xml(runner, session, cv["filename"])
            self.assertIn(cv["company"], xml)
            self.assertIn(cv["title"], xml)
            artifact = await runner.artifact_service.load_artifact(
                app_name="jobs", user_id=session.user_id, session_id=session.id, filename=cv["filename"],
            )
            doc = Document(io.BytesIO(artifact.inline_data.data))
            self.assertEqual(doc.paragraphs[0].style.name, "Title")
            self.assertTrue(any(p.style.name == "List Bullet" for p in doc.paragraphs))
            self.assertEqual(doc.styles["Normal"].font.name, "Arial")
            body = "\n".join(p.text for p in doc.paragraphs)
            if cv["offer_id"] == "java-82":
                self.assertIn("poziom podstawowy", body)
            else:
                self.assertNotIn("Rozkład Opole", body)

    async def test_failed_cv_is_retryable_while_other_documents_are_saved(self):
        from demo_support import add_docx

        async def save(ctx, event, filename, data):
            if "java-80-" in filename:
                raise OSError("Artifact storage unavailable")
            await add_docx(ctx, event, filename, data)

        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            out = Path(directory)
            with patch("jobs.agent.add_docx", side_effect=save), self.assertLogs("jobs.agent", level="WARNING"):
                self.assertEqual(await run_cli("fixture", 10, out, replay=True), 1)
            report = json.loads((out / "ranking.json").read_text())
            self.assertEqual(len(report["job_cvs"]), 2)
            self.assertEqual(report["job_cv_errors"][0]["offer_id"], "java-80")
            self.assertEqual(await run_cli("fixture", 10, out, replay=False), 0)
            report = json.loads((out / "ranking.json").read_text())
            self.assertEqual([offer["id"] for offer in report["job_ranking"]], ["java-80"])
            self.assertEqual(report["job_cvs"][0]["offer_id"], "java-80")

    async def test_invalid_model_selections_and_summary_fall_back_to_verified_facts(self):
        class InvalidModel(BaseLlm):
            purpose: str

            async def generate_content_async(self, llm_request, stream=False):
                text = 'invalid JSON' if self.purpose == "job_summary" else json.dumps({
                    "evidence_ids": ["invented-career"], "skill_ids": ["kubernetes"],
                })
                yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))

        def writer(name, instruction, **kwargs):
            return LlmAgent(name=name, instruction=instruction, include_contents="none", model=InvalidModel(model="test", purpose=name))

        with patch("jobs.agent.model_mode", return_value="local"), patch("jobs.agent.bielik_agent", side_effect=writer):
            runner, session = await self.create_runner(build_agent(limit=1))
            with self.assertLogs("jobs.agent", level="WARNING"):
                _, state = await self.invoke(runner, session)
        self.assertEqual(state["job_cvs"][0]["selection"], "reguły")
        self.assertEqual(state["job_summary"]["source"], "reguły")
        self.assertEqual(state["job_cv_errors"], [])
        xml = await self.document_xml(runner, session, state["job_cvs"][0]["filename"])
        self.assertNotIn("invented-career", xml)
        self.assertNotIn("Kubernetes", xml)
