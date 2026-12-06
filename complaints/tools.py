import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from google.adk.tools import FunctionTool, ToolContext

from demo_support import load_json

LOGGER = logging.getLogger(__name__)
HANDOFF_LOG = Path(__file__).resolve().parents[1] / ".adk/complaints/handoffs.jsonl"
FLAGS = set(load_json(Path(__file__).with_name("data") / "complaint_policy.json")["actions"])


async def forward_complaint(
    customer_id: str,
    order_id: str,
    sku: str,
    flag: str,
    customer_reply: str,
    tool_context: ToolContext,
) -> dict:
    """Simulate forwarding a complaint with its policy flag and customer reply to an external system."""
    triage = tool_context.state.get("complaint_triage") or {}
    if (
        flag not in FLAGS or flag != triage.get("action")
        or customer_id != tool_context.state.get("complaint_customer")
        or order_id != triage.get("order_id") or sku != triage.get("sku")
        or customer_reply != tool_context.state.get("complaint_reply")
    ):
        raise ValueError("Handoff must match the assessed complaint and the generated reply")
    record = {
        "ticket_id": "DEMO-" + uuid4().hex[:12].upper(),
        "status": "accepted",
        "demo": True,
        "system": "demo-complaints",
        "received_at": datetime.now(timezone.utc).isoformat(),
        "invocation_id": tool_context.invocation_id,
        "customer_id": customer_id,
        "order_id": order_id,
        "sku": sku,
        "flag": flag,
        "customer_reply": customer_reply,
    }
    HANDOFF_LOG.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(record, ensure_ascii=False)
    with HANDOFF_LOG.open("a", encoding="utf-8") as log:
        log.write(encoded + "\n")
    LOGGER.info("Demo complaint handoff: %s", encoded)
    return record


handoff_tool = FunctionTool(func=forward_complaint)
