# Results

## 1. Evaluation

Output of `python3 scripts/run_test_questions.py`, from `SUMMARY` to the end, with all five MCP servers on and the Langfuse plugin in `opencode.jsonc`. This was the first full evaluation run after the plugin was added; every question in it is traced in section 2.

```
SUMMARY
======================================================================

[PASS] Q1: Why is MAX_FIELD_LENGTH set to 240 in csvcheck/validators.py?
  session: ses_d60e00101ffeA53oxsyGGAt6Cs  cost: $0.0947  latency: 93.1s  tool calls: 12
  called submit_answer: True
  tool_calls  scenario hints=['codebase', 'design_doc', 'git_history', 'web']  actual=['codebase', 'design_doc', 'git_history', 'web']  ok
  escalate    expected=no  actual=no  ok

[PASS] Q2: Why doesn't check_row in csvcheck/validators.py validate for ill-formatted columns, only emptiness and field length?
  session: ses_d60de8ea3ffeq6TdWxQgq5Kcv2  cost: $0.2406  latency: 168.6s  tool calls: 21
  called submit_answer: True
  tool_calls  scenario hints=['codebase', 'design_doc', 'git_history']  actual=['codebase', 'design_doc', 'git_history']  ok
  escalate    expected=yes  actual=yes  ok

[PASS] Q3: Why is MAX_ROWS capped at 500000 in csvcheck/reader.py?
  session: ses_d60dbf4e2ffebxrIDQzS4aZ8gC  cost: $0.0433  latency: 42.2s  tool calls: 6
  called submit_answer: True
  tool_calls  scenario hints=['codebase', 'git_history']  actual=['codebase', 'design_doc', 'git_history']  ok
  note: also used ['design_doc'], beyond what this question requires
  escalate    expected=no  actual=no  ok

======================================================================
METRICS
======================================================================
pass rate: 3/3
submit_answer called: 100%
required evidence covered: 100%
over-fetched (used more than required): 1
gate rejections before success: 0
total cost: $0.3786  total tokens: 88125
escalation precision: 100%  recall: 100%
answers citing a source type they never retrieved: 0

Full results (including exported sessions) saved to .logs/test_runs/run_2026-12-22T19-05-12Z.json
```

## 2. Langfuse traces

The traces of the run in section 1. Each trace's `attributes.session.id`, in the Metadata panel, matches the `session:` line for that question above.

The cost and tokens in a trace header are a little lower than the eval's numbers for the same question (Q1: $0.0935 and 22,652 tokens in the trace, $0.0947 and 23,198 in the eval). The eval reads OpenCode's session totals, which also count one small call OpenCode makes to title the session. The trace shows only the agent's own steps, and its numbers equal the sum of those steps exactly.

### Q1

![Q1 trace](screenshots/q1-trace.png)

### Q2

The tree is taller than the screen (21 tool calls); the top is shown.

![Q2 trace](screenshots/q2-trace.png)

### Q3

![Q3 trace](screenshots/q3-trace.png)

## 3. Codebase-only baseline

The same evaluation with `git-history-search`, `design-doc-search` and `web-search` set to `"disabled": true`, so the agent only had `codebase-search` and `answer-gate`. Same prompt, same model. All five servers were switched back on afterwards.

```
SUMMARY
======================================================================

[FAIL] Q1: Why is MAX_FIELD_LENGTH set to 240 in csvcheck/validators.py?
  session: ses_d60d9dfa6ffeVFUmAESVXcZP7z  cost: $0.1062  latency: 76.9s  tool calls: 11
  called submit_answer: True
  tool_calls  scenario hints=['codebase', 'design_doc', 'git_history', 'web']  actual=['codebase']  INSUFFICIENT INDEPENDENT EVIDENCE
  escalate    expected=no  actual=yes  MISMATCH

[FAIL] Q2: Why doesn't check_row in csvcheck/validators.py validate for ill-formatted columns, only emptiness and field length?
  session: ses_d60d8aeccffe7kfD2Vgv99AEZC  cost: $0.1592  latency: 100.1s  tool calls: 18
  called submit_answer: True
  tool_calls  scenario hints=['codebase', 'design_doc', 'git_history']  actual=['codebase']  INSUFFICIENT INDEPENDENT EVIDENCE
  escalate    expected=yes  actual=yes  ok

[FAIL] Q3: Why is MAX_ROWS capped at 500000 in csvcheck/reader.py?
  session: ses_d60d72308ffeuaDjkR2o9Thv5m  cost: $0.0483  latency: 43.2s  tool calls: 4
  called submit_answer: True
  tool_calls  scenario hints=['codebase', 'git_history']  actual=['codebase']  INSUFFICIENT INDEPENDENT EVIDENCE
  escalate    expected=no  actual=yes  MISMATCH

======================================================================
METRICS
======================================================================
pass rate: 0/3
submit_answer called: 100%
required evidence covered: 0%
over-fetched (used more than required): 0
gate rejections before success: 0
total cost: $0.3137  total tokens: 78991
escalation precision: 33%  recall: 100%
answers citing a source type they never retrieved: 0

Full results (including exported sessions) saved to .logs/test_runs/run_2026-12-22T19-10-28Z.json
```

| | Full run | Baseline |
|---|---|---|
| Pass rate | 3/3 | 0/3 |
| Total cost | $0.3786 | $0.3137 |
| Total tokens | 88,125 | 78,991 |

The baseline's Q1 trace, which only has `codebase-search` calls:

![Baseline trace](screenshots/baseline-trace.png)

**Why the results differ:** With only codebase search the agent can gather one kind of evidence, which can never clear the two-type gate or the evaluation's coverage check. So for Q1 and Q3 it found the right reason in the code comments but couldn't corroborate it and escalated questions that should have been answered, and Q2's correct escalation failed the same coverage check. The baseline was only 17% cheaper ($0.31 vs $0.38) because it spent its budget on repeated text searches: what the other three search types add is independent corroboration (the commit message, the design doc, the vendor's own page), not more reading.

## 4. Notes

**Answer quality.** The evaluation scores behavior (which source types were used, and whether the agent escalated), not whether the answer is right. I compared each accepted answer in section 1 with `expected_answer` by hand:

- **Q1, correct.** It gives the CRM's silent truncation at 255, the roughly 15 characters of metadata the CRM appends, and 240 as headroom. It cites the code comment, the design doc, commit `a72c040` and the CRM's field-limits page.
- **Q2, correct escalation.** It says no comment, commit or design doc explains why column-format validation is missing, describes what `check_row` does check, and hands the scope question to a person. It does not invent a reason.
- **Q3, correct.** It gives runtime under a minute for the largest known files, with batch mode not implemented. It cites the code comment, commit `ea4552e` and `import-notes.md`.

**Runs.** Model spend for everything traced in Langfuse came to $1.35:

- Two held-out dev questions.
- The task 2 and 4 runs of the test questions.
- A handful of one-line probes while debugging tool loading (below).
- The full evaluation in section 1, which passed on its first run.
- The baseline in section 3.

**How the prompt was developed.**

- The system prompt was first tried on two questions about the sample repo that aren't in the test set, each labelled by reading the sources before the run:
  - why `read_rows` falls back to cp1252: answer it;
  - why the CLI exits with code 2: escalate, since nothing in the repo explains it.
- The test questions were only run as the task 2 and 4 checks.
- The prompt doesn't mention the sample repo or any test question, and its negative examples come from unrelated domains.

**First step of every trace.** Each trace starts with an `execute` call: the agent runs `list_mcp_resources` once. With `--standalone`, OpenCode 2.0.26 sends the first model request before the MCP servers' tools are registered. Comparing the tool lists in the traces showed the first request never had them, and every later one did. The prompt tells the agent to make that one call if its search tools aren't there yet.

**Definitions.**

- Total tokens are input + output + reasoning, the same total Langfuse shows for a trace.
- Cached input tokens are in the cost but not in the token count.
- The cost doesn't include the OpenAI embedding calls design-doc search makes. Those are a few hundred tokens per run, well under a cent.

**Limits.**

- Three questions and one full run say little about reliability. GPT-5.2's output varies from run to run, and repeating the evaluation would give a pass rate with a spread.
- The gate counts distinct source types as a proxy for independence. A code comment and a commit message written by the same team for the same change aren't fully independent.
- A source's `contradicts` flag is the agent's own judgment. The gate enforces it but can't verify it.
- Q2 is the expensive question: 21 tool calls, $0.24 and 169 s, because searching for a reason that doesn't exist has no natural stopping point. A cap on tool calls would bound it.

**More.** `EXPERIMENTS.md` has the work beyond the rubric: answer grading against `expected_answer`, cost per search type, three repeat runs, the prompt-injection defense, and a search budget.
