export function currentRunEvents(events) {
  const boundary = events.findLastIndex((event) => event.author === "user");
  return events.slice(boundary + 1);
}

export function currentExecutionSpans({ spans, events, busy, startedAt }) {
  const invocationId = currentRunEvents(events).find((event) => event.invocationId)?.invocationId;
  if (invocationId) {
    const traceIds = new Set(spans.filter((span) =>
      span.attributes["gcp.vertex.agent.invocation_id"] === invocationId,
    ).map((span) => span.trace_id));
    return spans.filter((span) => traceIds.has(span.trace_id));
  }
  const candidates = busy && startedAt ? spans.filter((span) => span.start_time >= startedAt) : spans;
  const latest = candidates.at(-1);
  return latest ? candidates.filter((span) => span.trace_id === latest.trace_id) : [];
}

export function stageForSpan(span) {
  if (span.attributes["gen_ai.tool.name"] === "forward_complaint") return "handoff";
  if (span.name === "basal.decide") return "decision";
  if (["assess_complaint", "select_office_case", "assess_skill_transfer"].includes(span.attributes["gen_ai.tool.name"])) return "decision";
  const node = span.attributes["gen_ai.agent.name"] || span.name.replace(/^invoke_(?:node|agent|workflow) /, "");
  if (["complaint_assessment", "office_router", "job_skill_matcher"].includes(node)) return "decision";
  if (node === "complaint_dispatch") return "handoff";
  if (["summarize_run", "job_summary"].includes(node)) return "summary";
  if (node.startsWith("tailor_cv_") || node.startsWith("cv_evidence_")) return "writer";
  if (span.name.startsWith("generate_content")) return "writer";
  return {
    scan_offers: "context", rank_offers: "rules", tailor_cvs: "writer",
    office_route: "decision", office_collect: "context", office_draft: "writer", office_document: "result",
  }[node];
}

export function workflowStageStates({ appId, sessionState, events, active, busy, firstStage }) {
  appId = appId.replace(/_llm_only$/, "");
  // Session state survives conversation turns. Only events after the latest user
  // message can confirm that this run completed a decision or generated a result.
  const runState = Object.assign({}, ...currentRunEvents(events).map((event) => event.actions?.stateDelta));
  const states = {};
  if (appId === "complaints") {
    if (sessionState.complaint_customer) states.context = "done";
    if (sessionState.complaint_pending) states.context = busy ? "running" : "waiting";
    if (runState.complaint_triage) Object.assign(states, { context: "done", decision: "done", rules: "done" });
    if (runState.complaint_draft_source) states.writer = "done";
    const handoffCall = currentRunEvents(events).some((event) => event.content?.parts?.some(
      (part) => part.functionCall?.name === "forward_complaint",
    ));
    if (handoffCall) states.handoff = "running";
    if (runState.complaint_handoff) {
      states.handoff = runState.complaint_handoff.status === "accepted" ? "done" : "error";
    }
    if (runState.complaint_reply_ready) states.result = "done";
  } else if (appId === "office") {
    const collected = currentRunEvents(events).findLast((event) =>
      event.output?.ready && event.output.key === sessionState.office_case?.key,
    )?.output;
    const officeCase = runState.office_case ?? collected ?? (!sessionState.office_case?.complete ? sessionState.office_case : null);
    if (officeCase?.key) {
      states.decision = "done";
      states.context = officeCase.ready || officeCase.complete ? "done" : "waiting";
    }
    if (runState.office_draft_source) states.writer = "done";
    if (officeCase?.complete) Object.assign(states, { writer: "done", result: "done" });
  } else {
    if (runState.job_scan) states.context = "done";
    if (runState.job_ranking) Object.assign(states, { decision: "done", rules: "done" });
    if (runState.job_cvs_ready) {
      states.writer = runState.job_ranking?.some((offer) => offer.accepted) ? "done" : "skipped";
      states.result = runState.job_cv_errors?.length ? "error" : runState.job_cvs?.length ? "done" : "skipped";
    }
    if (runState.job_summary) states.summary = "done";
  }
  for (const span of active) {
    const stage = stageForSpan(span);
    // SSE events and trace polling arrive independently. A completed state
    // update is stronger evidence than an older snapshot of a running span.
    if (stage && span.status === "running" && !["done", "skipped", "error"].includes(states[stage])) {
      states[stage] = "running";
    }
    if (stage && span.status === "error") states[stage] = "error";
  }
  if (busy && !Object.values(states).includes("running") && !active.length && !states[firstStage]) {
    states[firstStage] = "running";
  }
  return states;
}
