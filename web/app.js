// Sahayak customer app (LLD 12.1): welcome, camera + mic turns, spoken replies, yes/no, keypad,
// ticket card, push opt-in and notification polling.

import { t, applyI18n, LANGS, LANG_NAMES } from './i18n.js';
import { speak, stopSpeaking, unlockSpeech, hasUserGesture, SpeechBlockedError } from './speak.js';
import { startCamera, stopCamera, startRecording, stopRecording } from './capture.js';
import { openPad } from './pad.js';
import { enablePush, pushSupported } from './push.js';

const LS_SESSION = 'sahayak.session';
const LS_LANG = 'sahayak.lang';
const LS_NAME = 'sahayak.name';
const notifKey = (sid) => `sahayak.notifAfter.${sid}`;

const $ = (sel) => document.querySelector(sel);
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
};

const ICONS = {
  speaker:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M3 9v6h4l5 5V4L7 9H3Zm13.5 3A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4ZM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6Z"/></svg>',
  bell:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 22a2 2 0 0 0 2-2h-4a2 2 0 0 0 2 2Zm6-6V11a6 6 0 0 0-5-5.9V4a1 1 0 0 0-2 0v1.1A6 6 0 0 0 6 11v5l-2 2v1h16v-1l-2-2Z"/></svg>',
  ticket:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M22 10V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v4a2 2 0 0 1 0 4v4a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-4a2 2 0 0 1 0-4Zm-9 7.5h-2v-2h2v2Zm0-4.5h-2v-2h2v2Zm0-4.5h-2v-2h2v2Z"/></svg>',
  lock:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5Zm-3 8V7a3 3 0 0 1 6 0v3H9Z"/></svg>',
  warn:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M1 21h22L12 2 1 21Zm12-3h-2v-2h2v2Zm0-4h-2v-4h2v4Z"/></svg>',
  check:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="m9 16.2-3.5-3.5L4 14.2l5 5 11-11-1.4-1.4L9 16.2Z"/></svg>',
};

const state = {
  sessionId: localStorage.getItem(LS_SESSION) || null,
  lang: LANGS.includes(localStorage.getItem(LS_LANG)) ? localStorage.getItem(LS_LANG) : 'en',
  name: localStorage.getItem(LS_NAME) || '', // typed on the welcome screen; empty means Sahayak asks by voice
  vapidKey: '',
  customer: null,
  facing: 'environment',
  started: false,
  recording: false,
  busy: false,
  pushOn: false,
  polling: false,
  seen: new Set(),
  notifAfter: null,
  recTimer: null,
  recStart: 0,
};

// ---------- language ----------

function setLang(lang) {
  if (!LANGS.includes(lang)) return;
  state.lang = lang;
  localStorage.setItem(LS_LANG, lang);
  applyI18n(document, lang);
  document.querySelectorAll('.lang-chip').forEach((chip) => {
    const on = chip.dataset.lang === lang;
    chip.classList.toggle('on', on);
    chip.setAttribute('aria-checked', String(on));
  });
  $('#langBtn').textContent = LANG_NAMES[lang];
  setMicUi(state.recording ? 'recording' : state.busy ? 'busy' : 'idle');
}

// ---------- session ----------

async function ensureSession() {
  try {
    const res = await fetch('/api/session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: state.sessionId || undefined, lang_hint: state.lang, name: state.name || undefined }),
    });
    if (!res.ok) return false;
    const data = await res.json();
    if (data.session_id !== state.sessionId) {
      state.sessionId = data.session_id;
      localStorage.setItem(LS_SESSION, data.session_id);
      state.seen.clear();
    }
    state.vapidKey = data.vapid_public_key || '';
    state.customer = data.customer || null;
    state.notifAfter = localStorage.getItem(notifKey(state.sessionId));
    showCustomer(state.customer || {});
    return true;
  } catch {
    return false;
  }
}

// The top bar shows whose conversation this is: the name once it is known (typed, or told to Sahayak)
// and the bank, which follows the ATM screen the camera last read.
function showCustomer({ name, bank }) {
  state.customer = { name: name || '', bank: bank || 'Navodaya Bank' };
  $('#customerLine').textContent = [state.customer.name, state.customer.bank].filter(Boolean).join(' · ');
}

// ---------- screens ----------

async function onStart() {
  unlockSpeech(); // must run synchronously inside the tap
  state.started = true;
  $('#welcome').hidden = true;
  $('#main').hidden = false;
  if (!state.sessionId) await ensureSession();
  else ensureSession(); // sends the name typed on the welcome screen; no need to wait for it
  startCam();
  if (!$('#thread').children.length) {
    addAgentBubble({ text: t(state.lang, 'greeting'), lang: state.lang, speakNow: true });
  }
  pollNotifications();
}

async function startCam() {
  const video = $('#video');
  try {
    await startCamera(video, state.facing);
    $('#camOff').hidden = true;
    video.classList.toggle('mirror', state.facing === 'user');
  } catch {
    stopCamera(video);
    $('#camOff').hidden = false;
  }
}

function onFlip() {
  if (state.recording) return;
  state.facing = state.facing === 'environment' ? 'user' : 'environment';
  startCam();
}

function onRestart() {
  stopSpeaking();
  localStorage.removeItem(LS_SESSION);
  localStorage.removeItem(LS_NAME); // a new conversation may be a new customer
  if (state.sessionId) localStorage.removeItem(notifKey(state.sessionId));
  location.reload();
}

function cycleLang() {
  const next = LANGS[(LANGS.indexOf(state.lang) + 1) % LANGS.length];
  setLang(next);
}

// ---------- mic ----------

function setMicUi(mode) {
  const mic = $('#micBtn');
  mic.classList.toggle('recording', mode === 'recording');
  mic.classList.toggle('busy', mode === 'busy');
  mic.disabled = mode === 'busy';
  const key = mode === 'recording' ? 'tapToStop' : mode === 'busy' ? 'stepReplying' : 'tapToSpeak';
  $('#micLabel').textContent = t(state.lang, key);
  mic.setAttribute('aria-label', t(state.lang, key));
  $('#flipBtn').disabled = mode === 'recording';
}

async function onMic() {
  if (state.busy) return;
  if (state.recording) {
    finishRecording();
    return;
  }
  stopSpeaking();
  hideQuick();
  try {
    await startRecording($('#video'), {
      onUpdate: ({ frames }) => {
        $('#recFrames').textContent = t(state.lang, 'framesKept', { n: frames });
      },
      onAutoStop: () => finishRecording(),
    });
  } catch {
    toast(t(state.lang, 'micDenied'));
    return;
  }
  state.recording = true;
  state.recStart = performance.now();
  $('#recFrames').textContent = t(state.lang, 'framesKept', { n: 0 });
  $('#recTime').textContent = '0:00';
  $('#recBadge').hidden = false;
  $('#camera').classList.add('live');
  state.recTimer = setInterval(() => {
    const s = Math.floor((performance.now() - state.recStart) / 1000);
    $('#recTime').textContent = `0:${String(s).padStart(2, '0')}`;
  }, 250);
  setMicUi('recording');
}

async function finishRecording() {
  if (!state.recording) return;
  state.recording = false;
  state.busy = true; // blocks a second tap while the recorder finishes
  clearInterval(state.recTimer);
  $('#recBadge').hidden = true;
  $('#camera').classList.remove('live');
  setMicUi('busy');
  const result = await stopRecording();
  if (!result || result.tooShort) {
    state.busy = false;
    setMicUi('idle');
    if (result && result.tooShort) toast(t(state.lang, 'tooShort'));
    return;
  }
  const bubble = addUserBubble({ text: '…', frames: result.frames, pending: true });
  await runTurn(
    { audio: result.audio, filename: result.filename, frames: result.frames },
    bubble,
    { reading: result.frames.length > 0, understanding: true },
  );
}

// ---------- turns ----------

async function postTurn({ audio, filename, frames = [], tap, event }, retry = true) {
  if (!state.sessionId) await ensureSession();
  const fd = new FormData();
  fd.append('session_id', state.sessionId || '');
  fd.append('lang_hint', state.lang);
  fd.append('camera', state.facing);
  if (state.name) fd.append('name', state.name); // used only if the server has to start a new session
  if (audio) fd.append('audio', audio, filename || 'clip.webm');
  frames.forEach((blob, i) => fd.append('frames', blob, `frame-${i + 1}.jpg`));
  if (tap) fd.append('tap', tap);
  if (event) fd.append('event', event);
  let res;
  try {
    res = await fetch('/api/turn', { method: 'POST', body: fd });
  } catch {
    throw { message_user: t(state.lang, 'networkError') };
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (res.status === 404 && retry) {
    // The session is gone (for example after "Reset demo"): start a new one and try once more.
    localStorage.removeItem(LS_SESSION);
    state.sessionId = null;
    await ensureSession();
    return postTurn({ audio, filename, frames, tap, event }, false);
  }
  if (!res.ok || !data) throw { message_user: (data && data.message_user) || t(state.lang, 'networkError') };
  return data;
}

async function runTurn(payload, userBubble, steps) {
  state.busy = true;
  setMicUi('busy');
  hideQuick();
  const thinking = addThinking(steps);
  try {
    const data = await postTurn(payload);
    thinking.remove();
    renderTurn(data, userBubble);
  } catch (err) {
    thinking.remove();
    if (userBubble && userBubble.pending) userBubble.setText('…');
    addAgentBubble({
      text: (err && err.message_user) || t(state.lang, 'networkError'),
      lang: state.lang,
      error: true,
      speakNow: true,
    });
  } finally {
    state.busy = false;
    setMicUi('idle');
  }
}

function renderTurn(data, userBubble) {
  if (data.language && data.language !== state.lang) setLang(data.language);
  if (data.bank) showCustomer({ name: data.customer_name, bank: data.bank });
  if ('push_on' in data) state.pushOn = Boolean(data.push_on); // false again after "Reset demo"
  const lang = data.language || state.lang;
  if (userBubble) {
    userBubble.setText(data.transcript || (userBubble.pending ? '…' : userBubble.text));
    if (data.screen_text) userBubble.setScreen(data.screen_text, data.screen_bank);
    if (data.safety && data.safety.spoke_secret) userBubble.warn(t(lang, 'secretWarning'));
  }
  const reply = data.reply || {};
  const chips = [LANG_NAMES[lang] || lang, modelLabel(data), seconds(data.timings_ms && data.timings_ms.total)].filter(Boolean);
  if (reply.text) addAgentBubble({ text: reply.text, lang, chips, speakNow: true });

  const action = data.action;
  if (action && action.type === 'ticket_created') addTicketCard(action.ticket_id, lang);
  if (reply.kind === 'ask_yes_no') showQuick(reply.quick_replies, lang);
  if (action && action.type === 'open_pad') openKeypad(action, lang);
}

function modelLabel(data) {
  const model = String(data.model || '').toLowerCase();
  if (model.includes('lite') || data.route === 'lite') return 'Gemini Flash-Lite';
  if (model || data.route === 'full') return 'Gemini Flash';
  return '';
}

function seconds(ms) {
  if (!ms && ms !== 0) return '';
  return `${(ms / 1000).toFixed(1)} s`;
}

// ---------- yes / no ----------

function showQuick(labels, lang) {
  const [yes, no] = Array.isArray(labels) && labels.length === 2 ? labels : [t(lang, 'yes'), t(lang, 'no')];
  $('#yesBtn').textContent = yes;
  $('#noBtn').textContent = no;
  $('#quick').hidden = false;
}

function hideQuick() {
  $('#quick').hidden = true;
}

function onTap(which) {
  if (state.busy || state.recording) return;
  stopSpeaking();
  const label = (which === 'yes' ? $('#yesBtn') : $('#noBtn')).textContent;
  hideQuick();
  const bubble = addUserBubble({ text: label });
  runTurn({ tap: which }, bubble, { reading: false, understanding: false });
}

// ---------- keypad ----------

function openKeypad(action, lang) {
  openPad({
    purpose: action.purpose,
    padToken: action.pad_token,
    cards: action.cards || (action.card ? [action.card] : []),
    lang,
    sessionId: state.sessionId,
    onDone: (event) => {
      const key = event === 'pad_verified' ? 'eventVerified' : event === 'pin_set' ? 'eventPinSet' : 'eventCancelled';
      addSystemLine(t(state.lang, key), event === 'pad_cancelled' ? 'muted' : 'secure');
      runTurn({ event }, null, { reading: false, understanding: false });
    },
  });
}

// ---------- bubbles ----------

function scrollToEnd() {
  const thread = $('#thread');
  requestAnimationFrame(() => thread.scrollTo({ top: thread.scrollHeight, behavior: 'smooth' }));
}

function addUserBubble({ text, frames = [], pending = false }) {
  $('#main').classList.add('compact');
  const row = el('div', 'msg user');
  const bubble = el('div', 'bubble');
  const textEl = el('p', 'msg-text' + (pending ? ' pending' : ''), text);
  bubble.append(textEl);
  if (frames.length) {
    const strip = el('div', 'frames');
    for (const blob of frames) {
      const img = el('img');
      img.alt = '';
      img.src = URL.createObjectURL(blob);
      strip.append(img);
    }
    bubble.append(strip);
  }
  row.append(bubble);
  $('#thread').append(row);
  scrollToEnd();
  const api = {
    text,
    pending,
    setText(value) {
      api.text = value;
      api.pending = false;
      textEl.textContent = value;
      textEl.classList.remove('pending');
    },
    setScreen(screenText, bank) {
      const box = el('div', 'screen-read');
      const label = [t(state.lang, 'screenRead'), bank].filter(Boolean).join(' · '); // the bank named on the screen
      box.append(el('span', 'screen-read-label', label), el('span', 'screen-read-text', screenText));
      bubble.append(box);
      scrollToEnd();
    },
    warn(message) {
      const w = el('p', 'msg-warn');
      w.innerHTML = ICONS.warn;
      w.append(el('span', null, message));
      bubble.append(w);
    },
  };
  return api;
}

function addAgentBubble({ text, lang, chips = [], speakNow = false, error = false, update = false, title = '' }) {
  const row = el('div', 'msg agent' + (error ? ' error' : '') + (update ? ' update' : ''));
  const avatar = el('img', 'avatar');
  avatar.src = '/icon.svg';
  avatar.alt = '';
  const bubble = el('div', 'bubble');
  bubble.lang = lang;
  if (title) {
    const head = el('p', 'msg-title');
    head.innerHTML = ICONS.bell;
    head.append(el('span', null, title));
    bubble.append(head);
  }
  bubble.append(el('p', 'msg-text', text));
  const foot = el('div', 'msg-foot');
  const chipRow = el('div', 'chips');
  for (const c of chips) chipRow.append(el('span', 'chip', c));
  const replay = el('button', 'replay');
  replay.type = 'button';
  replay.innerHTML = ICONS.speaker;
  replay.setAttribute('aria-label', t(lang, 'replay'));
  replay.title = t(lang, 'replay');
  replay.addEventListener('click', () => {
    clearTapToHear(bubble);
    sayInBubble(text, lang, bubble);
  });
  foot.append(chipRow, replay);
  bubble.append(foot);
  row.append(avatar, bubble);
  $('#thread').append(row);
  scrollToEnd();
  if (speakNow) sayInBubble(text, lang, bubble);
  return bubble;
}

async function sayInBubble(text, lang, bubble) {
  if (!hasUserGesture() || state.recording) {
    showTapToHear(bubble, text, lang);
    return;
  }
  try {
    await speak(text, lang);
  } catch (err) {
    if (err instanceof SpeechBlockedError) showTapToHear(bubble, text, lang);
  }
}

function showTapToHear(bubble, text, lang) {
  if (bubble.querySelector('.tap-to-hear')) return;
  const btn = el('button', 'tap-to-hear');
  btn.type = 'button';
  btn.innerHTML = ICONS.speaker;
  btn.append(el('span', null, t(lang, 'tapToHear')));
  btn.addEventListener('click', () => {
    btn.remove();
    sayInBubble(text, lang, bubble);
  });
  bubble.append(btn);
}

function clearTapToHear(bubble) {
  const btn = bubble.querySelector('.tap-to-hear');
  if (btn) btn.remove();
}

function addSystemLine(text, tone = 'muted') {
  const line = el('div', `system-line ${tone}`);
  if (tone === 'secure') line.innerHTML = ICONS.lock;
  line.append(el('span', null, text));
  $('#thread').append(line);
  scrollToEnd();
}

function addThinking({ reading, understanding }) {
  const row = el('div', 'msg agent thinking');
  const avatar = el('img', 'avatar');
  avatar.src = '/icon.svg';
  avatar.alt = '';
  const bubble = el('div', 'bubble');
  const list = el('ol', 'steps');
  const keys = [];
  if (reading) keys.push('stepReading');
  if (understanding) keys.push('stepUnderstanding');
  keys.push('stepReplying');
  const items = keys.map((key) => {
    const li = el('li', 'step');
    li.append(el('span', 'step-mark'), el('span', 'step-text', t(state.lang, key)));
    list.append(li);
    return li;
  });
  bubble.append(list);
  row.append(avatar, bubble);
  $('#thread').append(row);
  scrollToEnd();

  let index = 0;
  const activate = (i) => items.forEach((li, j) => {
    li.classList.toggle('done', j < i);
    li.classList.toggle('active', j === i);
  });
  activate(0);
  // The server answers in one response, so advance by typical timings and hold on the last step.
  const timers = [900, 2600].slice(0, items.length - 1).map((ms) =>
    setTimeout(() => {
      index = Math.min(index + 1, items.length - 1);
      activate(index);
    }, ms),
  );
  return {
    remove() {
      timers.forEach(clearTimeout);
      row.remove();
    },
  };
}

function addTicketCard(ticketId, lang) {
  const card = el('div', 'ticket-card');
  const head = el('div', 'ticket-head');
  head.innerHTML = ICONS.ticket;
  head.append(el('span', null, t(lang, 'ticketCreated')));
  card.append(head, el('p', 'ticket-id', ticketId || ''), el('p', 'ticket-hint', t(lang, 'ticketHint')));
  if (state.vapidKey && pushSupported() && !state.pushOn) {
    const btn = el('button', 'push-btn');
    btn.type = 'button';
    btn.innerHTML = ICONS.bell;
    btn.append(el('span', null, t(lang, 'getUpdates')));
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        await enablePush(state.sessionId, state.vapidKey);
        state.pushOn = true;
        const ok = el('p', 'push-on');
        ok.innerHTML = ICONS.check;
        ok.append(el('span', null, t(state.lang, 'updatesOn')));
        btn.replaceWith(ok);
      } catch {
        btn.disabled = false;
        toast(t(state.lang, 'updatesFailed'));
      }
    });
    card.append(btn);
  } else if (state.pushOn) {
    const ok = el('p', 'push-on');
    ok.innerHTML = ICONS.check;
    ok.append(el('span', null, t(lang, 'updatesOn')));
    card.append(ok);
  }
  $('#thread').append(card);
  scrollToEnd();
}

// ---------- notifications ----------

async function pollNotifications() {
  if (!state.sessionId || state.polling) return;
  state.polling = true;
  try {
    const qs = new URLSearchParams({ session_id: state.sessionId });
    if (state.notifAfter) qs.set('after', state.notifAfter);
    const res = await fetch(`/api/notifications?${qs}`);
    if (!res.ok) return;
    const list = await res.json();
    if (!Array.isArray(list)) return;
    for (const n of list) {
      if (!n || state.seen.has(n.id)) continue;
      state.seen.add(n.id);
      if (!state.notifAfter || Date.parse(n.created_at) > Date.parse(state.notifAfter)) {
        state.notifAfter = n.created_at;
        localStorage.setItem(notifKey(state.sessionId), n.created_at);
      }
      showUpdate(n);
    }
  } catch {
    /* try again on the next tick */
  } finally {
    state.polling = false;
  }
}

function showUpdate(n) {
  const lang = n.lang || state.lang;
  const title = n.title || t(lang, 'updateTitle');
  toast(`${title}${n.ticket_id ? ` · ${n.ticket_id}` : ''}`);
  const canSpeakNow = state.started && document.visibilityState === 'visible';
  const bubble = addAgentBubble({
    title,
    text: n.text,
    lang,
    update: true,
    chips: [n.ticket_id].filter(Boolean),
    speakNow: canSpeakNow,
  });
  if (!canSpeakNow) showTapToHear(bubble, n.text, lang);
}

// ---------- toast ----------

let toastTimer = null;
function toast(message) {
  const box = $('#toast');
  box.textContent = message;
  box.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove('show'), 4500);
}

// ---------- boot ----------

function boot() {
  setLang(state.lang);
  setMicUi('idle');
  document.querySelectorAll('.lang-chip').forEach((chip) =>
    chip.addEventListener('click', () => setLang(chip.dataset.lang)),
  );
  $('#nameInput').value = state.name;
  $('#nameInput').addEventListener('input', (e) => {
    state.name = e.target.value.trim();
    localStorage.setItem(LS_NAME, state.name);
  });
  $('#startBtn').addEventListener('click', onStart);
  $('#micBtn').addEventListener('click', onMic);
  $('#flipBtn').addEventListener('click', onFlip);
  $('#restartBtn').addEventListener('click', onRestart);
  $('#langBtn').addEventListener('click', cycleLang);
  $('#yesBtn').addEventListener('click', () => onTap('yes'));
  $('#noBtn').addEventListener('click', () => onTap('no'));

  ensureSession().then((ok) => {
    if (ok) pollNotifications();
  });
  setInterval(() => {
    if (document.visibilityState === 'visible') pollNotifications();
  }, 5000);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') pollNotifications();
  });
}

boot();
