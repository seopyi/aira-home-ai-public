const $ = id => document.getElementById(id);
const koreanToday = () => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
}).format(new Date());
const dateObject = day => new Date(day + 'T12:00:00+09:00');
const dateLabel = day => new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', weekday: 'long',
}).format(dateObject(day));
function shiftDay(day, amount) {
  const date = dateObject(day);
  date.setUTCDate(date.getUTCDate() + amount);
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(date);
}
function validDay(day) {
  return /^\d{4}-\d{2}-\d{2}$/.test(day || '') &&
    !Number.isNaN(dateObject(day).getTime()) && shiftDay(day, 0) === day;
}

const entryText = entry => ({ content: entry?.content || '', english_content: entry?.english_content || '' });
const sameText = (a, b) => a.content === b.content && a.english_content === b.english_content;

export function initJournal(api, initialOwner) {
  let current = null, transitioning = false, timer, composing = false;
  let history = [], historyRequest = 0, contextRequest = 0;
  const editors = { content: $('journal-content'), english_content: $('journal-english-content') };
  const controls = ['journal-date', 'previous-day', 'next-day', 'today', 'yesterday'];
  const draftKey = m => 'aria-reflection:' + JSON.stringify([m.owner, m.day]);
  const path = m => '/api/reflections/' + m.day + '?user_id=' + encodeURIComponent(m.owner);

  function persist(m) {
    try {
      if (m.dirty) localStorage.setItem(draftKey(m), JSON.stringify({ ...m.text, revision: m.revision }));
      else localStorage.removeItem(draftKey(m));
      m.stored = true;
    } catch { m.stored = false; }
    return m.stored;
  }

  function restore(m) {
    try {
      const draft = JSON.parse(localStorage.getItem(draftKey(m)) || 'null');
      if (!draft) return;
      for (const [field, editor] of Object.entries(editors)) {
        if (typeof draft[field] === 'string' && draft[field].length <= editor.maxLength) {
          m.text[field] = draft[field];
          m.dirty = true;
        }
      }
      if (m.dirty && Number.isInteger(draft.revision) && draft.revision >= 0) m.revision = draft.revision;
    } catch { m.stored = false; }
  }

  function renderEditors(m) {
    for (const [field, editor] of Object.entries(editors)) {
      const value = m.text[field] ?? '';
      if (editor.value !== value) editor.value = value;
    }
  }

  function render(m = current) {
    if (!m || m !== current) return;
    const { content, english_content } = entryText(m.text);
    const count = Array.from(content).length + Array.from(english_content).length;
    $('character-count').textContent = '총 ' + count.toLocaleString('ko-KR') + '자';
    $('save-status').textContent = m.message;
    $('save-status').classList.toggle('error', Boolean(m.error));
    $('save-entry').disabled = transitioning || Boolean(m.inFlight) || m.conflicted;
    $('download-entry').disabled = !content && !english_content;
    document.querySelectorAll('[data-prompt]').forEach(button => { button.disabled = editors.content.disabled; });
    $('conflict').hidden = !m.conflicted;
    if (m.conflicted) {
      $('server-content').textContent = m.serverEntry?.content || '—';
      $('server-english-content').textContent = m.serverEntry?.english_content || '—';
    }
  }

  function setMessage(m, message, error = false) {
    m.message = message; m.error = error; render(m);
  }

  function conflict(m, entry) {
    m.conflicted = true; m.serverEntry = entry;
    setMessage(m, '다른 화면의 변경 내용을 확인해 주세요.', true);
  }

  function acceptServer(m, entry) {
    const revision = entry?.revision || 0;
    m.baseline = entryText(entry);
    // A draft from an older editor or a failed load may only contain one field.
    m.text = { ...m.baseline, ...m.text };
    m.known = true;
    if (m === current) renderEditors(m);
    m.dirty = !sameText(m.text, m.baseline);
    if (m.dirty && m.baseRevision !== revision) {
      conflict(m, entry);
      return;
    }
    m.revision = revision; m.baseRevision = revision;
    persist(m);
  }

  function scheduleSave(m) {
    clearTimeout(timer);
    if (!composing && m.dirty && !m.conflicted) timer = setTimeout(() => save(m), 1000);
  }

  async function save(m = current) {
    clearTimeout(timer);
    if (!m || m.conflicted || composing) return false;
    if (m.inFlight) return m.inFlight;
    if (!m.dirty && m.known) {
      setMessage(m, m.revision ? '서버에 저장됐어요.' : '편하게 하루를 적어 보세요.');
      return true;
    }
    let succeeded = false;
    const task = (async () => {
      try {
        if (!m.known) {
          const data = await api(path(m));
          m.baseRevision = m.revision;
          acceptServer(m, data.entry);
          if (m.conflicted) return false;
          if (!m.dirty) {
            setMessage(m, m.revision ? '서버에 저장됐어요.' : '편하게 하루를 적어 보세요.');
            succeeded = true;
            return true;
          }
        }
        const sentText = { ...m.text };
        m.pendingText = sentText;
        setMessage(m, '서버에 저장하고 있어요…');
        const data = await api('/api/reflections/' + m.day, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_id: m.owner, ...sentText, revision: m.revision }),
        });
        m.revision = data.entry.revision; m.baseRevision = m.revision;
        m.baseline = entryText(data.entry); m.dirty = !sameText(m.text, m.baseline);
        if (!sameText(sentText, m.baseline)) throw new Error('저장 결과가 요청한 글과 달라요.');
        persist(m);
        setMessage(m, m.dirty ? '추가로 쓴 내용을 저장할게요…' : '서버에 저장됐어요.');
        succeeded = true;
        if (m.owner === current?.owner) loadHistory();
        return true;
      } catch (error) {
        if (error.status === 409) conflict(m, error.entry);
        else {
          persist(m);
          setMessage(m, m.stored ? (error.status === 401 ? '브라우저에 임시 저장됨 · 다시 로그인해 주세요.' : '브라우저에 임시 저장됨 · 서버 저장을 다시 시도해 주세요.') : '저장하지 못했어요. 글을 내려받고 다시 시도해 주세요.', true);
        }
        return false;
      }
    })();
    m.inFlight = task;
    render(m);
    try { return await task; }
    finally {
      m.inFlight = null; m.pendingText = null; render(m);
      if (succeeded && m.dirty && m === current) scheduleSave(m);
    }
  }

  async function loadContext(m = current) {
    const request = ++contextRequest;
    const list = $('day-context');
    list.replaceChildren();
    const placeholder = document.createElement('li'); placeholder.className = 'empty';
    placeholder.textContent = '생활 기록을 확인하고 있어요…'; list.append(placeholder);
    try {
      const data = await api('/api/reflections/' + m.day + '/context?user_id=' + encodeURIComponent(m.owner));
      if (m !== current || request !== contextRequest) return;
      list.replaceChildren();
      data.activity.forEach(item => {
        const row = document.createElement('li'), time = document.createElement('time'), text = document.createElement('span');
        time.textContent = item.at ? item.at.slice(11,16) : '하루';
        text.textContent = item.title; row.append(time, text); list.append(row);
      });
      if (!data.activity.length) { placeholder.textContent = '남긴 생활 기록이 아직 없어요. 오늘의 이야기를 직접 적어 주세요.'; list.append(placeholder); }
    } catch {
      if (m !== current || request !== contextRequest) return;
      placeholder.textContent = '생활 기록을 불러오지 못했어요. 새로고침으로 다시 확인해 주세요.';
    }
  }

  async function loadHistory(more = false) {
    const owner = current.owner, request = ++historyRequest;
    $('more-history').disabled = true;
    const before = more && history.length ? '&before=' + history[history.length - 1].entry_date : '';
    try {
      const data = await api('/api/reflections/history?user_id=' + encodeURIComponent(owner) + before);
      if (owner !== current.owner || request !== historyRequest) return;
      history = more ? [...history, ...data.entries] : data.entries;
      const list = $('journal-history'); list.replaceChildren();
      history.forEach(entry => {
        const row = document.createElement('li'), button = document.createElement('button');
        const title = document.createElement('strong'), preview = document.createElement('span');
        title.textContent = dateLabel(entry.entry_date); preview.textContent = entry.preview;
        if (entry.entry_date === current.day) button.setAttribute('aria-current', 'date');
        button.append(title, preview); button.addEventListener('click', () => loadDay(entry.entry_date));
        row.append(button); list.append(row);
      });
      if (!history.length) { const row = document.createElement('li'); row.className = 'empty'; row.textContent = '첫 하루 기록을 기다리고 있어요.'; list.append(row); }
      $('more-history').hidden = data.entries.length < 30;
      $('more-history').textContent = '이전 기록 더 보기';
    } catch {
      if (owner !== current.owner || request !== historyRequest) return;
      if (!more) { history = []; const row = document.createElement('li'); row.className = 'empty'; row.textContent = '지난 기록을 불러오지 못했어요.'; $('journal-history').replaceChildren(row); }
      $('more-history').hidden = false; $('more-history').textContent = '기록 다시 불러오기';
    } finally { if (request === historyRequest) $('more-history').disabled = false; }
  }

  async function loadDay(day, owner = current?.owner || initialOwner) {
    if (transitioning || composing || !validDay(day)) {
      if (current) $('journal-date').value = current.day;
      return false;
    }
    transitioning = true;
    Object.values(editors).forEach(editor => { editor.disabled = true; });
    controls.forEach(id => { $(id).disabled = true; });
    try {
      if (current) {
        await save(current);
        if (current.dirty && !persist(current)) {
          setMessage(current, '전환하기 전에 글을 내려받거나 서버에 저장해 주세요.', true);
          $('journal-date').value = current.day;
          return false;
        }
      }
      const m = { owner, day, text: {}, baseline: entryText(), revision: 0, baseRevision: 0,
        dirty: false, known: false, stored: true, conflicted: false, message: '기록을 불러오고 있어요…' };
      current = m; restore(m); m.baseRevision = m.revision;
      const url = new URL(location.href);
      url.searchParams.set('date', day);
      window.history.replaceState(null, '', url);
      renderEditors(m);
      $('journal-date').value = day;
      $('day-label').textContent = day === koreanToday() ? '오늘' : '';
      $('paper-date').textContent = day.slice(0,4) + '년 ' + dateLabel(day);
      render(m); loadContext(m); loadHistory();
      try {
        const data = await api(path(m));
        acceptServer(m, data.entry);
        if (!m.conflicted) setMessage(m, m.dirty ? '임시 저장한 글을 이어서 작성해요.' : (m.revision ? '서버에 저장된 글이에요.' : '편하게 하루를 적어 보세요.'));
      } catch {
        setMessage(m, m.dirty ? '임시 저장한 글이에요. 서버 연결 후 다시 저장해 주세요.' : '서버에 연결하지 못했어요. 작성한 글은 이 브라우저에 임시 보관할게요.', true);
      }
      return true;
    } finally {
      transitioning = false;
      Object.values(editors).forEach(editor => { editor.disabled = false; });
      controls.forEach(id => { $(id).disabled = false; });
      render();
      if (current?.dirty && current.known && !current.error) scheduleSave(current);
    }
  }

  function changed(field) {
    const m = current;
    m.text[field] = editors[field].value;
    m.dirty = !m.known || !sameText(m.text, m.baseline) ||
      Boolean(m.pendingText && !sameText(m.text, m.pendingText));
    persist(m);
    if (!m.conflicted) setMessage(m, m.dirty ? (m.stored ? '브라우저에 임시 저장됨 · 자동 저장 대기' : '브라우저 임시 저장 불가 · 서버 저장 대기') : '서버에 저장됐어요.', !m.stored);
    render(m); scheduleSave(m);
  }
  for (const [field, editor] of Object.entries(editors)) {
    editor.addEventListener('input', () => changed(field));
    editor.addEventListener('compositionstart', () => { composing = true; clearTimeout(timer); });
    editor.addEventListener('compositionend', () => { composing = false; changed(field); });
  }
  $('save-entry').addEventListener('click', () => save());
  $('journal-date').addEventListener('change', event => loadDay(event.target.value));
  $('previous-day').addEventListener('click', () => loadDay(shiftDay(current.day, -1)));
  $('next-day').addEventListener('click', () => loadDay(shiftDay(current.day, 1)));
  $('today').addEventListener('click', () => loadDay(koreanToday()));
  $('yesterday').addEventListener('click', () => loadDay(shiftDay(koreanToday(), -1)));
  $('refresh-context').addEventListener('click', () => loadContext());
  $('more-history').addEventListener('click', () => loadHistory($('more-history').textContent === '이전 기록 더 보기'));
  $('keep-mine').addEventListener('click', () => {
    current.revision = current.serverEntry?.revision || 0;
    current.baseRevision = current.revision; current.conflicted = false;
    current.dirty = true; persist(current); save();
  });
  $('use-server').addEventListener('click', () => {
    // Keep the unsaved alternative recoverable even after explicitly choosing the server text.
    try { localStorage.setItem(draftKey(current) + ':previous', JSON.stringify(current.text)); }
    catch { setMessage(current, '현재 글을 먼저 내려받아 주세요.', true); return; }
    current.text = entryText(current.serverEntry); current.dirty = false;
    current.revision = current.serverEntry?.revision || 0; current.baseRevision = current.revision;
    current.baseline = entryText(current.serverEntry); current.conflicted = false; current.known = true;
    renderEditors(current); persist(current); setMessage(current, '서버에 저장된 글을 불러왔어요.');
  });
  document.querySelectorAll('[data-prompt]').forEach(button => button.addEventListener('click', () => {
    const editor = editors.content;
    const insertion = (editor.value ? '\n\n' : '') + button.dataset.prompt + '\n';
    if (editor.value.length + insertion.length > editor.maxLength) return;
    editor.value += insertion; changed('content'); editor.focus(); editor.setSelectionRange(editor.value.length, editor.value.length);
  }));
  $('download-entry').addEventListener('click', () => {
    const { content, english_content } = entryText(current.text);
    const body = english_content
      ? [content && '한글 일기\n' + content, '영어 일기\n' + english_content].filter(Boolean).join('\n\n')
      : content;
    const blob = new Blob([current.day + '\n\n' + body], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = 'ARIA-' + current.day + '.txt'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  addEventListener('online', () => { if (current?.dirty) save(); });
  addEventListener('pagehide', () => { if (current) persist(current); });
  addEventListener('beforeunload', event => {
    if (current?.dirty && !persist(current)) { event.preventDefault(); event.returnValue = ''; }
  });
  document.addEventListener('visibilitychange', () => {
    if (current && document.hidden) { persist(current); save(); }
  });
  document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 's' && !$('journal-view').hidden) { event.preventDefault(); save(); }
  });
  const requestedDay = new URLSearchParams(location.search).get('date');
  loadDay(validDay(requestedDay) ? requestedDay : koreanToday());
  return { switchOwner: owner => loadDay(current.day, owner) };
}
