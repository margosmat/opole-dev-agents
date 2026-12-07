import io
import json
import unittest
from copy import deepcopy
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import httpx
from docx import Document
from google.adk import Workflow
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import Field

from office.agent import CASES, build_agent, render_case


class OfficeModel(BaseLlm):
    response_text: str
    original: str
    reply_finish_reason: types.FinishReason = types.FinishReason.STOP
    prompts: list[str] = Field(default_factory=list)

    async def generate_content_async(self, llm_request, stream=False):
        prompt = str(llm_request.config.system_instruction)
        self.prompts.append(prompt)
        assert json.dumps(self.original, ensure_ascii=False) in prompt
        yield LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text=self.response_text)]),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=42, candidates_token_count=12, total_token_count=54,
            ),
            finish_reason=self.reply_finish_reason, model_version="test-bielik",
        )


class OfficeWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def create_runner(self, *, mode="fixture", model=None):
        def writer(name, instruction, **kwargs):
            return LlmAgent(name=name, instruction=instruction, include_contents="none", model=model)

        with patch("office.agent.model_mode", return_value=mode), patch("office.agent.bielik_agent", side_effect=writer):
            agent = build_agent()
        self.assertIsInstance(agent, Workflow)
        runner = InMemoryRunner(agent=agent, app_name="office")
        self.addAsyncCleanup(runner.close)
        session = await runner.session_service.create_session(app_name="office", user_id="test")
        return runner, session

    async def send(self, runner, session, message):
        events = [event async for event in runner.run_async(
            user_id=session.user_id, session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part(text=message)]),
        )]
        self.assertFalse(any(event.error_code for event in events))
        current = await runner.session_service.get_session(
            app_name="office", user_id=session.user_id, session_id=session.id,
        )
        reply = " ".join(
            part.text for event in events if event.content for part in event.content.parts or [] if part.text
        )
        for event in events:
            if event.content and any(part.text for part in event.content.parts or []):
                self.assertEqual(event.content.role, "model")
        return reply, deepcopy(dict(current.state)), events

    async def document_xml(self, runner, session, filename):
        artifact = await runner.artifact_service.load_artifact(
            app_name="office", user_id=session.user_id, session_id=session.id, filename=filename,
        )
        with ZipFile(io.BytesIO(artifact.inline_data.data)) as archive:
            return archive.read("word/document.xml").decode()

    async def document(self, runner, session, filename):
        artifact = await runner.artifact_service.load_artifact(
            app_name="office", user_id=session.user_id, session_id=session.id, filename=filename,
        )
        return Document(io.BytesIO(artifact.inline_data.data))

    async def test_long_fixture_example_preserves_paragraphs_in_the_document(self):
        original = CASES["usterka"]["additional_examples"][0]["text"]
        runner, session = await self.create_runner()
        _, state, _ = await self.send(runner, session, original)
        self.assertEqual(state["office_case"]["key"], "usterka")
        _, state, _ = await self.send(runner, session, "Przy Wrocławskiej 18, obok przystanku.")
        self.assertTrue(state["office_case"]["complete"])
        doc = await self.document(runner, session, "szkic-usterka.docx")
        body = [paragraph.text for paragraph in doc.paragraphs]
        self.assertEqual(body[body.index("Opis sprawy") + 1:], original.split("\n\n"))

    async def test_local_long_draft_uses_word_headings_lists_and_bold_text(self):
        original = CASES["usterka"]["additional_examples"][0]["text"]
        parts = original.split("\n\n")
        draft = (
            "## Przedmiot zgłoszenia\n\n" + parts[0] +
            "\n\n## Opis sytuacji\n\n" + "\n\n".join(parts[1:5]) +
            "\n\n## Oczekiwane działania\n\n"
            "- **Oświetlenie:** Proszę o sprawdzenie wszystkich trzech latarni.\n"
            "- Proszę o naprawę uszkodzonych płyt i ocenę przyczyny gromadzenia się wody.\n"
            "- Proszę o zabezpieczenie luźnych elementów oraz oznaczenie bezpiecznego przejścia.\n"
            "- Proszę o zachowanie dostępu do przystanku podczas prac.\n\n" + parts[6]
        )
        model = OfficeModel(model="test-bielik", original=original, response_text=draft)
        runner, session = await self.create_runner(mode="local", model=model)
        await self.send(runner, session, "/sprawa usterka")
        await self.send(runner, session, original)
        location = "Przy Wrocławskiej 18, obok przystanku."
        _, state, _ = await self.send(runner, session, location)
        self.assertEqual(state["office_draft_source"], "bielik")
        self.assertEqual(len(model.prompts), 1)
        data, _ = json.JSONDecoder().raw_decode(model.prompts[0].split("DANE SPRAWY:\n", 1)[1].lstrip())
        self.assertEqual(data, {
            "rodzaj_sprawy": CASES["usterka"]["title"], "opis": original,
            "dane_formularza": {"Dokładna lokalizacja": location},
        })
        doc = await self.document(runner, session, "szkic-usterka.docx")
        self.assertEqual(
            [p.text for p in doc.paragraphs if p.style.name == "Heading 2"],
            ["Przedmiot zgłoszenia", "Opis sytuacji", "Oczekiwane działania"],
        )
        bullets = [p for p in doc.paragraphs if p.style.name == "List Bullet"]
        self.assertEqual(len(bullets), 4)
        self.assertTrue(any(run.bold and run.text == "Oświetlenie:" for run in bullets[0].runs))
        for paragraph in doc.paragraphs:
            self.assertNotIn("##", paragraph.text)
            self.assertNotIn("**", paragraph.text)
            self.assertFalse(paragraph.text.startswith("- "))
        self.assertTrue(all(part in [p.text for p in doc.paragraphs] for part in parts[1:5]))

    async def test_truncated_draft_preserves_the_complete_original_text(self):
        original = CASES["usterka"]["additional_examples"][0]["text"]
        model = OfficeModel(
            model="test-bielik", original=original, response_text="## Urwany fragment",
            reply_finish_reason=types.FinishReason.MAX_TOKENS,
        )
        runner, session = await self.create_runner(mode="local", model=model)
        await self.send(runner, session, "/sprawa usterka")
        await self.send(runner, session, original)
        with self.assertLogs("office.agent", level="WARNING"):
            reply, state, _ = await self.send(runner, session, "Przy Wrocławskiej 18, obok przystanku.")
        self.assertIn("w brzmieniu podanym przez użytkownika", reply)
        self.assertEqual(state["office_draft_source"], "user_description")
        doc = await self.document(runner, session, "szkic-usterka.docx")
        body = [p.text for p in doc.paragraphs]
        self.assertNotIn("Urwany fragment", body)
        self.assertEqual(body[body.index("Opis sprawy") + 1:], original.split("\n\n"))

    def test_user_description_is_kept_as_literal_text_without_markdown_rendering(self):
        original = "## Opis użytkownika\n\n- **Tak zapisano treść.**"
        doc = Document(io.BytesIO(render_case(CASES["usterka"], description=original)))
        self.assertEqual([p.text for p in doc.paragraphs][-2:], original.split("\n\n"))
        self.assertFalse(any(p.style.name == "Heading 2" for p in doc.paragraphs))

    async def test_registered_cases_collect_fields_then_generate_docx(self):
        answers = {
            "informacja": {"okres": "rok 2025", "kontakt": "anna@example.com"},
            "usterka": {"miejsce": "Wrocławska 18"},
            "sala": {"termin": "2026-12-04 18:00", "uczestnicy": "18"},
        }
        for key, values in answers.items():
            with self.subTest(case=key):
                runner, session = await self.create_runner()
                reply, state, events = await self.send(runner, session, CASES[key]["example"])
                self.assertIn(f"wzor-{key}.docx", reply)
                self.assertEqual(state["office_case"]["values"], {})
                self.assertNotIn("office_collect", [event.node_info.name for event in events])
                self.assertIn("................................", await self.document_xml(runner, session, f"wzor-{key}.docx"))
                for value in values.values():
                    reply, state, events = await self.send(runner, session, value)
                self.assertTrue(state["office_case"]["ready"])
                self.assertTrue(state["office_case"]["complete"])
                self.assertEqual(state["office_case"]["values"], values)
                self.assertEqual(state["office_draft_source"], "fixture")
                self.assertIn(f"szkic-{key}.docx", reply)
                xml = await self.document_xml(runner, session, f"szkic-{key}.docx")
                for value in values.values():
                    self.assertIn(value, xml)
                self.assertIn(CASES[key]["example"], xml)
                self.assertEqual(
                    [event.node_info.name for event in events],
                    ["office_input", "office_collect", "office_draft", "office_document"],
                )
                self.assertEqual(len({event.invocation_id for event in events}), 1)

    async def test_document_failure_keeps_the_pending_field_for_a_retry(self):
        runner, session = await self.create_runner()
        await self.send(runner, session, CASES["usterka"]["example"])
        with (
            patch("office.agent.add_docx", new=AsyncMock(side_effect=OSError("Artifact storage unavailable"))),
            self.assertLogs(level="ERROR"),
        ):
            with self.assertRaises(OSError):
                await self.send(runner, session, "Wrocławska 18")
        current = await runner.session_service.get_session(
            app_name="office", user_id=session.user_id, session_id=session.id,
        )
        self.assertEqual(current.state["office_case"]["values"], {})
        self.assertFalse(current.state["office_case"].get("complete"))
        _, state, _ = await self.send(runner, session, "Wrocławska 18")
        self.assertTrue(state["office_case"]["complete"])

    async def test_invalid_date_count_and_email_keep_the_pending_field(self):
        runner, session = await self.create_runner()
        await self.send(runner, session, CASES["sala"]["example"])
        for value in ("w piątek", "2026-02-30 18:00"):
            reply, state, events = await self.send(runner, session, value)
            self.assertIn("RRRR-MM-DD", reply)
            self.assertEqual(state["office_case"]["values"], {})
            self.assertFalse(any(event.node_info.name in {"office_draft", "office_document"} for event in events))
        await self.send(runner, session, "2026-12-04 18:00")
        for value in ("0", "3.5", "-1"):
            reply, state, _ = await self.send(runner, session, value)
            self.assertIn("liczbę całkowitą", reply)
            self.assertEqual(state["office_case"]["values"], {"termin": "2026-12-04 18:00"})
        await self.send(runner, session, "/nowa")
        await self.send(runner, session, CASES["informacja"]["example"])
        await self.send(runner, session, "rok 2025")
        reply, state, _ = await self.send(runner, session, "anna@")
        self.assertIn("e-mail", reply)
        self.assertEqual(state["office_case"]["values"], {"okres": "rok 2025"})

    async def test_manual_routing_keeps_original_description_after_clarification(self):
        runner, session = await self.create_runner()
        original = "Mam pytanie do miasta."
        reply, state, _ = await self.send(runner, session, original)
        self.assertIn("doprecyzowania", reply)
        reply, state, _ = await self.send(runner, session, "/sprawa informacja")
        self.assertEqual(state["office_case"]["description"], original)
        self.assertEqual(state["office_case"]["values"], {})
        self.assertEqual(state["office_route"]["source"], "manual")
        self.assertIn("okresu", reply)
        await self.send(runner, session, "rok 2025")
        _, state, _ = await self.send(runner, session, "anna@example.com")
        self.assertTrue(state["office_case"]["complete"])

    async def test_manual_routing_without_description_asks_for_it_before_fields(self):
        runner, session = await self.create_runner()
        reply, _, _ = await self.send(runner, session, "/sprawa sala")
        self.assertIn("Opisz sprawę", reply)
        reply, state, _ = await self.send(runner, session, "Spotkanie koła szachowego.")
        self.assertIn("RRRR-MM-DD", reply)
        self.assertEqual(state["office_case"]["values"], {})
        self.assertEqual(state["office_case"]["description"], "Spotkanie koła szachowego.")

    async def test_template_and_reset_commands_preserve_conversation_boundaries(self):
        runner, session = await self.create_runner()
        reply, _, events = await self.send(runner, session, "/wzor")
        self.assertIn("Najpierw opisz sprawę", reply)
        self.assertFalse(any(event.actions.artifact_delta for event in events))
        await self.send(runner, session, CASES["informacja"]["example"])
        reply, state, _ = await self.send(runner, session, "/wzor")
        self.assertIn("wzor-informacja.docx", reply)
        self.assertEqual(state["office_case"]["values"], {})
        _, state, _ = await self.send(runner, session, "rok 2025")
        self.assertEqual(state["office_case"]["values"], {"okres": "rok 2025"})
        _, state, _ = await self.send(runner, session, "/sprawa nieznana")
        self.assertEqual(state["office_case"]["values"], {"okres": "rok 2025"})
        _, state, _ = await self.send(runner, session, "/nowa")
        self.assertIsNone(state["office_case"])
        self.assertIsNone(state["office_route"])
        reply, state, _ = await self.send(runner, session, "/wzor")
        self.assertIn("Najpierw opisz sprawę", reply)

    async def test_new_message_after_completion_routes_a_fresh_case(self):
        runner, session = await self.create_runner()
        await self.send(runner, session, CASES["usterka"]["example"])
        await self.send(runner, session, "Wrocławska 18")
        _, state, _ = await self.send(runner, session, CASES["sala"]["example"])
        self.assertEqual(state["office_case"]["key"], "sala")
        self.assertEqual(state["office_case"]["values"], {})
        self.assertFalse(state["office_case"].get("ready"))
        self.assertFalse(state["office_case"].get("complete"))

    async def test_local_models_use_case_state_after_all_fields_are_valid(self):
        original = CASES["informacja"]["example"]
        model = OfficeModel(
            model="test-bielik", original=original,
            response_text="Opis sprawy: Proszę o informację o wydatkach na remont rynku. [office_description]",
        )
        runner, session = await self.create_runner(mode="local", model=model)
        requests = []

        def decide(request):
            payload = json.loads(request.content)
            requests.append(payload)
            return httpx.Response(200, json={
                "model": "test-basal", "answers": {"sprawa": {"probabilities": {
                    "informacja": 0.9, "usterka": 0.04, "sala": 0.03, "inna": 0.03,
                }}},
            })

        async_client = httpx.AsyncClient
        with patch("demo_support.httpx.AsyncClient", side_effect=lambda **kwargs: async_client(
            transport=httpx.MockTransport(decide), **kwargs,
        )):
            for message in (original, "rok 2025", "błędny adres"):
                _, _, events = await self.send(runner, session, message)
                self.assertNotIn("office_description", [event.author for event in events])
            _, state, events = await self.send(runner, session, "anna@example.com")
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["state"]["wiadomość"], original)
        self.assertEqual(state["office_draft_source"], "bielik")
        model_event, = [event for event in events if event.author == "office_description"]
        self.assertEqual(model_event.usage_metadata.prompt_token_count, 42)
        self.assertIn("model_response", model_event.custom_metadata)
        self.assertTrue(model_event.custom_metadata["internal_model"])
        self.assertIn("wydatkach", model_event.content.parts[0].text)
        xml = await self.document_xml(runner, session, "szkic-informacja.docx")
        self.assertIn("Proszę o informację o wydatkach na remont rynku.", xml)
        self.assertIn("anna@example.com", xml)
        self.assertNotIn("Opis sprawy:", xml)
        self.assertNotIn("[office_description]", xml)

    async def test_low_confidence_and_server_failure_defer_to_manual_routing(self):
        for status in (200, 503):
            with self.subTest(status=status):
                model = OfficeModel(model="test-bielik", original="Mam sprawę.", response_text="Proszę o pomoc.")
                runner, session = await self.create_runner(mode="local", model=model)
                async_client = httpx.AsyncClient
                transport = httpx.MockTransport(lambda request: httpx.Response(status, json={
                    "model": "test-basal", "answers": {"sprawa": {"probabilities": {
                        "informacja": 0.4, "usterka": 0.4, "sala": 0.1, "inna": 0.1,
                    }}},
                }))
                with patch("demo_support.httpx.AsyncClient", side_effect=lambda **kwargs: async_client(
                    transport=transport, **kwargs,
                )):
                    reply, state, events = await self.send(runner, session, "Mam sprawę.")
                self.assertIn("doprecyzowania", reply)
                self.assertEqual(state["office_case"], {"description": "Mam sprawę."})
                self.assertFalse(any(event.actions.artifact_delta for event in events))
                self.assertNotIn("office_draft", [event.node_info.name for event in events])
                if status == 503:
                    self.assertEqual(state["office_route"]["source"], "basal_unavailable")
                await self.send(runner, session, "/sprawa usterka")
                _, state, _ = await self.send(runner, session, "Wrocławska 18")
                self.assertTrue(state["office_case"]["complete"])

    async def test_empty_model_reply_uses_the_original_description_in_docx(self):
        original = CASES["usterka"]["example"]
        model = OfficeModel(model="test-bielik", original=original, response_text="")
        runner, session = await self.create_runner(mode="local", model=model)
        await self.send(runner, session, "/sprawa usterka")
        await self.send(runner, session, original)
        with self.assertLogs("office.agent", level="WARNING"):
            reply, state, events = await self.send(runner, session, "Wrocławska 18")
        self.assertTrue(state["office_case"]["complete"])
        self.assertEqual(state["office_draft_source"], "user_description")
        self.assertIn("w brzmieniu podanym przez użytkownika", reply)
        self.assertTrue(any(event.custom_metadata.get("model_error") for event in events if event.custom_metadata))
        self.assertIn(original, await self.document_xml(runner, session, "szkic-usterka.docx"))

    async def test_interleaved_sessions_keep_their_own_case_and_fields(self):
        runner, first = await self.create_runner()
        second = await runner.session_service.create_session(app_name="office", user_id="test")
        await self.send(runner, first, CASES["informacja"]["example"])
        await self.send(runner, second, CASES["sala"]["example"])
        await self.send(runner, first, "rok 2025")
        await self.send(runner, second, "2026-12-04 18:00")
        _, first_state, _ = await self.send(runner, first, "anna@example.com")
        _, second_state, _ = await self.send(runner, second, "18")
        self.assertEqual(first_state["office_case"]["key"], "informacja")
        self.assertEqual(second_state["office_case"]["key"], "sala")
        self.assertEqual(first_state["office_case"]["values"]["kontakt"], "anna@example.com")
        self.assertEqual(second_state["office_case"]["values"]["uczestnicy"], "18")
