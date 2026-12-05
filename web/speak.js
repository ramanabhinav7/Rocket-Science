// Speaking replies (LLD 12.1): the phone's own voice first, the cloud voice (/api/tts) when the
// phone has no voice for the language.

export const SPEECH_LANG = { en: 'en-IN', hi: 'hi-IN', bn: 'bn-IN' };

const synth = 'speechSynthesis' in window ? window.speechSynthesis : null;
let voices = [];
let voicesPromise = null;
let currentAudio = null;
let gestured = false;

export class SpeechBlockedError extends Error {}

// Some Android builds report "hi_IN" instead of "hi-IN".
export function normLang(lang) {
  return String(lang || '').replace(/_/g, '-');
}

function refreshVoices() {
  if (synth) voices = synth.getVoices();
  return voices;
}

if (synth) synth.addEventListener('voiceschanged', refreshVoices);

// getVoices() is often empty until voiceschanged fires; wait for it, up to timeoutMs.
export function waitForVoices(timeoutMs = 1000) {
  if (!synth) return Promise.resolve([]);
  if (refreshVoices().length) return Promise.resolve(voices);
  if (!voicesPromise) {
    voicesPromise = new Promise((resolve) => {
      const done = () => resolve(refreshVoices());
      synth.addEventListener('voiceschanged', done, { once: true });
      setTimeout(done, timeoutMs);
    });
  }
  return voicesPromise;
}

export function pickVoice(lang) {
  const want = (SPEECH_LANG[lang] || lang || '').toLowerCase();
  const code = want.split('-')[0];
  const list = voices.length ? voices : refreshVoices();
  return (
    list.find((v) => normLang(v.lang).toLowerCase() === want) ||
    list.find((v) => {
      const l = normLang(v.lang).toLowerCase();
      return l === code || l.startsWith(`${code}-`);
    }) ||
    null
  );
}

// Call inside the Start tap: a speech made during a user gesture unlocks later speech.
export function unlockSpeech() {
  gestured = true;
  if (!synth) return;
  try {
    const u = new SpeechSynthesisUtterance(' ');
    u.volume = 0;
    synth.speak(u);
  } catch {
    /* nothing to unlock */
  }
}

export function hasUserGesture() {
  if (navigator.userActivation) return navigator.userActivation.hasBeenActive || gestured;
  return gestured;
}

export function stopSpeaking() {
  if (synth) synth.cancel();
  if (currentAudio) {
    currentAudio.pause();
    currentAudio = null;
  }
}

export function splitSentences(text) {
  return String(text)
    .split(/(?<=[।.!?])\s+/u)
    .map((s) => s.trim())
    .filter(Boolean);
}

// Speak `text` in `lang` ("en" | "hi" | "bn"). Resolves when done; rejects with
// SpeechBlockedError when the browser refuses to play sound without a tap.
export async function speak(text, lang) {
  stopSpeaking();
  if (!text) return;
  await waitForVoices();
  const voice = synth ? pickVoice(lang) : null;
  if (voice) return speakWithVoice(text, voice);
  return speakWithCloud(text, lang);
}

function speakWithVoice(text, voice) {
  return new Promise((resolve, reject) => {
    const parts = splitSentences(text);
    if (!parts.length) {
      resolve();
      return;
    }
    let remaining = parts.length;
    const finishOne = () => {
      remaining -= 1;
      if (remaining === 0) resolve();
    };
    for (const part of parts) {
      const u = new SpeechSynthesisUtterance(part);
      u.voice = voice;
      u.lang = normLang(voice.lang);
      u.rate = 0.95;
      u.onend = finishOne;
      u.onerror = (e) => {
        if (e.error === 'not-allowed') reject(new SpeechBlockedError('blocked'));
        else finishOne();
      };
      synth.speak(u);
    }
    if (synth.paused) synth.resume();
  });
}

async function speakWithCloud(text, lang) {
  const res = await fetch('/api/tts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, lang }),
  });
  if (!res.ok) throw new Error('tts_failed');
  const url = URL.createObjectURL(await res.blob());
  const audio = new Audio(url);
  currentAudio = audio;
  try {
    await audio.play();
  } catch (err) {
    URL.revokeObjectURL(url);
    if (err && err.name === 'NotAllowedError') throw new SpeechBlockedError('blocked');
    throw err;
  }
  await new Promise((resolve) => {
    audio.onended = resolve;
    audio.onerror = resolve;
    audio.onpause = resolve;
  });
  URL.revokeObjectURL(url);
}
