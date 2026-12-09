# Opole Dev Agents

Local Google ADK demos for the meetup **Workflow agentowe z użyciem modeli decyzyjnych i LLM**. See the [implementation plan](PLAN.md) for the architecture and rehearsal sequence.

## Presentation and minimal ReAct agent

The [14-slide presentation](presentation/index.html) includes three workflow diagrams, speaker notes with sources, and a clickable framework-logo reveal. Run `python3 -m http.server 8080 --bind 127.0.0.1` from this directory, then open <http://127.0.0.1:8080/presentation/>. Navigation: arrows, `F` for fullscreen, `N` for notes. Presenter details are stored in `presentation/presenter.json` and in the closing slide’s HTML. See [presentation instructions](presentation/README.md).

Run the standalone ReAct loop without an agent framework:

~~~sh
python3 -m react_demo
~~~

This explicitly labelled fixture rehearses a tool call and observation using fictional order Z-1001. It uses only Python's standard library. With Ollama running and the Bielik model below downloaded, use the actual model:

~~~sh
python3 -m react_demo --mode local "Jaki jest status zamówienia Z-1001?"
~~~

The standalone ReAct demo uses Ollama and Bielik. The three ADK workflows also use the Basal decision server in local mode.

The loop has three explicit ReAct stages. `reason()` asks the model to select the next step from the task and observation history. The model returns JSON with `reason` (a short next-step summary), `action`, `args`, and `answer`. `act()` dispatches an allowlisted read-only tool and captures tool errors. `observe()` adds the actual result or error to the history so the next decision can use it, including correcting failed tool arguments. The CLI prints `Reason`, `Act`, and `Observe` as they run. A `finish` decision returns the answer, and a step limit bounds the number of model calls.

This JSON protocol keeps the loop independent of native tool-call parsers. The example is a mechanics demo over synthetic data; it does not authenticate customers. Slide 7 shows a shortened loop using the same functions, while `react_demo/core.py` includes the adapter, validation, and error handling.

## Platform and hardware assumptions

Current defaults are **Bielik 11B v3.2 Q4_K_M** through Ollama and **Basal 3.0 mini** through basal-engine 3.0.3. Identifiers are shared in `model_config.py`. The previous local setup was verified on macOS with Apple Silicon using Basal 2.0 mini and Bielik 11B v3.1. The updated dependencies and fixture workflows have been checked, but inference with the new weights still needs rehearsal on the event machine. Windows and Linux instructions follow the upstream runtime documentation and remain unverified here.

| Machine | Basal backend for local models | Project verification |
| --- | --- | --- |
| Mac with Apple Silicon, macOS 14 or later | MLX 8-bit, two-way reading with `--mlx-forward metal` | New weights need rehearsal |
| Linux x86-64 | CUDA on NVIDIA, or GGUF through Ollama on CPU or supported GPU | Instructions provided, untested |
| Windows x86-64 | CUDA on NVIDIA, or GGUF through Ollama on CPU or supported GPU | PowerShell instructions provided, untested |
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

The command above uses fixture mode by default. For real model calls, start Ollama and use `OPOLE_MODEL_MODE=local`. The original three workflows also require Basal; the [LLM-only variants](#llm-only-variants) run with Ollama alone. See the complete commands in [Local model mode](#local-model-mode).

The inspector records active and completed spans in a bounded, in-memory buffer. A server restart clears this live trace history. Session messages and artifacts use ADK's normal local storage. Example chips fill the input so you can edit them before sending.

## LLM-only variants

Each demo has an additional variant that uses Bielik for decisions and writing. The variants share the original data, policy rules and document generators. Each has a separate ADK application name and session history.

| Application | Native model-requested tools | Interface |
| --- | --- | --- |
| `complaints_llm_only` | `assess_complaint`, `forward_complaint` | [/meetup/complaints_llm_only](http://127.0.0.1:8000/meetup/complaints_llm_only) |
| `office_llm_only` | `select_office_case` | [/meetup/office_llm_only](http://127.0.0.1:8000/meetup/office_llm_only) |
| `jobs_llm_only` | `assess_skill_transfer` for ambiguous technology pairs | [/meetup/jobs_llm_only](http://127.0.0.1:8000/meetup/jobs_llm_only) |

Start Ollama and download Bielik as described in [Local model mode](#local-model-mode), then start the application. Basal can remain stopped when you use these three variants.

~~~sh
LITELLM_LOCAL_MODEL_COST_MAP=True OPOLE_MODEL_MODE=local \
  OLLAMA_API_BASE=http://127.0.0.1:11434 \
  uv run --locked python -m meetup_ui
~~~

Select a name ending in `_llm_only` in either interface. Restart the backend after updating the repository. The native ADK CLI also supports `uv run --locked adk run complaints_llm_only` and `uv run --locked adk run office_llm_only` with the same environment variables. Run the jobs variant in a terminal to save its three CVs, ranking and summary:

~~~sh
LITELLM_LOCAL_MODEL_COST_MAP=True OPOLE_MODEL_MODE=local \
  OLLAMA_API_BASE=http://127.0.0.1:11434 \
  uv run --locked python -m jobs_llm_only --replay
~~~

The jobs command writes to `.adk/jobs_llm_only` by default. Add `--source live --limit 3` to scan live listings. Its CV agents still run concurrently with a separate prompt for each accepted offer, and Bielik summarizes the complete run after all CV branches finish.

The complaint assessment returns levels from 0 to 3 and a `needs_review` flag. Its confidence is `null`, and its probability arrays are empty. Python checks the cost policy and sends ambiguous assessments to a consultant. The handoff tool validates every identifier, flag and the exact customer reply against session state. Repeated tool requests in one dispatch reuse the existing receipt. The office tool selects an allowed route or asks for clarification. The job tool can choose only candidate pairs supplied by Python; hard requirements and the 80% threshold remain code checks.

```mermaid
flowchart LR
  A[Customer and order] --> B[Bielik calls assess_complaint]
  B --> C[Python checks cost and policy]
  C --> D[Bielik drafts three sentences]
  D --> E[Bielik calls forward_complaint]
  E --> F[Demo receipt and customer reply]
```

```mermaid
flowchart LR
  A[Case description] --> B[Bielik calls select_office_case]
  B --> C{Allowed and clear route?}
  C -->|No| D[Clarification or manual selection]
  C -->|Yes| E[Blank DOCX and field collection]
  E --> F[Bielik formats the description]
  F --> G[Completed DOCX]
```

```mermaid
flowchart LR
  A[Scan offers] --> B[Validate requirements and hard gates]
  B --> C[Bielik calls assess_skill_transfer for ambiguous pairs]
  C --> D[Python calculates coverage and checks 80%]
  D --> E[Run a CV agent for each accepted offer in parallel]
  E --> F[Save separate CV documents]
  F --> G[Bielik summarizes the complete run]
```

Fixture mode runs the tools through ADK using scripted `FixtureToolModel` responses and prepared annotations. These events are marked `decision_source=fixture`; they involve no model inference or token usage. Local mode sends tool schemas to Bielik through LiteLLM and Ollama. ADK records the original `functionCall` and `functionResponse` events, model spans and tool spans. Each tool task retains its own tool-result history and allows at most four model calls. A missing or invalid tool result stops that decision; the workflow never falls back to Basal. [ADK function tools](https://adk.dev/tools-custom/function-tools/)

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

For a longer document, choose **Rozbudowane zgłoszenie** in Workflow Lab. The example describes several lighting and pavement defects, their chronology, observed effects, and requested actions. Reply with `Przy Wrocławskiej 18, obok przystanku.` when asked for the location. The complete input is stored under `usterka.additional_examples` in [office_cases.json](office/office_cases.json).

In local mode, Bielik receives the case description and collected form fields. Its prompt preserves the supplied facts and requests sections, separate paragraphs, and bullet lists for longer letters. The DOCX generator converts Markdown headings, bullets, and bold text into native Word formatting. The model has a 2,048-token output budget. A truncated or failed model response uses the complete original description. Fixture mode preserves that description and its paragraph breaks.

ADK lists the blank `wzor-*.docx` immediately and the completed `szkic-*.docx` after validation. Use `/wzor` to get another copy of the blank form, `/nowa` to start a new case, or `/sprawa informacja`, `/sprawa usterka` or `/sprawa sala` to choose a route explicitly. The `office_route` session state shows the routing result.

The inspector shows the individual workflow nodes and their traces. It marks field collection as finished when the collected values reach the drafting step, and marks the document as finished after artifact storage succeeds. A failed model draft uses the original description and records the model error in event metadata. A failed document save leaves the final field pending so the user can retry it.

## IT job search

The `jobs` demo uses ADK `Workflow` to run `ScanOffers`, `RankOffers`, the dynamic `tailor_cvs` node, and `SummarizeRun`. Every qualifying offer starts its own `TailorCv` agent through `ctx.run_node(..., use_sub_branch=True)`. The node awaits these calls together with `asyncio.gather`, then the final step summarizes the complete run. The CLI and web UI run the same workflow. In the web UI, select `jobs` and send any message. The CLI writes the ranking, all CVs, and `summary.txt` to `.adk/jobs/`.

The diagram shows the parallel CV stage followed by the summary. Fixture mode uses prepared requirements and skill matches, deterministic CV selection, and a factual summary. Local mode uses Bielik to extract live requirements, select evidence and skills for each offer, and summarize the run. Basal resolves uncertain skill matches within the same technology family.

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
    rank --> accepted{"Which offers meet the threshold<br/>and hard criteria?"}
    accepted -->|Each accepted offer| parallel["tailor_cvs starts a separate CV agent<br/>for each offer in parallel"]
    parallel --> cv1["TailorCv for offer 1<br/>private offer context and evidence"]
    parallel --> cv2["TailorCv for offer 2<br/>private offer context and evidence"]
    parallel --> cv3["TailorCv for offer 3<br/>private offer context and evidence"]
    cv1 --> join["Collect saved DOCX files<br/>and per-offer errors"]
    cv2 --> join
    cv3 --> join
    accepted -->|No qualifying offer| join
    join --> summary["SummarizeRun uses Bielik to summarize<br/>ranking, CVs and errors"]
```

~~~sh
uv run --locked python -m jobs --replay
~~~

The seven fixture offers produce three accepted results: 100%, 82%, and 80%. Results of 79%, 73%, and 55% stay below the threshold. The 88% offer is rejected because the candidate lacks the required commercial Java experience. Each accepted offer receives its own DOCX with a unique filename and the target role and company. The CV opens with the candidate's name, contact details, and a three-sentence professional summary stored in `candidate.json`. The remaining sections are **Posiadane umiejętności**, **Doświadczenie zawodowe**, and **Projekty**, using the relevant skills and selected entries. Compact spacing, Word headings, and bullet lists provide a conventional CV layout. All text comes from verified candidate facts.

`ranking.json` includes `job_cvs`, `job_cv_errors`, and `job_summary` alongside the ranking. Every CV records its offer ID, company, selected evidence and skills, and selection source. The UI provides a separate download for each DOCX and shows the final summary. Model failure uses verified rule-based CV selection or a factual summary. A document-save failure is reported separately while the other documents remain available.

The CLI remembers assessed listing IDs for each source in `seen.sqlite3`. Accepted offers whose CV could not be saved remain retryable. Run without `--replay` to process listings that still need work. Use `--out` to keep runs in separate folders.

The workflow sends CV requests concurrently. Configure Ollama to process three requests for the model concurrently by starting its server with `OLLAMA_NUM_PARALLEL=3 ollama serve` in Bash or Zsh. In PowerShell, set `$env:OLLAMA_NUM_PARALLEL = "3"` before `ollama serve`. Apply this setting to the Ollama server process and restart it if it is already running. For the macOS desktop app, use `launchctl setenv OLLAMA_NUM_PARALLEL "3"` and restart the app. Parallel inference requires additional model-context memory. [Ollama concurrency and server settings](https://docs.ollama.com/faq#how-does-ollama-handle-concurrent-requests)

## Traces and model usage

Run a workflow in local mode and open the same session in ADK Web. In Traces, select the Bielik model call to inspect `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`. Its original event content, ID, and `usageMetadata` are preserved so ADK Web can display the intermediate model response and connect it to the trace. The raw response is also available under `customMetadata.model_response`. Workflow Lab hides events marked `customMetadata.internal_model` from its conversation and shows the composed workflow reply; its inspector retains the complete events.

The model location does not determine whether tracing works: local Bielik calls through LiteLLM produce `generate_content` spans. Native model-requested tool calls require an `LlmAgent` with tools. The original three workflows use Python to control routing, document creation, and other operations. The original complaint workflow explicitly dispatches `forward_complaint` and records its FunctionTool events and span. The `_llm_only` variants equip Bielik with native ADK tools for decisions and complaint dispatch. The standalone ReAct demo uses its own JSON protocol and terminal output independently of ADK Web.

Basal calls appear as `basal.decide` spans. Their attributes include the loaded model, request, answers, `basal.duration_ms` for the whole call, and the server's original `basal.usage`. Token counts reported by the server appear under the same `gen_ai.usage.*` attributes. A reported output count of zero is valid for a decision model. Missing counts remain unknown. Failed calls retain timing, HTTP status when available, and error type.

Fixture mode and customer selection commands perform no model inference. Model statistics appear on new local-mode runs after restarting ADK with the updated code.

The Traces view groups model spans beneath the workflow response using its `invocationId`. Workflow events and model events carry the same invocation ID. Trace spans are held in the running ADK server's memory, so after a server restart, send a new message to record a fresh trace for the session.

## Local model mode

The original three workflows use both Ollama and Basal. The `_llm_only` variants use Ollama; follow their [startup instructions](#llm-only-variants) and skip the Basal server steps below. Each Basal command serves the decision API on port 18081, the default in the original workflows. Basal 3.0 uses the distribution `basal-engine`, replacing `basal`. Use `uv sync --locked` for the migration so the old distribution is removed before the new one is installed. [Upstream migration guide](https://github.com/rkinas/basal/blob/v3.0.3/docs/UPGRADING.md)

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

Wait for both model servers to be ready, then start Workflow Lab and ADK together in a separate terminal from the repository root.

**macOS or Linux, Bash or Zsh**

~~~sh
LITELLM_LOCAL_MODEL_COST_MAP=True OPOLE_MODEL_MODE=local \
  OPOLE_BASAL_URL=http://127.0.0.1:18081 OLLAMA_API_BASE=http://127.0.0.1:11434 \
  uv run --locked python -m meetup_ui
~~~

**Windows, PowerShell**

~~~powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP = "True"
$env:OPOLE_MODEL_MODE = "local"
$env:OPOLE_BASAL_URL = "http://127.0.0.1:18081"
$env:OLLAMA_API_BASE = "http://127.0.0.1:11434"
uv run --locked python -m meetup_ui
~~~

Open [Workflow Lab](http://127.0.0.1:8000/meetup). The native ADK interface is available at [ADK Web](http://127.0.0.1:8000/dev-ui/). Keep both model servers and the application running in their terminals. The application uses port 8000 by default; add `--port 8002` if another server is using it.

To run the native ADK server on its own, use `uv run --locked adk web .` with the same environment variables. This starts ADK without the custom Workflow Lab interface.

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
