# Opole Dev Agents

Local Google ADK demos for the meetup **Workflow agentowe z użyciem modeli decyzyjnych i LLM**. See the [implementation plan](PLAN.md) for the architecture and rehearsal sequence.

## Presentation and minimal ReAct agent

The [13-slide presentation](presentation/index.html) includes three workflow diagrams, speaker notes with sources, and a clickable framework-logo reveal. Run `python3 -m http.server 8080 --bind 127.0.0.1` from this directory, then open <http://127.0.0.1:8080/presentation/>. Navigation: arrows, `F` for fullscreen, `N` for notes. Fill the presenter details in `presentation/presenter.json`. See [presentation instructions](presentation/README.md).

Run the standalone ReAct loop without an agent framework:

~~~sh
python3 -m react_demo
~~~

This explicitly labelled fixture rehearses a tool call and observation using fictional order Z-1001. It uses only Python's standard library. With Ollama running and the Bielik model below downloaded, use the actual model:

~~~sh
python3 -m react_demo --mode local "Jaki jest status zamówienia Z-1001?"
~~~

The model emits JSON actions, Python dispatches an allowlisted read-only tool, and the observation goes back into the context until `finish` or the step limit. This makes the loop independent of native tool-call parsers. The example is a mechanics demo over synthetic data; it does not authenticate customers. The slide shows a shortened core, while `react_demo/core.py` includes the adapter and error handling.

## Platform and hardware assumptions

Current defaults are **Bielik 11B v3.2 Q4_K_M** through Ollama and **Basal 3.0 mini** through basal-engine 3.0.3. Identifiers are shared in `model_config.py`. The previous local setup was verified on macOS with Apple Silicon using Basal 2.0 mini and Bielik 11B v3.1. The updated dependencies and fixture workflows have been checked, but inference with the new weights still needs rehearsal on the event machine. Windows and Linux instructions follow the upstream runtime documentation and remain unverified here.

| Machine | Basal backend for local models | Project verification |
| --- | --- | --- |
| Mac with Apple Silicon, macOS 14 or later | MLX 8-bit, two-way reading with `--mlx-forward metal` | New weights need rehearsal |
| Linux x86-64 | GGUF through Ollama on CPU or supported GPU | Instructions provided, untested |
| Windows x86-64 | GGUF through Ollama on CPU or supported GPU | PowerShell instructions provided, untested |
| Intel Mac or Windows ARM | Requires dependency and runtime adaptation | The current lockfile lacks PyTorch wheels for these platforms |

Fixture mode uses prepared data and drafts and runs without model servers or a GPU. Start there to verify the workflows. The common installation still includes Basal and PyTorch, so the platform restrictions of those dependencies apply to the initial sync as well. The MLX dependencies are selected only on Apple Silicon by Basal's package metadata.

Full local mode needs memory for both models, their context, and the operating system. Allow disk space for both model downloads, Python dependencies, and caches. Download size is separate from runtime RAM or VRAM usage. CPU inference can be slow, so check response time before the meetup. [Bielik GGUF model](https://huggingface.co/speakleash/Bielik-11B-v3.2-Instruct-GGUF)

Commands with inline environment variables and backslash continuations use Bash or Zsh. Windows users should use the PowerShell variants below. The plain commands such as `uv sync --locked`, `uv run --locked adk web .`, and `ollama pull` also work in PowerShell.

## Run the demos

Install [uv](https://docs.astral.sh/uv/). Full local mode also uses [Ollama](https://ollama.com/). Run every command below from the repository root, including commands in separate terminals. Start by installing the Python dependencies.

~~~sh
uv sync --locked
~~~

The project selects Python 3.12. This installs ADK, LiteLLM, and Basal into the environment managed by uv. Each command uses that environment through `uv run`.

Start the ADK web UI.

~~~sh
uv run --locked adk web .
~~~

The default fixture mode uses synthetic data and deterministic decisions or drafts. To rehearse the conversation workflows in a terminal, run `uv run --locked adk run complaints` or `uv run --locked adk run office`.

## Meetup interface

Start the custom interface and ADK together from the repository root.

~~~sh
uv run --locked python -m meetup_ui
~~~

Open [Workflow Lab](http://127.0.0.1:8000/meetup). Each workflow has its own page, an execution graph, a conversation with suggested examples, and a live inspector showing active model calls, durations, token counts, events, and session state. Documents appear as download buttons. The job workflow also displays its ranking.

This command serves the custom UI at `/meetup` and the native ADK interface at `/dev-ui/` in the same FastAPI application. It uses the existing ADK session, event-stream, and artifact endpoints. If another ADK server is already listening on port 8000, stop it first or use `uv run --locked python -m meetup_ui --port 8002`.

For real model calls, keep the model servers running and use the local-mode environment variables from the instructions below. Replace `adk web .` in the startup command with `python -m meetup_ui`. Fixture mode remains available with prepared examples.

The inspector records active and completed spans in a bounded, in-memory buffer. A server restart clears this live trace history. Session messages and artifacts use ADK's normal local storage. Example chips fill the input so you can edit them before sending.

## Complaints

Select `complaints` in ADK Web. Fixture decisions come from `complaints/data/scenarios.json`. The `complaint_triage` session state records the source, selected levels, confidence, cost estimate, and policy rule.

`ComplaintAgent` runs the following flow through its custom `BaseAgent` implementation. The diagram shows local model calls; fixture mode supplies prepared assessments and replies. Each clarification saves the pending complaint and ends the current turn.

```mermaid
flowchart TD
    message["The user submits a complaint"] --> details{"Are the customer, order,<br/>product and description known?"}
    details -->|No| question["The agent asks for missing details"]
    question -.->|The user replies in a new turn| message
    details -->|Yes| assess["Basal scores frustration and urgency<br/>in one request"]
    assess -->|Request succeeds| policy["Python applies the policy using<br/>scores, confidence, price and order status"]
    assess -->|Request fails| unavailable["The agent reports model unavailability<br/>and ends the turn"]
    policy --> draft["Bielik drafts a three-sentence reply"]
    draft --> valid{"Does the reply pass validation?"}
    valid -->|Yes| handoff["The agent calls forward_complaint"]
    valid -->|No or generation fails| fallback["The agent uses a template reply"]
    fallback --> handoff
    handoff --> stored{"Does the demo tool save<br/>the JSONL record?"}
    stored -->|Yes| accepted["The UI shows the reply and DEMO ticket"]
    stored -->|No| failed["The UI shows the reply and handoff error"]
```

| Start a session or switch customer | Then send |
| --- | --- |
| `/klient K-001` | Dzień dobry, przesyłka jeszcze nie dotarła. Klawiatura jest mi potrzebna jutro rano do pracy. |
| `/klient K-002` | Z-2001. To jest skandal! Nowe etui ma rysę. Mam już dość takich pomyłek! |
| `/klient K-003` | Monitor dotarł z pękniętą matrycą. Proszę o pomoc. |

For Anna, reply with `Z-1001` when prompted. For Zofia, the session finds her only order. The cost estimate uses the unit price of the affected item under the fictional store policy.

You can also select the customer and describe the complaint in one message.

~~~text
/klient K-001 Dzień dobry, przesyłka jeszcze nie dotarła. Klawiatura jest mi potrzebna jutro rano do pracy.
~~~

The assistant keeps the description and asks for the order number. Reply with `Z-1001`. To supply all the details at once, include the order number after the customer identifier.

~~~text
/klient K-001 Z-1001 Dzień dobry, przesyłka jeszcze nie dotarła. Klawiatura jest mi potrzebna jutro rano do pracy.
~~~

Bielik writes a complete, three-sentence Polish reply describing the problem and its impact, using the complaint facts and assessed tone. Python validates the three sentences. Fixture mode uses prepared replies; if local generation fails validation, the workflow uses a fallback and records `complaint_draft_source=szablon`.

After drafting, the workflow automatically invokes the ADK `forward_complaint` FunctionTool. The tool receives the customer, order, product, generated reply, and the flag selected by the policy: `priority_delivery_review`, `request_photo`, `consultant_review`, or `standard_review`. Tool invocation is controlled by the workflow. The demo tool appends a JSON record to `.adk/complaints/handoffs.jsonl` and logs it through Python logging. Each record contains a `DEMO-…` ticket number, `status=accepted`, the flag, and the full customer reply. This is a simulated external system; no complaint is sent to a real service.

The custom UI shows the **Przekazanie** graph node and a receipt with the ticket number, flag, status, and customer reply. The inspector exposes `TOOL CALL` / `TOOL RESULT` events and an `execute_tool forward_complaint` trace with arguments and result. `complaint_handoff` stores the receipt in the ADK session. A log write failure produces a visible error and no accepted ticket.

## Public office

Select `office` in ADK Web. Send an opening message and answer each prompt in a separate turn.

ADK `Workflow` runs a dynamic `office_turn` coordinator. It selects the `office_input`, `office_route`, `office_collect`, `office_draft`, and `office_document` steps through `ctx.run_node()`. Node outputs carry data within a turn, and `office_case` in session state preserves the conversation across turns. A question ends the current turn. The next message continues the case from its saved fields.

The diagram follows a case from route selection to its completed document. Local mode uses Basal for routing and Bielik for drafting. Fixture mode uses keyword routing and the original description. The `/sprawa` command selects the route directly.

```mermaid
flowchart TD
    message["The user sends a message"] --> input["office_input reads the message<br/>and saved case"]
    input -->|New case or manual route| route["office_route selects the form"]
    route --> chosen{"Is the route accepted?"}
    chosen -->|No or routing fails| clarify["The agent asks the user to clarify<br/>or choose a route"]
    clarify -.->|The user replies in a new turn| message
    chosen -->|Yes| template["office_document saves a blank DOCX"]
    input -->|/wzor for an existing case| template
    template --> prompt["The agent returns the form<br/>and any pending question"]
    prompt -.->|The user replies in a new turn| message
    input -->|Continue the saved case| collect["office_collect validates the next field"]
    collect --> ready{"Are all required fields valid?"}
    ready -->|No| ask["The agent saves progress<br/>and asks for the next field"]
    ask -.->|The user replies in a new turn| message
    ready -->|Yes| draft["office_draft prepares the description<br/>and uses the original if generation fails"]
    draft --> document["office_document creates and saves<br/>the completed DOCX"]
    document -->|Save succeeds| done["The agent marks the case complete<br/>and returns the document"]
    document -->|Save fails| retry["The final field stays pending"]
    retry -.->|The user resends the answer| message
```

| Opening message | Follow-up answers in order |
| --- | --- |
| Chcę się dowiedzieć, ile miasto wydało na remont rynku. | `rok 2025`, then `anna@example.com` |
| Latarnia przy przejściu na Wrocławskiej nie działa. | `Przy Wrocławskiej 18, obok przystanku.` |
| Potrzebujemy sali na spotkanie koła szachowego. | `2026-12-04 18:00`, then `18` |

ADK lists the blank `wzor-*.docx` immediately and the completed `szkic-*.docx` after validation. Use `/wzor` to get another copy of the blank form, `/nowa` to start a new case, or `/sprawa informacja`, `/sprawa usterka` or `/sprawa sala` to choose a route explicitly. The `office_route` session state shows the routing result.

The inspector shows the individual workflow nodes and their traces. It marks field collection as finished when the collected values reach the drafting step, and marks the document as finished after artifact storage succeeds. A failed model draft uses the original description and records the model error in event metadata. A failed document save leaves the final field pending so the user can retry it.

## IT job search

The `jobs` demo uses ADK `Workflow` with a sequential graph edge connecting `ScanOffers`, `RankOffers`, and `TailorCv`. Each step publishes session-state updates and events for the next step and the meetup inspector. The CLI and web UI run the same workflow. In the web UI, select `jobs` and send any message. The CLI writes the ranking and the CV to `.adk/jobs/`.

The diagram expands the three sequential stages. Fixture mode supplies prepared requirements and skill matches. Local mode uses Bielik to extract requirements from live offers and select CV evidence, and Basal resolves uncertain skill matches within the same technology family.

```mermaid
flowchart TD
    start["The user starts the job search"] --> scan
    subgraph scanning["ScanOffers"]
        scan["Load fixture or Remotive offers"] --> filter["Normalize offers and remove duplicates<br/>and previously assessed IDs"]
    end
    filter --> extract
    subgraph ranking["RankOffers — repeat for each offer"]
        extract["Obtain requirements and validate<br/>their schema and source quotes"] -->|Valid| hard["Python checks location<br/>and mandatory experience"]
        extract -->|Invalid or extraction fails| error["Record the offer error<br/>and continue with the other offers"]
        hard --> match["Match candidate skills and use Basal<br/>for eligible uncertain pairs"]
        match --> score["Python computes weighted coverage<br/>and accepts at least 80% with hard criteria met"]
        score --> rank["Sort offers by acceptance,<br/>coverage and publication date"]
        error --> rank
    end
    rank --> accepted
    subgraph tailoring["TailorCv"]
        accepted{"Is an offer accepted?"} -->|No| rankingOnly["Return the ranking without a CV"]
        accepted -->|Yes| evidence["Select verified evidence for the best offer<br/>and use deterministic selection on failure"]
        evidence --> cv["Render the source evidence into a DOCX<br/>and return the ranking and CV"]
    end
```

~~~sh
uv run --locked python -m jobs --replay
~~~

The expected results are 82% and 80% accepted, 79% and 73% below the threshold, and 88% rejected because the candidate lacks the required commercial Java experience. `ranking.json` lists requirement weights, coverage, and candidate evidence IDs. The CV uses verified entries corresponding to the evidence selected for the best offer.

The CLI remembers assessed listing IDs for each source in `seen.sqlite3`. Run without `--replay` to process only listings it has yet to assess. Use `--out` to keep runs in separate folders.

## Traces and model usage

Run a workflow in local mode and open its session in ADK Web. In Traces, select the Bielik model call to inspect `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`. Its original event is saved in the session with `usageMetadata`. The raw model response is available under `customMetadata.model_response` while the conversation displays the composed workflow reply.

Basal calls appear as `basal.decide` spans. Their attributes include the loaded model, request, answers, `basal.duration_ms` for the whole call, and the server's original `basal.usage`. Token counts reported by the server appear under the same `gen_ai.usage.*` attributes. A reported output count of zero is valid for a decision model. Missing counts remain unknown. Failed calls retain timing, HTTP status when available, and error type.

Fixture mode and customer selection commands perform no model inference. Model statistics appear on new local-mode runs after restarting ADK with the updated code.

The Traces view groups model spans beneath the workflow response using its `invocationId`. Workflow events and model events carry the same invocation ID. Trace spans are held in the running ADK server's memory, so after a server restart, send a new message to record a fresh trace for the session.

## Local model mode

Choose the Basal command for your platform below. Each serves the decision API on port 18081, also the default in all workflows. Basal 3.0 uses the distribution `basal-engine`, replacing `basal`. Use `uv sync --locked` for the migration so the old distribution is removed before the new one is installed. [Upstream migration guide](https://github.com/rkinas/basal/blob/v3.0.3/docs/UPGRADING.md)

Start Ollama in one terminal. If Ollama is already running through its desktop app, continue to downloading Bielik.

~~~sh
ollama serve
~~~

Download Bielik in another terminal.

~~~sh
ollama pull hf.co/speakleash/Bielik-11B-v3.2-Instruct-GGUF:Q4_K_M
~~~

Start Basal in a separate terminal. Its model weights are downloaded on the first run and cached under `.adk/huggingface/`.

**macOS with Apple Silicon, Bash or Zsh**

~~~sh
uv run --locked python -m serve_basal
~~~

The launcher selects `Remek/basal-3.0-mini-MLX-8bit --mode mlx --mlx-forward metal`, stores downloaded weights under `.adk/huggingface/`, and binds to loopback. `--mlx-forward metal` is required for this model's two-way reading. Inspect the command without loading weights with `uv run --locked python -m serve_basal --dry-run`. [MLX model card](https://huggingface.co/Remek/basal-3.0-mini-MLX-8bit)

**NVIDIA GPU, with compatible PyTorch/CUDA and drivers**

~~~sh
uv run --locked python -m serve_basal --backend cuda
~~~

This selects `Remek/basal-3.0-mini --mode fast --llama-graph on --template-prefix off`. The two flags are required for the published mini configuration. The locked PyTorch package is not a guarantee of compatibility with an arbitrary GPU driver. Follow the [Basal installation guide](https://github.com/rkinas/basal/blob/v3.0.3/docs/INSTALL.md) for the CUDA build. [Model card](https://huggingface.co/Remek/basal-3.0-mini)

**Linux / Windows CPU or desktop GPU through Ollama**

Basal's GGUF is an alternative backend. This model was trained for two-way reading, while Ollama reads one way, which reduces decision accuracy according to the model card. It is not equivalent to the MLX / CUDA configuration above. Validate thresholds on this backend separately. [GGUF model and limitations](https://huggingface.co/Remek/basal-3.0-mini-GGUF)

Download the model folder and create the Q8_0 Ollama tag. These three commands work in Bash, Zsh, and PowerShell, from the repository root:

~~~sh
uv run --locked hf download Remek/basal-3.0-mini-GGUF --local-dir .adk/basal-3.0-mini-GGUF --exclude "*Q5_K_M.gguf"
ollama create basal-3.0-mini:q8_0 -f .adk/basal-3.0-mini-GGUF/Modelfile.Q8_0
uv run --locked basal-serve --model .adk/basal-3.0-mini-GGUF --mode ollama --ollama-model basal-3.0-mini:q8_0 --host 127.0.0.1 --port 18081
~~~

The GGUF folder contains the tokenizer, template, and calibration used by `basal-serve`, while Ollama serves the weights. Ollama selects its supported hardware acceleration independently. The older `--mode eager --device cpu` commands are not used for the new two-way Llama model.

**Windows: choose the Hugging Face cache location before downloading, if desired**

~~~powershell
$env:HF_HOME = Join-Path $PWD ".adk/huggingface"
~~~

With Ollama and Basal running, start ADK in a separate terminal from the same repository directory.

**macOS or Linux, Bash or Zsh**

~~~sh
LITELLM_LOCAL_MODEL_COST_MAP=True OPOLE_MODEL_MODE=local \
  OPOLE_BASAL_URL=http://127.0.0.1:18081 OLLAMA_API_BASE=http://127.0.0.1:11434 \
  uv run --locked adk web .
~~~

**Windows, PowerShell**

~~~powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP = "True"
$env:OPOLE_MODEL_MODE = "local"
$env:OPOLE_BASAL_URL = "http://127.0.0.1:18081"
$env:OLLAMA_API_BASE = "http://127.0.0.1:11434"
uv run --locked adk web .
~~~

PowerShell keeps these variables for subsequent commands in that terminal. To return to fixture mode there, set `$env:OPOLE_MODEL_MODE = "fixture"` before starting ADK.

Use `OPOLE_BASAL_URL` to override the decision server URL and `OPOLE_OLLAMA_MODEL` to select an installed Ollama model tag. Basal scores complaints, selects office routes, and assesses ambiguous technology pairs. Bielik writes the three-sentence complaint reply, then the workflow forwards it through the demo tool with the policy-selected flag. Bielik also drafts office descriptions, extracts requirements from live listings, and selects CV evidence.

To scan real offers, use the CLI with the same model servers. The public Remotive feed carries a 24-hour delay. The CLI reports listing links and treats a listing as new the first time it is assessed. A short scan keeps the extraction time manageable. [Remotive API documentation](https://github.com/remotive-com/remote-jobs-api)

~~~sh
LITELLM_LOCAL_MODEL_COST_MAP=True OPOLE_MODEL_MODE=local \
  OPOLE_BASAL_URL=http://127.0.0.1:18081 OLLAMA_API_BASE=http://127.0.0.1:11434 \
  uv run --locked python -m jobs --source live --limit 3
~~~

In PowerShell, set the same four variables shown in the local ADK example, then run the job workflow.

~~~powershell
uv run --locked python -m jobs --source live --limit 3
~~~
