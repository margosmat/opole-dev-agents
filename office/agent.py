import json
import logging
import math
import re
from collections.abc import AsyncGenerator
from datetime import datetime
from pathlib import Path

import httpx
from google.adk import Context, Workflow
from google.adk.agents import BaseAgent, LlmAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event
from google.adk.workflow import node
from google.genai import types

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


def office_event(text: str | None = None, *, output: dict | None = None, **state) -> Event:
    """Keep user-facing replies in the model role when native nodes emit events."""
    return Event(
        content=types.Content(role="model", parts=[types.Part(text=text)]) if text else None,
        state=state, output=output,
    )


@node(name="office_input")
async def read_turn(ctx: Context) -> AsyncGenerator[Event, None]:
    parts = ctx.user_content.parts if ctx.user_content else None
    message = "\n".join(part.text for part in parts or [] if part.text).strip()
    case_state = ctx.state.get("office_case") or {}
    command = message.casefold().split(maxsplit=1)
    if command == ["/nowa"]:
        yield office_event("Opisz nową sprawę.", office_case=None, office_route=None)
        return
    if command == ["/wzor"]:
        if case_state.get("key"):
            yield office_event(output={"action": "template", "case": case_state})
        else:
            yield office_event("Najpierw opisz sprawę. " + ROUTE_HELP)
        return
    if command[:1] == ["/sprawa"]:
        if len(command) < 2 or command[1] not in CASES:
            yield office_event(ROUTE_HELP)
            return
        original = case_state.get("description", "") if not case_state.get("key") else ""
        yield office_event(output={"action": "route", "message": original, "key": command[1]})
    elif not message:
        yield office_event("Opisz sprawę i podaj informacje, które ma zawierać dokument.")
    elif not case_state.get("key") or case_state.get("complete"):
        yield office_event(output={"action": "route", "message": message})
    else:
        yield office_event(output={"action": "collect", "message": message})


@node(name="office_collect")
async def collect_fields(ctx: Context, node_input: dict) -> AsyncGenerator[Event, None]:
    case_state = ctx.state["office_case"]
    key, original = case_state["key"], case_state["description"]
    values = dict(case_state["values"])
    fields = [field for field in CASES[key]["fields"] if field["key"] not in values]
    message = node_input["message"]
    if not original:
        original = message
    else:
        pending = fields.pop(0)
        if not valid(pending, message):
            yield office_event(pending["question"])
            return
        values[pending["key"]] = message
    current = {"key": key, "description": original, "values": values}
    if fields:
        yield office_event(fields[0]["question"], office_case=current)
        return
    current["ready"] = True
    yield office_event(output=current, **{"temp:office_case": current})


class DraftOfficeDescription(BaseAgent):
    mode: str
    writer: LlmAgent | None = None

    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        original = ctx.session.state["temp:office_case"]["description"]
        description, source = original, self.mode
        if self.writer:
            yield make_event(ctx, self.name, **{"temp:office_draft": {"opis": original}})
            try:
                output = ModelOutput()
                async for event in run_model(self.writer, ctx, output):
                    # The workflow handles draft failures by rendering the user's description.
                    if event.error_code:
                        metadata = dict(event.custom_metadata or {})
                        metadata["model_error"] = {"code": event.error_code, "message": event.error_message}
                        event = event.model_copy(update={
                            "error_code": None, "error_message": None, "custom_metadata": metadata,
                        })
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
        event = make_event(ctx, self.name, office_draft_source=source)
        event.output = {"description": description, "source": source}
        yield event


@node(name="office_document")
async def create_case_document(ctx: Context, node_input: dict) -> AsyncGenerator[Event, None]:
    if node_input.get("action") == "template":
        current = node_input["case"]
        key, case = current["key"], CASES[current["key"]]
        filename = f"wzor-{key}.docx"
        state = {}
        if "routing" in node_input:
            question = case["fields"][0]["question"] if current["description"] else "Opisz sprawę."
            text = f"{case['title']}. Pusty wzór do pobrania: {filename}.\n\n{question}"
            state = {"office_case": current, "office_route": node_input["routing"]}
        else:
            text = f"Pusty wzór do pobrania: {filename}."
        event = office_event(text, **state)
        data = render_case(case)
    else:
        current = ctx.state["temp:office_case"]
        key, source = current["key"], node_input["source"]
        filename = f"szkic-{key}.docx"
        event = office_event(
            f"Szkic do pobrania: {filename}." + (
                " Szkic zawiera opis w brzmieniu podanym przez użytkownika." if source == "user_description" else ""
            ),
            office_case={**current, "complete": True}, office_draft_source=source,
        )
        data = render_case(CASES[key], values=current["values"], description=node_input["description"])
    await add_docx(ctx.get_invocation_context(), event, filename, data)
    yield event


def build_agent() -> Workflow:
    mode = model_mode()
    writer = bielik_agent("office_description", instruction, max_tokens=256) if mode == "local" else None
    draft = DraftOfficeDescription(
        name="office_draft", mode=mode, writer=writer,
        sub_agents=[writer] if writer else [],
    )

    @node(name="office_route")
    async def classify_case(ctx: Context, node_input: dict) -> AsyncGenerator[Event, None]:
        original = node_input["message"]
        if node_input.get("key"):
            key, routing = node_input["key"], {"source": "manual"}
        else:
            try:
                key, routing = await route_case(original, mode)
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                key, routing = None, {"source": "basal_unavailable"}
        if not key:
            yield office_event(
                "Potrzebuję doprecyzowania. " + ROUTE_HELP,
                office_case={"description": original}, office_route=routing,
            )
            return
        yield office_event(output={
            "action": "template", "routing": routing,
            "case": {"key": key, "description": original, "values": {}},
        })

    @node(name="office_turn", rerun_on_resume=True)
    async def handle_turn(ctx: Context):
        turn = await ctx.run_node(read_turn)
        if turn is None:
            return
        if turn["action"] == "template":
            await ctx.run_node(create_case_document, turn)
        elif turn["action"] == "route":
            routed = await ctx.run_node(classify_case, turn)
            if routed is not None:
                await ctx.run_node(create_case_document, routed)
        else:
            current = await ctx.run_node(collect_fields, turn)
            if current is not None:
                description = await ctx.run_node(draft)
                await ctx.run_node(create_case_document, description)

    return Workflow(
        name="office", description="Asystent urzędowy",
        edges=[("START", handle_turn)],
    )


root_agent = build_agent()
