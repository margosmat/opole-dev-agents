# Opole Dev Agents

Local Google ADK demos for the meetup **Workflow agentowe z użyciem modeli decyzyjnych i LLM**. See the [implementation plan](PLAN.md) for the architecture and rehearsal sequence.

## Platform and hardware assumptions

The local model setup was tested on **macOS with Apple Silicon**, using Python 3.12, Basal 2.0 mini through MLX, and Bielik 11B v3.1 Q4_K_M through Ollama. Windows and Linux instructions below follow the model runtime documentation and still need verification on those systems.

| Machine | Basal backend for local models | Project verification |
| --- | --- | --- |
| Mac with Apple Silicon, macOS 14 or later | MLX with the MLX-8bit model | Tested |
| Linux x86-64 | PyTorch on CPU, with the standard model | Instructions provided, untested |
| Windows x86-64 | PyTorch on CPU, with the standard model | PowerShell instructions provided, untested |
| Intel Mac or Windows ARM | Requires dependency and runtime adaptation | The current lockfile lacks PyTorch wheels for these platforms |

Fixture mode uses prepared data and drafts and runs without model servers or a GPU. Start there to verify the workflows. The common installation still includes Basal and PyTorch, so the platform restrictions of those dependencies apply to the initial sync as well. The MLX dependencies are selected only on Apple Silicon by Basal's package metadata.

Full local mode needs memory for both models, their context, and the operating system. Bielik's selected weights alone occupy about 6.7 GB. Allow additional disk space for Basal, Python dependencies, and caches. Download size is separate from runtime RAM or VRAM usage. CPU inference can be slow, so check the response time on your machine before the meetup. [Bielik GGUF model](https://huggingface.co/speakleash/Bielik-11B-v3.1-Instruct-GGUF)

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

## Complaints

Select `complaints` in ADK Web. Fixture decisions come from `complaints/data/scenarios.json`. The `complaint_triage` session state records the source, selected levels, confidence, cost estimate, and policy rule.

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

## Public office

Select `office` in ADK Web. Send an opening message and answer each prompt in a separate turn.

| Opening message | Follow-up answers in order |
| --- | --- |
| Chcę się dowiedzieć, ile miasto wydało na remont rynku. | `rok 2025`, then `anna@example.com` |
| Latarnia przy przejściu na Wrocławskiej nie działa. | `Przy Wrocławskiej 18, obok przystanku.` |
| Potrzebujemy sali na spotkanie koła szachowego. | `2026-12-04 18:00`, then `18` |

ADK lists the blank `wzor-*.docx` immediately and the completed `szkic-*.docx` after validation. Use `/wzor` to get another copy of the blank form, `/nowa` to start a new case, or `/sprawa informacja`, `/sprawa usterka` or `/sprawa sala` to choose a route explicitly. The `office_route` session state shows the routing result.

## IT job search

The `jobs` agent runs the same ADK sequence from the CLI or from the web UI. In the web UI, select `jobs` and send any message. The CLI writes the ranking and the CV to `.adk/jobs/`.

~~~sh
uv run --locked python -m jobs --replay
~~~

The expected results are 82% and 80% accepted, 79% below the threshold, and 88% rejected because the candidate lacks the required commercial Java experience. `ranking.json` lists requirement weights, coverage, and candidate evidence IDs. The CV uses verified entries corresponding to the evidence selected for the best offer.

The CLI remembers assessed listing IDs for each source in `seen.sqlite3`. Run without `--replay` to process only listings it has yet to assess. Use `--out` to keep runs in separate folders.

## Traces and model usage

Run a workflow in local mode and open its session in ADK Web. In Traces, select the Bielik model call to inspect `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`. Its original event is saved in the session with `usageMetadata`. The raw model response is available under `customMetadata.model_response` while the conversation displays the composed workflow reply.

Basal calls appear as `basal.decide` spans. Their attributes include the loaded model, request, answers, `basal.duration_ms` for the whole call, and the server's original `basal.usage`. Token counts reported by the server appear under the same `gen_ai.usage.*` attributes. A reported output count of zero is valid for a decision model. Missing counts remain unknown. Failed calls retain timing, HTTP status when available, and error type.

Fixture mode and customer selection commands perform no model inference. Model statistics appear on new local-mode runs after restarting ADK with the updated code.

The Traces view groups model spans beneath the workflow response using its `invocationId`. Workflow events and model events carry the same invocation ID. Trace spans are held in the running ADK server's memory, so after a server restart, send a new message to record a fresh trace for the session.

## Local model mode

Choose the Basal command for your platform below. Each backend serves the same decision API on port 18081. The CPU variants use the standard Basal mini weights. The Apple Silicon variant uses the MLX weights. [Basal installation and backends](https://github.com/rkinas/basal/blob/v2.8.1/docs/INSTALL.md)

Start Ollama in one terminal. If Ollama is already running through its desktop app, continue to downloading Bielik.

~~~sh
ollama serve
~~~

Download Bielik in another terminal.

~~~sh
ollama pull hf.co/speakleash/Bielik-11B-v3.1-Instruct-GGUF:Q4_K_M
~~~

Start Basal in a separate terminal. Its model weights are downloaded on the first run and cached under `.adk/huggingface/`.

**macOS with Apple Silicon, Bash or Zsh**

~~~sh
HF_HOME="$PWD/.adk/huggingface" uv run --locked basal-serve \
  --model Remek/basal-2.0-mini-MLX-8bit --mode mlx --host 127.0.0.1 --port 18081
~~~

**Linux x86-64, Bash, CPU**

~~~sh
HF_HOME="$PWD/.adk/huggingface" uv run --locked basal-serve \
  --model Remek/basal-2.0-mini --mode eager --device cpu --host 127.0.0.1 --port 18081
~~~

**Windows x86-64, PowerShell, CPU**

~~~powershell
$env:HF_HOME = Join-Path $PWD ".adk/huggingface"
uv run --locked basal-serve --model Remek/basal-2.0-mini --mode eager --device cpu --host 127.0.0.1 --port 18081
~~~

These CPU commands avoid a CUDA driver prerequisite for Basal inference. GPU acceleration on Linux or Windows needs a compatible PyTorch build and GPU drivers. Follow the Basal installation guide for that configuration, accounting for the PyTorch version in this project's lockfile. Ollama selects its supported acceleration independently.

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

Use `OPOLE_BASAL_URL` to override the decision server URL and `OPOLE_OLLAMA_MODEL` to select an installed Ollama model tag. Basal scores complaints, selects office routes, and assesses ambiguous technology pairs. Bielik drafts the complaint acknowledgment and Python appends the next step from the policy. Bielik also drafts office descriptions, extracts requirements from live listings, and selects CV evidence.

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
