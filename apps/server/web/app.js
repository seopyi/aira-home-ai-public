import { initJournal } from './journal.js';

const $ = id => document.getElementById(id);
let userId = 'default';
try { userId = localStorage.getItem('aria-user') || userId; } catch {}
$('user-id').value = userId;

async function api(path, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(path, { cache: 'no-store', redirect: 'manual', ...options, signal: controller.signal });
    if (response.type === 'opaqueredirect' || response.status === 401 ||
        (response.ok && !response.headers.get('content-type')?.includes('application/json'))) {
      $('auth-notice').hidden = false;
      const error = new Error('다시 로그인해 주세요.');
      error.status = 401;
      throw error;
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(body.detail?.message || (response.status === 422 ? '날짜와 입력 내용을 확인해 주세요.' : '서버에 연결하지 못했어요.'));
      error.status = response.status;
      error.entry = body.detail?.entry;
      throw error;
    }
    $('auth-notice').hidden = true;
    $('status').textContent = '연결됨';
    return body;
  } catch (error) {
    $('status').textContent = error.status === 401 ? '로그인 필요' :
      (error.status && error.status < 500 ? '연결됨' : '연결 확인 필요');
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

const journal = initJournal(api, userId);
let busy = false, refreshing = false, pendingSubmission = null;
let sessionId = crypto.randomUUID?.() || String(Date.now());

function say(text, error = false) {
  $('answer').textContent = text;
  $('answer').hidden = false;
  $('answer').classList.toggle('error', error);
}

function when(iso) {
  if (!iso) return '';
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + '+09:00');
  return Number.isNaN(date.getTime()) ? iso : new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul', month: 'short', day: 'numeric', weekday: 'short', hour: 'numeric', minute: '2-digit',
  }).format(date);
}

function render(id, items, meta, empty) {
  const list = $(id);
  list.replaceChildren();
  $(id === 'events' ? 'event-count' : id === 'tasks' ? 'task-count' : 'alarm-count').textContent = items.length;
  if (!items.length) {
    const row = document.createElement('li');
    row.className = 'empty'; row.textContent = empty; list.append(row);
    return;
  }
  items.forEach(item => {
    const row = document.createElement('li'), content = document.createElement('div');
    const title = document.createElement('span'), detail = document.createElement('span');
    title.className = 'item-title'; title.textContent = item.title;
    detail.className = 'item-meta'; detail.textContent = meta(item);
    content.append(title, detail); row.append(content);
    if (id === 'tasks') {
      row.className = 'task-row';
      const done = document.createElement('button');
      done.className = 'secondary'; done.textContent = '완료';
      const owner = userId;
      done.addEventListener('click', async () => {
        done.disabled = true;
        try {
          await api('/api/tasks/' + encodeURIComponent(item.id) + '/done?user_id=' + encodeURIComponent(owner), { method: 'PATCH' });
          await refresh();
        } catch (error) { if (owner === userId) say(error.message, true); done.disabled = false; }
      });
      row.append(done);
    }
    list.append(row);
  });
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  const owner = userId, uid = encodeURIComponent(owner);
  try {
    const [events, tasks, alarms] = await Promise.all([
      api('/api/events?days=30&user_id=' + uid), api('/api/tasks?user_id=' + uid),
      api('/api/alarms?days=30&user_id=' + uid),
    ]);
    if (owner !== userId) return;
    render('events', events, item => when(item.start_at) + (item.end_at ? ' → ' + when(item.end_at) : '') + (item.location ? ' · ' + item.location : ''), '예정된 일정이 없어요.');
    render('tasks', tasks, item => item.due_at ? '기한 ' + when(item.due_at) : '기한 없음', '남은 할 일이 없어요.');
    render('alarms', alarms, item => when(item.trigger_at) + (item.delivery_mode === 'alarm' ? ' · 소리 알람' : ' · 알림'), '예정된 알람이 없어요.');
  } catch (error) { if (owner === userId) say(error.message, true); }
  finally { refreshing = false; }
}

function showView() {
  const schedule = location.hash === '#schedule';
  $('schedule-view').hidden = !schedule;
  $('journal-view').hidden = schedule;
  $('journal-nav').removeAttribute('aria-current');
  $('schedule-nav').removeAttribute('aria-current');
  $(schedule ? 'schedule-nav' : 'journal-nav').setAttribute('aria-current', 'page');
  if (schedule) refresh();
}

$('command-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy || !$('command').value.trim()) return;
  busy = true; $('send').disabled = true; $('apply-user').disabled = true;
  say('요청을 확인하고 있어요…');
  const text = $('command').value.trim(), owner = userId;
  try {
    if (!pendingSubmission || pendingSubmission.text !== text || pendingSubmission.owner !== owner) {
      pendingSubmission = { text, owner, id: crypto.randomUUID?.() || String(Date.now()) + '-' + Math.random() };
    }
    const result = await api('/server/assistant/respond', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_text: text, user_id: owner, session_id: sessionId, request_id: pendingSubmission.id }),
    });
    pendingSubmission = null;
    say(result.answer || '요청을 처리하지 못했어요. 내용을 다시 확인해 주세요.', !result.handled);
    if (result.handled && $('command').value.trim() === text) $('command').value = '';
    await refresh();
  } catch { say('응답을 확인하지 못했어요. 목록에서 저장 여부를 확인한 뒤 다시 요청해 주세요.', true); }
  finally { busy = false; $('send').disabled = false; $('apply-user').disabled = false; }
});

$('apply-user').addEventListener('click', async () => {
  const next = $('user-id').value.trim() || 'default';
  if (next === userId || busy) return;
  $('apply-user').disabled = true;
  try {
    if (!await journal.switchOwner(next)) return;
    userId = next;
    try { localStorage.setItem('aria-user', userId); } catch {}
    sessionId = crypto.randomUUID?.() || String(Date.now());
    $('user-message').textContent = '사용자를 변경했어요.';
    ['events', 'tasks', 'alarms'].forEach(id => $(id).replaceChildren());
    if (!$('schedule-view').hidden) await refresh();
  } finally { $('user-id').value = userId; $('apply-user').disabled = false; }
});
$('refresh').addEventListener('click', refresh);
addEventListener('hashchange', showView);
document.addEventListener('visibilitychange', () => { if (!document.hidden && !$('schedule-view').hidden) refresh(); });
setInterval(() => { if (!document.hidden && !$('schedule-view').hidden) refresh(); }, 8000);
showView();
