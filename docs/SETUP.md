# Setup guide

How to run Sahayak on your own machine, deploy it to your own Google Cloud project, and run the demo. Allow about 15 minutes for a local run and about 45 minutes for the first deployment.

Sahayak is a voice helper for bank customers stuck at an ATM. The phone app sends a short voice clip and camera frames to a FastAPI service. The service reads the ATM screen with OCR, understands the speech with Gemini on Vertex AI, and answers in English, Hindi or Bengali. All bank data is mock data. [README.md](../README.md) has the overview, and [LLD.md](LLD.md) has the full build spec.

## 1. What you need

| For | You need |
|---|---|
| A local run | Python 3.12, [uv](https://docs.astral.sh/uv/) (or plain `pip`), the [gcloud CLI](https://cloud.google.com/sdk/docs/install), and a Google Cloud project with billing turned on and the Vertex AI API enabled |
| A deployment | All of the above, plus permission to enable APIs, create a service account and deploy to Cloud Run in that project |
| Email updates (optional) | Two Gmail accounts: one for Sahayak (it needs 2-Step Verification and an app password) and one that plays the bank. A third address for the demo customer is useful |
| The demo | An Android phone with Chrome. The phone needs an HTTPS address for the camera, microphone and push notifications, so use the deployed service, not `localhost` |

Gemini 3.5 Flash and Flash-Lite were verified in `asia-south1` (Mumbai). Another region works if both models are offered there.

## 2. Run it locally

```bash
git clone https://github.com/ramanabhinav7/Rocket-Science.git
cd Rocket-Science

uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt pytest

gcloud auth login
gcloud auth application-default login
gcloud auth application-default set-quota-project YOUR_PROJECT_ID
gcloud services enable aiplatform.googleapis.com texttospeech.googleapis.com --project YOUR_PROJECT_ID

export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
STORE=memory .venv/bin/uvicorn app.main:app --port 8080
```

Open http://localhost:8080 on the same computer. Chrome allows the camera and microphone on `localhost`.

- **Data:** `STORE=memory` keeps everything in the process, so a restart clears tickets and sessions. Firestore is only needed in the cloud.
- **Settings:** the defaults are fine for a local run: email and push are off, the staff console key is `demo-console`, and the demo mPIN is `2580`. Section 3 of [LLD.md](LLD.md) lists every variable.
- **OCR:** the models ship inside the `rapidocr` package. Nothing is downloaded when the app starts.
- **Behind a TLS-inspecting proxy:** point `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` and `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` at a certificate bundle that includes the proxy's root.

### Check it works

```bash
.venv/bin/python -m pytest -q tests                        # 40 unit tests, no network
.venv/bin/python scripts/smoke.py http://localhost:8080    # real Gemini, English, Hindi and Bengali
.venv/bin/python scripts/flow_a.py http://localhost:8080   # secure keypad flow end to end
```

Each smoke scenario should print `PASS`. The smoke script and the keypad flow call Gemini, so they cost a fraction of a cent per run.

## 3. Deploy to Google Cloud

### 3.1 One-time project setup

Run these once per project. Replace `YOUR_PROJECT_ID`, and keep `REGION` the same everywhere.

```bash
PROJECT=YOUR_PROJECT_ID
REGION=asia-south1
gcloud config set project $PROJECT

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  aiplatform.googleapis.com firestore.googleapis.com cloudscheduler.googleapis.com texttospeech.googleapis.com

# Firestore (Native mode) for sessions, tickets and photos
gcloud firestore databases create --location=$REGION

# The identity the service runs as: Gemini on Vertex AI, and Firestore
gcloud iam service-accounts create sahayak-run --display-name "Sahayak on Cloud Run"
for role in roles/aiplatform.user roles/datastore.user; do
  gcloud projects add-iam-policy-binding $PROJECT --role $role \
    --member serviceAccount:sahayak-run@$PROJECT.iam.gserviceaccount.com
done

# Source deploys build with the Compute Engine default service account, which needs this role
NUMBER=$(gcloud projects describe $PROJECT --format 'value(projectNumber)')
gcloud projects add-iam-policy-binding $PROJECT --role roles/run.builder \
  --member serviceAccount:$NUMBER-compute@developer.gserviceaccount.com
```

### 3.2 Secrets file

`deploy.sh` reads its private settings from `.env.deploy` in the repository root. Git ignores that file. Never commit it, and never paste its values into code, docs or issues: the repository is public.

```bash
cat > .env.deploy <<'EOF'
GMAIL_USER=sahayak-mailbox@example.com
GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
BANK_INBOX=bank-staff@example.com
CUSTOMER_EMAIL=demo-customer@example.com
CONSOLE_KEY=replace-me
JOB_TOKEN=replace-me
VAPID_PUBLIC_KEY=replace-me
VAPID_PRIVATE_KEY=replace-me
VAPID_SUBJECT=mailto:sahayak-mailbox@example.com
EOF
chmod 600 .env.deploy
```

How to fill it in:

- **`GMAIL_USER` and `GMAIL_APP_PASSWORD`:** Sahayak's own Gmail account. Turn on 2-Step Verification, then create an app password at https://myaccount.google.com/apppasswords. Sahayak sends mail from this account over SMTP and reads the bank's replies from its inbox over IMAP.
- **`BANK_INBOX`:** a different account, which plays the bank's support desk. New tickets are emailed there, and only replies sent from this address update a ticket.
- **`CUSTOMER_EMAIL`:** where updates for the demo customer go.
- **`CONSOLE_KEY` and `JOB_TOKEN`:** two random values. An empty value refuses every request.

  ```bash
  .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(9)); print(secrets.token_urlsafe(24))"
  ```

- **`VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY`:** the key pair for web push.

  ```bash
  .venv/bin/python -c "
  import base64
  from cryptography.hazmat.primitives import serialization
  from py_vapid import Vapid01
  v = Vapid01(); v.generate_keys()
  b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b'=').decode()
  print('VAPID_PUBLIC_KEY=' + b64(v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)))
  print('VAPID_PRIVATE_KEY=' + b64(v.private_key.private_numbers().private_value.to_bytes(32, 'big')))"
  ```

  Changing the keys later only means each phone taps "Get updates on this phone" again.

`deploy.sh` stops if one of these variables is missing. A variable that is present but empty is fine: to run without email, leave the four mail values empty (`GMAIL_USER=` and so on); to run without push, leave the two key values empty. Each channel switches itself off when its settings are empty.

### 3.3 Deploy

```bash
PROJECT=YOUR_PROJECT_ID ./deploy.sh        # REGION=... too, if not asia-south1
```

What the script does:

1. It builds the container from source with Cloud Build. The first build takes 4 to 8 minutes.
2. It deploys one Cloud Run instance, kept warm. It passes the secrets through a temporary env file that only you can read, so no secret appears on a command line.
3. On the first deploy, it sets `BASE_URL` to the service's own address.
4. It creates or updates the Cloud Scheduler job `sahayak-followup`, which calls the follow-up agent every minute.

The script prints the service URL at the end.

Check the deployment:

```bash
URL=$(gcloud run services describe sahayak --region asia-south1 --format 'value(status.url)')
curl -s $URL/api/health                     # {"ok":true}
gcloud logging read 'resource.type="cloud_run_revision" AND textPayload:"Sahayak ready"' --freshness 1h --limit 1 --format 'value(textPayload)'
```

The ready line should say `store=firestore`, `ocr=True`, `push=True` and `email=True`.

Run the smoke test against the live service:

```bash
.venv/bin/python scripts/smoke.py $URL
```

## 4. Run the demo

Open `$URL/demo.html#key=YOUR_CONSOLE_KEY` on a laptop. The page keeps the key, removes it from the address bar and shows it as dots. It links to everything else:

| Page | Where | What it is |
|---|---|---|
| Phone app | `/`, on the phone (scan the QR code on the demo page) | The customer's side. Allow the camera and microphone |
| Staff console | `/console.html`, on the laptop | The bank's side: tickets with photos, staff updates, "Run follow-up now" and "Reset demo" |
| Mock ATM screen | `/atm.html`, on the laptop, full screen | Six drawn error screens and six photos of real ATM screens. The picker hides 3 seconds after the mouse stops, so the camera does not read it. Number keys and arrow keys also switch screens |
| Voice check | `/voices.html`, on the phone | Shows whether the phone has Hindi and Bengali voices. Without one, Sahayak uses the cloud voice |

The demo mPIN for the secure keypad is `2580`, unless you set `DEMO_MPIN`. The demo page lists sentences that work in each language.

**Before each take:** press **Reset demo** in the console, then the round arrow at the top of the phone app. The reset reseeds the mock customer's cards and deletes all tickets, sessions and notifications.

## 5. Costs, and turning it off

Measured on 6 Dec 2026: one demo conversation uses about 10,000 Gemini tokens, about one US cent at list prices. The main fixed cost is the Cloud Run instance, which stays warm.

```bash
gcloud run services update sahayak --region asia-south1 --min-instances 0     # stop paying for idle time
gcloud scheduler jobs pause sahayak-followup --location asia-south1           # stop the every-minute job
gcloud run services delete sahayak --region asia-south1                       # remove the service
gcloud scheduler jobs delete sahayak-followup --location asia-south1          # remove the job
```

With zero minimum instances, the first request after an idle period takes longer while the OCR engine loads. Before a live demo, set it back to 1, or run `./deploy.sh` again.

## 6. Troubleshooting

| What you see | Cause and fix |
|---|---|
| `403 ... requires a quota project` from Text-to-Speech, locally | Run `gcloud auth application-default set-quota-project YOUR_PROJECT_ID`, then restart the server |
| `PERMISSION_DENIED` from Vertex AI | Enable `aiplatform.googleapis.com`. In the cloud, check that `sahayak-run` has `roles/aiplatform.user` |
| `deploy.sh` fails with a build permission error | The Compute Engine default service account needs `roles/run.builder` (section 3.1) |
| `/healthz` returns Google's own 404 | Cloud Run reserves that path. Use `/api/health` |
| The console keeps asking for the key | The key does not match `CONSOLE_KEY` in the service. Open the console from the demo page link |
| The phone shows no camera or microphone prompt | The page needs HTTPS. Use the Cloud Run URL, not a laptop IP address |
| "Get updates on this phone" fails | Push needs Chrome on Android, HTTPS, notification permission, and both VAPID keys set |
| Emails are `skipped` in the console's check log | `GMAIL_USER` or `GMAIL_APP_PASSWORD` is empty, or the app password was revoked |
| A bank reply by email changes nothing | Replies count only when they come from `BANK_INBOX` and keep `[SAHAYAK TKT-...]` in the subject. The job reads unread mail every minute |
| The follow-up agent never runs | Check the job with `gcloud scheduler jobs describe sahayak-followup --location asia-south1`. A 401 means its `X-Job-Token` header differs from `JOB_TOKEN`: run `./deploy.sh` again |
| Sahayak reads the ATM page's buttons as screen text | Move the mouse away and wait 3 seconds, so the picker hides |
| "Sorry, please say that again" on every turn | The clip was silent or too short. Hold the phone closer and tap the microphone to stop only after speaking |
