# ple-build-agent

A tool-calling agent harness for the Google **Physical Engineering's Last Exam (PLE)** competition.
It is derived from the official `custom-openai` sample harness in
[`google-research/ple`](https://github.com/google-research/ple) (Apache-2.0) and is submitted for
`google-cloud/gemini-3.8-flash`.

## Repository layout

| File | Purpose |
|---|---|
| `submission.yaml` | Entry declaration: `model_api: google-cloud/gemini-3.8-flash`, install and serve commands |
| `serve.py` | Agent loop: tool definitions, streaming model calls, context compaction, deadline handling |
| `taskbridge.py` | PLE WebSocket protocol (task session, exec/read/write/http tools, MCP client) |
| `requirements.txt` | Pinned `openai` and `websockets` dependencies |
| `LICENSE` | Apache-2.0 |
| `artifacts/` | Dev-set outputs exported by `eval/run.py` plus `manifest.json` |

## How it works

`serve.py` starts a WebSocket server on `0.0.0.0:$PORT`. For each task session it exposes four
container tools (`bash`, `read_file`, `write_file` with append, `edit_file`) and, when a task
provides MCP servers, either surfaces their tools directly as function tools or exposes
`mcp_find` / `mcp_call` for large catalogs. Every model call is streamed; provider specific fields
(Gemini thought signatures, Claude signed thinking blocks) are preserved across turns. Tool
outputs are truncated head/tail, and long conversations are compacted by trimming old tool
outputs and then summarizing older turns. Near the task deadline the harness interrupts the stream
and asks the model for a final summary, which becomes the `done` frame's `final_message`.

The model endpoint and credentials come from the evaluator's environment (`MODEL_BASE_URL`,
`MODEL_API_KEY`, `MODEL_NAME`, plus provider-native variables); no keys live in the repository.

## Local development run

The competition only accepts `google-cloud/<id>` entries. For local runs without a Vertex AI
project, this repository used a small local OpenAI-compatible proxy (`tools/ple_proxy.py` in the
project workspace, not part of the submission) that serves the declared model name on a personal
model endpoint and sets `MODEL_PROXY_URL` / `MODEL_PROXY_KEY`:

```bash
uv run python -m kit check ../entry --env-file ../local.env
uv run python eval/run.py ../entry --env-file ../local.env
```

Dev-set artifacts in `artifacts/` were generated with a local open-weight model
(Qwen3-14B-AWQ served by vLLM) behind that proxy, and the LLM judge for rubric tasks was the same
local model; `submission.yaml` remained set to `google-cloud/gemini-3.8-flash` throughout.

## License

Apache License 2.0 — see `LICENSE`.
