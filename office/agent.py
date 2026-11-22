import json
import logging
import math
import re
from collections.abc import AsyncGenerator
from datetime import datetime
from pathlib import Path

import httpx
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event

from demo_documents import create_document, document_bytes
from demo_support import ModelOutput, add_docx, ask_basal, bielik_agent, load_json, make_event, model_mode, run_model

CASES = load_json(Path(__file__).with_name("office_cases.json"))
ROUTES = {key: case["description"] for key, case in CASES.items()} | {"inna": "Inna sprawa"}
ROUTE_HELP = "Wybierz sprawę poleceniem /sprawa informacja, /sprawa usterka albo /sprawa sala."
MIN_TOP_PROBABILITY = 0.6
MIN_MARGIN = 0.15
LOGGER = logging.getLogger(__name__)


def render_case(case: dict, *, values: dict | None = None, description: str = "") -> bytes:
    note = "Dokument demonstracyjny"
    doc = create_document(case["title"], note)
    for field in case["fields"]:
        doc.add_heading(field["label"], level=1)
        doc.add_paragraph(values[field["key"]] if values else "........................................................................")
    doc.add_heading("Opis sprawy", level=1)
    doc.add_paragraph(description or "........................................................................")
    return document_bytes(doc)


def valid(field: dict, text: str) -> bool:
    kind = field.get("type")
    if not text or len(text) > 400:
        return False
    if kind == "email":
        return bool(re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", text))
    if kind == "count":
        return bool(re.fullmatch(r"[1-9][0-9]{0,3}", text))
    if kind == "datetime":
        try:
            return datetime.strptime(text, "%Y-%m-%d %H:%M").strftime("%Y-%m-%d %H:%M") == text
        except ValueError:
            return False
    return True


async def route_case(text: str, mode: str) -> tuple[str | None, dict]:
    if mode == "fixture":
        matches = [key for key, case in CASES.items() if any(term in text.casefold() for term in case["keywords"])]
        key = matches[0] if len(matches) == 1 else None
        return key, {"source": "fixture", "candidates": matches}

    result = await ask_basal(
        {"wiadomość": text},
        {"sprawa": {"type": "choice", "instructions": "Wybierz typ sprawy.", "criteria": ROUTES}},
    )
    answer = result["answers"]["sprawa"]
    probabilities = answer["probabilities"]
    if set(probabilities) != set(ROUTES) or not all(
        math.isfinite(value) and 0 <= value <= 1 for value in probabilities.values()
    ) or not math.isclose(sum(probabilities.values()), 1, abs_tol=0.01):
        raise ValueError("Invalid route probabilities")
    first, second, *_ = sorted(probabilities, key=probabilities.__getitem__, reverse=True)
    key = first if first in CASES and probabilities[first] >= MIN_TOP_PROBABILITY and (
        probabilities[first] - probabilities[second] >= MIN_MARGIN
    ) else None
    return key, {"source": result["model"], "probabilities": probabilities}


def instruction(context) -> str:
    data = json.dumps(context.state["temp:office_draft"], ensure_ascii=False)
    return (
        "Przeredaguj opis na krótki, formalny akapit po polsku w pierwszej osobie. "
        "Dane uzupełnione w rozmowie są już w osobnych polach dokumentu. "
        "Użyj wyłącznie faktów z opisu, bez dopisywania danych, adresatów, przepisów ani terminów. "
        "Zwróć sam akapit, bez nagłówków i etykiet pól.\n" + data
    )


class OfficeAgent(BaseAgent):
    mode: str
    writer: LlmAgent | None = None

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        parts = ctx.user_content.parts if ctx.user_content else None
        message = "\n".join(part.text for part in parts or [] if part.text).strip()
        case_state = ctx.session.state.get("office_case") or {}
        command = message.casefold().split(maxsplit=1)
        if command == ["/nowa"]:
            yield make_event(ctx, self.name, "Opisz nową sprawę.", office_case=None, office_route=None)
            return
        if command == ["/wzor"]:
            key = case_state.get("key")
            if key:
                filename = f"wzor-{key}.docx"
                event = make_event(ctx, self.name, f"Pusty wzór do pobrania: {filename}.")
                await add_docx(ctx, event, filename, render_case(CASES[key]))
                yield event
            else:
                yield make_event(ctx, self.name, "Najpierw opisz sprawę. " + ROUTE_HELP)
            return

        if command[:1] == ["/sprawa"]:
            if len(command) < 2 or command[1] not in CASES:
                yield make_event(ctx, self.name, ROUTE_HELP)
                return
            key, routing = command[1], {"source": "manual"}
            original = case_state.get("description", "") if not case_state.get("key") else ""
        elif not message:
            yield make_event(ctx, self.name, "Opisz sprawę i podaj informacje, które ma zawierać dokument.")
            return
        elif not case_state.get("key") or case_state.get("complete"):
            original = message
            try:
                key, routing = await route_case(original, self.mode)
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                key, routing = None, {"source": "basal_unavailable"}
        else:
            key, routing, original = case_state["key"], None, case_state["description"]

        if routing:
            if not key:
                yield make_event(
                    ctx, self.name, "Potrzebuję doprecyzowania. " + ROUTE_HELP,
                    office_case={"description": original}, office_route=routing,
                )
                return
            case = CASES[key]
            question = case["fields"][0]["question"] if original else "Opisz sprawę."
            filename = f"wzor-{key}.docx"
            event = make_event(
                ctx, self.name,
                f"{case['title']}. Pusty wzór do pobrania: {filename}.\n\n{question}",
                office_case={"key": key, "description": original, "values": {}}, office_route=routing,
            )
            await add_docx(ctx, event, filename, render_case(case))
            yield event
            return

        case = CASES[key]
        values = dict(case_state["values"])
        fields = [field for field in case["fields"] if field["key"] not in values]
        if not original:
            original = message
        else:
            pending = fields.pop(0)
            if not valid(pending, message):
                yield make_event(ctx, self.name, pending["question"])
                return
            values[pending["key"]] = message
        current = {"key": key, "description": original, "values": values}
        if fields:
            yield make_event(ctx, self.name, fields[0]["question"], office_case=current)
            return

        description, source = original, self.mode
        if self.writer:
            yield make_event(ctx, self.name, **{"temp:office_draft": {"opis": original}})
            try:
                output = ModelOutput()
                async for event in run_model(self.writer, ctx, output):
                    yield event
                draft = output.text
                draft = draft.removesuffix(f"[{self.writer.name}]").strip()
                draft = re.sub(r"^Opis sprawy\s*:\s*", "", draft, flags=re.IGNORECASE)
                if not draft:
                    raise ValueError("Bielik returned an empty office description")
                description = draft
                source = "bielik"
            except Exception:
                LOGGER.warning("Could not draft the office description with Bielik", exc_info=True)
                source = "user_description"
        filename = f"szkic-{key}.docx"
        event = make_event(
            ctx, self.name,
            f"Szkic do pobrania: {filename}." + (
                " Szkic zawiera opis w brzmieniu podanym przez użytkownika." if source == "user_description" else ""
            ),
            office_case={**current, "complete": True}, office_draft_source=source,
        )
        await add_docx(ctx, event, filename, render_case(case, values=values, description=description))
        yield event


def build_agent() -> OfficeAgent:
    mode = model_mode()
    writer = bielik_agent("office_description", instruction, max_tokens=256) if mode == "local" else None
    return OfficeAgent(
        name="office", description="Asystent urzędowy", mode=mode, writer=writer,
        sub_agents=[writer] if writer else [],
    )


root_agent = build_agent()
