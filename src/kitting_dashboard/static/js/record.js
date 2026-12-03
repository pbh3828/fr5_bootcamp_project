// ==============================================================================
// record.js (record 페이지: kitting_recorder 기록을 표와 상세 화면으로 보여 준다, 12-03 추가)
//
// - 5초마다 GET /api/records 로 주문 목록, 요약 통계(성공률, 평균 소요 시간, 자동 복구율),
//   최근 경고·정지(오류 이력)를 다시 읽는다.
// - 목록에서 주문을 고르면 GET /api/records/{order_id} 로 구멍별 결과, 저장한 영상,
//   시도 기록, 이벤트, 보고서 내려받기 주소를 읽어 오른쪽에 그린다. 처음에는 가장 최근 주문을 고른다.
// [연결] 서버: kitting_dashboard server.py + record_store.py (SQLite 읽기 전용)
//        기록: kitting_recorder (orders, order_holes, attempts, events, images 표)
// [주의] 문장은 모두 textContent 로 넣는다 (기록 속 글자가 HTML 로 실행되지 않게).
//        기록 DB 가 없으면 서버가 ready=false 와 이유를 보내고, 표에 그 이유를 보여 준다.
// ==============================================================================
(() => {
  // ---------------- 화면에 쓰는 이름 ----------------
  // 주문 결과 (OrderReport.result 이름) → [화면 글자, 색 상태]
  const RESULT_LABELS = {
    COMPLETE: ['완료', 'good'], PARTIAL: ['일부 완료', 'warn'],
    ABORTED: ['중단', 'bad'], FAILED: ['실패', 'bad'],
  };
  // 구멍 상태 (kitting_recorder hole_status.py)
  const HOLE_LABELS = { DONE: '완료', FAILED: '못 끝냄', SKIPPED: '건너뜀', MANUAL: '손으로 끼움' };
  // 시도 단계 (AttemptRecord.stage)
  const STAGE_LABELS = {
    detect: '자리 관찰', pick: '집기', transit_check: '이동 중 확인', place: '놓기',
    inspect: '확인·검사', box_pick: '상자 꺼내기',
  };
  // 결과 코드 (ResultCode.msg) 짧은 이름
  const CODE_LABELS = {
    0: '성공', 101: '블록 없음', 102: '집을 수 없음', 103: '빈손', 104: '그리퍼 폭 이상',
    105: '자리에 놓침', 106: '든 블록이 다름', 107: '덜 끼워짐', 108: '다른 블록', 109: '빈 구멍',
    201: '다른 품목', 202: '보호 정지', 203: '위치 모르는 낙하', 204: '상자 문제', 205: '남는 블록',
    206: '노드 무응답', 207: '로봇 오류', 208: '이동 실패', 209: '취소', 210: '화면 E-STOP',
    211: '캘리브레이션 오류', 301: '재고 없음',
  };
  // 영상을 남긴 순간과 영상 종류 (kitting_recorder image_capture.py)
  const REASON_LABELS = { fail: '실패 순간', inspect: '06 검사', hole_done: '구멍 완료' };
  const SOURCE_LABELS = { judge: '판정 그림', webcam: '웹캠' };
  const REFRESH_MS = 5000;

  const rowsBody = document.querySelector('#record-rows');
  const detail = document.querySelector('#record-detail');
  const live = document.querySelector('#record-live');
  const folder = document.querySelector('#record-folder');
  let selected = null;   // 고른 주문 번호
  let timer = null;
  let stopped = false;

  // ---------------- 작은 도구 ----------------
  // 태그 하나를 만든다. text 는 textContent 로만 넣는다
  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function duration(seconds) {
    if (seconds === null || seconds === undefined) return '-';
    const total = Math.round(seconds);
    const minutes = Math.floor(total / 60);
    return minutes ? `${minutes}분 ${String(total % 60).padStart(2, '0')}초` : `${total}초`;
  }
  function codeText(code) {
    if (code === null || code === undefined) return '-';
    return CODE_LABELS[code] ? `${code} ${CODE_LABELS[code]}` : String(code);
  }
  function resultBadge(result) {
    const [label, tone] = RESULT_LABELS[result] || [result, 'idle'];
    const badge = element('span', 'record-badge');
    badge.dataset.tone = tone;
    badge.append(element('span'), element('em', '', label));
    return badge;
  }
  function setLive(state, text) {
    live.dataset.state = state;
    live.querySelector('em').textContent = text;
  }
  async function getJson(url) {
    const response = await fetch(url, { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  // ---------------- 요약과 목록 ----------------
  function drawSummary(summary) {
    const byResult = summary.by_result || {};
    const set = (key, value) => {
      document.querySelector(`[data-summary="${key}"]`).textContent = value;
    };
    const percent = (value) => (value === null || value === undefined ? '-' : `${Math.round(value)} %`);
    set('orders', `${summary.orders}건`);
    const parts = Object.keys(RESULT_LABELS)
      .filter((name) => byResult[name])
      .map((name) => `${RESULT_LABELS[name][0]} ${byResult[name]}`);
    set('orders-note', parts.join(' · '));
    set('success', percent(summary.success_pct));
    set('success-note', summary.holes_total
      ? `완료 주문 비율 · 구멍 ${summary.holes_done}/${summary.holes_total} 완료` : '완료 주문 비율');
    set('duration', duration(summary.mean_duration_s));
    set('recovery', percent(summary.auto_recovery_pct));
    set('recovery-note', summary.retried_holes
      ? `재시도한 구멍 ${summary.retried_holes}개 중 버튼 없이 완료` : '재시도한 구멍 없음');
  }

  // 최근 경고·정지 (모든 주문, events 표의 INFO 가 아닌 것)
  function drawErrors(errors) {
    const list = document.querySelector('#record-errors');
    document.querySelector('#record-errors-note').textContent = errors.length ? `최근 ${errors.length}건` : '';
    list.replaceChildren();
    if (!errors.length) {
      list.append(element('li', 'record-events-empty', '아직 경고나 정지가 없습니다.'));
      return;
    }
    for (const event of errors) {
      const item = element('li');
      item.dataset.level = event.level;
      item.append(
        element('time', '', (event.time_kst || '').slice(5, 16)),
        element('strong', '', event.order_id || '-'),
        element('span', '', event.text || codeText(event.code)),
      );
      list.append(item);
    }
  }

  function drawRows(orders) {
    rowsBody.replaceChildren();
    if (!orders.length) {
      const row = element('tr');
      const cell = element('td', 'record-empty', '아직 기록이 없습니다.');
      cell.colSpan = 8;
      row.append(cell);
      rowsBody.append(row);
      return;
    }
    for (const order of orders) {
      const row = element('tr', 'record-row');
      row.tabIndex = 0;
      row.dataset.orderId = order.order_id;
      if (order.order_id === selected) row.setAttribute('aria-selected', 'true');
      const result = element('td');
      result.append(resultBadge(order.result));
      row.append(
        element('td', 'record-time', order.started_kst),
        element('td', 'record-order', order.order_id),
        element('td', '', order.box_type),
        result,
        element('td', '', `${order.holes_done}/${order.holes_total}`),
        element('td', '', order.failed_attempts
          ? `${order.n_attempts} (실패 ${order.failed_attempts})` : order.n_attempts),
        element('td', '', order.n_images || '-'),
        element('td', 'record-duration', duration(order.duration_s)),
      );
      row.addEventListener('click', () => select(order.order_id));
      row.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          select(order.order_id);
        }
      });
      rowsBody.append(row);
    }
  }

  function drawNotReady(reason) {
    rowsBody.replaceChildren();
    const row = element('tr');
    const cell = element('td', 'record-empty', reason);
    cell.colSpan = 8;
    row.append(cell);
    rowsBody.append(row);
  }

  async function refresh() {
    try {
      const data = await getJson('/api/records?limit=100');
      folder.textContent = data.data_dir ? `기록 폴더: ${data.data_dir}` : '';
      if (!data.ready) {
        setLive('WAITING', '기록 DB 없음');
        drawNotReady(data.reason);
        return;
      }
      drawSummary(data.summary);
      drawRows(data.orders);
      drawErrors(data.recent_errors || []);
      const now = new Date().toTimeString().slice(0, 8);  // HH:MM:SS (이 PC 시각)
      setLive('RECEIVING', `${now} 갱신`);
      if (!selected && data.orders.length) select(data.orders[0].order_id);
    } catch (error) {
      setLive('UNAVAILABLE', '서버 연결 끊김');
    } finally {
      if (!stopped) timer = setTimeout(refresh, REFRESH_MS);
    }
  }

  // ---------------- 주문 하나 ----------------
  async function select(orderId) {
    selected = orderId;
    for (const row of rowsBody.querySelectorAll('.record-row')) {
      row.toggleAttribute('aria-selected', row.dataset.orderId === orderId);
    }
    try {
      const data = await getJson(`/api/records/${encodeURIComponent(orderId)}`);
      if (selected !== orderId) return;  // 그사이 다른 주문을 골랐다
      if (!data.ready || !data.found) {
        detail.replaceChildren(element('p', 'record-detail-empty', '이 주문의 기록을 찾지 못했습니다.'));
        return;
      }
      drawDetail(data);
    } catch (error) {
      detail.replaceChildren(element('p', 'record-detail-empty', '기록을 읽지 못했습니다. 서버 연결을 확인해 주세요.'));
    }
  }

  function section(title, note) {
    const box = element('div', 'record-section');
    const heading = element('h3', '', title);
    if (note) heading.append(element('small', '', note));
    box.append(heading);
    return box;
  }

  function drawDetail(data) {
    const order = data.order;
    const head = element('div', 'record-detail-head');
    const name = element('div');
    name.append(element('span', 'task-eyebrow', `${order.box_type} 세트`), element('h2', '', order.order_id));
    head.append(name, resultBadge(order.result));
    const meta = element('p', 'record-detail-meta',
      `${order.started_kst} ~ ${(order.finished_kst || '').slice(11)} · ${duration(order.duration_s)} · 시도 ${order.n_attempts}번`);
    // 보고서 내려받기 (kitting_recorder 가 남긴 JSON·CSV, FR-606)
    const reports = data.reports || {};
    if (reports.json || reports.csv) {
      const links = element('span', 'record-report-links');
      links.append(element('span', '', '보고서'));
      for (const kind of ['json', 'csv']) {
        if (!reports[kind]) continue;
        const link = element('a', '', kind.toUpperCase());
        link.href = reports[kind];
        link.download = '';
        links.append(link);
      }
      meta.append(links);
    }

    // 구멍별 결과: 구멍 번호 순서로 3칸씩
    const holes = section('구멍별 결과', `${data.holes.filter((h) => h.status === 'DONE').length}/${data.holes.length} 완료`);
    const grid = element('div', 'record-holes');
    for (const hole of data.holes) {
      const card = element('div', 'record-hole');
      card.dataset.status = hole.status;
      card.append(
        element('span', 'record-hole-index', `구멍 ${hole.hole_index}`),
        element('strong', '', hole.display_name),
        element('small', '', HOLE_LABELS[hole.status] || hole.status),
      );
      if (hole.inspect_code !== null && hole.inspect_code !== 0) {
        card.append(element('small', 'record-hole-code', codeText(hole.inspect_code)));
      }
      grid.append(card);
    }
    holes.append(grid);

    // 저장한 영상
    const images = section('저장한 영상', data.images.length ? `${data.images.length}장` : '');
    if (data.images.length) {
      const gallery = element('div', 'record-images');
      for (const image of data.images) {
        const link = element('a', 'record-image');
        link.href = image.url;
        link.target = '_blank';
        link.rel = 'noopener';
        const picture = element('img');
        picture.src = image.url;
        picture.loading = 'lazy';
        picture.alt = `${REASON_LABELS[image.reason] || image.reason} ${SOURCE_LABELS[image.source] || image.source}`;
        const where = image.hole_index !== null ? `구멍 ${image.hole_index} · ` : '';
        const code = image.code ? ` · ${codeText(image.code)}` : '';
        link.append(picture, element('span', '',
          `${(image.time_kst || '').slice(11)} ${where}${REASON_LABELS[image.reason] || image.reason}${code}`),
          element('small', '', SOURCE_LABELS[image.source] || image.source));
        gallery.append(link);
      }
      images.append(gallery);
    } else {
      images.append(element('p', 'record-note', '이 주문에는 저장한 영상이 없습니다. 실패·06 검사·구멍 완료 순간에 판정 그림과 웹캠 영상을 저장합니다.'));
    }

    // 시도 기록
    const attempts = section('시도 기록', `${data.attempts.length}건`);
    const table = element('table', 'record-attempts');
    const headRow = element('tr');
    for (const title of ['시각', '구멍', '상품', '단계', '시도', '결과', '사례', '버튼']) headRow.append(element('th', '', title));
    const thead = element('thead');
    thead.append(headRow);
    const tbody = element('tbody');
    for (const row of data.attempts) {
      const line = element('tr');
      if (row.code !== 0) line.dataset.failed = 'true';
      line.append(
        element('td', '', (row.time_kst || '').slice(11)),
        element('td', '', row.hole_index < 0 ? '상자' : row.hole_index),
        element('td', '', row.hole_index < 0 ? '-' : row.display_name),
        element('td', '', STAGE_LABELS[row.stage] || row.stage || '-'),
        element('td', '', row.attempt),
        element('td', '', codeText(row.code)),
        element('td', '', row.case_id || '-'),
        element('td', '', row.operator_action || '-'),
      );
      tbody.append(line);
    }
    table.append(thead, tbody);
    const wrap = element('div', 'record-attempts-wrap');
    wrap.append(table);
    attempts.append(wrap);

    // 이벤트 (경고 이상만 보이고, 전체 수를 적는다)
    const warnings = data.events.filter((event) => event.level !== 'INFO');
    const events = section('경고·정지 이벤트', `${warnings.length}건 / 전체 ${data.events.length}건`);
    if (warnings.length) {
      const list = element('ul', 'record-events');
      for (const event of warnings) {
        const item = element('li');
        item.dataset.level = event.level;
        item.append(element('time', '', (event.time_kst || '').slice(11)), element('span', '', event.text || codeText(event.code)));
        list.append(item);
      }
      events.append(list);
    } else {
      events.append(element('p', 'record-note', '경고나 정지 없이 끝난 주문입니다.'));
    }

    detail.replaceChildren(head, meta, holes, images, attempts, events);
  }

  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); });
  refresh();
})();
