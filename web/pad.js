// Secure keypad (LLD 12.1, HLD 5.3). Digits live only in local arrays inside this closure:
// never in DOM text, never logged, never sent to /api/turn. They go straight to /bank/pad/*.

import { t } from './i18n.js';

const PIN_LENGTH = 4;

const LOCK_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5Zm-3 8V7a3 3 0 0 1 6 0v3H9Zm3 4a2 2 0 0 1 1 3.73V19h-2v-1.27A2 2 0 0 1 12 14Z"/></svg>';
const SHIELD_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12 2 4 5v6c0 5 3.4 9.6 8 11 4.6-1.4 8-6 8-11V5l-8-3Zm-1.2 14.2-3.5-3.5 1.4-1.4 2.1 2.1 4.9-4.9 1.4 1.4-6.3 6.3Z"/></svg>';
const BACK_SVG =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M21 5H9.4a2 2 0 0 0-1.5.7L3 12l4.9 6.3a2 2 0 0 0 1.5.7H21a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1Zm-3.3 10.3-1.4 1.4L14 14.4l-2.3 2.3-1.4-1.4 2.3-2.3-2.3-2.3 1.4-1.4 2.3 2.3 2.3-2.3 1.4 1.4-2.3 2.3 2.3 2.3Z"/></svg>';

function wipe(arr) {
  if (!arr) return;
  arr.fill(0);
  arr.length = 0;
}

async function postJson(url, body) {
  try {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body });
    let data = {};
    try {
      data = await res.json();
    } catch {
      data = {};
    }
    if (!res.ok && data.ok === undefined) data.ok = false;
    return data;
  } catch {
    return { ok: false, error: 'network' };
  }
}

// purpose: "verify" (mPIN) or "set_pin" (new PIN, typed twice).
// onDone(event): "pad_verified" | "pin_set" | "pad_cancelled".
export function openPad({ purpose, padToken, cards = [], lang = 'en', sessionId, onDone }) {
  let stage = purpose === 'set_pin' ? 'new' : 'verify';
  let digits = [];
  let firstPin = null;
  let busy = false;
  let closed = false;

  const overlay = document.createElement('div');
  overlay.className = 'pad-overlay';
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.innerHTML = `
    <div class="pad-top"><button type="button" class="pad-cancel">${t(lang, 'cancel')}</button></div>
    <div class="pad-head">
      <div class="pad-lock">${LOCK_SVG}</div>
      <h2 class="pad-title"></h2>
      <p class="pad-cards"></p>
    </div>
    <div class="pad-dots" aria-hidden="true">${'<span></span>'.repeat(PIN_LENGTH)}</div>
    <p class="pad-msg" role="alert"></p>
    <div class="pad-keys">
      ${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((d) => `<button type="button" class="pad-key" data-d="${d}">${d}</button>`).join('')}
      <button type="button" class="pad-key pad-key--icon" data-back aria-label="${t(lang, 'delete')}">${BACK_SVG}</button>
      <button type="button" class="pad-key" data-d="0">0</button>
      <span class="pad-key pad-key--blank" aria-hidden="true"></span>
    </div>
    <p class="pad-note">${SHIELD_SVG}<span>${t(lang, 'padNote')}</span></p>`;

  const titleEl = overlay.querySelector('.pad-title');
  const cardsEl = overlay.querySelector('.pad-cards');
  const dotsEl = overlay.querySelector('.pad-dots');
  const msgEl = overlay.querySelector('.pad-msg');

  const cardList = cards.filter(Boolean).map((c) => `••${c}`).join('  ·  ');
  cardsEl.textContent = cardList ? `${t(lang, 'padCardsLabel')} ${cardList}` : '';

  function render() {
    const key = stage === 'verify' ? 'padVerifyTitle' : stage === 'new' ? 'padNewPinTitle' : 'padConfirmTitle';
    titleEl.textContent = t(lang, key);
    [...dotsEl.children].forEach((dot, i) => dot.classList.toggle('on', i < digits.length));
    dotsEl.classList.toggle('busy', busy);
  }

  function showMessage(text, attemptsLeft) {
    msgEl.textContent = attemptsLeft != null && attemptsLeft > 0 ? `${text} ${t(lang, 'triesLeft', { n: attemptsLeft })}` : text;
    dotsEl.classList.remove('shake');
    void dotsEl.offsetWidth; // restart the animation
    dotsEl.classList.add('shake');
  }

  function errorText(code) {
    if (code === 'weak_pin') return t(lang, 'padWeak');
    if (code === 'mismatch') return t(lang, 'padMismatch');
    if (code === 'expired' || code === 'invalid_token') return t(lang, 'padExpired');
    return t(lang, 'padError');
  }

  function close(event) {
    if (closed) return;
    closed = true;
    wipe(digits);
    wipe(firstPin);
    document.removeEventListener('keydown', onKey);
    overlay.classList.add('closing');
    setTimeout(() => overlay.remove(), 220);
    if (onDone) onDone(event);
  }

  async function submit() {
    if (stage === 'new') {
      firstPin = digits;
      digits = [];
      stage = 'confirm';
      msgEl.textContent = '';
      render();
      return;
    }
    busy = true;
    render();
    try {
      if (stage === 'verify') {
        const body = JSON.stringify({ session_id: sessionId, pad_token: padToken, mpin: digits.join('') });
        wipe(digits);
        const res = await postJson('/bank/pad/verify', body);
        if (res.ok) {
          close('pad_verified');
          return;
        }
        if (res.error === 'expired' || res.error === 'invalid_token') {
          showMessage(t(lang, 'padExpired'));
          setTimeout(() => close('pad_cancelled'), 1400);
          return;
        }
        showMessage(res.error === 'network' ? t(lang, 'padError') : t(lang, 'padWrong'), res.attempts_left);
        if (res.attempts_left === 0) setTimeout(() => close('pad_cancelled'), 1200);
        return;
      }
      // stage === 'confirm'
      const same = firstPin.length === digits.length && firstPin.every((d, i) => d === digits[i]);
      if (!same) {
        wipe(firstPin);
        wipe(digits);
        firstPin = null;
        stage = 'new';
        showMessage(t(lang, 'padMismatch'));
        return;
      }
      const body = JSON.stringify({
        session_id: sessionId,
        pad_token: padToken,
        pin: firstPin.join(''),
        pin_confirm: digits.join(''),
      });
      wipe(firstPin);
      wipe(digits);
      firstPin = null;
      const res = await postJson('/bank/pad/set_pin', body);
      if (res.ok) {
        close('pin_set');
        return;
      }
      stage = 'new';
      showMessage(errorText(res.error));
      if (res.error === 'expired' || res.error === 'invalid_token') setTimeout(() => close('pad_cancelled'), 1400);
    } finally {
      busy = false;
      if (!closed) render();
    }
  }

  function press(d) {
    if (busy || closed || digits.length >= PIN_LENGTH) return;
    digits.push(d);
    if (navigator.vibrate) navigator.vibrate(8);
    render();
    if (digits.length === PIN_LENGTH) setTimeout(submit, 120);
  }

  function back() {
    if (busy || closed) return;
    digits.pop();
    render();
  }

  function onKey(e) {
    if (/^[0-9]$/.test(e.key)) {
      e.preventDefault();
      press(Number(e.key));
    } else if (e.key === 'Backspace') {
      e.preventDefault();
      back();
    } else if (e.key === 'Escape') {
      close('pad_cancelled');
    }
  }

  overlay.addEventListener('click', (e) => {
    const key = e.target.closest('button');
    if (!key) return;
    if (key.classList.contains('pad-cancel')) close('pad_cancelled');
    else if (key.hasAttribute('data-back')) back();
    else if (key.dataset.d !== undefined) press(Number(key.dataset.d));
  });
  document.addEventListener('keydown', onKey);

  render();
  document.body.appendChild(overlay);
  requestAnimationFrame(() => overlay.classList.add('open'));
  return { close: () => close('pad_cancelled') };
}
