import json
import os
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import httpx
from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types
from opentelemetry import trace

from model_config import BASAL_URL, BIELIK_MODEL

MODEL_TRACER = trace.get_tracer("opole_dev_agents.models")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def model_mode() -> str:
    mode = os.environ.get("OPOLE_MODEL_MODE", "fixture")
    if mode not in {"fixture", "local"}:
        raise ValueError("OPOLE_MODEL_MODE must be fixture or local")
    return mode


def _use_task_as_prompt(callback_context, llm_request) -> None:
    instruction = llm_request.config.system_instruction
    if isinstance(instruction, str):
        llm_request.config.system_instruction = None
        llm_request.contents = [types.Content(role="user", parts=[types.Part(text=instruction)])]


async def ask_basal(state: dict, questions: dict, *, url: str | None = None) -> dict:
    endpoint = url or os.environ.get("OPOLE_BASAL_URL", BASAL_URL)
    payload = {"lang": "pl", "state": state, "questions": questions}
    with MODEL_TRACER.start_as_current_span("basal.decide") as span:
        started = perf_counter()
        span.set_attributes({
            "gen_ai.operation.name": "decision",
            "gen_ai.provider.name": "basal",
            "http.request.method": "POST",
            "url.full": f"{endpoint.rstrip('/')}/v1/systemone",
            "basal.request": json.dumps(payload, ensure_ascii=False),
        })
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post(f"{endpoint.rstrip('/')}/v1/systemone", json=payload)
                span.set_attribute("http.response.status_code", response.status_code)
                response.raise_for_status()
            result = response.json()
            if model := result.get("model"):
                span.set_attribute("gen_ai.response.model", model)
            span.set_attribute("basal.answers", json.dumps(result.get("answers", {}), ensure_ascii=False))
            usage = result.get("usage") or {}
            span.set_attribute("basal.usage", json.dumps(usage, ensure_ascii=False))
            for key in ("input_tokens", "output_tokens"):
                value = usage.get(key)
                if type(value) is int and value >= 0:
                    span.set_attribute(f"gen_ai.usage.{key}", value)
            return result
        except Exception as error:
            span.set_attribute("error.type", type(error).__name__)
            raise
        finally:
            span.set_attribute("basal.duration_ms", (perf_counter() - started) * 1000)


def bielik_agent(name: str, instruction, *, max_tokens: int = 512, json_output: bool = False) -> LlmAgent:
    from google.adk.models.lite_llm import LiteLlm

    model = os.environ.get(
        "OPOLE_OLLAMA_MODEL", BIELIK_MODEL
    )
    options = {}
    if json_output:
        options["response_format"] = {"type": "json_object"}
        options["reasoning_effort"] = "none"
    return LlmAgent(
        name=name,
        model=LiteLlm(model=f"ollama_chat/{model}", timeout=120, **options),
        include_contents="none",
        instruction=instruction,
        before_model_callback=_use_task_as_prompt,
        generate_content_config=types.GenerateContentConfig(
            temperature=0 if json_output else 0.2, max_output_tokens=max_tokens,
        ),
    )


def make_event(
    ctx: InvocationContext, agent_name: str, text: str | None = None, **state_delta,
) -> Event:
    return Event(
        author=agent_name,
        invocation_id=ctx.invocation_id,
        branch=ctx.branch,
        content=types.Content(role="model", parts=[types.Part(text=text)]) if text else None,
        actions=EventActions(state_delta=state_delta),
    )


@dataclass
class ModelOutput:
    text: str = ""


async def run_model(
    agent: LlmAgent, ctx: InvocationContext, output: ModelOutput,
) -> AsyncGenerator[Event, None]:
    async for event in agent.run_async(ctx):
        if event.is_final_response() and event.content:
            output.text = "".join(
                part.text for part in event.content.parts or [] if part.text and not part.thought
            ).strip()
        # ADK Web associates model messages with traces through the original
        # event ID and content. Workflow Lab uses this marker to hide intermediate
        # model output from its conversation while retaining it in the inspector.
        metadata = dict(event.custom_metadata or {})
        metadata["internal_model"] = True
        if event.content:
            metadata["model_response"] = event.content.model_dump(mode="json", exclude_none=True)
        yield event.model_copy(update={"custom_metadata": metadata})
    if not output.text:
        raise ValueError(f"{agent.name} returned an empty answer")


async def add_docx(ctx: InvocationContext, event: Event, filename: str, data: bytes) -> None:
    await Context(ctx, event_actions=event.actions).save_artifact(
        filename=filename,
        artifact=types.Part.from_bytes(
            data=data, mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
    )
