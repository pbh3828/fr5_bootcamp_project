// 작업관리자(C)가 발행한 작업 상태·재고·로그·버튼 창을 main 화면에 그린다 (D11 5·6절).
// 서버 /api/task 를 1초마다 읽는다. 버튼은 /api/operator-command → /operator/command 로 간다.
// [!] 화면은 로봇을 직접 움직이지 않는다. 모든 동작은 C 가 판단한다.
(() => {
  const $ = selector => document.querySelector(selector);
  const STATE_LABEL = {
    IDLE: '주문 대기', RUNNING: '작업 중', WAITING_OPERATOR: '정지 · 확인 필요',
    WAITING_RESTOCK: '보충 대기', SCANNING_INVENTORY: '재고 파악 중', DONE: '완료', ABORTED: '중단',
  };
  const SET_LABEL = {BASIC: '베이직', PREMIUM: '프리미엄'};
  const STEP_LABEL = {
    observe_slot: '보관 자리 관찰', pick: '블록 집기', reobserve: '자리 다시 확인',
    transit_check: '이송 확인', place: '상자에 끼우기', post_insert_check: '끼운 뒤 확인',
    box_locate: '상자 찾기', box_pick: '상자 집기', box_place: '상자 지그에 놓기',
  };
  const BUTTON_LABEL = {
    RETRY: '재시도', NEXT: '다음으로 건너뛰기', MANUAL_DONE: '확인 후 계속',
    ABORT: '주문 중단', RESTOCK_DONE: '보충 완료', RESET: '정지 해제',
  };
  const CODE_LABEL = {
    101: '블록을 찾지 못함', 102: '집을 수 없는 블록', 103: '빈손으로 집음', 104: '잡은 폭 이상',
    105: '자리에 다시 떨어짐', 106: '다른 블록을 듦', 107: '덜 끼워짐', 108: '구멍에 다른 블록',
    109: '빈 구멍', 201: '자리에 다른 품목', 202: '충돌 감지 보호 정지', 203: '위치를 모르는 낙하',
    204: '상자 문제', 205: '상자 위에 남은 블록', 206: '노드 응답 없음', 207: '로봇 오류·비상정지',
    208: '이동 실패·도달 불가', 209: '취소됨', 210: '화면 E-STOP', 211: '보정 오류', 301: '재고 없음',
  };
  const DONE_HOLE = new Set([2, 4]);  // TaskState.HOLE_DONE, HOLE_MANUAL

  let holeSizes = {};      // box_type → [hole_size by hole_index]
  let productNames = {};   // item_code → 화면 이름
  let startedAt = null;
  let startedOrder = '';
  let finishedAt = null;
  let shownPrompt = '';
  window.kittingTask = {alive: false, state: null};

  async function loadOrderConfig() {
    try {
      const config = await (await fetch('/api/order-config', {cache: 'no-store'})).json();
      if (!config.ready) return;
      holeSizes = Object.fromEntries(Object.entries(config.boxes).map(([name, holes]) => [
        name, [...holes].sort((a, b) => a.hole_index - b.hole_index).map(hole => hole.hole_size)]));
      productNames = Object.fromEntries(config.products.map(p => [p.item_code, p.display_name]));
    } catch { /* 다음 갱신 때 다시 시도하지 않는다. 품목 이름 대신 코드가 보인다 */ }
  }

  function stageOf(state, phase) {
    if (state === 'DONE') return 6;
    if (phase <= 1) return 1;
    if (phase === 2) return 2;
    if (phase <= 4) return 3;
    if (phase === 5) return 4;
    if (phase <= 7) return 5;
    return 6;
  }

  function clock(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    return `${String(Math.floor(s / 60)).padStart(2, '0')} : ${String(s % 60).padStart(2, '0')}`;
  }

  function renderTask(snapshot) {
    const task = snapshot.state;
    const alive = snapshot.task_manager_alive;
    window.kittingTask = {alive, state: alive && task ? task.state : null};
    const badge = $('#task-badge');
    const note = $('#task-note');
    if (!alive || !task) {
      badge.dataset.state = 'UNAVAILABLE';
      badge.querySelector('em').textContent = '작업관리자 연결 안 됨';
      note.textContent = snapshot.link === 'UNAVAILABLE'
        ? `작업 연동 비활성: ${snapshot.detail}`
        : '작업관리자(kitting_task_manager)의 /task/state 를 기다리는 중입니다.';
      return;
    }
    badge.dataset.state = task.state;
    badge.querySelector('em').textContent = STATE_LABEL[task.state] || task.state;
    note.textContent = '작업관리자 연결됨 · 1초마다 갱신';
    $('#task-order-id').textContent = task.order_id || '—';
    $('#task-set').textContent = SET_LABEL[task.box_type] || task.box_type || '미접수';

    // 현재 작업
    const step = STEP_LABEL[task.step] || task.step;
    $('#task-current-title').textContent = task.text
      || (task.state === 'IDLE' ? '주문을 기다리고 있어요' : step || STATE_LABEL[task.state]);
    const details = [];
    if (task.current_hole >= 0) details.push(`구멍 ${task.current_hole}`);
    if (task.current_item) details.push(productNames[task.current_item] || task.current_item);
    if (step) details.push(step);
    if (task.attempt && task.max_attempts) details.push(`시도 ${task.attempt}/${task.max_attempts}`);
    if (task.last_code) details.push(`코드 ${task.last_code} ${CODE_LABEL[task.last_code] || ''}`.trim());
    $('#task-current-text').textContent = details.join(' · ')
      || (task.state === 'IDLE' ? '주문이 접수되면 포장 상태가 여기에 표시됩니다.' : '');

    // 진행률
    const total = task.total_holes;
    const done = task.done_holes;
    const percent = total ? Math.round(done / total * 100) : 0;
    $('#task-progress-text').innerHTML = `${percent}% <small>· ${done} / ${total || '—'}개</small>`;
    $('#task-progress > span').style.width = `${percent}%`;
    $('#task-progress').setAttribute('aria-valuenow', String(percent));
    const sizes = holeSizes[task.box_type] || [];
    document.querySelectorAll('.task-items strong[data-size]').forEach(cell => {
      const size = cell.dataset.size;
      const indexes = sizes.map((s, i) => (s === size ? i : -1)).filter(i => i >= 0);
      const finished = indexes.filter(i => DONE_HOLE.has(task.hole_status[i])).length;
      cell.innerHTML = `${finished} <small>/ ${task.order_id ? indexes.length : '—'}개</small>`;
    });

    // 단계 표시
    const current = task.order_id ? stageOf(task.state, task.phase) : 0;
    [...$('#task-stages').children].forEach((item, index) => {
      item.classList.toggle('is-done', index + 1 < current || (task.state === 'DONE' && index + 1 === current));
      item.classList.toggle('is-active', index + 1 === current && task.state !== 'DONE');
      item.classList.toggle('is-halted', index + 1 === current
        && ['WAITING_OPERATOR', 'WAITING_RESTOCK', 'ABORTED'].includes(task.state));
    });

    // 경과 시간: 주문 번호가 처음 보일 때부터 DONE·ABORTED 까지
    if (task.order_id && task.order_id !== startedOrder) {
      startedOrder = task.order_id;
      startedAt = Date.now();
      finishedAt = null;
    }
    if (startedAt && ['DONE', 'ABORTED', 'IDLE'].includes(task.state) && !finishedAt) finishedAt = Date.now();
    $('#task-elapsed').textContent = startedAt ? clock(((finishedAt || Date.now()) - startedAt) / 1000) : '— : —';
  }

  function renderInventory(inventory) {
    const badge = $('#inventory-badge');
    if (!inventory) return;
    badge.dataset.state = 'RECEIVING';
    badge.querySelector('em').textContent = inventory.full_scan ? '재고 파악 완료' : '수신 중';
    const byItem = Object.fromEntries(inventory.slots.map(slot => [slot.item_code, slot]));
    document.querySelectorAll('.inventory-product[data-item]:not([data-unused])').forEach(row => {
      const slot = byItem[row.dataset.item];
      const value = row.querySelector('dd');
      if (!slot) return;
      row.dataset.level = slot.level;
      value.innerHTML = slot.level === 'UNKNOWN'
        ? '확인 전'
        : `${slot.count}<span>/ ${slot.capacity}개</span>`;
    });
    if (inventory.time) {
      $('#inventory-updated').textContent = new Date(inventory.time * 1000).toLocaleTimeString('ko-KR');
    }
    $('#inventory-note').textContent = '작업관리자가 발행한 재고입니다 (확인 전 = 아직 관찰하지 않음).';
  }

  // 관리자 확인 창 (로그 오른쪽 고정 칸, 12-02). 평소엔 안내 한 줄, 멈추면 위치·원인·할 일 + 버튼 4개.
  // 버튼 4개는 항상 보이고, 이번 정지에서 C 가 허락하지 않은 버튼(prompt.allowed 에 없음)은 회색으로 막는다.
  const MAIN_BUTTONS = ['RETRY', 'NEXT', 'MANUAL_DONE', 'ABORT'];
  let lastTask = null;

  function whereText(task) {
    if (!task) return '—';
    const parts = [];
    if (task.current_hole >= 0) parts.push(`구멍 ${task.current_hole}`);
    if (task.current_item) parts.push(productNames[task.current_item] || task.current_item);
    const step = STEP_LABEL[task.step] || task.step;
    if (step) parts.push(step);
    return parts.join(' · ') || STATE_LABEL[task.state] || '—';
  }

  function renderPrompt(prompt) {
    const panel = $('#operator-prompt');
    const body = $('#operator-prompt-body');
    const idle = $('#operator-prompt-idle');
    if (!prompt || !prompt.active) {
      panel.dataset.active = 'false';
      $('#operator-prompt-title').textContent = '관리자 확인';
      $('#operator-prompt-code').textContent = '';
      body.hidden = true;
      idle.hidden = false;
      shownPrompt = '';
      return;
    }
    $('#operator-prompt-where').textContent = whereText(lastTask);  // 위치는 매초 상태로 갱신
    if (prompt.prompt_id === shownPrompt) return;  // 같은 창이면 체크 상태를 지키려고 버튼은 다시 그리지 않는다
    shownPrompt = prompt.prompt_id;
    panel.dataset.active = 'true';
    $('#operator-prompt-title').textContent = '관리자 확인 필요';
    $('#operator-prompt-code').textContent = prompt.code
      ? `코드 ${prompt.code}${prompt.case_id ? ` · ${prompt.case_id}` : ''}` : '';
    $('#operator-prompt-cause').textContent = prompt.code
      ? (CODE_LABEL[prompt.code] || `코드 ${prompt.code}`) : '작업 정지';
    $('#operator-prompt-text').textContent = prompt.text || '화면의 버튼으로 다음 동작을 고르세요.';
    const area = $('#operator-prompt-area');
    const check = $('#operator-prompt-clear');
    area.hidden = !prompt.need_area_clear_check;
    check.checked = false;
    $('#operator-prompt-status').textContent = prompt.allowed.length
      ? '' : '로봇 오류가 풀리기를 기다리는 중입니다.';
    const buttons = $('#operator-prompt-buttons');
    buttons.replaceChildren();
    // 기본 4개 + 이번 정지에만 있는 버튼(보충 완료, 정지 해제)
    const commands = [...MAIN_BUTTONS, ...prompt.allowed.filter(c => !MAIN_BUTTONS.includes(c))];
    commands.forEach(command => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.command = command;
      button.textContent = BUTTON_LABEL[command] || command;
      if (!prompt.allowed.includes(command)) button.title = '이번 정지에서는 쓸 수 없는 버튼입니다';
      button.addEventListener('click', () => sendCommand(prompt, command, check.checked, buttons));
      buttons.append(button);
    });
    check.onchange = () => enableButtons(prompt, buttons);
    enableButtons(prompt, buttons);
    idle.hidden = true;
    body.hidden = false;
  }

  async function sendCommand(prompt, command, areaClear, buttons) {
    buttons.querySelectorAll('button').forEach(button => { button.disabled = true; });
    $('#operator-prompt-status').textContent = `${BUTTON_LABEL[command] || command} 전송 중…`;
    try {
      const reply = await (await fetch('/api/operator-command', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({prompt_id: prompt.prompt_id, command, area_clear_confirmed: areaClear}),
      })).json();
      $('#operator-prompt-status').textContent = reply.message;
      if (!reply.ok) enableButtons(prompt, buttons);  // 거부되면 다시 누를 수 있게 한다
    } catch {
      $('#operator-prompt-status').textContent = '서버가 응답하지 않습니다. 잠시 뒤 다시 누르세요.';
      enableButtons(prompt, buttons);
    }
  }

  function enableButtons(prompt, buttons) {
    const cleared = $('#operator-prompt-clear').checked;
    buttons.querySelectorAll('button').forEach(button => {
      button.disabled = !prompt.allowed.includes(button.dataset.command)
        || (prompt.need_area_clear_check && !cleared);
    });
  }

  let timer;
  let stopped = false;
  async function update() {
    try {
      const snapshot = await (await fetch('/api/task', {cache: 'no-store'})).json();
      renderTask(snapshot);
      lastTask = snapshot.task_manager_alive ? snapshot.state : null;
      renderInventory(snapshot.inventory);
      renderPrompt(snapshot.task_manager_alive ? snapshot.prompt : null);
    } catch {
      window.kittingTask = {alive: false, state: null};
      $('#task-badge').dataset.state = 'UNAVAILABLE';
      $('#task-badge em').textContent = '대시보드 서버 연결 안 됨';
    } finally {
      if (!stopped) timer = setTimeout(update, 1000);
    }
  }
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); });
  loadOrderConfig().finally(update);
})();
