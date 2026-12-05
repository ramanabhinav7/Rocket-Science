# Rocket-Science

## Sahayak: voice-first ATM helper (Build with Google Gemini, PS 03)

Sahayak helps a bank customer who is stuck at an ATM. They open a link on their phone, point the camera at the ATM screen and say what is wrong in English, Hindi or Bengali. Sahayak reads the screen with on-server OCR and understands the speech with Gemini 3.5 Flash-Lite. It then diagnoses the problem with short yes/no questions, using Gemini 3.5 Flash with function calling, and answers out loud in the same language.

If Sahayak cannot fix the problem, it files a bilingual ticket with the ATM photo for bank staff. The ticket is in the customer's own name: Sahayak asks for it by voice, or the customer types it on the first screen. A scheduled follow-up agent then tells the customer about every update, in the app, by push notification and by email. Bank actions such as blocking a card or setting a PIN go through a secure keypad whose digits never reach the AI. The app also shows the bank whose ATM the camera is looking at, when the screen names it.

- **Setup guide:** [docs/SETUP.md](docs/SETUP.md), to run it locally, deploy it to your own Google Cloud project, and run the demo.
- Design: [docs/HLD.md](docs/HLD.md). Build spec: [docs/LLD.md](docs/LLD.md).
- For AI coding agents working in this repository: [AGENTS.md](AGENTS.md).
- Stack: FastAPI on Cloud Run (asia-south1), Gemini on Vertex AI, Firestore, Cloud Scheduler, RapidOCR (PP-OCRv6), plain HTML and JavaScript.

### Run locally

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt pytest
gcloud auth application-default login
STORE=memory .venv/bin/uvicorn app.main:app --port 8080   # then open http://localhost:8080
.venv/bin/python -m pytest -q tests                          # unit tests
.venv/bin/python scripts/smoke.py http://localhost:8080      # real Gemini, 3 languages
```

Behind a TLS-inspecting proxy, also set `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` and `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` to a certificate bundle that includes the proxy's root.

### Deploy

Run `./deploy.sh`. It reads secrets from a git-ignored `.env.deploy`; LLD section 3 lists the variables.

### Demo

- **Live prototype:** https://sahayak-cm73ws3mva-el.a.run.app/demo.html lists everything below on one page.
- **Customer app:** `/` on the service URL. The demo mPIN for the secure keypad is 2580.
- **Mock ATM screen:** `/atm.html`. Six drawn error screens and six photos of real ATM screens to point the phone's camera at. The picker at the bottom hides after 3 seconds so the camera does not read it.
- **Staff console:** `/console.html`. It asks for the console key, which the team shares privately.
- **Voice check for the demo phone:** `/voices.html`.
- **Mock data:** Navodaya Bank, the customer, the cards and the tickets are made up. The photos of real ATM screens are test images, and Sahayak is not affiliated with any bank.
- **Left out of this prototype, compared with the idea deck:** Gemini Live streaming; ADK with a separate MCP server; the ATM dispute flow with T+5 tracking.


# Setup & first commit  
```
echo "# Rocket-Science" >> README.md
git init
git add README.md
git commit -m "first commit"
git branch -M main
git remote add origin https://github.com/ramanabhinav7/Rocket-Science.git
git push -u origin main
```
