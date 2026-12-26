# ple-build-agent

Engineering task harness for [Physical-Engineering’s Last Exam](https://www.kaggle.com/competitions/physical-engineerings-last-exam). The starting point was the [custom-openai sample](https://github.com/google-research/ple/tree/main/sample_submissions/custom-openai). The harness and its task bridge use the Apache License 2.0.

## Execution

`submission.yaml` selects `google-cloud/gemini-3.8-flash` for evaluation. The evaluator starts `serve.py` on `$PORT` with its own model endpoint and credentials. `harness.py` is an equivalent entry point. `taskbridge.py` relays file reads, writes, commands and the task's MCP calls through the evaluator. No other model, web tool or external service is needed.

1. The agent inventories the project directory. If the brief explicitly calls for an opening text record, the agent looks for that record first. For a small set of drawings it can attach the sheets before the first model call. `record_reader.py` returns excerpts with page, line, paragraph or cell references. PDF text extraction uses Poppler when present. Spreadsheet formula caches can be stale.
2. `workflow.py` groups tool failures by cause, retains the most recent drawing batches and identifies likely delivery paths from the brief. Image inputs follow the corresponding group of tool results. Context compaction keeps the original brief and recent observations.
3. The agent writes and tests deliverables in the task container. `deliverables.py` guards direct text writes to binary formats. It checks paths, package structure, ZIP contents, selected signatures and syntax. For detected output files up to 8 MiB present at startup, it also flags unchanged contents. Failed checks can trigger up to two review prompts. Engineering validity still depends on the calculations and evidence. Remote records may require separate MCP verification.

## Reproduction

The [competition kit](https://github.com/google-research/ple) provides the WebSocket evaluator, Docker build and development tasks. Run from the kit checkout with dependencies installed and a separate working copy of this repository. Use an authorized endpoint serving the declared model and configure the actual judge. Keep local configuration outside the checkout.

```bash
uv run python -m kit validate ../entry
uv run python -m kit build ../entry
uv run python eval/run.py ../entry --env-file ../evaluation.env --trials 1
uv run python -m kit artifacts ../entry
uv run python -m kit check ../entry --env-file ../evaluation.env
```

Only export artifacts from the run being reported. For exploratory trials use `--no-export` and a new `--out` directory. A release needs the unpacked kit export with its original manifest and the corresponding code. A successful build alone establishes neither submission readiness nor a score.
