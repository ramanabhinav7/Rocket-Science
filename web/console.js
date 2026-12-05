// Staff console (LLD 12.2): ticket list, case detail, staff update (the human in the loop),
// "Run follow-up now" and "Reset demo".

const LS_KEY = 'sahayak.consoleKey';
const $ = (sel) => document.querySelector(sel);

// The demo page links here with #key=...: keep the key and take it out of the address bar.
const linkKey = new URLSearchParams(location.hash.slice(1)).get('key');
if (linkKey) {
  localStorage.setItem(LS_KEY, linkKey);
  history.replaceState(null, '', location.pathname);
}

const state = { key: localStorage.getItem(LS_KEY) || '', selected: null, tickets: [], sending: false };

const CATEGORY_NAMES = {
  card_unreadable: 'Card unreadable',
  pin_not_set_new_card: 'New card, PIN not set',
  lost_or_stolen_card: 'Lost or stolen card',
  cash_not_dispensed: 'Cash not dispensed',
  scam_risk: 'Scam risk',
  other_atm_issue: 'Other ATM issue',
};
const LANG_NAMES = { en: 'English', hi: 'Hindi', bn: 'Bengali' };
const STATUS_NAMES = {
  open: 'Open',
  in_progress: 'In progress',
  approved: 'Approved',
  resolved: 'Resolved',
  rejected: 'Rejected',
};

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

function category(c) {
  return CATEGORY_NAMES[c] || String(c || 'Unknown').replace(/_/g, ' ');
}

function time(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function dateTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function age(iso) {
  if (!iso) return '';
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  return hours < 24 ? `${hours} h ago` : `${Math.round(hours / 24)} d ago`;
}

function untilText(iso) {
  if (!iso) return '';
  const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (mins <= 0) return 'due now';
  if (mins < 60) return `in ${mins} min`;
  return `in ${Math.round(mins / 60)} h`;
}

let toastTimer = null;
function toast(message) {
  const box = $('#toast');
  box.textContent = message;
  box.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.remove('show'), 4000);
}

// ---------- API ----------

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { 'X-Console-Key': state.key, ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) },
  });
  if (res.status === 401 || res.status === 403) {
    askForKey('That key was not accepted. Please enter the console key.');
    throw new Error('unauthorised');
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) throw new Error((data && (data.message_user || data.error)) || `HTTP ${res.status}`);
  return data;
}

// ---------- key ----------

function askForKey(message) {
  const opening = $('#keyGate').hidden; // the 10 s refresh calls this again: do not wipe a key being typed
  $('#keyGate').hidden = false;
  if (message) $('#keyForm p').textContent = message;
  if (!opening) return;
  $('#keyInput').value = '';
  $('#keyInput').focus();
}

$('#keyForm').addEventListener('submit', (e) => {
  e.preventDefault();
  state.key = $('#keyInput').value.trim();
  localStorage.setItem(LS_KEY, state.key);
  $('#keyGate').hidden = true;
  refresh();
});

$('#keyBtn').addEventListener('click', () => askForKey('Enter the console key.'));

// ---------- list ----------

async function loadList() {
  const list = await api('/api/console/tickets');
  state.tickets = Array.isArray(list) ? list : [];
  renderList();
  $('#listUpdated').textContent = `Updated ${time(new Date().toISOString())}`;
}

function renderList() {
  const box = $('#ticketList');
  if (!state.tickets.length) {
    box.innerHTML = '<p class="c-empty">No tickets yet. When Sahayak escalates a case it appears here.</p>';
    return;
  }
  box.innerHTML = state.tickets
    .map(
      (tk) => `
      <button type="button" class="t-card${tk.id === state.selected ? ' active' : ''}" data-id="${esc(tk.id)}">
        <span class="t-row">
          <span class="t-id">${esc(tk.id)}</span>
          <span class="pill ${esc(tk.status)}">${esc(STATUS_NAMES[tk.status] || tk.status)}</span>
          ${tk.sentiment ? `<span class="mood ${esc(tk.sentiment)}">${esc(tk.sentiment)}</span>` : ''}
        </span>
        <span class="t-cat">${esc(category(tk.category))}${tk.severity ? ` · <span class="pill sev-${esc(tk.severity)}">${esc(tk.severity)}</span>` : ''}</span>
        ${tk.summary_en ? `<p class="t-sum">${esc(tk.summary_en)}</p>` : ''}
        <span class="t-meta">${tk.customer_name ? `${esc(tk.customer_name)} · ` : ''}${esc(LANG_NAMES[tk.language] || tk.language || '')} · ${esc(age(tk.created_at))}${tk.next_check_at ? ` · next check ${esc(untilText(tk.next_check_at))}` : ''}</span>
      </button>`,
    )
    .join('');
}

$('#ticketList').addEventListener('click', (e) => {
  const card = e.target.closest('.t-card');
  if (!card) return;
  state.selected = card.dataset.id;
  renderList();
  loadDetail();
});

// ---------- detail ----------

async function loadDetail() {
  if (!state.selected) return;
  const tk = await api(`/api/console/tickets/${encodeURIComponent(state.selected)}`);
  renderDetail(tk);
}

function checkLine(tk) {
  const chose = tk.agent_check_after_hours != null ? `agent chose ${tk.agent_check_after_hours} h` : '';
  const override = tk.demo_override_minutes ? `demo override ${tk.demo_override_minutes} min` : '';
  const why = [chose, override].filter(Boolean).join('; ');
  if (!tk.next_check_at) return 'No automated check scheduled';
  return `Next automated check: ${time(tk.next_check_at)} (${untilText(tk.next_check_at)})${why ? ` · ${why}` : ''}`;
}

function renderDetail(tk) {
  const box = $('#detail');
  box.classList.remove('empty');
  const keyParam = encodeURIComponent(state.key);
  const photos = Array.from({ length: Number(tk.evidence_count) || 0 }, (_, n) => {
    const src = `/api/console/evidence/${encodeURIComponent(tk.id)}/${n}?key=${keyParam}`;
    return `<a href="${src}" target="_blank" rel="noopener"><img src="${src}" alt="ATM photo ${n + 1}"></a>`;
  }).join('');
  const checks = (tk.check_log || []).slice(-3).reverse();
  const updates = (tk.bank_updates || []).slice().reverse();
  const transcript = Array.isArray(tk.transcript) ? tk.transcript : tk.transcript ? [tk.transcript] : [];
  const userLang = LANG_NAMES[tk.language] || tk.language || '';
  const currentStatus = tk.status === 'open' ? 'in_progress' : tk.status;

  box.innerHTML = `
    <div class="d-head">
      <div>
        <h2>${esc(tk.id)}</h2>
        <div class="d-sub">${esc(tk.customer ? `${tk.customer.name} · ${tk.customer.bank}` : '')}${tk.created_at ? ` · opened ${esc(dateTime(tk.created_at))}` : ''}${userLang ? ` · speaks ${esc(userLang)}` : ''}</div>
      </div>
      <div class="d-tags">
        <span class="pill ${esc(tk.status)}">${esc(STATUS_NAMES[tk.status] || tk.status)}</span>
        ${tk.severity ? `<span class="pill sev-${esc(tk.severity)}">${esc(tk.severity)} severity</span>` : ''}
        ${tk.sentiment ? `<span class="mood ${esc(tk.sentiment)}">Mood: ${esc(tk.sentiment)}</span>` : ''}
      </div>
    </div>

    <div class="d-check">
      <strong>${esc(checkLine(tk))}</strong>
      ${checks.length ? `<ul>${checks.map((c) => `<li><time>${esc(time(c.at))}</time>${esc(c.result)}</li>`).join('')}</ul>` : '<ul><li>No checks yet.</li></ul>'}
    </div>

    <div class="d-sec"><h3>${esc(category(tk.category))}: summary (English)</h3><p class="d-box">${esc(tk.summary_en || '')}</p></div>
    <div class="d-sec"><h3>Summary in the customer's language${userLang ? ` (${esc(userLang)})` : ''}</h3><p class="d-box" lang="${esc(tk.language || '')}">${esc(tk.summary_user || '')}</p></div>

    <div class="d-grid">
      <div class="d-sec"><h3>What the customer said</h3>${transcript.length ? `<ul class="d-lines">${transcript.map((l) => `<li lang="${esc(tk.language || '')}">${esc(l)}</li>`).join('')}</ul>` : '<p class="d-box">No transcript.</p>'}</div>
      <div class="d-sec"><h3>ATM screen (read by OCR)</h3><p class="d-box mono">${esc(tk.screen_text || 'Not read')}</p></div>
    </div>

    <div class="d-sec"><h3>Photos from the customer's camera</h3>${photos ? `<div class="d-photos">${photos}</div>` : '<p class="d-box">No photos.</p>'}</div>

    <div class="d-sec"><h3>Bank updates</h3>${
      updates.length
        ? `<ul class="d-updates">${updates
            .map(
              (u) => `<li><div class="u-meta"><span class="u-src">${esc(u.source)}</span><span class="pill ${esc(u.status)}">${esc(STATUS_NAMES[u.status] || u.status || '')}</span><time>${esc(dateTime(u.at))}</time></div>${esc(u.text_en || '')}</li>`,
            )
            .join('')}</ul>`
        : '<p class="d-box">No updates yet.</p>'
    }${tk.notified_count != null ? `<p class="t-meta" style="margin:8px 2px 0">Customer told about ${esc(tk.notified_count)} of ${esc((tk.bank_updates || []).length)} updates.</p>` : ''}</div>

    <form class="d-form" id="updateForm">
      <h3>Update the customer's case</h3>
      <label>Status
        <select name="status">
          ${['in_progress', 'approved', 'resolved', 'rejected'].map((s) => `<option value="${s}"${s === currentStatus ? ' selected' : ''}>${STATUS_NAMES[s]}</option>`).join('')}
        </select>
      </label>
      <label>Note for the customer (English; Sahayak translates it)
        <textarea name="note" placeholder="For example: Replacement card approved. It will reach your home branch in 5 working days."></textarea>
      </label>
      <button type="submit" class="send">Send update</button>
    </form>`;

  $('#updateForm').addEventListener('submit', onSendUpdate);
}

async function onSendUpdate(e) {
  e.preventDefault();
  if (state.sending || !state.selected) return;
  const form = e.target;
  const note = form.note.value.trim();
  const status = form.status.value;
  state.sending = true;
  form.querySelector('.send').disabled = true;
  try {
    const tk = await api(`/api/console/tickets/${encodeURIComponent(state.selected)}/update`, {
      method: 'POST',
      body: JSON.stringify({ status, note_en: note }),
    });
    toast('Update saved. The follow-up agent will tell the customer.');
    if (tk && tk.id) renderDetail(tk);
    else await loadDetail();
    await loadList();
  } catch (err) {
    if (err.message !== 'unauthorised') toast(`Could not save: ${err.message}`);
  } finally {
    state.sending = false;
    const btn = document.querySelector('#updateForm .send');
    if (btn) btn.disabled = false;
  }
}

// ---------- header actions ----------

$('#followupBtn').addEventListener('click', async () => {
  const btn = $('#followupBtn');
  btn.disabled = true;
  try {
    const res = await api('/api/console/followup-now', { method: 'POST', body: '{}' });
    toast(`Follow-up agent ran: ${res && res.processed != null ? res.processed : 0} ticket(s) processed.`);
    await refresh();
  } catch (err) {
    if (err.message !== 'unauthorised') toast(`Follow-up failed: ${err.message}`);
  } finally {
    btn.disabled = false;
  }
});

$('#resetBtn').addEventListener('click', async () => {
  if (!window.confirm('Reset the demo? This deletes all tickets, notifications and sessions and reseeds the demo customer.')) return;
  const btn = $('#resetBtn');
  btn.disabled = true;
  try {
    await api('/api/console/reset', { method: 'POST', body: '{}' });
    state.selected = null;
    $('#detail').classList.add('empty');
    $('#detail').innerHTML = '<p>Demo reset. Select a ticket to see the customer\'s case.</p>';
    toast('Demo reset.');
    await loadList();
  } catch (err) {
    if (err.message !== 'unauthorised') toast(`Reset failed: ${err.message}`);
  } finally {
    btn.disabled = false;
  }
});

// ---------- refresh ----------

async function refresh() {
  if (!state.key) {
    askForKey();
    return;
  }
  try {
    await loadList();
    // Do not redraw the detail while staff are typing a note.
    const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest('#updateForm');
    if (state.selected && !typing) await loadDetail();
  } catch (err) {
    if (err.message !== 'unauthorised') {
      $('#listUpdated').textContent = `Could not load: ${err.message}`;
    }
  }
}

refresh();
setInterval(refresh, 10000);
