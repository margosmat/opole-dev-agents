import json
import os
from pathlib import Path

import httpx
from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.genai import types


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
    endpoint = url or os.environ.get("OPOLE_BASAL_URL", "http://127.0.0.1:8001")
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{endpoint.rstrip('/')}/v1/systemone",
            json={"lang": "pl", "state": state, "questions": questions},
        )
        response.raise_for_status()
    return response.json()


def bielik_agent(name: str, instruction, *, max_tokens: int = 512, json_output: bool = False) -> LlmAgent:
    from google.adk.models.lite_llm import LiteLlm

    model = os.environ.get(
        "OPOLE_OLLAMA_MODEL", "hf.co/speakleash/Bielik-11B-v3.1-Instruct-GGUF:Q4_K_M"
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


def make_event(agent_name: str, text: str | None = None, **state_delta) -> Event:
    return Event(
        author=agent_name,
        content=types.Content(role="model", parts=[types.Part(text=text)]) if text else None,
        actions=EventActions(state_delta=state_delta),
    )


async def generate_text(agent: LlmAgent, ctx: InvocationContext) -> str:
    reply = ""
    async for event in agent.run_async(ctx):
        if event.is_final_response() and event.content:
            reply = "".join(part.text for part in event.content.parts or [] if part.text and not part.thought)
    if not reply.strip():
        raise ValueError(f"{agent.name} returned an empty answer")
    return reply.strip()


async def add_docx(ctx: InvocationContext, event: Event, filename: str, data: bytes) -> None:
    await Context(ctx, event_actions=event.actions).save_artifact(
        filename=filename,
        artifact=types.Part.from_bytes(
            data=data, mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
    )
