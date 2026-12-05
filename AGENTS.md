# AGENTS.md

Guidance for AI coding agents working in this repository. People should start with [README.md](README.md).

## Project

Sahayak is a voice-first helper for bank customers stuck at an ATM, built as a hackathon prototype. The customer points a phone at the ATM screen and speaks in English, Hindi or Bengali; Sahayak reads the screen, understands the speech with Gemini, and answers aloud.

- `app/`: FastAPI service. `turn.py` runs one turn (OCR and triage in parallel, then the agent). `agent.py` is the Gemini function-calling loop, `prompts.py` holds every prompt and playbook, `bank.py` is the mock bank with the secure keypad, `tickets.py` and `followup.py` handle tickets and the scheduled follow-up agent.
- `web/`: plain HTML, CSS and JavaScript with no build step: the phone app, the staff console, the mock ATM screen and the demo page.
- `tests/`: unit tests that need no network. `scripts/`: end-to-end checks against a running server with real Gemini.
- `docs/HLD.md` and `docs/LLD.md`: the design and the build spec. Keep the LLD in step when behaviour changes.

## Commands

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt pytest
.venv/bin/python -m pytest -q tests                          # unit tests, no network
STORE=memory .venv/bin/uvicorn app.main:app --port 8080      # run locally (Gemini needs: gcloud auth application-default login)
.venv/bin/python scripts/smoke.py http://localhost:8080      # real Gemini, three languages
.venv/bin/python scripts/flow_a.py http://localhost:8080     # keypad flow end to end
./deploy.sh                                                  # Cloud Run; reads the git-ignored .env.deploy
```

## Rules for this repository

- **No secrets in the repository.** The console key, the job token, the VAPID private key and the mail password live only in `.env.deploy` (git-ignored) and in the Cloud Run environment. Never put them in code, tests, docs or web pages. `web/demo.html` takes the console key from the link, never from the file.
- **PIN and mPIN digits never reach the model.** They go only from the keypad to `/bank/pad/*`, are stored as bcrypt hashes, and must not appear in a prompt, a log line or a stored document. `tests/test_bank.py` checks this.
- **Bank actions are enforced in code, not in prompts.** Blocking a card or setting a PIN needs a single-use grant (`bank.consume_grant`). Do not move that check into a prompt.
- **A reply must not promise what did not happen.** When a tool call is refused or fails, the agent loop discards the reply written next to it (`REDO` in `app/agent.py`). Keep new tools inside that rule.
- **Session documents are written field by field.** A turn writes only `turn.OWNED`; the keypad grant, the pad, the push subscription and the customer's name are written by the code that owns them.
- **Prompt changes are measured, not eyeballed.** After changing anything in `app/prompts.py`, run `scripts/smoke.py` in all three languages. The triage prompt in particular was tuned against the fixture clips in several conversation states (LLD section 8).
- **Match the existing style:** small modules, plain functions, comments that say why, and no new dependency without a reason.

## Working guidelines

Behavioural guidelines to reduce common LLM coding mistakes. They bias toward caution over speed; for trivial tasks, use judgment.

### 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

### 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

### 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

### 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

These four guidelines are adapted from Andrej Karpathy's observations on LLM coding pitfalls, as packaged in [multica-ai/andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills) (MIT licence).
