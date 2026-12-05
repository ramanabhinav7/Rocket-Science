# Sahayak: Low-Level Design

The build spec for the prototype in [HLD.md](HLD.md). Version 2, revised after two independent reviews and a live model test on 5 Dec 2026. Section 15 was added on 6 Dec.

## 1. Stack

- **Backend:** Python 3.12, FastAPI and Uvicorn. One process, one Cloud Run instance (`--min-instances 1 --max-instances 1`).
- **Libraries:**
  - `google-genai` 3.7.0 (Vertex AI mode), `google-cloud-firestore`, `google-cloud-texttospeech`;
  - `rapidocr` 3.10 + `onnxruntime` + `opencv-python-headless`, `Pillow`, `numpy`;
  - `bcrypt`, `pywebpush`, `python-multipart`, `pydantic`;
  - `smtplib`, `imaplib` and `email` from the standard library.
- **Frontend:** plain HTML, CSS and ES modules, with no build step, served from `web/` by FastAPI.
- **Local development:**
  - `STORE=memory`, or `firestore` against the real database.
  - Gemini through gcloud application-default credentials.
  - Behind a TLS-inspecting proxy, point `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` and `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` at a bundle that includes the proxy's root (httpx, google-auth and Firestore's gRPC read them), and run `uv` with `UV_NATIVE_TLS=1`.

**Verified on 5 Dec:**

- google-genai 3.7.0 Vertex calls to `gemini-3.5-flash-lite` and `gemini-3.5-flash` in asia-south1, with audio, `response_schema` (Pydantic), and function calling with `mode="ANY"` and `thinking_level="low"`;
- RapidOCR 3.10 result API (`.txts`, `.scores`, `.boxes`) and its bundled models;
- Firestore (default) database created in asia-south1.

## 2. Repository layout

```
sahayak/
  app/
    main.py        FastAPI app, routes, static files, startup (OCR warm-up, seed)
    config.py      settings from environment variables
    turn.py        /api/turn pipeline
    ocr.py         screen reader
    triage.py      first pass on Flash-Lite
    agent.py       agent loop, tool dispatch
    prompts.py     system prompt, playbooks, event texts, fixed words per language
    bank.py        bank-core mock: demo customer (seed), cards, verification grants, keypad endpoints
    banks.py       bank name from the ATM screen text
    tickets.py     tickets, evidence, staff console API, demo reset
    followup.py    scheduled follow-up agent, inbox reader
    notify.py      in-app, web push, email
    tts.py         Cloud Text-to-Speech fallback
    store.py       Firestore access, plus an in-memory version
    gemini.py      shared client, one retry on 429/5xx
    masking.py     digit masking for transcripts
  web/
    index.html  app.js  capture.js  speak.js  pad.js  push.js  i18n.js  styles.css
    sw.js  manifest.webmanifest  icon.svg  icon-192.png  icon-512.png
    console.html  console.js  voices.html
    atm.html  atm-screens.js  atm/ (six photos of real ATM screens)  demo.html
  tests/
    test_ocr_and_masking.py  test_bank.py  test_followup.py  test_name.py  test_banks.py
    fixtures/ (hi, bn and en clips; one ATM image)
  scripts/
    smoke.py  flow_a.py
  docs/
    HLD.md  LLD.md  SUBMISSION.md  deck/ (slide source)  Sahayak-prototype-deck.pdf
  Dockerfile  requirements.txt  deploy.sh  .gcloudignore  .gitignore  README.md
```

## 3. Configuration (environment variables; no Secret Manager for the demo)

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | `sahayankjsm` | GCP project |
| `GOOGLE_CLOUD_LOCATION` | `asia-south1` | Vertex endpoint for Gemini (verified) |
| `TRIAGE_MODEL` | `gemini-3.5-flash-lite` | first pass |
| `AGENT_MODEL_FULL` | `gemini-3.5-flash` | first turn of a case, safety cases, unclear speech, keypad events, every turn once two questions have been asked |
| `AGENT_MODEL_LITE` | `gemini-3.5-flash-lite` | simple follow-up turns before that; the follow-up message |
| `STORE` | `memory` | `firestore` in the cloud |
| `BASE_URL` | `http://localhost:8080` | links in push and email; set after the first deploy |
| `CONSOLE_KEY` | `demo-console` | staff console shared key. The default is for local runs only: a deployment must set its own value, and an empty value refuses every request |
| `JOB_TOKEN` | `demo-job` | header that Cloud Scheduler sends. Same rule as `CONSOLE_KEY` |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | (empty) | web push; push is off when empty |
| `GMAIL_USER`, `GMAIL_APP_PASSWORD` | (empty) | Sahayak's mailbox: SMTP send and IMAP read; email is off when empty |
| `BANK_INBOX` | (empty) | plays the bank's support desk: new tickets are emailed here, and only replies sent from this address count. **Must be a different account from `GMAIL_USER`** |
| `CUSTOMER_EMAIL` | (empty) | demo customer's email |
| `FOLLOWUP_DEMO_MINUTES` | `1` | replaces the agent's chosen check interval for the demo; 0 turns this off |
| `DEMO_MPIN` | `2580` | seed only; stored as a bcrypt hash |

Every channel switches off cleanly when its settings are missing. The follow-up agent records `skipped` for that channel.

## 4. Data model (Firestore, default database, asia-south1)

Collections are flat. Every query uses at most one equality filter, and the rest is filtered in Python (the demo has a handful of documents), so no composite indexes are needed. Times are stored as UTC datetimes.

```text
sessions/{sid}
  customer_id: "cust_suresh"
  user_name: "Ramesh Kumar" | null                 # typed on the welcome screen, or told to Sahayak
  bank_name: "SBI" | null                          # bank named on the last ATM screen read; null means Navodaya Bank
  language: "hi"                                   # en | hi | bn, last detected
  camera: "environment" | "user"
  case: { category, status: active|resolved|escalated, started_at, questions_asked, ticket_id }
  history: [ { role: user|agent|event, text, lang, at } ]      # last 20; user text already masked
  last_screen_text, last_sentiment, last_agent_text, last_agent_kind   # kind of Sahayak's last reply
  pad:   { token, purpose: verify|set_pin, actions: [{action, card}], card, expires_at, attempts_left }
  grant: { actions: [{action, card, used}], expires_at }
  push_subscription: { endpoint, keys: { p256dh, auth } } | null
  created_at, updated_at

customers/{cid}                                    # never contains secrets
  name: "Suresh Yadav", bank: "Navodaya Bank", email
  cards: [ { last4: "4321", network: "RuPay", status: "active", pin_set: true,  reported_lost: true,  issued: "2022-03" },
           { last4: "8890", network: "Visa",  status: "active", pin_set: false, reported_lost: false, issued: "2026-11" } ]
  txns:  [ { id: "TXN-88123", type: "atm_withdrawal", amount: 5000, status: "debited_not_dispensed",
             atm_id: "NVB-PUNE-0142", at: 2026-12-04T12:50:00Z } ]

secrets/{cid}_mpin, secrets/{cid}_pin_{last4}      { hash, set_at }

tickets/{tid}
  id: "TKT-1042", session_id, customer_id, customer_name, bank_name, category, severity: low|medium|high
  status: open|in_progress|approved|resolved|rejected
  language, summary_en, summary_user, transcript (masked, last 6 user lines), screen_text, sentiment
  txn_id, amount, t5_due                           # designed for the dispute flow, not built: no ticket has them
  agent_check_after_hours                          # what the agent chose
  next_check_at, check_log: [ { at, result } ]     # last 10, shown in the console
  bank_updates: [ { at, source: console|email, status, text_en } ]
  notified_count, evidence_count, bank_email: pending|sent|failed|skipped, created_at, updated_at

evidence/{tid}_{n}        { id, ticket_id, jpeg: bytes }   # one frame per document, each at most 350 KB
notifications/{nid}       { session_id, ticket_id, lang, title, text, created_at,
                            channels: { push: sent|failed|skipped, email: sent|failed|skipped } }
counters/tickets          { next: 1043 }
```

**Camera frames are not stored per turn.** The last turn's best 2 frames live in process memory, `FRAMES[sid]`; this is safe on a single instance. They are copied to `evidence` only when a ticket is created.

**Session writes are field-level.** The turn path writes only the fields it owns (`language`, `camera`, `case`, `history`, `last_*`, `bank_name`, `updated_at`) with `update()`. `user_name` is written only by `/api/session` and by `create_ticket`. `grant`, `pad` and `push_subscription` are written only by the code that changes them: bank tools, keypad endpoints and the subscribe endpoint. That way a turn can never undo a used grant or drop a push subscription.

## 5. HTTP API

| Method and path | Caller | Request | Response |
|---|---|---|---|
| `POST /api/session` | app | `{session_id?, lang_hint?, name?}`; reuses the session if it exists; a non-empty `name` is cleaned and stored | `{session_id, customer: {name, bank}, language, vapid_public_key}`; `name` is empty until known, `bank` follows the ATM screen |
| `POST /api/turn` | app | multipart: `session_id`, `audio?`, `frames?` (up to 5 JPEGs), `camera` (environment or user), `tap?` (yes/no), `event?` (pad_verified, pin_set, pad_cancelled), `lang_hint?`, `name?` | TurnResponse, below |
| `POST /bank/pad/verify` | keypad | `{session_id, pad_token, mpin}` | `{ok, attempts_left, error?}` |
| `POST /bank/pad/set_pin` | keypad | `{session_id, pad_token, pin, pin_confirm}` | `{ok, error?}` |
| `GET /api/notifications` | app, on load, on `visibilitychange` and every 5 s while visible | `?session_id&after=<iso>` | `[{id, title, text, lang, ticket_id, created_at}]` |
| `POST /api/push/subscribe` | app | `{session_id, subscription}` | `{ok}`; 404 when the session no longer exists, for example after "Reset demo" |
| `POST /api/tts` | app | `{text, lang}` | `audio/mpeg` |
| `GET /api/console/tickets` | console, header `X-Console-Key` | | ticket summaries, newest first |
| `GET /api/console/tickets/{id}` | console | | full ticket including `check_log` and `next_check_at` |
| `GET /api/console/evidence/{tid}/{n}` | console, `?key=` | | `image/jpeg` |
| `POST /api/console/tickets/{id}/update` | console | `{status, note_en}` | ticket |
| `POST /api/console/followup-now` | console | `{}` | `{processed, emails_read}` |
| `POST /api/console/reset` | console | `{}` | reseeds the customer; deletes tickets, evidence, notifications and sessions |
| `POST /jobs/followup` | Cloud Scheduler, header `X-Job-Token`, body `{}` | | `{processed, emails_read}` |
| `GET /api/health` | anyone | | `{ok: true}` (Cloud Run reserves `/healthz` on run.app) |
| `GET /api/qr.png` | demo page | | QR code of `BASE_URL`, made with OpenCV |

TurnResponse:

```json
{
  "turn_id": "t_8f2c",
  "language": "hi",
  "transcript": "मेरा कार्ड ATM में नहीं चल रहा, chip read नहीं हो रहा",
  "screen_text": "UNABLE TO READ CARD | PLEASE CONTACT YOUR BANK",
  "reply": { "text": "समझ गया। क्या आपने कार्ड चिप वाली तरफ़ से, तीर की दिशा में डाला था?",
             "kind": "ask_yes_no", "quick_replies": ["हाँ", "नहीं"] },
  "action": null,
  "case": { "category": "card_unreadable", "status": "active", "ticket_id": null },
  "customer_name": "",
  "bank": "Navodaya Bank",
  "screen_bank": "Navodaya Bank",
  "push_on": false,
  "safety": { "spoke_secret": false },
  "timings_ms": { "ocr": 420, "triage": 1700, "agent": 1650, "total": 3900 }
}
```

`action` is one of:

- `null`
- `{"type": "open_pad", "purpose": "verify", "pad_token": "...", "cards": ["4321", "8890"]}`
- `{"type": "open_pad", "purpose": "set_pin", "pad_token": "...", "card": "8890"}`
- `{"type": "ticket_created", "ticket_id": "TKT-1042"}`

Errors come back as `{error, message_user}`, where `message_user` is in the session language, so the app can always say something.

## 6. Turn pipeline (`turn.py`)

```python
FRAMES: dict[str, list[bytes]] = {}                       # sid -> best 2 frames of the last turn

async def handle_turn(form) -> TurnResponse:
    s = await to_thread(store.get, "sessions", form.session_id)        # an unknown id starts a new session
    frames = [reencode(f, max_side=1024, quality=70) for f in form.frames[:5]]
    mime = form.audio_mime.split(";")[0]                   # "audio/webm;codecs=opus" -> "audio/webm"
    screen = None
    if form.event:
        tri, user_text = None, prompts.EVENT_TEXT[form.event](s)
    elif form.tap:
        tri, user_text = Triage.from_tap(form.tap, s), prompts.TAP_WORD[s["language"]][form.tap]
    else:
        screen, tri = await asyncio.gather(to_thread(ocr.read_screen, frames),
                                           triage.run(form.audio, mime, s, form.lang_hint))
        user_text = masking.mask_transcript(tri.transcript, tri.spoke_secret)
    if screen and screen.text_ok:
        s["last_screen_text"] = screen.text
    if frames:
        FRAMES[s["id"]] = pick_best(frames, screen, n=2)
    if tri and tri.transcript:
        s["language"], s["last_sentiment"] = tri.language, tri.sentiment
    case_started = update_case(s, tri)                     # new case if none active, or a confident (>= 0.7) new category
    model = route(s, tri, form.event, case_started)
    image = None
    if screen and not screen.text_ok and frames and form.camera == "environment":
        image = frames[screen.best_index]                  # never send a selfie to Gemini
    result = await agent.run(s, user_text, image, model)   # bank tools write grant/pad themselves
    s["history"] = (s["history"] + [user_entry(user_text), agent_entry(result.reply_text)])[-20:]
    await to_thread(store.update, "sessions", s["id"], owned_fields(s))
    return build_response(s, tri, screen, result, timings)
```

Routing rule:

```text
FULL  if event is not None                       # keypad finished or cancelled: decision turn
      or case_started
      or (tri and tri.category in SAFETY)        # SAFETY = {lost_or_stolen_card, scam_risk, cash_not_dispensed}
      or (tri and (tri.confidence < 0.6 or tri.needs_reasoning))
      or s.case.questions_asked >= 2             # demo playbooks decide after 2 questions
LITE  otherwise
```

## 7. Screen reader (`ocr.py`, written and tested)

- **Engine:** RapidOCR 3.10. Its default models are the bundled PP-OCRv6 small detection (9.5 MiB) and recognition (20.3 MiB) models, plus a 0.6 MiB angle classifier, so there is no download at runtime. It is created once at import time and warmed at startup.
- **Interface:** `read_screen(frames) -> ScreenRead(text, lines, best_index, text_ok)`.
- **Per frame:** EXIF-correct, convert to RGB, run the engine. If `txts` is `None` (a blank frame), the frame has no lines. Keep lines with score ≥ 0.55 and at least 2 characters.
- **Merging across frames:** de-duplicate on a normalised key, order top to bottom, join with `" | "`, and cap at 400 characters. `text_ok` means at least 8 letters or digits. `best_index` is the frame with the most recognised characters.
- **Measured:** 0.22 s for a 1280x720 frame on a laptop; up to 5 frames run serially in a worker thread, alongside triage. On Cloud Run (2 vCPU) the OCR step took 1.4 to 2.4 s per spoken turn on 6 Dec.
- **If the import fails** (a bad wheel), `turn.py` catches it and runs with OCR off, so the screen text is empty. A broken OCR wheel must not break the deploy.
- **Fallback:** when `text_ok` is false and the back camera was used, the agent gets the best frame with `media_resolution=MEDIA_RESOLUTION_MEDIUM`. Low resolution would make the text unreadable, and that is exactly the case the fallback covers.
- **Tests:** `tests/test_ocr_and_masking.py` (4 passing).

## 8. Triage (`triage.py`)

```python
class Triage(BaseModel):
    transcript: str            # original script; digits of PIN/OTP/CVV/card number replaced by '#'
    language: Literal["en", "hi", "bn"]
    english_gist: str          # 25 words at most
    yes_no: Literal["yes", "no", "none"]
    category: Literal["card_unreadable", "pin_not_set_new_card", "lost_or_stolen_card",
                      "cash_not_dispensed", "scam_risk", "other_atm_issue", "none"]
    confidence: float
    sentiment: Literal["calm", "worried", "distressed", "angry"]
    spoke_secret: bool
    needs_reasoning: bool
```

- **Request:** one user `Content` containing `Part.from_bytes(data=audio, mime_type=mime)` (keyword arguments only), followed by the prompt.
- **Config:** `response_mime_type="application/json"`, `response_schema=Triage`, `max_output_tokens=2048` (Devanagari and Bengali JSON needs room), `thinking_level="minimal"` (Flash-Lite's default). No `temperature`: Gemini 3.5 ignores it.
- **Measured:** 1.7-3.2 s on 5 Dec with a shorter prompt (about 350 tokens in and 85 out for an 8-second clip). With the final prompt on 6 Dec: about 950 tokens in and 125 out, and 1.7 to 2.4 s on Cloud Run.

Prompt (English, with values filled in):

```text
You are the first listener for Sahayak, a bank helper used at ATMs in India.
Listen to the audio clip. The customer speaks English, Hindi, Bengali, or a mix such as Hinglish.
The app's language setting is {lang_hint}.
Return JSON only.
- transcript: the words spoken in the clip, word for word, and nothing else. Write Hindi words in Devanagari and
  Bengali words in Bengali script, never in Latin letters (मेरा कार्ड, not "mera card"); English words as spoken.
  The customer may repeat the problem or say something new instead of answering Sahayak: transcribe it anyway.
  Never write words that were not spoken. Only when the clip has no speech at all: "".
  Replace every digit of a PIN, OTP, CVV or card number with '#'. Keep money amounts.
- language: main language, en, hi or bn. Hinglish counts as hi.
- english_gist: the meaning in English, 25 words at most.
- yes_no: whether this answers the last question with yes or no (haan, ji, ha, hyan, na, nahi, naa); otherwise none.
- category:
  card_unreadable: card not read, chip error, "unable to read card", card error
  pin_not_set_new_card: new card does not work, PIN not set, green PIN, activation (choose this even if
    they also say an old card was lost, as long as they talk about a new card)
  lost_or_stolen_card: card lost or stolen, unknown debits
  cash_not_dispensed: money debited but no or partial cash
  scam_risk: someone asked for OTP, PIN or CVV, a helpline from a web search, a screen-sharing app
  other_atm_issue: card kept by the ATM, wrong PIN or blocked, declined, limit, expired, ATM out of service
  none: nothing about a problem (for example only yes or no, or a greeting)
  If this is just an answer to Sahayak's question, keep the current problem as the category.
- confidence: 0 to 1 for the category.
- sentiment: calm, worried, distressed or angry.
- spoke_secret: true if they said a PIN, OTP, CVV or full card number.
- needs_reasoning: true if the request is unusual, mixes several problems, or is about lost money.
Context for yes_no and category only, never for the transcript:
Sahayak's last message was: "{last_agent_text}". Current problem: {case_category or "none yet"}.
```

Sahayak's last message goes at the end, marked as context for `yes_no` and `category` only. When it came first, the model sometimes answered that message instead of transcribing the clip. Measured on 6 Dec over eight fixture clips in five conversation states: with the old order, 7 of 120 calls gave an empty or invented transcript (once an invented name) and 5 wrote Hindi or Bengali in Latin letters; with this prompt, 0 of 240 and 0.


**Tap turns.** `Triage.from_tap(tap, s)` builds the result without calling the model: the tap word, the session language, `yes_no` set to the tap, the case category, confidence 1, the last sentiment, and both flags false.

**Masking.** `masking.mask_transcript` (written and tested) always masks runs of 12-19 digits. With `spoke_secret` it also masks every 4-6 digit run, so "5000 rupaye" survives otherwise.

**Errors.** `gemini.py` retries once after 1 s on 429 or 5xx. If triage still fails, or the transcript is empty, the agent is not called. The turn returns `prompts.SAY_AGAIN[lang]` ("Sorry, please say that again").

## 9. Agent (`agent.py`, `prompts.py`)

### 9.1 System instruction (built for each turn)

```text
You are Sahayak, the voice helper of Navodaya Bank, talking to a customer standing at an ATM in India.
Sound like a calm, kind bank officer speaking to someone anxious who may not know banking terms.

LANGUAGE: Reply only in {lang_name}. Hindi in Devanagari, Bengali in Bengali script.
ATM, PIN, card and UPI may stay as everyday words. Your text is read aloud by the phone:
no markdown, lists or emojis; numbers as digits; at most 2 short sentences, then at most 1 question.
Prefer questions the customer can answer with yes or no. Do not repeat a question already answered.

SAFETY, always:
- Never ask for or repeat a PIN, OTP, CVV, password or full card number. If the customer said one,
  gently tell them never to say it aloud, then continue.
- Bank actions (block card, set PIN) need the customer's yes and the secure keypad: call request_verification.
  Never accept digits by voice.
- Lost card or a scam: the first advice is to block the card. For a scam also say: never share an OTP, call 1930.
- State only these rights and rules: {rbi_facts}. Never invent rules, amounts or timelines.
- If you cannot fix the problem with the playbook, create a ticket for bank staff.

CUSTOMER: {name}. Cards: {masked cards: network, status, pin_set, reported_lost}.
Recent ATM transactions: {txns}.
Mention other cards or transactions only if they matter for the current problem.
ATM SCREEN (camera): "{s.last_screen_text or 'not read'}"
PROBLEM: {category}. Questions asked so far: {n}. Customer mood: {sentiment}.
PLAYBOOK:
{playbook for the category}

Finish every turn by calling reply_to_user. Call other tools before it only when needed.
```

`{rbi_facts}` is fixed text:

- failed ATM cash must be reversed by T+5 days, then Rs 100 per day;
- report an unauthorised transaction within 3 working days for zero liability;
- if the bank does not reply within 30 days, complain at cms.rbi.org.in;
- cyber fraud: call 1930.

### 9.2 Tools (function declarations)

| Tool | Arguments | Effect | Returns to the model |
|---|---|---|---|
| `request_verification` | `actions: [{action: block_card\|set_pin, card_last4}]` | writes `session.pad` (purpose verify, 2 min, 3 attempts); the turn's `action` becomes `open_pad` | `{status: "keypad_opened"}` |
| `block_card` | `card_last4` | `bank.consume_grant(sid, "block_card", card)`, then sets the card's status to blocked | `{status: "blocked"}` or `{error: verification_required\|card_not_found\|already_blocked}` |
| `start_pin_setup` | `card_last4` | `consume_grant(sid, "set_pin", card)`, then writes `session.pad` (purpose set_pin); the turn's `action` becomes `open_pad` | `{status: "pin_keypad_opened"}` or `{error}` |
| `raise_dispute` (designed, not built) | `txn_id` | the transaction must be `debited_not_dispensed`; sets it to `disputed`; creates a `cash_not_dispensed` ticket with `t5_due` = transaction date + 5 days | `{ticket_id, t5_due, compensation_per_day: 100}` |
| `create_ticket` | `category`, `severity`, `summary_en`, `summary_user`, `check_after_hours`, `customer_name?` | refused with `customer_name_needed` while the session has no name; then `tickets.create(...)`; the case becomes escalated; the turn's `action` becomes `ticket_created` | `{ticket_id}` |
| `reply_to_user` | `text`, `kind: ask_yes_no\|ask_open\|instruct\|resolved\|escalated` | ends the turn | (none) |

The five tools that exist are offered on every turn: `reply_to_user`, `create_ticket`, `request_verification`, `block_card` and `start_pin_setup`. `raise_dispute` is not declared, so the model cannot call it.

### 9.3 Loop

```python
config = GenerateContentConfig(
    system_instruction=system_text, tools=[Tool(function_declarations=enabled_tools())],
    tool_config=ToolConfig(function_calling_config=FunctionCallingConfig(mode="ANY")),
    automatic_function_calling=AutomaticFunctionCallingConfig(disable=True),
    thinking_config=ThinkingConfig(thinking_level="low"),
    media_resolution=MEDIA_RESOLUTION_MEDIUM if image else None)
contents = history_to_contents(s["history"][-12:]) + [user_content(user_text, image)]
for step in range(4):
    resp = await gemini.generate(model, contents, config)
    cand = resp.candidates[0] if resp.candidates else None
    calls = resp.function_calls or []
    if cand is None or cand.content is None or not calls:
        break                                              # malformed, blocked or empty
    contents.append(cand.content)                          # keeps thought signatures for this turn
    reply = next((c for c in calls if c.name == "reply_to_user"), None)
    results = {i: dispatch(c, s) for i, c in enumerate(calls)
               if c.name != "reply_to_user"}               # every other call runs first
    redo = any(r.get("error") in REDO for r in results.values())   # a ticket was refused or a tool failed
    if reply and not redo:
        return finish(reply.args, s)                       # appends "Ticket TKT-1042" if one was created
    contents.append(Content(role="user", parts=[           # one function response per call, in call order
        Part.from_function_response(name=c.name, id=c.id, response=results.get(i, NOT_SENT))
        for i, c in enumerate(calls)]))
return fallback(s)                                         # fixed words: the ticket number if one was filed,
                                                           # the name question if a name is still missing,
                                                           # otherwise "Sorry, please say that again"
```

- Only text is kept in history between turns, so thought signatures never have to be stored.
- `quick_replies` are filled in on the server from `prompts.YES_NO[lang]` when `kind == ask_yes_no`.
- `case.questions_asked` goes up by one when `kind` is `ask_yes_no` or `ask_open`.
- `finish()` adds the ticket number to the reply text when `create_ticket` ran in this turn, so the user always hears it.

### 9.4 Event texts (sent as the user message when the keypad finishes)

- `pad_verified`: "[event] The customer finished the secure keypad. Verified for: block_card 4321, set_pin 8890. Continue."
- `pin_set`: "[event] A new PIN was set for card 8890 on the secure keypad."
- `pad_cancelled`: "[event] The customer closed the keypad without finishing."

### 9.5 Playbooks (demo-length: decide after 2 questions)

`card_unreadable`:

```text
Goal: get the card working now, or arrange a replacement.
1. Ask if they inserted the card chip-first, facing the arrow. If no: explain, and ask them to try again.
2. Ask if it failed at another ATM too, or if the chip looks scratched or damaged.
3. If yes to either: the card is likely faulty. Call create_ticket (category card_unreadable, severity medium,
   check_after_hours 24) for a replacement card. Tell them cash is still possible with UPI cash withdrawal at
   ATMs that show the UPI option, and give the ticket number.
```

- `pin_not_set_new_card` (Flow A): get consent, then verify, block the lost card, and set the new PIN.
- `lost_or_stolen_card`: block first.
- `cash_not_dispensed`: no retry, then the T+5 rule and a ticket.
- `scam_risk`: the safety script first; if something was shared or money has moved, offer the block, 1930 and a ticket.
- `other_atm_issue`: one compact playbook built from HLD section 6.

## 10. Bank-core mock (`bank.py`)

- **Seeding:** on startup, and on `/api/console/reset`, write `customers/cust_suresh`, `secrets/cust_suresh_mpin` (bcrypt of `DEMO_MPIN`) and the sample transaction. The reset also clears the card's blocked state and the PIN hash.
- **Keypad tokens:** `secrets.token_urlsafe(16)`, valid for 2 minutes, with 3 mPIN attempts.
- **`POST /bank/pad/verify`:** checks the token and the expiry, then the mPIN with `bcrypt.checkpw`. A wrong mPIN decrements `attempts_left` and returns it, so the video can show the exception. On success it writes `grant = {actions: [...each used: false], expires_at: now + 2 min}` and clears `pad`.
- **`POST /bank/pad/set_pin`:** checks the token and that the purpose is `set_pin`. `pin == pin_confirm`, 4 digits, and not in a short weak list (`0000`, `1111`, `1234`, ...). It writes the bcrypt hash and sets `pin_set: true`.
- **`consume_grant(sid, action, card)`:** reads the session's grant. It must exist and not be expired, and the action-and-card pair must be listed and unused. It marks the pair used and writes `grant` back at once. The in-memory session used by the agent is updated too, and the turn's later `update()` never writes `grant`.
- **No digits leak:** the keypad endpoints read the body into local variables only. Request bodies are never logged; logs hold paths, status codes and timings only.

## 11. Tickets, follow-up agent and notifications

### 11.1 Creating a ticket (`tickets.create`)

- The ID comes from `counters/tickets`, formatted as `TKT-1042`.
- `FRAMES[sid]` is copied to `evidence/{tid}_0..1`. Frames are already re-encoded to at most 1024 px at quality 70. Any frame over 350 KB is dropped. The write is wrapped in try/except so a photo problem never blocks the ticket.
- `agent_check_after_hours` stores the agent's choice. `next_check_at` = now + `FOLLOWUP_DEMO_MINUTES` when that is set, otherwise now + the agent's hours.
- **One ticket per problem.** `create_ticket` returns the existing ticket when the case already has one. A later spoken turn on a problem that already has a ticket keeps that case, so no second ticket is filed.
- If email is on, send to `BANK_INBOX`:
  - subject `[SAHAYAK TKT-1042] Card unreadable - Ramesh Kumar` (the name on the ticket), sent as "Sahayak for" followed by the ticket's bank;
  - body: the English summary, the customer-language summary, the screen text and a console link;
  - `Reply-To`: `GMAIL_USER`.

  The SMTP call runs in a worker thread while the agent writes its reply (15 s socket timeout, 25 s in all). The request waits for it before it responds, because Cloud Run throttles CPU after the response is sent.

### 11.2 Staff console update

This appends `{source: "console", status, text_en}` to `bank_updates`, sets `status` and sets `next_check_at = now`. "Run follow-up now" calls `followup.run()` directly, so the video doesn't wait for the scheduler.

### 11.3 Follow-up agent (`followup.run(now)`), serialised by a process-wide lock

```text
1. If email is on: open Sahayak's own mailbox (GMAIL_USER) over IMAP.
   Search UNSEEN messages whose subject contains "SAHAYAK" and keep those tagged [SAHAYAK TKT-n].
   A reply counts only when its From address is BANK_INBOX (compared without case; for Gmail also
   without dots). Mail from GMAIL_USER itself is skipped. Other tagged mail is ignored and logged.
   For each reply: take the text/plain part, cut the quoted text (lines starting with '>', and everything
   from "On ... wrote:"), and set the status by keyword: reject/declined/not approved -> rejected;
   resolved/fixed/completed/delivered/done -> resolved; approve/dispatch/issued/sent -> approved;
   otherwise in_progress.
   Append {source: "email", status, text_en: reply text, max 1,000 characters}. Fetching marks the message seen.
2. For every ticket, filtered in Python:
   new = bank updates the customer has not been told about (len(bank_updates) > notified_count), whatever the status;
   due = status in (open, in_progress, approved) and next_check_at <= now.
   Skip the ticket when there is nothing new and it is not due.
3. For each ticket left:
   a. If there are new updates: compose one customer message (step 4) and deliver it (11.4).
      Set notified_count = len(bank_updates).
      Write check_log += {at: now, result: "Bank update sent to customer (in-app, push ..., email ...)"}.
   b. Otherwise: write check_log += {at: now, result: "Checked with the bank: no change yet"}.
      (SLA reminder emails to the bank were designed and not built.)
   c. Set next_check_at = now + interval. The interval is FOLLOWUP_DEMO_MINUTES, or the agent's hours.
4. Compose on Flash-Lite, thinking low, returning JSON {title, text} in the ticket's language:
   "Tell the customer this bank update in simple {lang}: 2 sentences at most. Include what happens next
   and the ticket number. No markdown."
```

The console's ticket view shows "Next automated check at 21:47 (agent chose 24 h; demo override 1 min)" and the last 3 `check_log` lines. That makes the scheduled checks visible in the video.

### 11.4 Delivery (`notify.deliver`)

- **In-app:** always write a `notifications` document.
- **Push:** if the session has a subscription, call `pywebpush.webpush(subscription, json.dumps({title, body, url: BASE_URL}), vapid_private_key=..., vapid_claims={"sub": VAPID_SUBJECT}, ttl=300)`. Build a fresh claims dict on every call, because the library mutates it. On `WebPushException` with `e.response.status_code` 404 or 410, delete the subscription.
- **Email:** if email is on, use `smtplib.SMTP("smtp.gmail.com", 587, timeout=15)` with STARTTLS and the app-password login, and send to `CUSTOMER_EMAIL`. The subject carries the ticket number but **not** the `[SAHAYAK TKT-` tag. Body: the message in the user's language, then one English line.
- SMTP and IMAP run in `to_thread`. Each channel's result is recorded in `channels`.

## 12. Frontend

### 12.1 Customer app (`index.html`, `app.js`)

**Session:** `session_id` is kept in `localStorage` and sent to `/api/session`, so a reload or a tap on a notification resumes the same session and ticket. On load, the app fetches notifications it missed.

**Screens:**

1. **Welcome:** bank name, the en/hi/bn language chips (only a hint for triage), an optional name field, and a big Start button. The Start tap unlocks audio: the app speaks a single space.
2. **Camera:**
   - live preview from `getUserMedia({video: {facingMode: "environment", width: {ideal: 1280}}})`, video only;
   - a button to flip camera (environment or user);
   - a big mic button: tap to start, tap to stop, automatic stop at 20 s.
3. **Thinking:** three steps that tick as they finish: Reading screen, Understanding you, Replying.
4. **Conversation:**
   - bubbles with the transcript, a strip of kept frame thumbnails with "Screen read: ...", and the reply;
   - yes/no buttons under the reply, a replay button, and the mic button.
5. **Keypad overlay:** a full-screen 3x4 keypad with dots instead of digits, and an "attempts left" line.
6. **Notification banner:** a short toast for each update. If speaking is blocked (no recent tap), it shows "Tap to hear".

**Capture (`capture.js`):**

```text
on mic tap:
  speechSynthesis.cancel()                                  # stop any reply that is still speaking
  mic = getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}})   # opened only now
  recorder = new MediaRecorder(mic, {mimeType: first supported of
                               ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"]})
  every 300 ms while recording:
    draw the video frame onto a 320x180 canvas and convert it to grey
    sharp = variance of the Laplacian; skip the frame if sharp < SHARP_MIN (start at 60; tune on the phone)
    capture JPEG (1280 wide, quality 0.8) when it is the first acceptable frame, or
      when its mean grey difference from the last kept frame is > 6
    always remember the latest acceptable frame as "last"
  on stop: kept = kept + last (deduplicated), keep the sharpest 5 at most and at least 2 when available
           mic.getTracks().forEach(t => t.stop())            # mic closed again
           recordings shorter than 0.7 s are ignored
           POST /api/turn with the audio, the frames and the camera facing
```

**Speaking (`speak.js`):**

```text
voices = speechSynthesis.getVoices()     # wait for voiceschanged, up to 1 s, the first time
norm(v) = v.lang.replace("_", "-")       # some Android builds report hi_IN
pickVoice(lang): exact en-IN / hi-IN / bn-IN, else any voice whose lang starts with the code
speak(text, lang):
  voice = pickVoice(lang)
  if no voice: POST /api/tts and play the MP3          # P0: Bengali must always speak
  else split at । . ? ! and queue one utterance per sentence (voice, lang = norm(voice), rate 0.95)
```

**Keypad (`pad.js`):** digits live only in a local array inside a closure. They are never put in the DOM as text, never logged, and never sent to `/api/turn`. Submit posts to `/bank/pad/verify` or `/bank/pad/set_pin`. On `ok` the app posts `/api/turn` with `event=pad_verified` or `event=pin_set`. Closing the keypad sends `event=pad_cancelled`. The array is cleared after each submit.

**Push (`push.js`):** after a ticket is created the app shows a "Get updates on this phone" button. Tapping it:

1. calls `Notification.requestPermission()`;
2. registers `/sw.js` (served from the root, so its scope covers the whole app);
3. calls `pushManager.subscribe({userVisibleOnly: true, applicationServerKey})`;
4. posts the subscription to `/api/push/subscribe`.

`sw.js` shows the notification and opens `BASE_URL` on click. The app then resumes the session from `localStorage`.

**UI words (`i18n.js`):** button labels and step names in en, hi and bn. Yes/no: Yes/No, हाँ/नहीं, হ্যাঁ/না.

### 12.2 Staff console (`console.html`, `console.js`)

- On first use the console asks for the key and keeps it in `localStorage`. A link ending in `#key=...` (from the demo page) sets it without typing.
- **Ticket list:** refreshed every 10 s, showing ID, category, severity, status, a mood chip, the customer's name, age and the next automated check.
- **Detail view:** both summaries, transcript, screen text, photos, bank updates, the check log, a status drop-down, an English note box, and a Send update button.
- **Buttons:** "Run follow-up now" and "Reset demo".

### 12.3 Voice check (`voices.html`)

This page lists the phone's voices, normalised, with a test button for en-IN, hi-IN and bn-IN. Open it on the demo phone before recording.

### 12.4 Mock ATM screen (`atm.html`, `atm-screens.js`, `atm/`)

A page to point the phone's camera at. It shows one of six drawn error screens (all headed NAVODAYA BANK ATM) or one of six photos of real ATM screens. A picker at the bottom, the number keys and the arrow keys switch the screen; `?s=<id>` opens one directly. The picker shows when the mouse moves or the page is tapped and hides 3 seconds later with no fade, because OCR reads its labels if they are in the frame. `atm-screens.js` holds the one list that both this page and the demo page use.

### 12.5 Demo page (`demo.html`)

One page with everything needed to try the prototype: the app link with a QR code (`/api/qr.png`), the console link and key, the ATM screens, the demo mPIN and sample sentences. The console key is never in the file. The page reads it from the link (`demo.html#key=...`) or from `localStorage`, where the console also keeps it, takes it out of the address bar, shows it as dots until "Show" is pressed, checks it against `/api/console/tickets`, and opens the console with `console.html#key=...`.

## 13. Deployment (`deploy.sh`)

One script deploys everything. The project and region default to `sahayankjsm` and `asia-south1`; set `PROJECT` and `REGION` in the environment to deploy elsewhere ([SETUP.md](SETUP.md) walks through a new project). It:

1. reads the settings that must stay private from a git-ignored `.env.deploy`: `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `BANK_INBOX`, `CUSTOMER_EMAIL`, `CONSOLE_KEY`, `JOB_TOKEN` and the three `VAPID_` values. The script stops if one of them is not set;
2. writes them, together with `STORE=firestore`, the project, the region and `FOLLOWUP_DEMO_MINUTES=1`, to a temporary env file that only the owner can read (mode 600) and that is deleted when the script ends;
3. runs `gcloud run deploy sahayak --source .` in asia-south1 with `--env-vars-file`, so no secret is on that command line. Other flags: the service account `sahayak-run`, `--allow-unauthenticated`, 2 CPU, 2 GiB, `--min-instances 1 --max-instances 1`, concurrency 20, timeout 120 s;
4. on the first deploy, reads the service URL and sets `BASE_URL` to it. Later deploys put the known URL in the env file;
5. creates the Cloud Scheduler job `sahayak-followup`, or updates it when it exists: every minute, `POST {URL}/jobs/followup` with body `{}` and the headers `X-Job-Token` and `Content-Type: application/json`. The job token is passed to `gcloud scheduler` as a header flag.

Set up once by hand on 5 Dec: the APIs, the Firestore (default) database in asia-south1, the service account with `roles/aiplatform.user`, `roles/datastore.user` and `roles/secretmanager.secretAccessor`, and `roles/run.builder` for the Compute Engine default service account, which source deploys need.

- Secrets stay out of the repo and out of the container image: they live in `.env.deploy` and in the Cloud Run service's environment.
- `STORE=firestore` from the very first deploy, and always one instance, so sessions never vanish between requests.
- `--source` builds with Cloud Build, about 4-8 minutes per build with the OCR dependencies. Develop and test locally and deploy rarely. After recording, set `--min-instances 0`.
- `Dockerfile`: `python:3.12-slim`, `pip install -r requirements.txt`, copy `app/` and `web/`, `CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}`. No `libgl1` is needed with opencv-headless. The build imports the OCR engine once so a bad wheel shows up in the build log, and `turn.py` guards the import, so a bad OCR wheel cannot take the service down.

## 14. Tests and checks

| Test | Proves |
|---|---|
| `test_ocr_and_masking.py` (done, 4 passing) | ATM text read and de-duplicated; blank frame not `text_ok`; card numbers masked; amounts kept unless a secret was spoken |
| `test_bank.py` (5 tests) | a grant is single-use, **including after a turn saves the session**; a grant covers only the listed action and card; an expired grant is refused; the mPIN pad closes after 3 wrong tries; the typed mPIN and PIN appear in no stored document and no log record, and set_pin needs a matching confirmation (`test_typed_digits_never_stored_or_logged`, criterion S5) |
| `test_followup.py` | email parsing: subject tag, quoted text cut, own mail skipped, keyword status; a console update leads to one notification, not two |
| `test_name.py` | a name is cleaned; a ticket is refused until a name is known; a typed name wins and survives a turn's session save; the bank email and console carry it; the demo page's QR code decodes to the app address |
| `test_banks.py` | the bank is read from screen text (logo quirks, dropped spaces, first bank wins); the prompt, ticket and both emails follow it; a turn stores it and keeps it when a later screen names no bank |
| `scripts/smoke.py` | against a running server: the en, hi and bn fixture clips plus the ATM image give the right language, category and reply script |
| Human phone checks | on the deployed service: a full turn with a real voice and the camera; then ticket, console, push and email |

## 15. Added on 6 Dec: the customer's name and the bank on the screen

**Name on the ticket.** A ticket is filed in the customer's own name, not the name on the mock bank record.

- The welcome screen has an optional name field. The app keeps it in `localStorage` and sends it with `/api/session`. `tickets.clean_name` keeps letters of any script, dots, hyphens and apostrophes, turns everything else into a space and cuts at 60 characters, because the name reaches a prompt, an email subject and two pages.
- When the session has no name, the system instruction's CUSTOMER line becomes `prompts.NAME_UNKNOWN`: ask what name to put on the ticket (kind `ask_open`) before `create_ticket`, pass the answer as `customer_name` in English letters, use "Not given" if the customer will not say it, never guess.
- The code enforces it. `create_ticket` returns `customer_name_needed` until a name is known, then stores the name on the session. A name with letters outside the Latin script is sent back once (`customer_name_in_english`), because the live model sometimes wrote the name in Devanagari; a second spelling in another script is accepted. "Not given" (or another word that is not a name, such as "Unknown") is accepted only when Sahayak's previous reply was an open question, so the model cannot skip the question; it goes on that ticket only and is not stored as the session's name.
- A reply that arrives in the same response as a refused `create_ticket`, a refused bank action (no keypad grant, unknown card) or any tool call that failed is not used, since it would promise something that did not happen. A keypad that only that reply announced does not open. The model gets every result (and `not_sent` for the reply) and answers again. If no usable reply comes within four rounds, Sahayak speaks in fixed words: the ticket number if a ticket was filed, the name question (`prompts.ASK_NAME`) if a name is still needed, otherwise a request to say it again.
- A keypad opened in the same turn as a ticket stays on screen, because the spoken reply tells the customer to use it. The ticket number is still spoken.
- Ticket decisions belong to Flash. When the turn was routed to Flash-Lite and its first response asks for `create_ticket`, nothing is run and the whole turn is given to Flash (`agent.run`); the response then reports Flash as the model. In testing, Flash-Lite sometimes filed a ticket after one question and without asking the name.
- One open ticket per problem: `create_ticket` returns the existing ticket when the turn, the case, or the session's own tickets already hold an open one in the same category.
- A name needs at least one letter. `/api/turn` also takes the typed `name`, used only when the turn has to start a new session (for example after "Reset demo" with the app left open).
- With a name typed up front the instruction is the same as before, so the tested flows do not change. The keypad flows never ask for a name.
- The ticket stores `customer_name`. The bank email subject and body, the console list and detail, and the app's top bar show it.

**Bank from the ATM screen (`banks.py`).** `banks.detect(lines)` looks for about twenty Indian banks in the OCR lines with regular expressions (spaces optional, because OCR drops them; `OSBI` counts as SBI, because the round logo reads as an O). Names match as whole words only, and "Reserve Bank of India" is not taken for Bank of India. The bank named first on the screen wins. There is no model call.

- A turn that reads a screen naming a bank stores it as `session.bank_name`. Within one problem, a screen that names none keeps the last one. A new problem starts from the screen in front of the camera: if that screen names no bank, the bank goes back to Navodaya Bank (`banks.DEFAULT`). A one-letter misread of the drawn screens' header, such as NAVOOAYA, still counts as Navodaya.
- `prompts._for_bank` replaces the demo bank's name in the system instruction and in the follow-up prompt, so Sahayak speaks for the bank it sees. The ticket stores `bank_name`; emails, the follow-up line, the console detail and the app's top bar use it. The turn response carries `bank` and `screen_bank` (the bank read in this turn, or empty).
- The customer record, cards and keypad are the same mock data whichever bank is shown.

**Safe to reset at any moment.** "Reset demo" can land while a turn, a bank email or a follow-up run is still writing. Such a late write used to leave a half-written record with no id, which then broke the console list, the follow-up job and the next reset. Now every listed document carries its id (`store.list`), so the reset deletes it; the console and the follow-up job skip records that are not whole; the late writers check the ticket still exists; and a session that is not whole is replaced by a new one. The turn response carries `push_on`, so the app offers "Get updates on this phone" again after a reset.

**Tests.** `tests/test_name.py` (21) and `tests/test_banks.py` (5) bring the suite to 40. Nine of them drive the agent loop with a scripted stand-in for Gemini. `scripts/smoke.py` also runs the name-by-voice flow in Hindi, Bengali and English.
