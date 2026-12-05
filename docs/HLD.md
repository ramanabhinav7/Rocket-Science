# Sahayak: High-Level Design

Prototype for **Build with Google Gemini** (YourStory, Google Cloud, H2S), problem statement PS 03, Customer & Frontline Voice Agents.
Team Rocket Science (Abhinav Dubey, Indranil Mondal). Version 1, 5 Dec 2026. The demo video is due the morning of 6 Dec 2026.
The build spec is in [LLD.md](LLD.md).

## 1. What we are building

Sahayak is a voice-first banking helper for people stuck at an ATM in India. The customer opens a web link on their phone, points the camera at the ATM screen and says what is wrong in English, Hindi or Bengali. Sahayak reads the screen, works out the likely cause with short yes/no questions, and answers out loud in the same language using the phone's own voice.

If Sahayak can fix the problem with the bank, it does: for example it blocks a lost card or sets a new card's PIN, through a secure keypad that the AI never sees. If it cannot, it files a bilingual ticket with the ATM photo for bank staff. A follow-up agent then checks the ticket on a schedule and tells the customer about every update, in the app, by push notification and by email.

### 1.1 Success criteria (each is checked on the deployed URL)

| # | Criterion | How we check |
|---|---|---|
| S1 | On an Android phone in Chrome, the user speaks Hindi, Bengali or English and hears the reply in the same language, in that language's script, about 5 s after they stop speaking | Three tries per language; the API returns per-step timings |
| S2 | For "card unreadable / chip error", Sahayak asks at most 4 yes/no questions and ends with a fix or an escalation | Walk the playbook in front of an ATM error screen (real or printed) |
| S3 | Escalation creates a ticket with an English summary, a summary in the user's language, the ATM photo, the transcript and the customer's mood, visible in the staff console | Open the console after S2 |
| S4 | When staff update the ticket (console, or by replying to the bank email), the user gets a push notification and an email in their language within 2 minutes, and a spoken update when they return to the app | Watch the phone with Sahayak in the background, then reopen it |
| S5 | PIN and mPIN digits typed on the keypad go only to the bank module: never into a Gemini request, a log line or a stored transcript. Digits the user says aloud reach Gemini as audio, so triage masks them in the transcript and the agent warns the user | Automated test `test_typed_digits_never_stored_or_logged` in `tests/test_bank.py`: the typed mPIN and PIN appear in no stored document and no log record. Plus a log search after a run |
| S6 | Everything runs on Google Cloud: Cloud Run and Firestore in asia-south1 (Mumbai), Gemini through the Vertex AI Mumbai endpoint | Cloud console. Both models were called successfully in asia-south1 on 5 Dec |

### 1.2 Scope for tomorrow

- **P0, the video cannot happen without it:**
  - voice and camera turn; screen reading; triage and diagnosis in 3 languages;
  - spoken reply, with a cloud voice when the phone lacks one (so Bengali always speaks);
  - ticket and staff console;
  - scheduled follow-up whose checks are visible in the console, with an in-app spoken update;
  - a console button that resets the demo for retakes;
  - deployed on Cloud Run.
- **P1, in the video if ready by about 03:30:**
  - secure keypad that blocks the old card and sets the new card's PIN (the PDF's Flow A);
  - email to the customer and to the bank, and bank replies read from Sahayak's inbox;
  - push notifications.
- **P2, only if time is left (designed, not built):** ATM cash-not-dispensed dispute with T+5 tracking (Flow B, the `raise_dispute` tool); SLA reminder emails to the bank; polish of the fraud warning (Flow D).
- **Not in this prototype:** real bank integration, customer login or KYC, Gemini Live streaming, ADK and a separate MCP server, analytics, production hardening.

### 1.3 Added on 6 Dec

- **The customer's name.** Sahayak asks for the customer's name by voice before it files a ticket, or the customer types it on the first screen. The ticket, the bank email and the staff console carry that name.
- **The bank on the screen.** The app shows the bank whose ATM the camera is looking at, read from the screen text (for example SBI or HDFC Bank), and Sahayak speaks for that bank. When the screen names no bank it stays Navodaya Bank, the mock bank.
- **Mock ATM page and demo page.** `/atm.html` shows six drawn error screens and six photos of real ATM screens to point the camera at. `/demo.html` lists every demo link on one page.

LLD section 15 has the details.

## 2. What this design is based on

- **The team's idea submission (12-slide PDF).** Sahayak, a "zero-PIN multilingual voice banking agent", with flows A Card Recovery (P0), B ATM Dispute (P1), C Staff Hand-off (P0) and D Fraud Guard (P1).
- **The team brief of 5 Dec.** ATM trouble-shooting by camera and voice; 2-5 distinct frames read by a small OCR model; a cheap Gemini model classifies first; the reply comes back as text in the user's language and the phone's TTS reads it; a yes/no question loop; mock bank tickets; a scheduled follow-up agent; notifications in the app, by push, by email, and through a bank email loop. Languages: English, Hindi, Bengali.
- **The hackathon,** per the YourStory launch article of 20 Nov 2026:
  - Shortlisted teams get USD 100 of Google Cloud credit and submit a 1-2 minute demo video.
  - Participants build "voice-first agentic workflows" with Gemini. The solution "should coordinate multiple steps, handle exceptions, and involve a human when approval or judgment is required."
  - Judging covers use case and business impact, effective use of Gemini Enterprise capabilities, product quality and execution, innovation, and presentation.
- **Research run on 5 Dec 2026.** Facts and sources are in section 9.

## 3. Decisions, and how they differ from the submitted PDF

| Area | PDF (idea round) | Prototype | Why |
|---|---|---|---|
| Voice loop | Gemini Live API, streaming audio both ways over a WebSocket | Turn-based. The phone records each answer, Gemini hears the clip, the reply comes back as text and the phone's own voice reads it | Live audio output was 62% of the PDF's cost per call. This removes it, and the streaming server with it. Live remains the upgrade path |
| Understanding speech | Gemini Live native audio | One Gemini Flash-Lite call per answer transcribes the clip, detects en/hi/bn and classifies the problem (team choice, 5 Dec) | Handles Hinglish and needs no language picker |
| Reading the ATM | Image frame sent to Gemini Live | OCR on up to 5 distinct frames on our server; the text goes to Gemini. The image is sent only when OCR finds almost nothing | Every turn stays text-only, so later turns stay cheap, and the app can show "screen read: ..." |
| Model routing | One Live model | Flash-Lite triages every spoken answer and answers the simple follow-ups. Flash takes the first turn of a case, the safety categories, unclear or unusual speech, keypad events, and every turn once two questions have been asked | The step that runs on every spoken answer uses the cheaper model. Measured on 6 Dec, most agent turns ran on Flash, so the saving comes from small prompts, no audio output and OCR instead of images, not from the routing (section 7) |
| Agent runtime | ADK `run_live` with McpToolset calling a FastMCP bank-core (2 Cloud Run services) and 9 tools | One Cloud Run instance. Gemini function calling via the google-genai SDK with 5 tools: `request_verification`, `block_card` and `start_pin_setup` keep the PDF's names; `create_ticket` replaces `handoff_to_staff`; `reply_to_user` ends every turn. `raise_dispute` was designed and not built. Customer context goes into the prompt instead of `get_customer_context` and `list_cards`. Bank-core is a separate module | One deploy tonight. The tool contracts can move behind FastMCP later without changing the agent |
| Data | SQLite | Firestore (Native) | Survives redeploys and more than one instance; the free tier covers the demo |
| Frontend | React + Vite | Plain HTML and JavaScript, no build step | Fewer moving parts for a one-day build |
| Flows | A, B, C, D | ATM trouble-shooting (new, P0), C hand-off (P0), A card recovery (P1). B and D are playbooks only: B ends in a ticket, with no dispute tool and no T+5 tracking | Team brief, and the scope answer of 5 Dec |

## 4. Architecture

```mermaid
flowchart LR
  subgraph Phone["Customer phone, Android Chrome"]
    UI["Sahayak web app<br/>camera, mic, frame picker"]
    TTS["Phone text-to-speech"]
    PAD["Secure keypad<br/>no AI"]
    SW["Service worker<br/>push"]
  end
  subgraph Run["Cloud Run service: sahayak, asia-south1"]
    TURN["Turn API"]
    OCR["Screen reader<br/>PP-OCR on ONNX, CPU"]
    TRI["Triage<br/>Flash-Lite"]
    AG["Agent<br/>Flash or Flash-Lite, tools"]
    BANK["Bank-core mock<br/>verification gate, PIN hashes"]
    TKT["Tickets"]
    FU["Follow-up agent"]
    NOTE["Notifier<br/>in-app, push, email"]
    CON["Staff console"]
  end
  GEM["Vertex AI Gemini<br/>asia-south1"]
  FS[("Firestore<br/>asia-south1")]
  SCH["Cloud Scheduler<br/>every minute"]
  GM["Gmail<br/>SMTP send, IMAP read"]
  CTTS["Cloud Text-to-Speech<br/>fallback voice"]

  UI -->|"audio clip + frames"| TURN
  TURN --> OCR
  TURN --> TRI --> GEM
  TURN --> AG --> GEM
  AG -->|"tool calls"| BANK
  AG -->|"create_ticket"| TKT
  PAD -->|"HTTPS, the only path for digits"| BANK
  TURN -->|"reply text"| UI
  UI --> TTS
  UI -.->|"no phone voice for the language"| CTTS
  SCH --> FU
  FU --> TKT
  FU -->|"read bank replies"| GM
  FU --> NOTE
  NOTE --> SW
  NOTE -->|"email customer"| GM
  TKT -->|"email bank"| GM
  CON --> TKT
  TKT --> FS
  BANK --> FS
```

Components (detail in the LLD):

1. **Web app,** static files served by the same service. Capture, frame picking, upload, spoken replies, yes/no buttons, notifications, the keypad overlay and the push subscription.
2. **Turn API.** One request per user answer. It runs OCR and triage in parallel, then the agent. It returns the reply text, an optional UI action (open the keypad, ticket created) and timings.
3. **Screen reader.** PP-OCR models on ONNX Runtime on the server CPU, loaded once. It returns de-duplicated screen text and the index of the best frame.
4. **Triage** (Gemini Flash-Lite). From the audio clip it returns the transcript, language, problem category, yes/no answer, sentiment, a "spoke a secret" flag and a confidence, as JSON against a schema.
5. **Agent** (Gemini Flash or Flash-Lite). Gets the category playbook, the customer context, the screen text and the conversation history. It calls tools and always finishes by calling `reply_to_user`.
6. **Bank-core mock.** One demo customer, Suresh Yadav of the fictional Navodaya Bank, with an old RuPay card reported lost but still active, a new Visa card with no PIN yet, and a recent failed ATM withdrawal.
   - Tools the agent can call: `request_verification`, `block_card` and `start_pin_setup` (bank-core), `create_ticket` (the hand-off to staff) and `reply_to_user`, which ends every turn. `raise_dispute` was designed and not built.
   - Mutations need a verification grant, and only the keypad can create one.
7. **Tickets and staff console.** A bilingual ticket with photos, transcript and sentiment, in the customer's own name. Staff change the status and write updates, which is the human approval step. (An SLA on the ticket was designed and not built.)
8. **Follow-up agent.** Cloud Scheduler calls it every minute. It:
   - reads email replies sent from the bank's inbox and spots ticket changes or checks that are due;
   - writes the customer message in their language and sends it on every channel.

   Reminding the bank when an SLA is near was designed and not built.
9. **Notifier.** In-app messages (polled every 5 s and spoken), Web Push (VAPID keys, no Firebase project needed) and email (Gmail SMTP).

## 5. Key flows

### 5.1 One turn: speak and show

```mermaid
sequenceDiagram
  participant U as User
  participant P as Phone app
  participant R as Cloud Run
  participant G as Gemini on Vertex AI
  U->>P: tap mic, point camera, speak
  P->>P: keep up to 5 sharp, different frames
  U->>P: tap stop
  P->>R: POST /api/turn with audio and frames
  par screen
    R->>R: OCR frames to screen text
  and speech
    R->>G: triage on Flash-Lite: transcript, language, category
  end
  R->>G: agent on Flash or Flash-Lite: playbook, context, screen text
  G-->>R: tool calls, then reply_to_user
  R-->>P: reply text, language, optional action
  P->>U: shows the text and speaks it with the phone voice
```

### 5.2 Diagnose with yes/no

The agent follows the playbook for the category (section 6) and asks one yes/no question per turn. The user can tap Haan/Na (or Hyan/Na, Yes/No) or speak. A tap skips triage, so the listening step costs nothing and the reply comes in about 1 s.

### 5.3 Secure action (PDF Flow A, P1)

1. The agent explains the risk and asks for consent.
2. It calls `request_verification` with the actions and cards, and the app opens the keypad.
3. The user types their mPIN. Bank-core checks it against a bcrypt hash and stores a grant: the listed actions on the listed cards, each usable once, for 2 minutes.
4. The app tells the agent "verified". The agent calls `block_card`, then `start_pin_setup`, which opens the keypad for the new PIN, typed twice.
5. Bank-core stores the PIN hash, and the agent confirms "your new card is ready for the ATM".

Gemini is only told that the keypad check passed, for which action and card, and later that a PIN was set for which card. It never sees a digit.

### 5.4 Escalate, follow up, notify

```mermaid
sequenceDiagram
  participant A as Agent
  participant T as Tickets in Firestore
  participant B as Bank staff: console or email
  participant S as Cloud Scheduler
  participant F as Follow-up agent
  participant U as User phone
  A->>T: create_ticket with both summaries, photo, next check
  T->>B: ticket in console, email with subject [SAHAYAK TKT-1042]
  A-->>U: ticket number, "we will keep you posted"
  B->>T: staff update in console, or email reply
  S->>F: every minute
  F->>T: changed or due tickets, new bank emails
  F->>F: write the update in the user's language on Flash-Lite
  F->>U: in-app spoken, push, email
  F->>T: set next check time
```

An email reply counts only when it comes from the bank's inbox. Reminding the bank when an SLA is near was designed and not built.

## 6. Problem categories and playbooks (India)

| Category | Typical screen text or words | Yes/no questions that tell causes apart | Fix on the spot | Escalate when |
|---|---|---|---|---|
| `card_unreadable` (the brief's main case) | "UNABLE TO READ CARD", "CARD ERROR", "chip read nahi ho raha" | Inserted chip first, facing the arrow? Chip clean and not scratched? Worked at another ATM or shop recently? | Re-insert as shown; wipe the chip with a dry cloth; try another ATM; use UPI cash withdrawal if the ATM offers it | Fails at 2 ATMs, or the chip is visibly damaged: ticket for a replacement card |
| `pin_not_set_new_card` (Flow A) | "PIN NOT SET", "INVALID PIN" on a new card | Is the card new? PIN set since it arrived? Is the old card lost? | Set the PIN on the secure keypad (P1), or green PIN at the bank's ATM | Keypad fails or the OTP does not arrive |
| `lost_or_stolen_card` | "card kho gaya", "chori ho gaya" | Is the card with you? Any debit SMS you do not recognise? | Block now (keypad, P1) | Always. Block first; reporting within 3 working days keeps liability at zero |
| `cash_not_dispensed` (Flow B) | "UNABLE TO DISPENSE CASH", debit SMS but no cash | Debit SMS received? Any cash in the tray? | Keep the slip, note the ATM, do not retry | Always: a ticket for bank staff (the dispute tool was designed and not built). The bank must reverse by T+5, then Rs 100 per day |
| `card_retained` | "CARD RETAINED", "card andar reh gaya" | Did the machine keep it after a wrong PIN or a timeout? | Do not accept help from strangers | Always: block and reissue |
| `wrong_pin_blocked` | "INCORRECT PIN", "PIN TRIES EXCEEDED" | How many wrong tries? Does it say blocked? | Stop trying | If blocked |
| `txn_declined` | "DECLINED", "LIMIT EXCEEDED", "INSUFFICIENT FUNDS" | Enough balance? Daily limit used? ATM use switched on in the bank app? | Check balance and limits; switch on ATM use | Settings are on and it still declines |
| `scam_risk` (Flow D) | someone asked for an OTP or PIN; a "helpline" number from a web search | Did anyone ask for OTP, PIN or CVV? Did you install a screen-sharing app? | Never share; uninstall the app; block the card | Money has moved: block and call 1930 |
| `card_expired`, `atm_out_of_service`, `partial_cash`, `unauthorized_txn`, `other` | | Short playbooks in the LLD | | |

To keep misroutes on camera low, triage uses 6 categories:

- 5 with their own playbook: `card_unreadable`, `pin_not_set_new_card`, `lost_or_stolen_card`, `cash_not_dispensed`, `scam_risk`;
- `other_atm_issue`, whose one playbook covers retained card, wrong PIN, declined, expired, out of service and partial cash, using the rows above.

Rules that hold in every category:

- Never ask for a PIN, OTP, CVV or full card number.
- For a lost or retained card, the first advice is to block the card. For a scam, Sahayak first says never to share an OTP, PIN or CVV, and offers to block the card if something was shared or money has moved.
- Quote RBI rights only as listed in section 9.

## 7. Gemini models and cost

**Models.** Both are called through the Vertex AI endpoint in Mumbai (asia-south1):

- **Triage of every spoken answer, simple follow-ups and the follow-up message:** `gemini-3.5-flash-lite`.
- **The first turn of a case, safety categories, unclear or unusual speech, keypad events, and every turn once two questions have been asked:** `gemini-3.5-flash`, with thinking set to low.

**Tested on 5 Dec** on project sahayankjsm, asia-south1, with the clips in `tests/fixtures`:

- Flash-Lite transcribed a Hindi clip into correct Devanagari and a Bengali clip into correct Bengali script. It detected both languages and both problem categories (confidence 0.95-0.98). Each call took 1.7-3.2 s, with about 350 tokens in and 85 out.
- Flash, at its default thinking level, spent 500-650 thinking tokens and misheard "ATM" once. Flash-Lite is the better listener.
- Flash with a forced tool call at thinking level low produced a correct Hindi yes/no question in 1.7 s.

If Hindi or Bengali spoken on the demo phone transcribes badly, the transcript step moves to `gemini-3.5-transcribe`. That model documents hi-IN, bn-IN and code-mixed speech, but it is global-only.

**Cost per conversation: the estimate made before the build (5 Dec).** It assumed 6 user answers, 2 of them taps, and Gemini Developer API list prices; Vertex prices were still to be confirmed in the console. 3.8 Flash prices stand in as an upper bound for 3.5 Flash.

| Step | Tokens per call | Price per 1M tokens | Cost |
|---|---|---|---|
| Triage x4 | about 1,300 in (20 s of audio is about 640) and 150 out | $0.30 in, $2.50 out | about $0.003 |
| Agent on Flash x2 (first diagnosis, escalation) | about 3,000 in and 500 out incl. thinking, x1.5 for tool steps | $0.75 in, $3.75 out | about $0.012 |
| Agent on Flash-Lite x4 | about 3,000 in and 300 out | $0.30 in, $2.50 out | about $0.007 |
| Follow-up message x1 | about 600 in and 150 out | Flash-Lite | about $0.001 |
| OCR, Cloud Run, Firestore | CPU and free tiers | | about $0.001 |
| **Total** | | | **about $0.024 (about Rs 2)** |

This was an estimate. The 3.5 Flash price is not published on the page we read, so the 3.8 Flash price stands in for it (unconfirmed). Bengali and Devanagari also use more tokens than English, so at design time we took $0.03-0.04 a conversation as the realistic range.

**Measured on 6 Dec.** We ran the demo conversation three times with real Gemini calls and read the token counts from the responses: Hindi, card not read, name asked by voice, ticket, one follow-up message. That is 4 customer answers (2 spoken, 2 tapped) and 8 Gemini calls. The three runs were almost identical.

| Step | Calls | Tokens | Cost at the prices above |
|---|---|---|---|
| Agent on Flash: first diagnosis, decision, ticket (the ticket turn takes two calls) | 4 | about 5,850 in and 770 out, thinking included | $0.0073 |
| Triage on Flash-Lite, 2 spoken answers | 2 | about 950 in and 125 out each | $0.0012 |
| Agent on Flash-Lite, 1 simple follow-up | 1 | about 1,365 in and 55 out | $0.0006 |
| Follow-up message on Flash-Lite | 1 | about 220 in and 55 out | $0.0002 |
| **Gemini total** | 8 | about 10,000 | **about $0.009** |

With the same $0.001 allowance for OCR on CPU, Cloud Run and Firestore, the demo conversation costs about $0.010, under Rs 1. A longer conversation of 6 answers works out to about $0.015. The estimate was high because it assumed about 3,000 tokens in for every agent call; the real agent prompt is about 1,350 to 1,700 tokens. The prices are still the assumption above, so this is an estimate and not a bill.

The PDF estimated $0.038 for a 2.5-minute Live call. The measured saving comes from three things: prompts are small; the phone speaks the reply, so there is no audio output to pay for; and OCR turns the camera frames into text, so no image is sent. Routing matters less than we expected: in the measured conversation three of the four agent turns ran on Flash. Flash-Lite does the listening, the simple follow-up and the follow-up message.

**OCR versus sending images.** A 1280x720 frame costs about 1,548 tokens. Sending 3 frames would add about 4,600 tokens to a turn and to every later turn's history. OCR text is about 100 tokens.

**Budget.** With one Cloud Run instance kept warm through the demo window, the hackathon should cost well under USD 10 of the USD 100 credit.

### 7.1 Gemini capabilities shown, against the judging criteria

| Judging criterion | What the demo shows |
|---|---|
| Effective use of Gemini | Audio understanding in 3 languages and code-mixed speech; structured JSON output; function calling with code-enforced guards; cheap-model-first routing between Flash-Lite and Flash; vision fallback when OCR reads nothing; all on Vertex AI in Mumbai |
| Voice-first agentic workflow: multiple steps, exceptions, a human when judgment is needed | Diagnose, then act (block, set PIN) or escalate; a scheduled follow-up agent; staff approve in the console; fallbacks: cloud voice, image instead of OCR, retry; the wrong-mPIN limit |
| PS 03: intent, context, sentiment, tasks, languages, hand-off | Triage gives category and mood; the screen and customer context reach the agent; bank tasks run through tools; en/hi/bn; bilingual ticket hand-off |
| Use case and business impact | ATM failures and fake-helpline scams; RBI rights (T+5, zero liability); about Rs 1 per conversation (measured tokens, list prices) |
| Product quality | Works on a normal Android phone over a link, with no install |

Show these as short captions in the video.

## 8. Security, privacy and safety

- **Zero-PIN path.** PIN and mPIN are typed only on the keypad and posted straight to the bank module over HTTPS. They are stored only as bcrypt hashes, never sent to Gemini and never logged.
- **Spoken secrets.** If the user says a PIN aloud anyway, it reaches Gemini as audio. Triage masks the digits of a PIN, OTP or card number in the transcript and raises `spoke_secret`. The server also masks any run of 12-19 digits. The agent then reminds the user, kindly, never to say these aloud. Audio is not stored. (The PDF's instant barge-in cut-off needs streaming audio, so it is not in this turn-based prototype.)
- **Verification is enforced in code, not in the prompt.** Every mutation needs a grant from the keypad, limited to the listed actions and cards, each usable once, for 2 minutes.
- **Fraud guard.** For the `scam_risk` category, the first reply starts with the safety script: never share an OTP, PIN or CVV. If something was shared or money has moved, Sahayak offers to block the card, says to call 1930 and files a ticket.
- **Data minimisation.**
  - Cards are masked to the last 4 digits.
  - Camera frames stay in server memory for the session, and are written to Firestore only as evidence when a ticket is created. Selfie frames are never sent to Gemini.
  - Firestore is in asia-south1, and Gemini is called through the asia-south1 endpoint.
  - We use paid Vertex AI, not the free Gemini API tier, because prompts on the free tier may be used to improve Google products.
- **Demo limits.** One seeded demo customer and no login. The staff console is protected by a shared key and the scheduler endpoint by a token.

## 9. Facts relied on (checked 5 Dec 2026)

- **Failed ATM withdrawals.** RBI circular RBI/2019-20/67 (20 Sep 2019, the TAT harmonisation circular): the bank must reverse a failed cash withdrawal by T+5. After that it owes Rs 100 per day, credited without the customer having to claim.
- **Unauthorised transactions.** RBI circular RBI/2017-18/15 (6 Jul 2017):
  - zero liability if reported within 3 working days;
  - capped liability for 4-7 working days (Rs 5,000 to Rs 25,000 depending on the account);
  - the disputed amount is credited back (shadow reversal) within 10 working days.
- **Ombudsman.** The Reserve Bank Integrated Ombudsman Scheme 2026 has applied since 1 Jul 2026. The customer complains to the bank first, and goes to the Ombudsman if there is no reply in 30 days or they are unhappy with it, via cms.rbi.org.in. The 14448 helpline guides but cannot file complaints.
- **Cyber fraud** is reported on 1930 or cybercrime.gov.in.
- **Gemini on Vertex in asia-south1:** `gemini-3.5-flash-lite` and `gemini-3.5-flash` answered real calls from project sahayankjsm on 5 Dec. Google's model pages differ on whether pay-as-you-go processing stays in the region, so we do not claim in-India processing.
- **Gemini Developer API prices:**
  - 3.5 Flash-Lite: $0.30 in, $2.50 out per 1M tokens.
  - 3.8 Flash: $0.75 in, $3.75 out until 31 Dec 2026, doubling on 1 Jan 2027.
  - Audio counts as 32 tokens per second.
- **Credits.** Free-trial credits cannot pay for Gemini: not on the Developer API, and not on Vertex for trials started from 16 Nov 2026. The hackathon credit is a separate credit; **confirm on Billing > Credits that it covers Vertex AI.**
- **OCR.** The engine is RapidOCR 3.10. It ships PaddleOCR **PP-OCRv6 small** models inside the package: detection 9.5 MiB, recognition 20.3 MiB (21.2 MB). The recognition model is very likely the "~22 MB model" the team heard of, though it came out in June 2026. It read a synthetic "UNABLE TO READ CARD" screen at 0.99 confidence in 0.22 s on a laptop. Recent alternatives:
  - No other OCR model of about 22 MB released in recent weeks could be confirmed. The recent tiny releases are Docsumo sumoOCR-tiny (GitHub, 1 Dec 2026, 1.8 MB, Apache-2.0, English and other Latin-script languages only, tuned for documents) and LlamaIndex OCRia-nano-1 (announced 23 Nov 2026). OCRia-nano-1 has about 13 MB of models without its layout model. Its character set includes Devanagari and Bengali, but its licence limits commercial use.
  - PaddleOCR PP-OCRv5 mobile detection plus English and Devanagari recognition is about 20.6 MB, Apache-2.0, in ONNX format. There is no Bengali model.
- **Cloud voices.** Google Cloud Text-to-Speech has hi-IN and bn-IN voices. Its Chirp 3 HD voices cost $30 per 1M characters, with 1M free each month.
- **Web Push** works in a normal Chrome tab on Android. On an iPhone it works only after "Add to Home Screen" (iOS 16.4+).

## 10. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Real phone speech (Android Chrome webm/opus, noisy street) transcribes worse than the test clips | Wrong diagnosis on camera | A real phone clip at the first phone check (about 00:30); switch the transcript step to `gemini-3.5-transcribe` if needed |
| The phone's microphone hears the phone's own voice, or Android lowers the speech volume while recording | Echo, garbled turns | Open the mic only while recording; stop speech when the mic is tapped; check that Android's screen recorder captures both voices, or film with a second phone |
| The demo phone has no Bengali voice | Silent Bengali demo | Cloud voice fallback is P0; also install Google's Bengali voice on the phone |
| Glare means OCR reads nothing | Weaker diagnosis | Send the best frame to Gemini instead; the user can also describe the screen by voice |
| The USD 100 credit does not cover Vertex AI | Small charges on the billing account (calls already work) | Check Billing > Credits; demo usage is a few dollars |
| Gmail app password not allowed, or Google blocks a sign-in from Cloud Run | No email legs | Get the app password first and test SMTP and IMAP from Cloud Run early; the console path still covers the bank's update |
| Retakes break once the demo card is blocked or a ticket exists | Lost recording time | Console "Reset demo" button (P0) |
| Not enough time | Features missing from the video | P0, then P1, then P2. Record a complete P0 take as soon as P0 works (about 02:30) so a submittable video always exists |

## 11. Demo video plan (target 1:45, hard limit 2:00)

Film a mock ATM screen, printed or shown on a second monitor, rather than a real ATM. A spoken turn takes about 4 s from the end of speech to the reply (measured on Cloud Run), plus the time to speak and to listen, so the demo playbook asks 2 questions before deciding. Rehearse the full run several times, and use "Reset demo" between takes.

| Time | Shot |
|---|---|
| 0:00-0:08 | The problem: mobile and electronic banking made up 16.86% of complaints to the RBI Ombudsman in FY25 (49,951 complaints); ATMs speak English; panicked customers call fake helplines |
| 0:08-0:45 | **Hindi.** The mock ATM shows "UNABLE TO READ CARD". The user opens Sahayak, points the camera and says "Mera card chal nahi raha". The app shows the frames it kept, "Screen read: ...", and the transcript, then replies aloud in Hindi with a yes/no question. Two answers follow, one tapped and one spoken. Sahayak concludes the chip is damaged and files a ticket |
| 0:45-1:00 | **Staff console.** The bilingual ticket with the photo, transcript and "worried" mood chip, and "Next automated check: agent chose 24 h, demo override 1 min". Staff approve a replacement card: the human in the loop |
| 1:00-1:15 | **Follow-up agent.** The Cloud Scheduler run log, or "Run follow-up now": a push notification on the phone, an email in the inbox, and the spoken Hindi update when the app reopens |
| 1:15-1:35 | **Bengali.** A short card-unreadable exchange in Bengali (P0), or the keypad flow (P1): the new card has no PIN and the old card is lost but active; the keypad blocks the old card and sets the new PIN. Caption: "typed digits never reach the AI". Optional exception beat: a wrong mPIN shows "2 tries left" |
| 1:35-1:45 | **Stack** as a lower-third: Gemini on Vertex AI (Mumbai endpoint), Cloud Run, Firestore, Cloud Scheduler; about Rs 1 per conversation (estimate from measured tokens) |
