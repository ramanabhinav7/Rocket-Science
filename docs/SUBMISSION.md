# Sahayak: prototype submission

Build with Google Gemini (YourStory, Google Cloud, H2S), problem statement PS 03, Customer & Frontline Voice Agents.
Team Rocket Science: Abhinav Dubey and Indranil Mondal.

This file holds what goes into the Hack2skill dashboard: two short answers, three links and one PDF.

## 1. Prototype brief: what we built and who it helps

Sahayak is a voice helper for bank customers stuck at an ATM, especially people who are not comfortable with English menus. The customer opens a web link, points the phone camera at the ATM screen and says what is wrong in Hindi, Bengali or English. Sahayak reads the screen, understands the speech with Gemini, asks short yes or no questions and answers aloud in the same language. It can block a lost card or set a new card's PIN through a secure keypad whose digits never reach the AI. If it cannot fix the problem, it files a ticket in the customer's name with the ATM photo for bank staff, and a follow-up agent tells the customer about every update in the app, by push notification and by email.

## 2. Build journey: how the project developed and what we learned

Our idea deck planned a streaming voice agent on Gemini Live with ADK and an MCP server. Audio output was most of that plan's cost, and the phone can read replies aloud, so we moved to a turn-based design. Gemini 3.5 Flash-Lite does the listening and the simple follow-ups, and Gemini 3.5 Flash makes the first diagnosis and the decisions through function calling. A spoken turn takes about 4 seconds. We measured about 10,000 tokens per conversation: about one US cent of Gemini usage at list prices, under Rs 1. We learned to keep safety out of the prompt: PIN digits travel only from the keypad to the bank module, and every bank action needs a single-use grant checked in code. A small OCR model on our server reads ATM screens and keeps prompts small.

## 3. Links

| Field | Link |
|---|---|
| Working prototype | https://sahayak-cm73ws3mva-el.a.run.app/demo.html |
| Public GitHub repository | https://github.com/ramanabhinav7/Rocket-Science |
| Demo video (1 to 2 minutes) | TO ADD after recording |

The prototype link opens one page with everything a reviewer needs: the phone app with a QR code, the staff console, a mock ATM screen to point the camera at, and the demo mPIN. The staff console asks for a key. To let reviewers open it in one click, add `#key=` and the console key to the end of the prototype link when you paste it into the dashboard. Keep the key out of this file, because the repository is public.

## 4. Deck to upload

Upload `docs/Sahayak-prototype-deck.pdf` (13 slides).

Its source is `docs/deck/index.html`. To change the deck, edit that file, open it in Chrome, choose Print, then Save as PDF with margins set to None and background graphics switched on.

## Before you submit

- Record the demo video and replace `TO ADD after recording` above.
- Open all three links in a private browser window, to check that reviewers can open them. The GitHub repository has to be public.
- Phones need Chrome on Android for the camera, the microphone and push notifications.
