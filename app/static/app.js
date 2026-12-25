const rowsEl = document.querySelector('#conversation-rows');
const metricsEl = document.querySelector('#metrics');
const detail = document.querySelector('#detail');
let conversations = [];
let selectedId = null;

const metrics = [
  ['Total NDRs', 'total_ndrs'], ['Contacted', 'contacted'], ['Resolved', 'resolved'],
  ['Contacted ≤30 min (goal 100%)', 'contacted_within_30_percent', '%'],
  ['Reply rate', 'reply_rate_percent', '%'], ['Rescued', 'rescued'],
  ['Rescued / contacted', 'rescued_percent_contacted', '%'],
  ['Re-attempt write accepted', 'reattempt_write_acceptance_percent', '%'],
  ['Re-attempt delivery success', 'reattempt_delivery_success_percent', '%'],
  ['RTO rate (goal <24%)', 'rto_rate_percent', '%'], ['RTO confirmed', 'rto_confirmed'],
  ['Opted out', 'opted_out'], ['Opt-out rate', 'opt_out_rate_percent', '%'],
  ['Human takeover rate', 'human_takeover_rate_percent', '%'],
  ['Wrong-write rate (goal 0%)', 'wrong_write_rate_percent', '%'], ['Ops queue', 'in_ops_queue'],
  ['Median resolve time', 'median_time_to_resolve_minutes', ' min'],
  ['Cost / rescued (goal ₹10)', 'estimated_cost_per_rescued_inr', ' INR'],
  ['RTO freight avoided', 'estimated_rto_freight_avoided_inr', ' INR'],
];

async function api(path, options = {}) {
  const response = await fetch(path, {credentials: 'same-origin', ...options});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data;
}

function optionList(selectId, values, label) {
  const select = document.querySelector(selectId);
  const current = select.value;
  select.replaceChildren(new Option(label, ''), ...values.filter(Boolean).sort().map(value => new Option(value, value)));
  select.value = values.includes(current) ? current : '';
}

async function loadMetrics() {
  const data = await api('/api/metrics');
  metricsEl.replaceChildren(...metrics.map(([label, key, suffix = '']) => {
    const card = document.createElement('article');
    card.className = 'metric';
    const value = data[key];
    card.innerHTML = `<span>${label}</span><strong>${value == null ? '—' : `${value}${suffix}`}</strong>`;
    return card;
  }));
}

async function loadBrandConfig() {
  const data = await api('/api/ops/brands');
  const entries = [['Default', data.default], ...Object.entries(data.brands || {})];
  const container = document.querySelector('#brand-config');
  container.replaceChildren(...entries.map(([brand, config]) => {
    const card = document.createElement('article');
    card.className = 'brand-card';
    const title = document.createElement('strong');
    title.textContent = brand;
    const body = document.createElement('p');
    body.textContent = `${config.tone} · ${config.reminder_delay_minutes} min · ${config.languages.join(', ')}`;
    const actions = document.createElement('small');
    actions.textContent = `Actions: ${config.allowed_actions.join(', ') || 'none'}`;
    card.append(title, body, actions);
    return card;
  }));
}

function visibleRows() {
  const search = document.querySelector('#search').value.trim().toLowerCase();
  const filters = [['#filter-state', 'state'], ['#filter-reason', 'reason'], ['#filter-brand', 'brand'], ['#filter-language', 'language']];
  return conversations.filter(row => (!search || row.awb.toLowerCase().includes(search)) &&
    filters.every(([selector, key]) => !document.querySelector(selector).value || row[key] === document.querySelector(selector).value));
}

function time(value) {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? '—' : parsed.toLocaleString([], {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'});
}

function renderRows() {
  rowsEl.replaceChildren(...visibleRows().map(row => {
    const tr = document.createElement('tr');
    tr.tabIndex = 0;
    tr.setAttribute('role', 'button');
    tr.innerHTML = `<td><strong>${escapeHtml(row.awb)}</strong><a class="chat-link" href="/chat/${row.id}" target="_blank" rel="noreferrer">Open chat ↗</a></td><td>${escapeHtml(row.brand || '—')}</td><td>${escapeHtml(row.reason || '—')}</td><td>${escapeHtml(row.language || '—')}</td><td><span class="pill">${escapeHtml(row.state)}</span></td><td>${time(row.last_message_time)}</td><td>${row.rescued ? 'Yes' : 'No'}</td><td>${escapeHtml(row.phone || '—')}</td>`;
    tr.addEventListener('click', event => { if (!event.target.closest('a')) openConversation(row.id); });
    tr.addEventListener('keydown', event => { if (event.key === 'Enter') openConversation(row.id); });
    return tr;
  }));
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}

async function loadConversations() {
  try {
    const data = await api('/api/ops/conversations');
    conversations = data.conversations || [];
    optionList('#filter-state', [...new Set(conversations.map(item => item.state))], 'All states');
    optionList('#filter-reason', [...new Set(conversations.map(item => item.reason))], 'All reasons');
    optionList('#filter-brand', [...new Set(conversations.map(item => item.brand))], 'All brands');
    optionList('#filter-language', [...new Set(conversations.map(item => item.language))], 'All languages');
    renderRows();
    document.querySelector('#refresh-status').textContent = `Updated ${new Date().toLocaleTimeString()}`;
  } catch (error) { document.querySelector('#table-error').textContent = error.message; }
}

function renderMessages(messages) {
  const list = document.querySelector('#message-list');
  list.replaceChildren(...messages.map(message => {
    const bubble = document.createElement('article');
    const sender = message.sender === 'inbound' ? 'customer' : message.sender === 'ops' ? 'ops' : 'agent';
    bubble.className = `bubble ${sender}`;
    const text = document.createElement('p');
    text.textContent = message.text;
    const meta = document.createElement('small');
    meta.textContent = `${sender === 'inbound' ? 'Customer' : sender === 'ops' ? 'Operations' : 'Agent'} · ${time(message.timestamp)}`;
    bubble.append(text, meta);
    return bubble;
  }));
  list.scrollTop = list.scrollHeight;
}

async function openConversation(id) {
  selectedId = id;
  detail.hidden = false;
  document.querySelector('#detail-error').textContent = '';
  try {
    const data = await api(`/api/ops/conversations/${id}`);
    document.querySelector('#detail-title').textContent = `${data.conversation.awb} · ${data.conversation.state}`;
    renderMessages(data.messages || []);
    document.querySelector('#timeline-list').replaceChildren(...(data.timeline || []).map(event => {
      const li = document.createElement('li');
      li.innerHTML = `<strong>${escapeHtml(event.type.replaceAll('_', ' '))}</strong><time>${time(event.timestamp)}</time>`;
      return li;
    }));
  } catch (error) { document.querySelector('#detail-error').textContent = error.message; }
}

for (const id of ['search', 'filter-state', 'filter-reason', 'filter-brand', 'filter-language']) {
  document.querySelector(`#${id}`).addEventListener('input', renderRows);
  document.querySelector(`#${id}`).addEventListener('change', renderRows);
}
document.querySelector('#close-detail').addEventListener('click', () => { detail.hidden = true; selectedId = null; });
document.querySelector('#takeover').addEventListener('click', async () => {
  if (!selectedId) return;
  try { await api(`/api/ops/conversations/${selectedId}/takeover`, {method:'POST'}); await openConversation(selectedId); await loadConversations(); }
  catch (error) { document.querySelector('#detail-error').textContent = error.message; }
});
document.querySelector('#handback').addEventListener('click', async () => {
  if (!selectedId) return;
  try { await api(`/api/ops/conversations/${selectedId}/handback`, {method:'POST'}); await openConversation(selectedId); await loadConversations(); }
  catch (error) { document.querySelector('#detail-error').textContent = error.message; }
});
document.querySelector('#ops-form').addEventListener('submit', async event => {
  event.preventDefault();
  const input = document.querySelector('#ops-text');
  if (!selectedId || !input.value.trim()) return;
  try {
    await api(`/api/ops/conversations/${selectedId}/messages`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text:input.value.trim()})});
    input.value = '';
    await openConversation(selectedId);
    await loadConversations();
  } catch (error) { document.querySelector('#detail-error').textContent = error.message; }
});
document.querySelector('#create-ndr').addEventListener('click', async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try { await api('/api/admin/sandbox-ndr', {method:'POST'}); await loadConversations(); await loadMetrics(); }
  catch (error) { window.alert(error.message); }
  finally { button.disabled = false; }
});

loadMetrics().catch(error => { document.querySelector('#metrics').textContent = error.message; });
loadBrandConfig().catch(error => { document.querySelector('#brand-config').textContent = error.message; });
loadConversations();
window.setInterval(() => { loadConversations(); loadMetrics().catch(() => {}); loadBrandConfig().catch(() => {}); if (selectedId && !detail.hidden) openConversation(selectedId); }, 5000);
