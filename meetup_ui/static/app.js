import { currentRunEvents, currentExecutionSpans, workflowStageStates } from "./progress.mjs?v=7c91ad71de41";

const appId = location.pathname.split("/").filter(Boolean).at(-1);
const workflowFamily = appId.replace(/_llm_only$/, "");
const elements = Object.fromEntries(
  [...document.querySelectorAll("[id]")].map((element) => [element.id, element]),
);
const sessionKey = "workflowLab:session:" + appId;
const userId = localStorage.getItem("workflowLab:user") || crypto.randomUUID();
localStorage.setItem("workflowLab:user", userId);

let catalog;
let workflow;
let sessionId;
let sessionState = {};
let events = [];
let spans = [];
let busy = false;
let failure = "";
let view = "trace";
let pollTimer;
let executionRequest;
let startedAt;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function request(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    let explanation = response.status + " " + response.statusText;
    try {
      const error = await response.json();
      explanation = error.detail || explanation;
    } catch {
      // Keep the HTTP status when the server returned a non-JSON error.
    }
    throw new Error(typeof explanation === "string" ? explanation : JSON.stringify(explanation));
  }
  return response.json();
}

function sessionUrl() {
  return "/apps/" + appId + "/users/" + userId + "/sessions/" + sessionId;
}

function setError(error) {
  failure = error ? error.message || String(error) : "";
  elements.error.textContent = failure;
  elements.error.hidden = !failure;
}

function setBusy(value) {
  busy = value;
  elements.send.disabled = value;
  elements["new-session"].disabled = value;
  elements.message.readOnly = value;
  elements.send.firstElementChild.textContent = value ? "Wykonuje…" : "Wyślij";
  for (const button of elements.examples.children) button.disabled = value;
}

async function newSession() {
  setError(null);
  setBusy(true);
  try {
    const response = await request("/apps/" + appId + "/users/" + userId + "/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    sessionId = response.id;
    localStorage.setItem(sessionKey, sessionId);
    sessionState = response.state || {};
    events = response.events || [];
    spans = [];
    startedAt = undefined;
    elements.message.value = "";
    elements["session-label"].textContent = "Sesja " + sessionId.slice(0, 8);
  } finally {
    setBusy(false);
    renderConversation();
    renderExamples();
    renderExecution();
  }
}

async function refreshSession() {
  const session = await request(sessionUrl());
  sessionState = session.state || {};
  events = session.events || [];
  elements["session-label"].textContent = "Sesja " + sessionId.slice(0, 8);
  renderConversation();
  renderExamples();
}

function renderConversation() {
  const visible = events.filter((event) =>
    !event.customMetadata?.internal_model && !event.partial && event.content?.parts?.some((part) => part.text && !part.thought),
  );
  const fragment = document.createDocumentFragment();
  for (const event of visible) {
    const isUser = event.author === "user" || event.content.role === "user";
    const row = element("article", "message " + (isUser ? "user" : "assistant"));
    row.append(element("div", "avatar", isUser ? "TY" : "w."));
    const body = element("div", "message-body");
    if (!isUser) body.append(element("span", "message-author", "Asystent"));
    body.append(document.createTextNode(
      event.content.parts.filter((part) => part.text && !part.thought).map((part) => part.text).join(""),
    ));
    row.append(body);
    fragment.append(row);
  }
  if (!visible.length) {
    const empty = element("div", "empty-chat");
    empty.append(element("div", "empty-symbol", ">_"));
    const copy = element("div");
    copy.append(element("p", "", workflowFamily === "jobs" ? "Uruchom workflow i sprawdź dopasowania." : "Zacznij od opisu sprawy."));
    copy.append(element("small", "", "Możesz też skorzystać z przykładów poniżej."));
    empty.append(copy);
    fragment.append(empty);
  }
  if (busy) fragment.append(element("div", "waiting", "Workflow jest w trakcie wykonania"));
  elements.messages.replaceChildren(fragment);
  elements.messages.scrollTop = elements.messages.scrollHeight;
  renderResults();
}

function followUps() {
  if (workflowFamily === "complaints" && sessionState.complaint_pending) {
    const pending = sessionState.complaint_pending;
    if (!pending.order_id) {
      const orders = { "K-001": ["Z-1001", "Z-1002"], "K-002": ["Z-2001", "Z-2002"], "K-003": ["Z-3001"] };
      return (orders[sessionState.complaint_customer] || []).map((id) => ({ label: id, text: id }));
    }
    if (pending.order_id === "Z-2001") {
      return [{ label: "Etui ochronne", text: "ETU-01" }, { label: "Szkło ochronne", text: "SZK-01" }];
    }
  }
  if (workflowFamily === "office") {
    const current = sessionState.office_case;
    if (current?.key && !current.complete) {
      if (!current.description) return workflow.examples;
      const values = current.values || {};
      const answers = {
        informacja: [["okres", "rok 2025"], ["kontakt", "anna@example.com"]],
        usterka: [["miejsce", "Przy Wrocławskiej 18, obok przystanku."]],
        sala: [["termin", "2026-12-04 18:00"], ["uczestnicy", "18"]],
      };
      const next = answers[current.key]?.find(([key]) => !(key in values));
      if (next) return [{ label: next[1], text: next[1] }];
    }
  }
  return workflow.examples;
}

function renderExamples() {
  elements.examples.replaceChildren(...followUps().map((example) => {
    const button = element("button", "example", example.label);
    button.type = "button";
    button.disabled = busy;
    button.title = example.text;
    button.addEventListener("click", () => {
      elements.message.value = example.text;
      elements.message.focus();
    });
    return button;
  }));
}

async function downloadArtifact(filename, version) {
  const artifact = await request(sessionUrl() + "/artifacts/" + encodeURIComponent(filename) + "?version=" + version);
  const encoded = artifact.inlineData?.data;
  if (!encoded) throw new Error("Plik jest niedostępny. Uruchom ponownie krok generujący dokument.");
  const bytes = Uint8Array.from(atob(encoded.replace(/-/g, "+").replace(/_/g, "/")), (character) => character.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], { type: artifact.inlineData.mimeType }));
  const anchor = element("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderResults() {
  elements.results.replaceChildren();
  if (workflowFamily === "complaints" && sessionState.complaint_handoff) {
    const handoff = sessionState.complaint_handoff;
    const accepted = handoff.status === "accepted";
    const card = element("section", "handoff " + (accepted ? "accepted" : "failed"));
    const heading = element("div", "handoff-heading");
    heading.append(element("strong", "", "System reklamacyjny · demo"));
    heading.append(element("span", "handoff-status", accepted ? "Przyjęto zgłoszenie" : "Błąd przekazania"));
    card.append(heading);
    const details = element("dl", "handoff-details");
    for (const [label, value] of [["Zgłoszenie", handoff.ticket_id], ["Zamówienie", handoff.order_id], ["Flaga", handoff.flag]]) {
      if (value) details.append(element("dt", "", label), element("dd", "", value));
    }
    card.append(details, element("p", "handoff-label", "Odpowiedź dla klienta"), element("p", "handoff-reply", handoff.customer_reply));
    if (!accepted) card.append(element("p", "handoff-error", "Nie zapisano przekazania zgłoszenia. Sprawdź log serwera i ponów próbę."));
    elements.results.append(card);
  }
  const artifacts = new Map();
  for (const event of (workflowFamily === "jobs" ? currentRunEvents(events) : events)) {
    for (const [filename, version] of Object.entries(event.actions?.artifactDelta || {})) {
      artifacts.set(filename, version);
    }
  }
  if (artifacts.size) {
    const files = element("div", "artifact-list");
    for (const [filename, version] of artifacts) {
      const button = element("button", "artifact");
      button.type = "button";
      button.append(element("span", "artifact-type", "DOCX"), element("span", "", filename));
      button.title = "Pobierz dokument";
      button.addEventListener("click", () => downloadArtifact(filename, version).catch(setError));
      files.append(button);
    }
    elements.results.append(files);
  }
  if (workflowFamily === "jobs" && sessionState.job_ranking?.length) {
    const table = element("section", "ranking");
    table.append(element("div", "ranking-title", "Dopasowanie ofert"));
    for (const offer of sessionState.job_ranking) {
      const row = element("div", "ranking-row");
      row.append(element("strong", "score " + (offer.accepted ? "accepted" : ""), offer.coverage + "%"));
      const title = element("div", "offer", offer.title);
      title.append(element("small", "", offer.company));
      if (offer.reasons.length) title.append(element("small", "", offer.reasons.join(" · ")));
      row.append(title, element("span", "outcome " + (offer.accepted ? "accepted" : ""), offer.accepted ? "Pasuje" : "Odrzucona"));
      table.append(row);
    }
    elements.results.append(table);
  }
  if (workflowFamily === "jobs" && sessionState.job_summary) {
    const summary = element("section", "ranking");
    summary.append(element("div", "ranking-title", "Podsumowanie przebiegu"));
    summary.append(element("p", "run-summary", sessionState.job_summary.text));
    elements.results.append(summary);
  }
}

function currentSpans() {
  return currentExecutionSpans({ spans, events, busy, startedAt });
}

function stageStates(active) {
  return workflowStageStates({ appId, sessionState, events, active, busy, firstStage: workflow.nodes[0].id });
}

function renderGraph(active) {
  const states = stageStates(active);
  const labels = { done: "wykonano", running: "w trakcie", error: "błąd", waiting: "oczekuje na dane", skipped: "pominięto" };
  for (const node of workflow.nodes) {
    const card = document.getElementById("node-" + node.id);
    card.className = "node " + (states[node.id] || "");
    const indicator = card.querySelector(".node-indicator");
    indicator.textContent = states[node.id] === "done" ? "✓" : states[node.id] === "error" ? "!" : "";
    card.title = node.label + " · " + (labels[states[node.id]] || "oczekuje");
  }
  let note = busy ? "Wykonanie w toku…" : "Wybierz przykład, aby rozpocząć.";
  if (!busy && events.length) note = "Możesz kontynuować rozmowę.";
  if (sessionState.complaint_triage) note = sessionState.complaint_triage.rule;
  if (sessionState.office_case?.key) note = "Ścieżka · " + sessionState.office_case.key;
  if (sessionState.job_cvs_ready) note = "Przygotowane CV · " + sessionState.job_cvs.length;
  elements["graph-note"].textContent = note;
}

function duration(milliseconds) {
  if (milliseconds < 1000) return Math.round(milliseconds) + " ms";
  return (milliseconds / 1000).toLocaleString("pl-PL", { maximumFractionDigits: 1 }) + " s";
}

function pretty(value) {
  return JSON.stringify(value, (_key, entry) => {
    if (typeof entry === "string" && /^[{[]/.test(entry)) {
      try { return JSON.parse(entry); } catch { return entry; }
    }
    return entry;
  }, 2);
}

function spanLabel(span) {
  const name = span.attributes["gen_ai.agent.name"] || span.name.replace(/^invoke_(?:node|agent|workflow) /, "");
  if (name.startsWith("tailor_cv_") || name.startsWith("cv_evidence_")) return "CV · " + name.split("_").at(-1);
  if (span.attributes["gen_ai.tool.name"] === "forward_complaint") return "Narzędzie · przekazanie zgłoszenia";
  if (span.attributes["gen_ai.tool.name"]) return "Narzędzie · " + span.attributes["gen_ai.tool.name"];
  if (span.name === "basal.decide") return "Basal · decyzja";
  if (span.name.startsWith("generate_content")) return "Bielik · generowanie";
  return {
    complaints: "Obsługa reklamacji", office: "Sprawa urzędowa", jobs: "Szukanie pracy",
    complaints_llm_only: "Reklamacje · LLM only", office_llm_only: "Urząd · LLM only", jobs_llm_only: "Praca · LLM only",
    complaint_assessment: "Bielik · ocena zgłoszenia", complaint_dispatch: "Bielik · przekazanie",
    office_router: "Bielik · wybór sprawy", job_skill_matcher: "Bielik · pokrewieństwo technologii",
    bielik_reply: "Redakcja odpowiedzi", office_description: "Opis dokumentu",
    office_turn: "Obsługa tury", office_input: "Wiadomość i komendy", office_route: "Klasyfikacja sprawy",
    office_collect: "Zbieranie pól", office_draft: "Redakcja opisu", office_document: "Tworzenie dokumentu",
    scan_offers: "Pobranie ofert", rank_offers: "Ocena dopasowania", tailor_cvs: "Równoległe przygotowanie CV",
    summarize_run: "Podsumowanie przebiegu", job_summary: "Podsumowanie Bielika",
  }[name] || span.name.replace("invoke_workflow ", "Workflow · ").replace("invoke_agent ", "");
}

function renderTrace(active) {
  if (!active.length) {
    return emptyInspector(
      busy ? "Oczekiwanie na pierwszy krok…" : "Przebieg pojawi się tutaj",
      "Zobaczysz kroki workflow, wywołania modeli i ich rzeczywiste zużycie tokenów.",
    );
  }
  const fragment = document.createDocumentFragment();
  fragment.append(element("div", "trace-group-label", busy ? "Bieżący przebieg" : "Ostatni przebieg"));
  for (const span of active) {
    const isModel = span.name.startsWith("generate_content") || span.name === "basal.decide";
    const isTool = span.attributes["gen_ai.operation.name"] === "execute_tool";
    const row = element("details", "trace-row " + (isModel ? "model " : isTool ? "tool " : "workflow ") + span.status);
    row.dataset.key = span.id;
    const summary = element("summary");
    summary.append(element("span", "span-status " + span.status, span.status === "ok" ? "✓" : span.status === "error" ? "!" : ""));
    const title = element("div", "span-label", spanLabel(span));
    const model = span.attributes["gen_ai.response.model"] || span.attributes["gen_ai.request.model"];
    if (isModel && model) title.append(element("small", "", model.split("/").at(-1)));
    const input = span.attributes["gen_ai.usage.input_tokens"];
    const output = span.attributes["gen_ai.usage.output_tokens"];
    if (isModel && (input !== undefined || output !== undefined)) {
      title.append(element("span", "token-inline", (input ?? "—") + " in · " + (output ?? "—") + " out"));
    }
    summary.append(title, element("span", "span-time", duration(span.duration_ms)));
    if (isTool && span.attributes["complaint.flag"]) {
      title.append(element("small", "", span.attributes["complaint.flag"] + " · " + (span.attributes["complaint.status"] || "w trakcie")));
    }
    row.append(summary, element("pre", "span-detail", pretty(span.attributes)));
    fragment.append(row);
  }
  return fragment;
}

function emptyInspector(title, description) {
  const empty = element("div", "empty-inspector");
  const icon = element("div", "trace-icon");
  icon.append(element("i"), element("i"), element("i"));
  empty.append(icon, element("p", "", title), element("small", "", description));
  return empty;
}

function renderInspector(active) {
  const open = new Set([...elements.inspector.querySelectorAll("details[open]")].map((row) => row.dataset.key));
  const focused = document.activeElement?.closest("details")?.dataset.key;
  let content;
  if (view === "trace") {
    content = renderTrace(active);
  } else if (view === "events") {
    content = document.createDocumentFragment();
    if (!events.length) content.append(emptyInspector("Oczekiwanie na zdarzenia", "Odpowiedzi, zmiany stanu i dane modeli z sesji ADK."));
    for (const event of [...events].reverse()) {
      const row = element("details", "event-row");
      row.dataset.key = event.id;
      const toolCall = event.content?.parts?.find((part) => part.functionCall)?.functionCall;
      const toolResult = event.content?.parts?.find((part) => part.functionResponse)?.functionResponse;
      const tool = toolCall || toolResult;
      const summary = element("summary", "", tool ? tool.name : event.author === "user" ? "Wiadomość użytkownika" : event.author);
      summary.append(element("small", "", toolCall ? "TOOL CALL" : toolResult ? "TOOL RESULT" : event.usageMetadata ? "MODEL" : "EVENT"));
      row.append(summary, element("pre", "", pretty(event)));
      content.append(row);
    }
  } else {
    content = element("div", "state-panel");
    const state = Object.fromEntries(Object.entries(sessionState).filter(([key]) => !key.startsWith("temp:")));
    content.append(element("pre", "", pretty(state)));
  }
  elements.inspector.replaceChildren(content);
  for (const row of elements.inspector.querySelectorAll("details")) {
    row.open = open.has(row.dataset.key);
    if (row.dataset.key === focused) row.querySelector("summary").focus({ preventScroll: true });
  }
}

function renderExecution() {
  const active = currentSpans();
  const inference = active.filter((span) => span.name.startsWith("generate_content") || span.name === "basal.decide");
  for (const [field, attribute] of [["input-tokens", "gen_ai.usage.input_tokens"], ["output-tokens", "gen_ai.usage.output_tokens"]]) {
    const counts = inference.map((span) => span.attributes[attribute]).filter((count) => typeof count === "number");
    elements[field].textContent = counts.length ? counts.reduce((sum, count) => sum + count, 0).toLocaleString("pl-PL") : "—";
  }
  const workflowSpan = active.find((span) => span.name.startsWith("invoke_workflow"));
  const elapsed = workflowSpan?.duration_ms ?? (busy && startedAt ? Date.now() - startedAt : undefined);
  elements.duration.textContent = elapsed !== undefined ? duration(elapsed) : "—";
  const running = busy || active.some((span) => span.status === "running");
  const hasError = failure || active.some((span) => span.status === "error");
  const status = running ? "running" : hasError ? "error" : events.length ? "done" : "";
  elements["run-status"].className = "run-status " + status;
  elements["run-status"].replaceChildren(element("i"), document.createTextNode(
    { running: "W trakcie", error: "Błąd", done: "Zakończono" }[status] || "Oczekuje",
  ));
  elements["trace-count"].textContent = active.length;
  elements["event-count"].textContent = events.length;
  renderGraph(active);
  renderInspector(active);
}

async function refreshExecution() {
  if (!sessionId) return;
  if (executionRequest) return executionRequest;
  const requestedSession = sessionId;
  const requestedRun = startedAt;
  executionRequest = request("/meetup/api/execution/" + requestedSession).then((response) => {
    if (sessionId !== requestedSession || startedAt !== requestedRun) return;
    spans = response.spans;
    elements.connection.textContent = "ADK · połączono";
    renderExecution();
  }).catch(() => {
    elements.connection.textContent = "ADK · brak połączenia";
  }).finally(() => {
    executionRequest = undefined;
  });
  return executionRequest;
}

function acceptEvent(event) {
  if (event.errorCode || event.error) throw new Error(event.errorMessage || event.error || "Błąd wykonania workflow.");
  const index = events.findIndex((existing) => existing.id === event.id);
  if (index >= 0) events[index] = event;
  else events.push(event);
  Object.assign(sessionState, event.actions?.stateDelta || {});
  renderConversation();
  renderExamples();
  renderExecution();
}

async function readEventStream(response) {
  if (!response.ok) throw new Error("ADK zwróciło HTTP " + response.status + ".");
  if (!response.body) throw new Error("Przeglądarka nie udostępniła strumienia odpowiedzi.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  function consume(frame) {
    const data = frame.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
    if (data && data !== "[DONE]") acceptEvent(JSON.parse(data));
  }
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, "\n");
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        consume(buffer.slice(0, boundary));
        buffer = buffer.slice(boundary + 2);
      }
      if (done) break;
    }
    if (buffer.trim()) consume(buffer);
  } finally {
    reader.releaseLock();
  }
}

async function send(event) {
  event.preventDefault();
  const text = elements.message.value.trim();
  if (busy || !text) return;
  setError(null);
  setBusy(true);
  startedAt = Date.now();
  spans = [];
  events.push({ id: crypto.randomUUID(), author: "user", content: { role: "user", parts: [{ text }] } });
  elements.message.value = "";
  renderConversation();
  renderExecution();
  pollTimer = setInterval(refreshExecution, 400);
  try {
    const response = await fetch("/run_sse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        appName: appId, userId, sessionId, streaming: true,
        newMessage: { role: "user", parts: [{ text }] },
      }),
    });
    await readEventStream(response);
  } catch (error) {
    setError(error);
  } finally {
    clearInterval(pollTimer);
    try {
      if (executionRequest) await executionRequest;
      await refreshSession();
      await refreshExecution();
    } catch (error) {
      setError(error);
    }
    setBusy(false);
    renderConversation();
    renderExamples();
    renderExecution();
    elements.message.focus();
  }
}

async function initialize() {
  catalog = await request("/meetup/api/config");
  workflow = catalog.workflows[appId];
  if (!workflow) throw new Error("Nieznany workflow.");
  document.title = workflow.name + " · Workflow Lab";
  document.querySelector('[data-app="' + appId + '"]').setAttribute("aria-current", "page");
  elements.title.textContent = workflow.title;
  elements.description.textContent = workflow.description;
  elements["workflow-name"].textContent = workflow.name;
  elements.message.placeholder = workflow.placeholder;
  elements.mode.textContent = catalog.mode === "local" ? "MODELE LOKALNE" : "TRYB DEMO";
  elements.mode.classList.toggle("fixture", catalog.mode === "fixture");
  elements.graph.replaceChildren();
  elements.graph.classList.toggle("has-handoff", workflow.nodes.some((node) => node.id === "handoff"));
  elements.graph.classList.toggle("has-summary", workflow.nodes.some((node) => node.id === "summary"));
  for (const [index, node] of workflow.nodes.entries()) {
    if (index) elements.graph.append(element("div", "edge"));
    const card = element("div", "node");
    card.id = "node-" + node.id;
    const kind = element("span", "node-kind", catalog.mode === "fixture" && ["Basal", "Bielik"].includes(node.kind) ? "Demo" : node.kind);
    kind.append(element("i", "node-indicator"));
    card.append(kind, element("strong", "node-name", node.label), element("span", "node-detail", node.detail));
    elements.graph.append(card);
  }
  sessionId = localStorage.getItem(sessionKey);
  if (sessionId) {
    const response = await fetch(sessionUrl());
    if (response.status === 404) await newSession();
    else {
      if (!response.ok) throw new Error("Nie można odczytać sesji (" + response.status + ").");
      const session = await response.json();
      sessionState = session.state || {};
      events = session.events || [];
      elements["session-label"].textContent = "Sesja " + sessionId.slice(0, 8);
      renderConversation();
      renderExamples();
    }
  } else await newSession();
  await refreshExecution();
  setBusy(false);
  elements.composer.addEventListener("submit", send);
  elements.message.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      elements.composer.requestSubmit();
    }
  });
  elements["new-session"].addEventListener("click", () => newSession().catch(setError));
  for (const tab of document.querySelectorAll("[data-view]")) {
    tab.addEventListener("click", () => {
      view = tab.dataset.view;
      for (const other of document.querySelectorAll("[data-view]")) other.setAttribute("aria-selected", String(other === tab));
      renderInspector(currentSpans());
    });
  }
}

initialize().catch((error) => {
  setError(error);
  elements.connection.textContent = "ADK · brak połączenia";
  elements.send.disabled = true;
});
