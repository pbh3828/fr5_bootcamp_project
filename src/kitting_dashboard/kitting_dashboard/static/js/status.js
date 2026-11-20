/*
  ==============================================================================
  status.js
  화면 이름: 작업 현황 (D11 5절, 첫 화면)

  주문 요약, 단계 띠(00~08), 지금 하는 일, 상자 그림, D435·웹캠 영상, 메시지 목록을 보인다.

  [쓰는 API] GET /api/events?limit=50 (화면을 열거나 다시 연결했을 때 메시지 목록 채우기)
             web_video_server 의 /stream (MJPEG, <img> 로 바로 받음)
  [쓰는 토픽] /task/state (요약, 단계 띠, 지금 하는 일, 상자 그림)
              /task/event (메시지 목록)
              영상: D435 컬러(이름 미정), /vision/debug_image, /webcam/image_raw
  [주의] 1) 메시지 문장은 C가 정한다. 화면은 바꾸지 않고 시각과 등급만 붙인다 (D11 5.3).
         2) 영상은 이 탭이 보일 때만 받는다. 다른 탭에서는 주소를 비워 운영 PC 부담을 줄인다.
         3) 웹캠 영상이 들어오지 않으면 그 영역을 숨긴다 (D11 5.1).
  [근거] D11 5.1~5.3, FR-603, FR-604, 시험 GT-6
  [설계서와의 차이]
      1) 구멍별 상태는 TaskState 에 없다 (미정, D11 11절 2번). 정해지기 전에는 지금 구멍만
         강조하고 완료 수를 숫자로 보인다. hole_status 필드가 오면 그 값으로 칠한다.
      2) '시작 시각'은 TaskState 에 없다. 그 주문 번호를 처음 본 시각(또는 SQLite 에 남은
         그 주문의 가장 이른 이벤트 시각)을 쓴다 (제안).
  ==============================================================================
*/
"use strict";

(function () {
  /** 메시지 목록에 두는 최대 개수 (D11 5.1) */
  const MAX_MESSAGES = 50;
  /** 같은 문장이 이 시간 안에 되풀이되면 한 줄로 묶는다 (ms, D11 5.3 제안) */
  const MERGE_WINDOW_MS = 1000;

  /** 메시지 목록 (새 것이 앞). 항목: {stamp, level, text, code, case_id, order_id, count, open} */
  let messages = [];
  /** 지금 주문의 시작 시각 {order_id, iso}. 주문이 없으면 null */
  let orderStart = null;
  /** D435 칸에 검출 결과 영상을 보이는 중인가 */
  let showDebug = false;

  // TODO(D): 구멍별 상태 배열이 정해지면(D11 11절 2번) 숫자와 뜻을 D07에 맞춰 고친다.
  /** hole_status 값 → 그림에 붙일 class (제안: 0 대기, 1 진행 중, 2 완료, 3 건너뜀, 4 수동, 5 문제) */
  const HOLE_STATUS_CLASS = ["", "current", "s-done", "s-skipped", "s-manual", "s-failed"];

  // ---------------- 주문 요약, 단계 띠, 지금 하는 일 (D11 5.1, 5.2) ----------------
  function renderState() {
    const s = KD.state;
    if (!s || !KD.config) return;

    // 1) 주문 요약: 주문 번호 · 키트 · 시작 시각 · 걸린 시간
    if (s.order_id) {
      if (!orderStart || orderStart.order_id !== s.order_id) {
        orderStart = { order_id: s.order_id, iso: s.stamp || new Date(KD.serverNow()).toISOString() };
      }
      const elapsed = (KD.serverNow() - Date.parse(orderStart.iso)) / 1000;
      KD.$("st-summary").textContent =
        "주문 " + s.order_id + " · " + s.box_type + " · 시작 " + KD.kst(orderStart.iso).hm +
        " · 걸린 시간 " + KD.mmss(elapsed);
    } else {
      orderStart = null;
      KD.$("st-summary").textContent = "진행 중인 주문이 없습니다 · " + KD.stateText(s.state_name).text;
    }

    // 2) 단계 띠: 00~08 가운데 지금 단계를 강조하고 이름을 붙인다
    const strip = KD.clear(KD.$("st-phases"));
    const active = s.state_name !== "IDLE" ? s.phase : -1; // 대기 중에는 강조하지 않는다
    KD.texts.phase_names.forEach(function (name, index) {
      const number = (index < 10 ? "0" : "") + index;
      strip.appendChild(KD.el("span", {
        class: "phase" + (index === active ? " active" : ""),
        text: index === active ? number + " " + name : number,
        title: name,
      }));
    });

    // 3) 지금 하는 일: 구멍, 품목, 단계 이름, 시도 수
    const parts = [];
    if (s.current_hole >= 0) {
      parts.push("지금 구멍 " + s.current_hole +
        (s.current_item ? " (" + KD.productName(s.current_item) + ")" : ""));
    }
    if (s.step) parts.push(KD.texts.step_names[s.step] || s.step);
    if (s.attempt > 0) parts.push("시도 " + s.attempt + "/" + s.max_attempts);
    KD.$("st-now").textContent = parts.join(" · ");
    KD.$("st-text").textContent = s.text || "";

    // 4) 상자 그림
    const box = KD.config.boxes[s.box_type];
    KD.$("st-done").textContent = s.total_holes > 0 ? "· 완료 " + s.done_holes + "/" + s.total_holes : "";
    KD.drawBox(KD.$("st-box"), box, {
      cls: function (h) {
        if (s.hole_status) return HOLE_STATUS_CLASS[s.hole_status[h.hole_index]] || "";
        return h.hole_index === s.current_hole ? "current" : "";
      },
    });
  }

  // ---------------- 메시지 목록 (D11 5.1, 5.3) ----------------
  /**
   * 이벤트 하나를 목록 맨 앞에 넣는다. 같은 문장이 1초 안에 또 오면 횟수만 올린다.
   * [인자] e: 이벤트 / live: WebSocket 으로 방금 받은 것이면 true (SQLite 에서 읽은 것은 false)
   */
  function addMessage(e, live) {
    const item = {
      live: !!live,
      stamp: e.stamp,
      level: e.level_name || e.level, // 실시간은 level_name, SQLite 에서 읽은 것은 level
      text: e.text,
      code: e.code,
      case_id: e.case_id,
      order_id: e.order_id,
      count: 1,
      open: false,
    };
    const newest = messages[0];
    if (
      newest && newest.text === item.text && newest.level === item.level &&
      Math.abs(Date.parse(item.stamp) - Date.parse(newest.stamp)) <= MERGE_WINDOW_MS
    ) {
      newest.count += 1;
      newest.stamp = item.stamp;
    } else {
      messages.unshift(item);
      if (messages.length > MAX_MESSAGES) messages.length = MAX_MESSAGES;
    }
  }

  function renderMessages() {
    const body = KD.clear(KD.$("st-messages"));
    messages.forEach(function (m) {
      const level = String(m.level || "INFO");
      const row = KD.el("tr", { class: "clickable ev-" + level.toLowerCase() }, [
        KD.el("td", { class: "ev-time", text: KD.kst(m.stamp).time }),
        KD.el("td", { class: "ev-level", text: KD.texts.level[level] || level }),
        KD.el("td", { text: m.text + (m.count > 1 ? " (×" + m.count + ")" : "") }),
      ]);
      row.onclick = function () {
        m.open = !m.open; // 누르면 code 와 case_id 를 보인다
        renderMessages();
      };
      body.appendChild(row);
      if (m.open) {
        const detail = "코드 " + m.code + " · 사례 " + (m.case_id || "-") +
          " · 주문 " + (m.order_id || "-") + " · " + KD.kst(m.stamp).date;
        body.appendChild(KD.el("tr", { class: "ev-detail" }, [
          KD.el("td", {}), KD.el("td", {}), KD.el("td", { text: detail }),
        ]));
      }
    });
  }

  /** SQLite events 표에서 최근 50개를 읽어 목록을 채운다 (D11 5.3). */
  function loadMessages() {
    KD.fetchJson("/api/events?limit=" + MAX_MESSAGES)
      .then(function (events) {
        // 읽는 사이에 실시간으로 받은 것 가운데 SQLite 에 아직 없는(더 새로운) 것은 남긴다
        const newestSaved = events.length ? events[0].stamp : "";
        const keep = messages.filter(function (m) {
          return m.live && m.stamp > newestSaved;
        });
        messages = [];
        events.slice().reverse().forEach(function (e) {
          addMessage(e, false); // 오래된 것부터 넣어야 새 것이 앞에 온다
        });
        keep.reverse().forEach(function (m) {
          addMessage(m, true);
        });
        renderMessages();
        // 지금 주문의 가장 이른 이벤트가 더 이르면 시작 시각으로 쓴다 (머리말 차이 2)
        if (orderStart) {
          events.forEach(function (e) {
            if (e.order_id === orderStart.order_id && e.stamp < orderStart.iso) {
              orderStart.iso = e.stamp;
            }
          });
        }
      })
      .catch(function (e) {
        console.error("이벤트 목록을 읽지 못했습니다", e);
      });
  }

  // ---------------- 영상 (D11 5.1) ----------------
  function renderVideo() {
    if (!KD.config) return;
    const v = KD.config.video;
    const visible = KD.tab === "status";
    const d435 = KD.$("vid-d435");
    const webcam = KD.$("vid-webcam");

    // D435: [검출 표시 켜기] 를 누르면 A의 검출 결과 영상으로 바꾼다
    const d435On = visible && KD.cameras.d435;
    const d435Url = d435On ? KD.streamUrl(showDebug ? v.debug_topic : v.d435_topic) : "";
    if (d435.getAttribute("src") !== d435Url) {
      if (d435Url) d435.setAttribute("src", d435Url);
      else d435.removeAttribute("src");
    }
    d435.hidden = !d435On;
    KD.$("vid-d435-off").hidden = d435On;
    KD.$("vid-debug-toggle").textContent = showDebug ? "검출 표시 끄기" : "검출 표시 켜기";

    // 웹캠: 영상이 들어오지 않으면 영역을 숨긴다
    const webcamOn = visible && KD.cameras.webcam;
    const webcamUrl = webcamOn ? KD.streamUrl(v.webcam_topic) : "";
    if (webcam.getAttribute("src") !== webcamUrl) {
      if (webcamUrl) webcam.setAttribute("src", webcamUrl);
      else webcam.removeAttribute("src");
    }
    KD.$("vid-webcam-panel").hidden = !KD.cameras.webcam;
  }

  // ---------------- 연결 ----------------
  KD.on("ready", function () {
    KD.$("vid-debug-toggle").addEventListener("click", function () {
      showDebug = !showDebug;
      renderVideo();
    });
    renderMessages();
    setInterval(renderState, 1000); // 걸린 시간을 1초마다 올린다
  });
  KD.on("state", renderState);
  KD.on("event", function (e) {
    addMessage(e, true);
    renderMessages();
  });
  KD.on("connection", function (connected) {
    if (connected) loadMessages(); // 다시 연결되면 끊긴 동안의 이벤트를 SQLite 에서 채운다
  });
  KD.on("cameras", renderVideo);
  KD.on("tab", renderVideo);
})();
