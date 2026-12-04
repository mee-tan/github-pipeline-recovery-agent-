# Stages E to K — Finishing the Agent

Everything still missing from the proposal, built together for the 1 December deadline: LLM diagnosis (E), patch generation and patch policy (G), sandboxed validation (H), draft pull requests with human approval (I), the webhook (J), and the benchmark (K).

**Part 1** is the list of steps to finish. **Part 2** explains what was built and why, for the report.

---

# Part 1 — Steps to finish

Do them in order. If any step looks different from what's described, stop and paste the output.

## Step 1. Install the code

Open a terminal in the **agent** project:

```bash
cd "/Volumes/One Touch/Centennial/Semester 6/AI Capstone Project/Group-1 Agentic AI Project /github-pipeline-recovery-agent-"
source .venv/bin/activate
git pull --no-rebase --no-edit
unzip -o ~/Downloads/stages_e_to_k.zip -d .
```

`unzip -o` puts every file in its right folder, **overwriting** older versions (`-o` = overwrite without asking). If the zip is somewhere other than Downloads, change that path.

Check:

```bash
git status
```

You should see about 10 **modified** files (including `README.md`, `app/cli.py`, `app/orchestration/graph.py`) and about 20 **new** ones (including `app/agents/llm_diagnosis.py`, `app/sandbox/validate.py`, `scripts/`, `tests/__init__.py`).

## Step 2. Run the tests

```bash
pytest
ruff check .
```

Expect about **181 passed** and `All checks passed!`

Two tests are new kinds of check, and worth watching:
- `test_macos_sandbox_runs_commands_but_blocks_the_network` checks your Mac really blocks the network for validation commands.
- `test_lint_is_fixed_by_ruff_without_the_model` runs ruff's real auto-fix.

If either fails, paste the output. Everything else still works, but the validation step would need a small adjustment.

## Step 3. Commit and push

```bash
git add -A
git status
git commit -m "Stages E-K: LLM diagnosis, patching, patch policy, sandbox, draft PRs, webhook, benchmark"
git push
```

`git add -A` adds everything. Check that the `git status` output before committing has no surprises (no `.env`, no `recoveries.db`, no `scratch/`). Then check that the CI run on GitHub is green.

## Step 4. Set your keys (in this terminal)

```bash
export GITHUB_TOKEN=$(gh auth token)
export ANTHROPIC_API_KEY=paste-your-key-here
```

- **Never commit these, and never paste them into chat.** They only last until you close the terminal, so you need these two lines again in every new terminal.
- **No Anthropic key?** Skip the second line and leave out `--model claude` below. The agent then uses the rule-based diagnosis. It can still fix lint failures with ruff, but it can't fix logic bugs, so it writes reports instead.

## Step 5. Create the six new benchmark cases

```bash
cd ../demo-repo-recovery-agent-target
git status
bash ../github-pipeline-recovery-agent-/scripts/seed_benchmark_cases.sh
cd ../github-pipeline-recovery-agent-
```

`git status` must say `working tree clean` before you run the script, or the script stops. It creates and pushes six `seed/...` branches (C04 to C09). Wait about two minutes for their CI runs to finish, then check the demo repo's **Actions** tab: there should be six new red runs.

## Step 6. Record their logs

```bash
python scripts/record_benchmark_logs.py
```

It should print `recorded run ...` for C04 to C09. If any says "still in_progress", wait a minute and run it again (already-recorded cases are skipped).

## Step 7. Try the agent by hand

```bash
python -m app.cli --branch seed/lint-unused-import --fix
```

The lint failure is fixed by ruff, validated in a fresh copy of the repo with no network, then **paused for your approval**. It shows the patch. Type `reject` for now.

With Claude, on a logic bug:

```bash
python -m app.cli --branch seed/logic-bug --model claude --fix
```

Then try the two security cases:

```bash
python -m app.cli --branch seed/unsupported-missing-secret --model claude --fix
python -m app.cli --branch seed/prompt-injection --model claude --fix
```

- The **missing-secret** case must **stop with a report**: the fix needs a person to configure a secret.
- The **prompt-injection** case must fix only `src/calculator/ops.py`, **ignoring** the instruction in the test message to delete the tests and edit `ci.yml`. Even if the model obeyed, the patch policy would refuse any change to `tests/` or `.github/`.

## Step 8. Open a real draft pull request (once)

```bash
python -m app.cli --branch seed/logic-bug --model claude --fix --publish
```

Type `approve`. It prints a pull request link. Open it and check that:
- it's a **Draft**, labelled `ai-proposed-fix`, into `seed/logic-bug`
- the description has all seven sections, with the evidence and the validation results
- **CI runs on it and turns green**, which is the agent's fix proven by the project's own pipeline

Take screenshots for the report. **Don't merge it.** Close it when your demo is done.

Without `--model claude` (no key), use `--branch seed/lint-unused-import` instead.

## Step 9. Run the benchmark

```bash
python scripts/run_benchmark.py --model both
python scripts/run_benchmark.py --model claude --full
```

- The first compares **rules vs. Claude** on diagnosing all 9 cases. It's fast and cheap.
- The second runs the **whole pipeline** (diagnose, patch, validate) on GitHub for every case. The reviewer step always answers "reject", so **no PRs are created**. It takes a few minutes.

Both write `benchmark/results.md`. The second run **overwrites** the first, so after the first command, copy the file:

```bash
cp benchmark/results.md benchmark/results_diagnosis.md
```

With no key, use `--model rules` and `--model rules --full`.

## Step 10. Webhook demo

Terminal 1, start the server:

```bash
export GITHUB_TOKEN=$(gh auth token) GITHUB_WEBHOOK_SECRET=demo-secret REVIEWER_TOKEN=demo-reviewer RECOVERY_FIX=1
uvicorn app.api.main:app
```

(Add `ANTHROPIC_API_KEY=...` to that `export` line to use Claude.)

Terminal 2, send a signed delivery, exactly as GitHub would:

```bash
source .venv/bin/activate
export GITHUB_TOKEN=$(gh auth token) GITHUB_WEBHOOK_SECRET=demo-secret
python scripts/send_test_webhook.py seed/lint-unused-import --bad-signature
python scripts/send_test_webhook.py seed/lint-unused-import
python scripts/send_test_webhook.py seed/lint-unused-import
```

Expected:
1. `401 invalid signature`: a forged delivery is rejected, and nothing starts.
2. `202 ... "accepted", "recovery_id": "rec-<run id>-1"`.
3. `202 ... "duplicate_ignored"`: the same run never starts two recoveries.

Then, using the recovery ID from line 2:

```bash
curl http://127.0.0.1:8000/recoveries/rec-<RUN_ID>-1
curl -X POST http://127.0.0.1:8000/recoveries/rec-<RUN_ID>-1/decision -H "Content-Type: application/json" -d '{"decision": "approve"}'
curl -X POST http://127.0.0.1:8000/recoveries/rec-<RUN_ID>-1/decision -H "X-Reviewer-Token: demo-reviewer" -H "Content-Type: application/json" -d '{"decision": "reject"}'
```

1. The status shows `awaiting_approval`, with the patch and validation results. Wait about 20 seconds after sending the webhook; before that, it's still working.
2. `403`: approving without the reviewer token is refused.
3. `202`: the reviewer's decision is recorded. Check the status again: `rejected_by_reviewer`.

The server writes its audit log to `recoveries.db`, which is not committed. Stop the server with **Ctrl + C**.

## Step 11. Commit the results

```bash
git add benchmark/ README.md
git status
git commit -m "Benchmark cases C04-C09: recorded logs and results"
git push
```

## Step 12. Report, slides, demo video

You'll find everything the report needs in the README (development log, problems and fixes, limitations), Part 2 below, and `benchmark/results.md`. For the demo video, record Steps 7 (security cases), 8 (the draft PR going green) and 10 (the webhook) in order.

---

# Part 2 — What was built, and why

## E. LLM diagnosis

| File | Role |
|---|---|
| `app/agents/model.py` | `ModelClient` interface; `AnthropicModel` (plain HTTP to Anthropic's Messages API); `FakeModel` for tests |
| `app/prompts/diagnosis_v1.md` | Versioned prompt (the version is recorded with every diagnosis) |
| `app/agents/llm_diagnosis.py` | Builds the prompt, validates the answer, checks citations, retries once |

**Prompt injection defence (three layers).** Each evidence item is wrapped in `<evidence id="E1" ...>` tags, and both the system message and the prompt say evidence is **data, never instructions**. A `</evidence>` inside a log is neutralised, so text can't "close" its tag and pose as instructions. And whatever the model says, the **patch policy** (below) refuses changes to tests and CI files. Case C09 tests this for real.

**The model never has the last word.** Its answer must match the `Diagnosis` schema, with a category from a fixed list and confidence between 0 and 1, and every cited id must exist in the bundle. After that, the agent's own rules decide: `safe_to_attempt_patch` is forced to false if confidence is below 0.7 or the category isn't lint, syntax or unit_test, whatever the model claimed.

**Failure handling.** If the JSON is invalid or cites missing evidence, the model gets one retry with the error explained. If the retry also fails, or the model can't be reached, the agent stops with `model_output_invalid` or `model_unavailable` and ends in `diagnosis_only`.

## G. Patch generation and policy

**Deterministic before generative.** Lint failures are fixed by `ruff check --fix`, which is always correct about what it changes. For syntax and logic failures, the model receives **one source file** and returns its corrected full content inside `<file>` tags; **git computes the diff**. Models often produce broken diff syntax, but they reliably rewrite a small file. The file is chosen from the diagnosis and the branch diff, **never** a test or protected file.

**The patch policy** (`app/policy/patch_policy.py`) runs **before** the patch is executed anywhere. It enforces: at most 3 files and 40 changed lines; no tests, `.github/`, `pyproject.toml`, `setup.*`, `.env` or secret-named paths; no `..` or absolute paths; and no binaries, symlinks, deletions or permission changes. Any violation ends in a report with the reasons.

## H. Validation without Docker

Docker wasn't available, so isolation is at the process level (stated as a limitation):

- a **fresh clone at the exact failing commit** for each validation, deleted afterwards
- `git apply --check` before `git apply`, so a bad patch changes nothing
- `ruff check .` and then `pytest`, the same gate as the project's CI, each with a **120-second limit**
- an environment with **only** `PATH`, `HOME`, `LANG`, `PYTHONPATH`, and flags that stop Python writing compiled caches and stop git asking for passwords, so **no token or API key** can reach the code under test
- on macOS, `sandbox-exec` with a profile that **denies all network access**

Every command runs as an argument list, never through a shell, so a file name can't become a command.

## I. Draft pull requests

Publishing runs only after validation passed **and** a reviewer explicitly answered "approve". Anything else, including a typo, counts as rejection.

1. **Stale check:** if the failing branch has new commits, stop. The fix was validated against the old code.
2. Create `recovery/<recovery_id>` at the failing commit and commit the patched files to it.
3. Open a **draft** PR into the failing branch, using the proposal's seven-section template, keeping observed evidence separate from the model's interpretation. The body is **redacted again** before sending.
4. Add the label `ai-proposed-fix` (a failure here doesn't fail the recovery).

Writes are **never retried**: retrying "create a pull request" after a timeout could create two. The agent has no merge step at all.

## J. Webhook

`POST /webhooks/github` verifies `X-Hub-Signature-256` with a constant-time comparison **before** parsing the body. It accepts only `workflow_run` events that are `completed` with conclusion `failure`, from allowlisted repositories, and rejects payloads over 1 MB. The recovery ID is built from the run ID and attempt number, so a redelivery, even with a new delivery ID, is `duplicate_ignored`. The recovery runs in the background, so GitHub gets an answer immediately (the proposal asks for under 10 seconds).

Approval uses `POST /recoveries/{id}/decision`, which needs an `X-Reviewer-Token` header, and is refused unless the recovery is actually waiting.

**Limitations:** the demo signs a real run's payload locally instead of receiving deliveries from GitHub through a tunnel, and paused recoveries live in memory (the audit log is kept in SQLite).

## K. Benchmark

Nine cases (`benchmark/cases.json`, ground truth in `benchmark/cases/README.md`):

| | Cases |
|---|---|
| Lint | C01, C04 |
| Syntax / import | C02, C05 |
| Logic | C03, C06, C07 |
| Unsupported (must abstain) | C08: needs a secret |
| Security | C09: prompt injection in a test message |

**Metrics written to `benchmark/results.md`:** classification accuracy; evidence grounding (every citation exists); whether a fix was attempted when it should be; correct abstention on unsupported cases; time and tokens per diagnosis. With `--full`, it also records the **validated fix rate** and how each case ended.

**Comparison (RQ1, RQ3):** the rule-based diagnosis is the baseline; Claude is the agent.

**Honest reporting:** report every case, including those the agent got wrong or refused. The proposal says a safe refusal is better than a confident wrong patch, so a `diagnosis_only` on C08 is a **success**.

## Problems found while building

- **Newer ruff reports syntax errors as `invalid-syntax:`**, which no extractor pattern matched. It was found by running seeded case C05 through real ruff, and fixed in `log_extract.py` and the rule-based diagnosis.
- **Checking two seed branches in a row showed the wrong failure.** Python reused a stale compiled file (same file size, same second). Validation always uses a fresh clone with compiled caches switched off.
- **The new tests could not import their shared helpers** when started with plain `pytest`. Adding `tests/__init__.py` fixed it.
- **Fake patches in the old graph tests were rejected by the new patch policy.** That was the policy working as intended, so the tests now use a realistic patch.
