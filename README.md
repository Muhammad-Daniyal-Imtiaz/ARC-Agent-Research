# Agentic Requirement Compiler (ARC)

<p align="center">
  ARC treats requirements as compilable artifacts rather than loose prompt context.
  It turns structured requirement trees into interfaces, tests, code, and an auditable execution trail.
</p>

<p align="center">
  <a href="#news">News</a> &middot;
  <a href="#what-arc-does">Pipeline</a> &middot;
  <a href="#getting-started">Getting Started</a> &middot;
  <a href="#visualization">ARC-Bench</a>
</p>

[![License: MIT](https://img.shields.io/badge/License-MIT-0f172a.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-2563eb.svg)](#getting-started)
[![CLI](https://img.shields.io/badge/Interface-CLI-16a34a.svg)](#cli-usage)
[![Status](https://img.shields.io/badge/Status-Active%20Build-9333ea.svg)](#news)

> Instead of asking an LLM to "write an app" from a long prompt, ARC compiles structured requirements through staged agents, test-first generation, and explicit traceability.

## News &#x2728;

- <font color="#93b071"><strong>2026-06-25 &middot; Accepted</strong></font> The paper <em>Compiling Large Multi-Modal Requirement Documents into Runnable Software Systems: From an Agentic Test-Driven Perspective</em> was accepted to ISSTA 2026.
- <font color="#93b071"><strong>2026-07-06 &middot; Released</strong></font> Open-sourced ARC CLI v1 and published the WeChat article: [Agentic Requirement Compilation: Turning Requirements into Source Code](https://mp.weixin.qq.com/s/AQSjEMdhEZZRetgQyVclGw)
- <font color="#598f91"><strong>In progress</strong></font> Integrating ARC into the visual web experience for a more interactive development workflow.
- <font color="#939ca3"><strong>Planned</strong></font> Extend ARC into a VS Code plugin so requirement compilation fits directly into day-to-day coding.

## Replication Benchmark (ARC-Bench)

The performance of ARC can be validated on [ARC-Bench](https://github.com/code-philia/arc-bench), which consists of a number of applications, their requirements, corresponding validation tests, and reference behavior (via web domain address).


## Why ARC

Most AI coding workflows are still prompt-centric. A model reads a large requirement document, tries to infer structure implicitly, and produces code in one or a few broad passes.

ARC takes a compiler-oriented view instead:

- Requirements are not just context. They are the source program.
- Tests are not just verification. They are executable constraints.
- Traceability is not optional metadata. It is part of the system contract.

In practice, ARC models requirements as a structured graph, compiles them through multiple agent stages, and records how each requirement node maps to interfaces, tests, code, and commits.

## What ARC Does

ARC is designed as a requirement-to-system compiler with a staged pipeline:

| Stage | What ARC does |
| --- | --- |
| **Structured requirement modeling** | Consumes a hierarchical requirement tree with dependencies, scenarios, and optional multimodal references such as screenshots or design assets. |
| **Global database preparation** | Analyzes the complete requirement tree into validated JSON table and bootstrap records; deterministically generates database code and initializes SQLite before any node design or TDD. |
| **Node design** | Improves existing frontend pages/components and wires real client requests, then materializes node-owned backend call skeletons with API/FUNC/DB operation contracts. UI is not modeled as interface nodes. |
| **Test-first generation** | Produces unit, integration, and end-to-end tests from requirement scenarios before implementation. |
| **Traceability by default** | Records the requirement-to-interface-to-test-to-code chain instead of treating generation as a black box. |

## Getting Started

Use the following setup as a practical baseline. The installation example below uses `uv`.

### Requirements

- [Python 3.11+](https://www.python.org/downloads/)
- A virtual environment and package manager such as [`uv`](https://docs.astral.sh/uv/getting-started/installation/)
- An OpenAI-compatible API endpoint and model

Additional requirements for web generation:
- [Node.js 20+](https://nodejs.org/en/download) with [`pnpm`](https://pnpm.io/installation)

Additional requirements for Android generation:
- [JDK 21](https://adoptium.net/temurin/releases/)
- [Android SDK / Android Studio](https://developer.android.com/studio) with `platforms;android-34` and `build-tools;34.0.0`

### Installation

```bash
# Clone the repository and its template submodule
git clone --recurse-submodules https://github.com/code-philia/agentic-requirement-compiler.git
cd agentic-requirement-compiler

# Initialize and update submodules if you didn't use --recurse-submodules
git submodule update --init --recursive

# Create and activate virtual environment
uv venv
source .venv/bin/activate  # On Linux/macOS
# .venv\Scripts\Activate.ps1  # On Windows PowerShell

# Install ARC
uv pip install -e .
```

After installation, the `arc` command will be available in your virtual environment.

**Verify installation:**
```bash
arc --version
arc --help
```

### Configuration

**Quick setup (recommended):**

```bash
arc config
```

This will interactively prompt you for required configuration values and create/update `.env`.

**Manual setup:**

Copy `.env_example` to `.env` and fill in your API credentials:

```bash
cp .env_example .env
```

Edit `.env` with your configuration:

```bash
# Required
OPENAI_API_KEY=sk-your-api-key-here
OPENAI_BASE_URL=https://api.openai.com/v1
MODEL=gpt-5.5
ARC_OPENAI_API_MODE=chat_completions

# Optional: Visual analysis
VISUAL_API_KEY=
VISUAL_BASE_URL=
VISUAL_MODEL=

# Optional: Debug mode
ARC_DEBUG=0

# Optional: model request watchdog (defaults shown)
ARC_MODEL_TIMEOUT_SECONDS=600
ARC_MODEL_IDLE_TIMEOUT_SECONDS=300
ARC_MODEL_TOTAL_TIMEOUT_SECONDS=
ARC_MODEL_MAX_RETRIES=3

# Optional: auto-install missing Playwright browsers before E2E (default: 1)
ARC_PLAYWRIGHT_AUTO_INSTALL=1
```

**Validate configuration:**
```bash
arc doctor
```

### Input: Requirement Model

ARC consumes a hierarchical requirement tree with `FOLDER` and `ATOMIC` nodes, dependency links, and executable scenarios. See [example/](example/) for complete examples.

At minimum, ARC expects:

- `requirements.yaml`
- optional assets such as `reference/...`

Conceptually, ARC produces three layers of output:

- **Runnable system**: the generated web or Android project
- **Execution memory**: queue state, debug logs, and intermediate compiler artifacts
- **Audit trail**: traceability records and git history that explain how requirements became code

This is one of the main differences between ARC and prompt-only code generation: the result is not just an output directory, but a recoverable compilation process.


### CLI Usage

ARC expects a requirement directory containing `requirements.yaml`.

Minimal input layout:

```text
my-requirement-dir
|-- requirements.yaml
`-- reference/
    `-- homepage.png
```

**Basic usage:**

```bash
arc compile /path/to/my-requirement-dir -o workspace/output
```

**With options:**

```bash
arc compile example/ticketbooking-demo -o workspace/demo \
  --type web \
  --port 3301 \
  --clean
```

#### Available Commands

- **`arc compile`** - Compile requirements into a working application
- **`arc config`** - Configure ARC interactively (create/update .env)
- **`arc doctor`** - Check configuration and environment health

Run `arc --help` or `arc compile --help` for detailed usage.

#### Main Arguments

| Argument | Description |
| --- | --- |
| `requirement_path` | Requirement directory containing `requirements.yaml` |
| `-o, --output-dir` | Output workspace directory (required) |
| `-t, --type` | Application type: `web`, `android`, or `cli` (default: `web`) |
| `--port` | Backend port for web applications (default: 3301) |
| `--clean` | Remove existing output directory before compilation |
| `--resume` | Resume from saved compilation queue |
| `--retry-failed` | Retry all failed nodes (requires `--resume`) |
| `--retry NODE_ID...` | Retry specific node IDs (requires `--resume`) |


#### Model API mode

ARC supports two OpenAI-compatible API modes, configured via `ARC_OPENAI_API_MODE` in `.env`:

- `chat_completions` (default) - Uses `/v1/chat/completions` endpoint, most compatible
- `responses` - Uses `/v1/responses` endpoint for models that support it

Set this in your `.env` file (see Configuration section above).

#### Model request watchdog

Every model call is bounded so a stalled provider cannot silently hang a compilation stage:

- `ARC_MODEL_TIMEOUT_SECONDS` (default `600`) limits one transport attempt.
- `ARC_MODEL_IDLE_TIMEOUT_SECONDS` (default `300`, `0` disables) cancels an attempt that returns no response headers or no stream data for that long. A stream that is still producing tokens keeps running until the per-attempt timeout, so a slow-but-live answer is never truncated just because it is long.
- `ARC_MODEL_TOTAL_TIMEOUT_SECONDS` (optional) limits the whole request, retries included. When unset it is derived from the attempt policy (`attempts x per-attempt + backoff`, e.g. `4 x 600s`), so every allowed attempt gets a full window.
- `ARC_MODEL_MAX_RETRIES` (default `3`) controls retries after the first attempt for timeout, connection, `429` and `5xx` failures.
- `ARC_MODEL_RETRY_BACKOFF_SECONDS` / `ARC_MODEL_RETRY_BACKOFF_MAX_SECONDS` (defaults `2` / `30`) control backoff.

Every attempt opens a new client and a new connection. A request cancelled by the watchdog can leave a half-open keep-alive socket behind; reusing it makes the next retry hang for its whole timeout instead of reaching a healthy backend.

Chat-completion requests are streamed and reassembled locally (`stream=True` + `include_usage`). A non-streamed response must arrive as one body after the whole generation: the gateway keeps billing while the client connection stays silent, and multi-minute write batches never reach the client. Streaming lets long generations arrive token by token and logs the first-token latency.

In this gateway the failure mode is binary: an attempt either starts delivering quickly or never delivers at all, while the provider still bills the generated tokens. Successful attempts observed here finished within 236 s; stalled attempts stayed silent until the watchdog fired. The idle watchdog therefore costs a stalled worker ~5 minutes instead of a full per-attempt window, and the retry lands on a new connection.

When a DESIGN model request exhausts its transport budget, the DESIGN call is retried (after a short backoff) with the next of its three allowed calls instead of aborting the whole compilation.

Each start, retry and terminal failure is written to the workspace `.arc/debug.log` under the `[Model]` tag, including elapsed time and the timeout/retry settings in effect.

#### E2E preflight

Before an E2E run, ARC verifies that `@playwright/test` and the Chromium browsers are installed. Missing browsers are installed automatically unless `ARC_PLAYWRIGHT_AUTO_INSTALL=0`; failures report the missing browser paths and the exact remediation command instead of looping through code-repair rounds.


## Visualization

If you want a visual execution workflow with progress tracking and result visualization, use **ARC-Bench**: [arc-bench.com](http://arc-bench.com). Package and upload your custom version:

1. Copy the contents of `src/` into your submission bundle root
2. Keep `main.py` at the bundle root
3. Zip the bundle
4. Upload to ARC-Bench as a custom agent

ARC-Bench provides the container runtime, workspace lifecycle, event streaming, and visualization layer. ARC performs the actual requirement-to-project compilation inside that environment.

## Positioning

ARC is not trying to be a generic chat wrapper around an LLM.  
It is an attempt to make AI software generation more **structured**, **test-constrained**, and **inspectable**.

If you care about:

- turning requirement documents into working systems,
- making agent execution auditable,
- connecting tests directly to requirement intent,
- and keeping generated code understandable after the run,

then ARC is the right abstraction to explore.

## Research Context

ARC is also a research-driven system. It reflects a broader idea:

> software generation becomes more reliable when requirements are structured, tests are generated before implementation, and every transformation step remains inspectable.

That is the technical direction behind ARC's requirement graph modeling, test-first workflow, and traceability design. See  https://arxiv.org/abs/2602.13723

#### Citation

```bibtex
@article{kong2026arc,
  author    = {Weiyu Kong and Yun Lin and Xiwen Teoh and Duc-Minh Nguyen and Ruofei Ren and Jiaxin Chang and Haoxu Hu and Haoyu Chen},
  title     = {Compiling Large Multi-Modal Requirement Documents into Runnable Software Systems: From an Agentic Test-Driven Perspective},
  booktitle = {Proceedings of the ACM SIGSOFT International Symposium on Software Testing and Analysis},
  year      = {2026},
  series    = {ISSTA}
}
```

The data reported in the paper comes from an earlier implementation whose workflow was built on Trae Agent. Due to difficulties with its installation and use, this repository has since switched to a minimal agent developed.

## Contact

For questions about ARC or the accompanying research, please contact Yun Lin at <lin_yun@sjtu.edu.cn> or Weiyu Kong at <kwy160034@sjtu.edu.cn>.

## Contributing

ARC is currently best understood as a set of ideas and a framework for requirement-driven software generation.
You are welcome to build on top of it by integrating your own tools, skills, workflows, or even foundation agents.

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to open an issue or submit a pull request.

If you want to join the community, you are also welcome to join the ARC WeChat group for updates, discussion, and collaboration. 🎉

<p align="center">
  <img src="assets/qr.jpg" alt="ARC WeChat Group QR Code" width="300" />
</p>

<p align="center">
  Welcome to contribute and build ARC together ✨🤝
</p>

## License

Distributed under the MIT License. See [LICENSE](LICENSE).
