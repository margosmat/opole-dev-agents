import assert from "node:assert/strict";
import test from "node:test";
import { currentExecutionSpans, stageForSpan, workflowStageStates } from "../meetup_ui/static/progress.mjs";

test("LLM-only clones use their workflow family's progress states", () => {
  for (const [family, delta, expected] of [
    ["complaints", { complaint_reply_ready: true }, "result"],
    ["office", { office_case: { key: "usterka", complete: true } }, "result"],
    ["jobs", { job_summary: { text: "Gotowe" } }, "summary"],
  ]) {
    const states = workflowStageStates({
      appId: family + "_llm_only", sessionState: delta, active: [], busy: false,
      events: [{ author: "user" }, { actions: { stateDelta: delta } }],
    });
    assert.equal(states[expected], "done");
  }
});

test("native decision models and tools map to the decision stage", () => {
  for (const name of ["complaint_assessment", "office_router", "job_skill_matcher"]) {
    assert.equal(stageForSpan({ name: "generate_content bielik", attributes: { "gen_ai.agent.name": name } }), "decision");
  }
  for (const name of ["assess_complaint", "select_office_case", "assess_skill_transfer"]) {
    assert.equal(stageForSpan({ name: "execute_tool " + name, attributes: { "gen_ai.tool.name": name } }), "decision");
  }
  assert.equal(stageForSpan({ name: "generate_content bielik", attributes: { "gen_ai.agent.name": "complaint_dispatch" } }), "handoff");
});

const userMessage = { author: "user" };
const update = (stateDelta, invocationId = "current") => ({
  author: "complaints", invocationId, actions: { stateDelta },
});
const basal = { name: "basal.decide", status: "running", attributes: {} };
const writer = { name: "generate_content bielik", status: "running", attributes: {} };
const complaintState = {
  complaint_customer: "K-001",
  complaint_triage: { action: "priority_delivery_review" },
  complaint_draft_source: "bielik",
  complaint_handoff: { status: "accepted" },
  complaint_reply_ready: true,
};

function progress(overrides = {}) {
  return workflowStageStates({
    appId: "complaints", sessionState: complaintState,
    events: [userMessage], active: [], busy: true, firstStage: "context",
    ...overrides,
  });
}

test("an SSE triage update completes assessment and reaction despite a delayed running trace", () => {
  const events = [userMessage, update({ complaint_triage: complaintState.complaint_triage })];
  const states = progress({ events, active: [basal, writer] });
  assert.equal(states.decision, "done");
  assert.equal(states.rules, "done");
  assert.equal(states.writer, "running");
  assert.equal(states.result, undefined);
});

test("a completed reply cannot regress when a running writer snapshot arrives later", () => {
  const states = progress({
    events: [userMessage, update(complaintState)], active: [basal, writer],
  });
  for (const stage of ["context", "decision", "rules", "writer", "handoff", "result"]) {
    assert.equal(states[stage], "done");
  }
});

test("the next message does not inherit a previous assessment or reply as completed work", () => {
  const states = progress({
    events: [userMessage, update(complaintState, "previous"), userMessage], active: [basal],
  });
  assert.equal(states.decision, "running");
  for (const stage of ["rules", "writer", "handoff", "result"]) assert.equal(states[stage], undefined);
});

test("a real model error remains visible after the application returns a fallback reply", () => {
  const states = progress({
    events: [userMessage, update(complaintState)],
    active: [{ ...writer, status: "error" }, writer],
  });
  assert.equal(states.writer, "error");
  assert.equal(states.result, "done");
});

test("a completed fixture run stays completed before the SSE connection closes", () => {
  const states = progress({ events: [userMessage, update(complaintState)] });
  assert.equal(states.context, "done");
  assert.equal(states.result, "done");
});

test("office and jobs completion updates take precedence over running trace snapshots", () => {
  const office = progress({
    appId: "office", firstStage: "decision",
    events: [userMessage, update({ office_case: { key: "usterka", complete: true } })],
    active: [basal, writer],
  });
  assert.equal(office.decision, "done");
  assert.equal(office.writer, "done");
  const jobs = progress({
    appId: "jobs", events: [userMessage, update({ job_scan: {}, job_ranking: [{ accepted: true }], job_cvs: [{}], job_cvs_ready: true, job_summary: {} })],
    active: [basal, writer, { name: "invoke_node tailor_cvs", status: "running", attributes: { "gen_ai.agent.name": "tailor_cvs" } }],
  });
  assert.equal(jobs.decision, "done");
  assert.equal(jobs.rules, "done");
  assert.equal(jobs.writer, "done");
});

test("skipping CV generation is not confused with completion of a previous run", () => {
  const states = progress({
    appId: "jobs", busy: false,
    sessionState: { job_cvs: [], job_ranking: [] },
    events: [userMessage, update({ job_ranking: [], job_cvs: [], job_cvs_ready: true, job_summary: {} })],
  });
  assert.equal(states.writer, "skipped");
  assert.equal(states.result, "skipped");
  assert.equal(states.summary, "done");
});

test("native office nodes map to the corresponding workflow stages", () => {
  for (const [node, stage] of Object.entries({ office_route: "decision", office_collect: "context", office_document: "result" })) {
    assert.equal(stageForSpan({ name: `invoke_node ${node}`, attributes: {} }), stage);
  }
});

test("office collection finishes before drafting and document generation finish separately", () => {
  const officeCase = { key: "usterka", ready: true };
  const args = {
    appId: "office", firstStage: "decision", sessionState: { office_case: { key: "usterka" } },
    events: [userMessage, { author: "office", invocationId: "current", output: officeCase }],
    active: [{ name: "invoke_agent office_draft", status: "running", attributes: { "gen_ai.agent.name": "office_draft" } }],
  };
  const drafting = progress(args);
  assert.equal(drafting.context, "done");
  assert.equal(drafting.writer, "running");
  assert.equal(drafting.result, undefined);
  const generating = progress({
    ...args,
    events: [...args.events, update({ office_draft_source: "bielik" })],
    active: [{ name: "invoke_node office_document", status: "running", attributes: {} }],
  });
  assert.equal(generating.writer, "done");
  assert.equal(generating.result, "running");
});

test("polling before the first event excludes traces from the previous run", () => {
  const previous = { ...basal, start_time: 100, trace_id: "old" };
  const current = { ...basal, start_time: 201, trace_id: "new" };
  const args = { events: [userMessage], busy: true, startedAt: 200 };
  assert.deepEqual(currentExecutionSpans({ ...args, spans: [previous] }), []);
  assert.deepEqual(currentExecutionSpans({ ...args, spans: [previous, current] }), [current]);
});

test("the invocation ID selects its trace and child spans even when another trace arrives later", () => {
  const root = { name: "invoke_workflow", trace_id: "current-trace", attributes: { "gcp.vertex.agent.invocation_id": "current" } };
  const child = { ...basal, trace_id: "current-trace" };
  const previous = { ...basal, trace_id: "old-trace", attributes: { "gcp.vertex.agent.invocation_id": "previous" } };
  const args = { events: [userMessage, update({})], busy: true };
  assert.deepEqual(currentExecutionSpans({ ...args, spans: [root, child, previous] }), [root, child]);
  assert.deepEqual(currentExecutionSpans({ ...args, spans: [previous] }), []);
});

test("generating the reply does not mark handoff or the final result complete", () => {
  const states = progress({ events: [userMessage, update({ complaint_draft_source: "bielik" })] });
  assert.equal(states.writer, "done");
  assert.equal(states.handoff, undefined);
  assert.equal(states.result, undefined);
});

test("the tool call is visible immediately and its result cannot regress to running", () => {
  const call = { author: "complaints", content: { parts: [{ functionCall: { name: "forward_complaint" } }] } };
  const events = [userMessage, update({ complaint_draft_source: "bielik" }), call];
  assert.equal(progress({ events }).handoff, "running");
  events.push(update({ complaint_handoff: { status: "accepted" } }));
  const active = [{ name: "execute_tool forward_complaint", status: "running", attributes: { "gen_ai.tool.name": "forward_complaint" } }];
  assert.equal(progress({ events, active }).handoff, "done");
});

test("a failed handoff stays visibly failed when the customer reply is ready", () => {
  const states = progress({ events: [userMessage, update({ ...complaintState, complaint_handoff: { status: "error" } })] });
  assert.equal(states.handoff, "error");
  assert.equal(states.result, "done");
});


test("parallel CV calls map to writing and the final Bielik call maps to summary", () => {
  assert.equal(stageForSpan({name: "invoke_agent cv_evidence_123", attributes: {}}), "writer");
  assert.equal(stageForSpan({name: "invoke_agent tailor_cv_123", attributes: {}}), "writer");
  assert.equal(stageForSpan({name: "invoke_node tailor_cvs", attributes: {}}), "writer");
  assert.equal(stageForSpan({name: "invoke_agent job_summary", attributes: {}}), "summary");
  assert.equal(stageForSpan({name: "invoke_agent summarize_run", attributes: {}}), "summary");
});

test("resetting the CV list does not finish the parallel stage before the join", () => {
  const states = progress({appId: "jobs", events: [userMessage, update({job_scan: {}, job_cvs: [], job_cvs_ready: false})],
    active: [{name: "invoke_agent cv_evidence_123", status: "running", attributes: {}}]});
  assert.equal(states.writer, "running");
  assert.equal(states.result, undefined);
  assert.equal(states.summary, undefined);
});

test("the summary can run after CV completion and preserves a partial document failure", () => {
  const states = progress({appId: "jobs", events: [userMessage, update({job_ranking: [{accepted: true}],
    job_cvs: [{}], job_cv_errors: [{offer_id: "failed"}], job_cvs_ready: true})],
    active: [{name: "invoke_agent job_summary", status: "running", attributes: {}}]});
  assert.equal(states.writer, "done");
  assert.equal(states.result, "error");
  assert.equal(states.summary, "running");
});
