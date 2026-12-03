// main·camera 화면이 함께 쓰는 로그 창 (D11 5.3: 문장은 C 가 정하고 화면은 바꾸지 않는다).
// /api/task 의 events(/task/event, 최신 순)를 1초마다 읽어 그린다. 등급 버튼으로 거를 수 있다.
(() => {
  const panel = document.querySelector('.task-log-panel');
  if (!panel) return;
  const list = panel.querySelector('.task-log');
  const live = panel.querySelector('.task-log-live');
  const filters = [...panel.querySelectorAll('[data-filter]')];
  const LEVEL = {
    INFO: {label: '정보', group: 'INFO', icon: 'i'},
    WARN: {label: '경고', group: 'WARN', icon: '!'},
    CRITICAL: {label: '위험', group: 'HALT', icon: '!'},
    HALT: {label: '정지', group: 'HALT', icon: '■'},
  };
  const MAX_ROWS = 60;
  let events = [];
  let filter = 'ALL';
  let lastKey = null;
  let newestSeen = null;  // 처음 그린 뒤 새로 들어온 줄만 반짝이게 한다

  function setLive(state, text) {
    live.dataset.state = state;
    live.querySelector('em').textContent = text;
  }

  const pad = value => String(value).padStart(2, '0');
  const clock = date => `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;

  function row(event) {
    const level = LEVEL[event.level] || LEVEL.INFO;
    const item = document.createElement('li');
    item.className = 'task-log-row';
    item.dataset.level = event.level;
    if (newestSeen !== null && event.time > newestSeen) item.classList.add('is-new');
    const icon = document.createElement('span');
    icon.className = 'task-log-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = level.icon;
    const time = document.createElement('time');
    time.textContent = event.time ? clock(new Date(event.time * 1000)) : '--:--:--';
    const chip = document.createElement('span');
    chip.className = 'task-log-chip';
    chip.textContent = event.case_id ? `${level.label} · ${event.case_id}` : level.label;
    const text = document.createElement('span');
    text.className = 'task-log-text';
    text.textContent = event.text || `코드 ${event.code}`;
    item.append(icon, time, chip, text);
    if (event.order_id) {
      const order = document.createElement('span');
      order.className = 'task-log-order';
      order.textContent = event.order_id;
      item.append(order);
    }
    return item;
  }

  function empty(message) {
    const item = document.createElement('li');
    item.className = 'task-log-empty';
    item.textContent = message;
    return item;
  }

  function render() {
    const counts = {ALL: events.length, WARN: 0, HALT: 0};
    events.forEach(event => {
      const group = (LEVEL[event.level] || LEVEL.INFO).group;
      if (group in counts) counts[group] += 1;
    });
    filters.forEach(button => {
      button.querySelector('b').textContent = String(counts[button.dataset.filter] ?? 0);
      button.setAttribute('aria-pressed', String(button.dataset.filter === filter));
    });
    const shown = events.filter(event => filter === 'ALL'
      || (LEVEL[event.level] || LEVEL.INFO).group === filter).slice(0, MAX_ROWS);
    list.replaceChildren(...(shown.length ? shown.map(row)
      : [empty(events.length ? '이 등급의 기록이 없습니다.' : '아직 기록이 없습니다. 주문이 시작되면 여기에 표시됩니다.')]));
    newestSeen = events.length ? events[0].time : (newestSeen ?? 0);
  }

  filters.forEach(button => button.addEventListener('click', () => {
    filter = button.dataset.filter;
    lastKey = null;
    render();
  }));

  let timer;
  let stopped = false;
  async function update() {
    try {
      const snapshot = await (await fetch('/api/task', {cache: 'no-store'})).json();
      if (snapshot.task_manager_alive) setLive('RECEIVING', '실시간');
      else if (snapshot.link === 'UNAVAILABLE') setLive('UNAVAILABLE', '연동 꺼짐');
      else setLive('WAITING', '작업관리자 대기');
      events = snapshot.events || [];
      const key = `${events.length}|${events[0]?.time}|${events[0]?.text}`;
      if (key !== lastKey) {
        lastKey = key;
        render();
      }
    } catch {
      setLive('UNAVAILABLE', '서버 연결 안 됨');
    } finally {
      if (!stopped) timer = setTimeout(update, 1000);
    }
  }
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); });
  render();
  update();
})();
