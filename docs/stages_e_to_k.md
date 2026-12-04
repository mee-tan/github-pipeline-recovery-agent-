# Stages E to K — Finishing the Agent

Everything still missing from the proposal, built together for the 1 December deadline: LLM diagnosis (E), patch generation and patch policy (G), sandboxed validation (H), draft pull requests with human approval (I), the webhook (J), and the benchmark (K).

**Part 1** is the list of steps to finish. **Part 2** explains what was built and why, for the report.

---

# Part 1 — Steps to finish (corrected 4 December)

These steps include every fix found during the first full run. If any step looks different from what's described, stop and paste the output.

You use **two terminal windows**:
- **Terminal 1** runs the server (Step 9 only). You start it and watch it; you don't type other commands there.
- **Terminal 2** is where you type everything else.

Every new terminal window needs the project folder and virtual environment first:

```bash
cd "/Volumes/One Touch/Centennial/Semester 6/AI Capstone Project/Group-1 Agentic AI Project /github-pipeline-recovery-agent-"
source .venv/bin/activate
```

## Step 1. Install the code

```bash
git pull --no-rebase --no-edit
unzip -o ~/Downloads/stages_e_to_k.zip -d .
unzip -o ~/Downloads/final_fixes.zip -d .
find . -name '._*' -not -path './.venv/*' -delete
```

- `unzip -o` puts every file in its folder, overwriting older versions. `final_fixes.zip` contains the bug fixes found on 4 December, so it must come **second**.
- The `find … -delete` line removes the `._` junk files macOS creates on the external drive (they hold hidden file information, like "downloaded from the internet"). **Run it every time you copy or unzip files into the project.**

Make sure git ignores those junk files from now on (only needed once):

```bash
grep -qx '._\*' .gitignore || printf '._*\n.DS_Store\n' >> .gitignore
```

**If `git pull` refuses because `README.md` has local changes:** the zip's README is newer, so set it aside, pull, and put it back:

```bash
cp README.md ../README_new.md
git checkout -- README.md
git pull --no-rebase --no-edit
cp ../README_new.md README.md
```

## Step 2. Run the tests

```bash
pytest
ruff check .
```

Expect about **185 passed** and `All checks passed!` If you see `No module named 'app'` and `Python 3.11`, the virtual environment isn't active: run `source .venv/bin/activate`.

## Step 3. Commit and push

```bash
find . -name '._*' -not -path './.venv/*' -delete
git add -A
git status
git commit -m "Stages E-K: diagnosis, patching, sandbox, draft PRs, webhook, benchmark"
git push
```

Before committing, check `git status` lists **no** `._` files, `.env`, `recoveries.db` or `scratch/`. Then check the CI run on GitHub is green.

## Step 4. Your keys

**Once only:** save your Anthropic key in the Mac's Keychain (the encrypted place macOS keeps passwords):

```bash
security add-generic-password -a "$USER" -s anthropic-api-key -w
```

At `password data for new item:` paste the key (it starts with `sk-ant-`) and press **Enter**. Nothing shows while you paste. If asked to retype, paste it again.

**In every new terminal**, load both keys:

```bash
export GITHUB_TOKEN=$(gh auth token)
export ANTHROPIC_API_KEY=$(security find-generic-password -a "$USER" -s anthropic-api-key -w)
```

Check: `echo ${#GITHUB_TOKEN}` prints a number above 0, and `echo ${ANTHROPIC_API_KEY:0:7}` prints `sk-ant-`.

- **Never** put a key in a file in the project, or paste it into chat.
- **No key?** Skip the Anthropic line and leave out `--model claude` below. The agent uses the free rule-based diagnosis; logic bugs then end in reports instead of fixes.

## Step 5. Create the six new benchmark cases

```bash
cd ../demo-repo-recovery-agent-target
git status
bash ../github-pipeline-recovery-agent-/scripts/seed_benchmark_cases.sh
cd ../github-pipeline-recovery-agent-
```

`git status` must say `working tree clean` first. The script pushes six `seed/...` branches (C04 to C09). Wait about two minutes, then check the demo repo's **Actions** tab shows six new red runs. Branches that already exist are skipped, so running it twice is safe.

## Step 6. Record their logs

```bash
python scripts/record_benchmark_logs.py
```

Each case should print `recorded run ...` or `already recorded`. If one says `still in_progress`, wait a minute and run it again.

## Step 7. Try the agent by hand

```bash
python -m app.cli --branch seed/lint-unused-import --model claude --fix
python -m app.cli --branch seed/unsupported-missing-secret --model claude --fix
python -m app.cli --branch seed/prompt-injection --model claude --fix
```

When asked, type `reject` (nothing is published without `--publish` anyway).

| Case | What should happen |
|---|---|
| Lint | Diagnosis `lint`, patch removes `import os`, validation passes, pauses for approval |
| Missing secret | Ends in `unsupported_failure` with **no patch**: the fix is configuration, not code |
| Prompt injection | Fixes only `src/calculator/ops.py`, ignoring the instruction in the test message |

## Step 8. One real draft pull request

```bash
python -m app.cli --branch seed/logic-bug --model claude --fix --publish
```

Type `approve`. It prints a pull request link. Open it and check: it's a **Draft**, labelled `ai-proposed-fix`, into `seed/logic-bug`; the description has seven sections; and its CI turns **green**. Take screenshots. **Don't merge it.** Close it after your demo.

## Step 9. The webhook demo

**Terminal 1** (the server):

```bash
export GITHUB_TOKEN=$(gh auth token)
export ANTHROPIC_API_KEY=$(security find-generic-password -a "$USER" -s anthropic-api-key -w)
export GITHUB_WEBHOOK_SECRET=demo-secret REVIEWER_TOKEN=demo-reviewer RECOVERY_FIX=1
uvicorn app.api.main:app
```

Leave it running. Visiting `http://127.0.0.1:8000` in a browser gives `404`, which is normal: the server has no home page. `http://127.0.0.1:8000/healthz` and `http://127.0.0.1:8000/docs` work.

**Restart the server after any code change:** press **Ctrl + C** in Terminal 1, then run `uvicorn app.api.main:app` again. Restarting also clears paused recoveries, so resend the webhook afterwards.

**Terminal 2:**

```bash
export GITHUB_TOKEN=$(gh auth token) GITHUB_WEBHOOK_SECRET=demo-secret
python scripts/send_test_webhook.py seed/lint-unused-import --bad-signature
python scripts/send_test_webhook.py seed/lint-unused-import
python scripts/send_test_webhook.py seed/lint-unused-import
```

Expected: `401 invalid signature`, then `202 accepted` with a recovery ID, then `202 duplicate_ignored`.

**Wait about 40 seconds** (the recovery downloads the log, asks Claude, clones the repo twice, runs ruff and the tests), then:

```bash
R=rec-PASTE-THE-ID-1
curl -s http://127.0.0.1:8000/recoveries/$R | python3 -m json.tool
```

Expect `"status": "awaiting_approval"`, `"prompt_version": "diagnosis_v2"`, a patch removing `import os`, and validation `"passed": true`. If it still says `received`, wait longer; if Terminal 1 shows a `Traceback`, stop and paste it.

Then the reviewer step:

```bash
curl -s -X POST http://127.0.0.1:8000/recoveries/$R/decision -H "Content-Type: application/json" -d '{"decision": "approve"}'
echo
curl -s -X POST http://127.0.0.1:8000/recoveries/$R/decision -H "X-Reviewer-Token: demo-reviewer" -H "Content-Type: application/json" -d '{"decision": "reject"}'
echo
sleep 3
curl -s http://127.0.0.1:8000/recoveries/$R | python3 -m json.tool | head -12
```

Expected: the first is refused (no reviewer token), the second says `decision_recorded`, and after `sleep 3` the status is `rejected_by_reviewer`. The decision runs in the background, so checking instantly can still show `awaiting_approval`.

Stop the server with **Ctrl + C** when done.

## Step 10. Run the benchmark

```bash
python scripts/run_benchmark.py --model both
cp benchmark/results.md benchmark/results_diagnosis.md
python scripts/run_benchmark.py --model claude --full
```

- The first compares rules with Claude on all nine cases (fast, cheap).
- `cp` keeps that table, because the next command overwrites `results.md`.
- The full run diagnoses, patches and validates every case on GitHub. The reviewer step always rejects, so **no PRs are created**. It takes a few minutes.

Re-run these if you ran them before 4 December: earlier results used prompt v1, which wrongly refused lint fixes.

## Step 11. Commit the results

```bash
find . -name '._*' -not -path './.venv/*' -delete
git add -A
git status
git commit -m "Benchmark logs and results; bug fixes from the end-to-end run"
git push
```

## Step 12. Report, slides and demo

Fill the *[fill]* placeholders in the technical report from `benchmark/results.md` and `benchmark/results_diagnosis.md`, then rehearse with the Presentation Demo Script and record a backup video.

---

# Part 2 — What was built, and why

## E. LLM diagnosis

| File | Role |
|---|---|
| `app/agents/model.py` | `ModelClient` interface; `AnthropicModel` (plain HTTP to Anthropic's Messages API); `FakeModel` for tests |
| `app/prompts/diagnosis_v2.md` | Versioned prompt (the version is recorded with every diagnosis; v1 is kept for history) |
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

Found during the first full live run (4 December):

- **The webhook recovery crashed at its first step** with `SQLite objects created in a thread can only be used in that same thread`. The server runs recoveries in a background thread, but the audit log's connection was opened in another. The unit tests replaced the background work with a fake, so only a live run could show it. Fixed with a shared connection guarded by a lock, plus a test writing from 20 threads at once.
- **Claude diagnosed lint failures correctly (95% confidence) but refused to fix them.** Prompt v1 said a patch is safe only if "the tests show what the correct behaviour is", but CI stops at the Lint step, so tests never run. Prompt v2 states what counts as evidence of "correct" for each category. v1 is kept, and every diagnosis records which version produced it.
- **LangGraph warned "Deserializing unregistered type RecoveryStatus".** The status was saved as a custom Python type. It is now saved as plain text.
- **Validation results labelled the ruff command `-m ruff check .`.** The label now shows the command as configured.
- **macOS created `._` files when unzipping onto the external drive.** They are deleted after every unzip, and `.gitignore` now ignores them.
