# ple-build-agent

Engineering task harness for [Physical-Engineering’s Last Exam](https://www.kaggle.com/competitions/physical-engineerings-last-exam). The starting point was the [custom-openai sample](https://github.com/google-research/ple/tree/main/sample_submissions/custom-openai). The harness and its task bridge use the Apache License 2.0.

## Execution

`submission.yaml` selects `google-cloud/gemini-3.8-flash` for evaluation. The evaluator starts `serve.py` on `$PORT` with its own model endpoint and credentials. `harness.py` is an equivalent entry point. `taskbridge.py` relays file reads, writes, commands and the task's MCP calls through the evaluator. No other model, web tool or external service is needed.

1. The agent inventories the project directory and reads the requested opening text. If that file repeats the brief byte for byte, the harness records the match. With a complete inventory it can spend the freed space on up to two relevant text records such as a change notice or schedule. Excerpts and first-column identifiers retain line references. The solver must verify dates, coverage and quantities against the originals. For a small set of drawings it can attach the sheets before the first model call. `record_reader.py` returns excerpts with page, line, paragraph or cell references. PDF text extraction uses Poppler when present. Spreadsheet formula caches can be stale.
2. `workflow.py` groups tool failures by cause, retains the most recent drawing batches and identifies likely delivery paths from the brief. Image inputs follow the corresponding group of tool results. Context compaction keeps the original brief and recent observations.
3. For spatial tasks, `geometry.py` checks axis-aligned boxes in millimetres. It lists intersections, disconnected components and gaps along target segments. The solver needs to extract the boxes in a common coordinate frame. Round or sloped parts may occupy only a fraction of their envelope. Verify ports and exact geometry independently.
4. For a single output ZIP, `archive_plan.py` infers required member paths from the brief. Optional items, alternatives and unresolved patterns get reminders. The brief takes precedence. `deliverables.py` checks paths, selected nested formats and starter files up to 8 MiB. It can flag a missing member or wrong archive root and prompt up to two repairs. A structural check does not establish engineering validity. Directory checks examine Office files and list other files. Legacy Office formats receive a signature check only. When a brief specifies a document name without a path, confirm the destination in the project records. For service actions, read back the identifier and status separately. A local document cannot certify a remote change.
5. For delimited files in a package, `table_contract.py` extracts column names, row counts, row markers and explicit lists of alternatives. It relaxes header matching only when the brief gives a convention. A warning calls for review against the source. Conditional verdicts still require calculation. After three identical command failures within eight local actions the harness suggests a diagnostic. The command still runs each time.
6. The optional `check_tables` tool compares counts, sums or sums of products. Supply two entries in `tables`, each with a path, exact keys and optional value fields. It accepts CSV, TSV, XLSX and XLSM, including individual ZIP members. Match units on both sides. Spreadsheet formulas use stored results. Blank keys, missing numeric inputs or incompatible units require investigation. Matching totals can conceal offsetting errors.

7. After half the working time has elapsed, the next batch of tool calls can trigger one read-only delivery check. The agent skips it if a repair has begun, the batch already checked delivery, no path is known or at most a minute remains before wrap-up. Failures appear before the next ordinary response. This leaves both final repair attempts available. An interrupted wrap-up keeps an existing answer draft when available. Text accompanying a tool call or a requested repair remains provisional.

8. Some briefs give both a project directory and an absolute delivery path inside it. When the opening statement identifies a single nested directory and the physical path agrees, file tools resolve relative names there. Each shell command starts there too. Absolute paths stay unchanged. If the directory later becomes unavailable, the shell stops before running the command.

9. For an explicit project directory with a fixed list of files at the ZIP root, `pack_delivery` takes one relative source directory. Use `.` for files at the project root. It copies the listed files, reopens the new archive to compare bytes and runs the delivery check. Refresh it after changing any source file. A first package can still fail the structural check. When refreshing an existing archive the tool checks the proposed ZIP before replacing the previous copy. The tool refuses empty or missing sources, links and incompatible existing ZIP layouts. It does not resolve alternate filenames, decide which design to submit or supply missing content.

10. When the package list also specifies a CSV or TSV header, `write_table` accepts data rows as arrays of strings in the displayed order. It supplies the header, quotes fields, parses the result back and applies the same structural checks used on the ZIP. A validation error leaves the source untouched. Full text writes and edits to those table names receive a review after saving. Appends, shell commands and edits through other applications do not trigger this review. Check the source quantities and marker columns before using `pack_delivery`. A companion marker can be present in the wrong column.

11. For millimetre IFC4 briefs specifying IfcOpenShell 0.8.4, the first message includes an API example for project setup, placement in SI units and a check on the reopened file. It leaves the choice of elements, geometry, orientation and identifiers to the solver. Selected Python exceptions prompt a correction in the saved script. A clean schema check leaves coverage, clearances and actual routing to verify.

12. For new standalone Word reports, use `write_report` with a local destination, title and complete body. Each line is a paragraph. Start a heading with `## ` and separate table cells with tabs. A table needs a header and at least one data row. Reopen the document with `inspect_records` and verify the entries against the calculations and cited records. The writer checks the packaged text and only revises its own unchanged drafts. It cannot sign, fill in existing forms or file a document in another system. Use the applicable project tools for those steps.

13. The bash tool checks a limited set of literal text redirects to binary formats before dispatch. Use the appropriate document or archive tool instead. Dynamic paths, complex pipelines and arbitrary scripts still require inspection.

14. For a constraint register, use `check_register` on a CSV, TSV, XLSX or XLSM file. For an archived table supply the ZIP path and `member`. Specify the sheet and header row when needed. The check reports missing fields, repeated entries and different numerical values under the same document, clause, scope, units and context. Optional `references` are document and clause pairs from the calculation or memo. A match only confirms that the pair appears in the register. Verify the original wording, effective revision, unit conversions and scope against the source documents.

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
