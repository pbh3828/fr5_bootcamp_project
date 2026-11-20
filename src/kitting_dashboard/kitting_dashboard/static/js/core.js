/*
  ==============================================================================
  core.js
  화면 이름: 공통 (모든 화면이 함께 쓰는 바탕과 공통 윗줄)

  하는 일
    1) 서버와의 연결: 설정 읽기, WebSocket 연결과 다시 연결, 요청 보내고 reply 받기
    2) 마지막 값 보관: state, prompt, inventory, robot (화면들이 KD.state 처럼 읽는다)
    3) 공통 윗줄: 탭 바꾸기, 셀 상태 글자, 연결 점 네 개, [E-STOP]
    4) 여러 화면이 쓰는 도우미: 한국 시간, 문구 채우기, 상자 그림

  [쓰는 API] GET /api/config
             WebSocket /ws
               받는 것: state | event | prompt | inventory | robot | report | reply
               보내는 것: submit_order | operator_command | request_scan | estop
             web_video_server 의 /snapshot (영상이 들어오는지 확인용)
  [쓰는 토픽] 서버를 거쳐 /task/state, /task/event, /task/prompt, /task/order_report,
              /inventory/state, /robot/status
  [사용] 다른 파일은 KD.on("state", 함수) 로 값을 받고 KD.request("estop", {}) 로 요청한다.
  [주의] 화면은 로봇을 직접 움직이지 않는다. 보낼 수 있는 요청은 위 네 가지뿐이고,
         estop 만 B로 바로 간다 (서버가 /motion/emergency_stop 을 부른다, 11/19 확정).
  [근거] D11 2.3 (연결 끊김), 3.2 (공통 윗줄, E-STOP), 3.3 (이동 규칙), 9.2 (메시지 모양)
  [설계서와의 차이]
      1) D435·웹캠 연결 점은 web_video_server 의 /snapshot 을 1초마다 받아 보고 정한다.
         D11 3.2는 '영상이 2초 안에 들어왔는지'만 정하고 방법은 정하지 않았다 (제안).
      2) 로봇 연결 점은 /robot/status 가 3초 넘게 오지 않아도 빨강으로 바꾼다 (제안).
         B가 죽으면 connected=true 인 마지막 값이 남기 때문이다.
  ==============================================================================
*/
"use strict"; // 엄격 모드: 선언하지 않은 변수에 값을 넣는 실수를 오류로 잡아 준다

// ---------------- 공용 보관함 ----------------
// KD: 모든 화면 파일이 함께 쓰는 하나뿐인 객체다 (Kitting Dashboard).
const KD = {
  /** GET /api/config 의 응답 (products, boxes, texts, video ...). 읽기 전에는 null */
  config: null,
  /** KD.config.texts 의 줄임. 화면 문구 표 (texts.py) */
  texts: null,
  /** 마지막 /task/state. 아직 못 받았으면 null */
  state: null,
  /** 마지막 /task/prompt */
  prompt: null,
  /** 마지막 /inventory/state */
  inventory: null,
  /** 마지막 /robot/status */
  robot: null,
  /** WebSocket 이 연결되어 있나 (서버 연결 점) */
  connected: false,
  /** 영상이 들어오고 있나 (D435, 웹캠 연결 점) */
  cameras: { d435: false, webcam: false },
  /** 지금 보이는 탭 이름: order | status | inventory | history */
  tab: "",
  /** 브라우저 시계 − 서버 시계 (ms). 걸린 시간을 서버 시각 기준으로 세는 데 쓴다 */
  clockSkewMs: 0,
  _listeners: {}, // 종류 → 함수 목록
  _pending: {}, // req_id → reply 를 기다리는 요청
  _nextReqId: 1,
  _ws: null,
  _robotSeenAt: 0, // 마지막 /robot/status 를 받은 시각 (ms)
  _toastTimer: null,
};

// ---------------- 값 전달 ----------------
/** 종류(type)의 값이 올 때마다 fn 을 부르게 등록한다. 예: KD.on("state", render) */
KD.on = function (type, fn) {
  (KD._listeners[type] = KD._listeners[type] || []).push(fn);
};

/** 등록된 함수들을 부른다. 한 화면의 오류가 다른 화면을 막지 않게 따로 감싼다. */
KD.emit = function (type, data) {
  (KD._listeners[type] || []).forEach(function (fn) {
    try {
      fn(data);
    } catch (e) {
      console.error("[" + type + "] 화면 갱신 오류", e);
    }
  });
};

// ---------------- 화면 만들기 도우미 ----------------
/** id 로 요소를 찾는다. */
KD.$ = function (id) {
  return document.getElementById(id);
};

/**
 * 요소 하나를 만든다.
 * [인자] tag: "td" 등 / props: {class, text, 그 밖의 속성이나 on... 함수} / children: 자식 목록
 * [주의] 글자는 항상 textContent 로 넣는다. C가 보낸 문장을 HTML 로 해석하지 않기 위해서다.
 */
KD.el = function (tag, props, children) {
  const node = document.createElement(tag);
  Object.keys(props || {}).forEach(function (key) {
    const value = props[key];
    if (value === undefined || value === null) return;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.slice(0, 2) === "on") node[key] = value; // onclick, onchange ...
    else if (value === true) node.setAttribute(key, "");
    else if (value !== false) node.setAttribute(key, value);
  });
  (children || []).forEach(function (child) {
    if (child) node.appendChild(child);
  });
  return node;
};

/** 요소의 자식을 모두 지운다. */
KD.clear = function (node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
};

/** 문구의 {이름} 자리를 값으로 채운다 (texts.py 의 format_text 와 같은 규칙). */
KD.fmt = function (template, values) {
  let text = String(template || "");
  Object.keys(values || {}).forEach(function (key) {
    text = text.split("{" + key + "}").join(String(values[key]));
  });
  return text;
};

/** 화면에서는 1x2 를 2×1 로 쓴다 (D03 용어, D11 4.1). */
KD.screenSize = function (text) {
  return String(text || "").split("1x2").join("2×1");
};

/** 품목 코드로 products.yaml 의 품목을 찾는다. 없으면 null. */
KD.product = function (itemCode) {
  const list = (KD.config && KD.config.products) || [];
  for (let i = 0; i < list.length; i++) {
    if (list[i].item_code === itemCode) return list[i];
  }
  return null;
};

/** 품목 코드 → 화면에 보일 상품 이름. 예: "1x2_orange" → "2×1 주황" */
KD.productName = function (itemCode) {
  const product = KD.product(itemCode);
  return KD.screenSize(product ? product.name : itemCode);
};

/** 품목 코드 → 마지막 재고표의 그 자리. 재고표가 없거나 그 품목이 없으면 null. */
KD.slotOfItem = function (itemCode) {
  const slots = (KD.inventory && KD.inventory.slots) || [];
  for (let i = 0; i < slots.length; i++) {
    if (slots[i].item_code === itemCode) return slots[i];
  }
  return null;
};

/** 지금 셀 상태 이름 ("IDLE" ...). 아직 못 받았으면 null. */
KD.stateName = function () {
  return KD.state ? KD.state.state_name : null;
};

/** 셀 상태 이름 → {text, color} (D11 3.2). 모르는 이름이면 이름 그대로 회색. */
KD.stateText = function (name) {
  const table = (KD.texts && KD.texts.state) || {};
  return table[name] || { text: name || "알 수 없음", color: "gray" };
};

// ---------------- 시각 (서버는 UTC, 화면은 한국 시간. D11 9.2) ----------------
function pad2(n) {
  return (n < 10 ? "0" : "") + n;
}

/**
 * UTC ISO 문자열 → 한국 시간.
 * [반환] {date: "2026-11-25", time: "14:05:12", hm: "14:05"}. 빈 값이면 모두 "-"
 * [주의] 브라우저의 시간대 설정과 상관없이 UTC+9 로 계산한다.
 */
KD.kst = function (iso) {
  const ms = iso ? Date.parse(iso) : NaN;
  if (isNaN(ms)) return { date: "-", time: "-", hm: "-" };
  const d = new Date(ms + 9 * 3600 * 1000); // 9시간을 더한 뒤 UTC 로 읽으면 한국 시간이다
  const date = d.getUTCFullYear() + "-" + pad2(d.getUTCMonth() + 1) + "-" + pad2(d.getUTCDate());
  const hm = pad2(d.getUTCHours()) + ":" + pad2(d.getUTCMinutes());
  return { date: date, time: hm + ":" + pad2(d.getUTCSeconds()), hm: hm };
};

/** 오늘의 한국 날짜 "YYYY-MM-DD" (기록 화면의 '오늘'). */
KD.kstToday = function () {
  return KD.kst(new Date().toISOString()).date;
};

/** 초 → "03:12" (분:초). 값이 없으면 "-". */
KD.mmss = function (seconds) {
  if (seconds === null || seconds === undefined || isNaN(seconds)) return "-";
  const total = Math.max(0, Math.round(seconds));
  return pad2(Math.floor(total / 60)) + ":" + pad2(total % 60);
};

/** 서버 시계로 본 지금 시각 (ms). 브라우저 PC의 시계가 틀려도 걸린 시간이 맞게 한다. */
KD.serverNow = function () {
  return Date.now() - KD.clockSkewMs;
};

/** JSON 을 GET 으로 읽는다. 실패하면 예외를 낸다. */
KD.fetchJson = function (url) {
  return fetch(url).then(function (response) {
    if (!response.ok) throw new Error(url + " → " + response.status);
    return response.json();
  });
};

/** 날짜 입력 두 개로 "from=…&to=…" 를 만든다. 날짜만 보내면 서버가 한국 날짜로 본다. */
KD.rangeQuery = function (from, to) {
  const parts = [];
  if (from) parts.push("from=" + encodeURIComponent(from));
  if (to) parts.push("to=" + encodeURIComponent(to));
  return parts.join("&");
};

// ---------------- 알림 ----------------
/** 오른쪽 위에 잠깐 보였다 사라지는 알림. bad 가 true 면 빨강. */
KD.toast = function (text, bad) {
  const box = KD.$("toast");
  box.textContent = text;
  box.className = bad ? "bad" : "";
  box.hidden = false;
  clearTimeout(KD._toastTimer);
  KD._toastTimer = setTimeout(function () {
    box.hidden = true;
  }, 6000);
};

// ---------------- 상자 그림 (D11 4.1, 5.1) ----------------
const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag); // SVG 요소는 이 함수로 만들어야 그려진다
  Object.keys(attrs || {}).forEach(function (key) {
    node.setAttribute(key, attrs[key]);
  });
  return node;
}

/**
 * 상자를 위에서 본 그림으로 그린다. 구멍 위치와 크기는 boxes.yaml 값이다.
 * [인자] svg: <svg> 요소 / box: KD.config.boxes[키트]
 *        opt.fill(hole)    → 칠할 색 (없으면 흰색)
 *        opt.cls(hole)     → 더 붙일 class ("bad", "current", "s-done" ...)
 *        opt.onclick(hole) → 구멍을 눌렀을 때 (없으면 누를 수 없음)
 * [주의] 상자 좌표는 마커 중심이 원점이고 x는 긴 변이다 (D12 6.3). 화면에서는 y를 뒤집어
 *        D11 그림처럼 마커가 오른쪽 위, 구멍 0이 왼쪽 아래에 오게 한다.
 */
KD.drawBox = function (svg, box, opt) {
  KD.clear(svg);
  if (!box) return;
  opt = opt || {};
  const marker = 30; // 상자 마커 한 변 (mm, D12 6.2)
  let minX = -marker / 2, maxX = marker / 2, minY = -marker / 2, maxY = marker / 2;
  box.holes.forEach(function (h) {
    const half = Math.max(h.w_mm, h.h_mm) / 2; // 돌아가 있어도 들어가게 넉넉히 잡는다
    minX = Math.min(minX, h.xy_mm[0] - half);
    maxX = Math.max(maxX, h.xy_mm[0] + half);
    minY = Math.min(minY, -h.xy_mm[1] - half);
    maxY = Math.max(maxY, -h.xy_mm[1] + half);
  });
  const pad = 12;
  minX -= pad; minY -= pad; maxX += pad; maxY += pad;
  svg.setAttribute("viewBox", [minX, minY, maxX - minX, maxY - minY].join(" "));
  svg.appendChild(svgEl("rect", {
    class: "box-outline", x: minX + 2, y: minY + 2, width: maxX - minX - 4,
    height: maxY - minY - 4, rx: 4,
  }));
  svg.appendChild(svgEl("rect", {
    class: "marker", x: -marker / 2, y: -marker / 2, width: marker, height: marker,
  }));
  box.holes.forEach(function (h) {
    const cx = h.xy_mm[0], cy = -h.xy_mm[1];
    const rect = svgEl("rect", {
      class: "hole " + ((opt.cls && opt.cls(h)) || "") + (opt.onclick ? " clickable" : ""),
      x: cx - h.w_mm / 2, y: cy - h.h_mm / 2, width: h.w_mm, height: h.h_mm, rx: 2,
      transform: "rotate(" + -h.yaw_deg + " " + cx + " " + cy + ")",
    });
    const fill = opt.fill && opt.fill(h);
    if (fill) rect.style.fill = fill;
    if (opt.onclick) {
      rect.addEventListener("click", function () {
        opt.onclick(h);
      });
    }
    svg.appendChild(rect);
    const label = svgEl("text", { x: cx, y: cy });
    label.textContent = String(h.hole_index);
    svg.appendChild(label);
  });
};

// ---------------- 탭 (D11 3.1, 3.3) ----------------
/** 화면을 바꾼다. 버튼 창과 팝업은 그대로 둔다 (화면을 옮겨도 닫히지 않는다). */
KD.showTab = function (name) {
  KD.tab = name;
  document.querySelectorAll(".tab").forEach(function (section) {
    section.hidden = section.id !== "tab-" + name;
  });
  document.querySelectorAll(".tab-btn").forEach(function (button) {
    button.classList.toggle("active", button.dataset.tab === name);
  });
  KD.emit("tab", name);
};

// ---------------- 공통 윗줄 (D11 3.2) ----------------
/** 셀 상태 글자를 그린다. 예: "ORD-0007 · 작업 중 (구멍 4/9)" */
function renderCellStatus() {
  const box = KD.$("cell-status");
  const s = KD.state;
  if (!s) {
    box.textContent = KD.connected ? "상태를 기다리는 중" : "연결 중";
    box.className = "c-gray";
    return;
  }
  const shown = KD.stateText(s.state_name);
  let text = (s.order_id ? s.order_id + " · " : "") + shown.text;
  if (s.total_holes > 0) text += " (구멍 " + s.done_holes + "/" + s.total_holes + ")";
  box.textContent = text;
  box.className = "c-" + shown.color;
}

/** 연결 점 네 개를 그린다 (초록 = on). */
function renderDots() {
  const robotFresh = Date.now() - KD._robotSeenAt < 3000; // 머리말 [설계서와의 차이] 2
  KD.$("dot-server").classList.toggle("on", KD.connected);
  KD.$("dot-robot").classList.toggle(
    "on", KD.connected && robotFresh && !!KD.robot && KD.robot.connected
  );
  KD.$("dot-d435").classList.toggle("on", KD.cameras.d435);
  KD.$("dot-webcam").classList.toggle("on", KD.cameras.webcam);
}

/** [E-STOP]: 확인 창 없이 한 번에 보낸다. 셀 상태와 상관없이 늘 눌린다 (FR-703). */
function onEstop() {
  if (!KD.connected) return; // 끊겼으면 닿지 않는다. 윗줄에 안내 문구가 떠 있다
  KD.request("estop", {}).then(function (reply) {
    if (reply.code === 0) {
      KD.toast(KD.texts ? KD.texts.estop_sent : "정지 명령을 보냈습니다.", false);
    } else {
      const template = KD.texts ? KD.texts.estop_failed : "정지 명령이 전달되지 않았습니다: {reason}";
      KD.toast(KD.fmt(template, { reason: reply.reason || "" }), true);
    }
  });
}

// ---------------- 서버 연결 (D11 2.3, 9.2) ----------------
/** 연결 상태를 바꾸고 화면 전체에 알린다. 끊기면 모든 버튼을 막는다 (style.css). */
function setConnected(flag) {
  KD.connected = flag;
  document.body.classList.toggle("offline", !flag);
  renderDots();
  renderCellStatus();
  KD.emit("connection", flag);
}

/** 기다리던 요청을 모두 '응답 없음'으로 끝낸다 (연결이 끊겼을 때). */
function failPending() {
  Object.keys(KD._pending).forEach(function (id) {
    KD._pending[id]({ code: 206, reason: "", data: { timeout: true } });
  });
}

/** 서버가 보낸 메시지 하나를 처리한다. */
function onMessage(message) {
  const type = message.type, data = message.data;
  if (type === "reply") {
    const done = KD._pending[message.req_id];
    if (done) done(message);
    return;
  }
  if (type === "state") {
    KD.state = data;
    if (data.stamp) KD.clockSkewMs = Date.now() - Date.parse(data.stamp);
    renderCellStatus();
  } else if (type === "prompt") {
    KD.prompt = data;
  } else if (type === "inventory") {
    KD.inventory = data;
  } else if (type === "robot") {
    KD.robot = data;
    KD._robotSeenAt = Date.now();
    renderDots();
  }
  KD.emit(type, data); // event, report 는 보관하지 않고 전달만 한다
}

/** WebSocket 을 연결한다. 끊기면 1초 뒤 다시 연결한다. */
function connect() {
  const scheme = location.protocol === "https:" ? "wss://" : "ws://";
  const ws = new WebSocket(scheme + location.host + "/ws");
  KD._ws = ws;
  ws.onopen = function () {
    setConnected(true); // 서버가 마지막 state, prompt, inventory, robot 을 곧바로 보낸다
  };
  ws.onmessage = function (e) {
    let message;
    try {
      message = JSON.parse(e.data);
    } catch (err) {
      return;
    }
    onMessage(message);
  };
  ws.onclose = function () {
    if (KD._ws === ws) KD._ws = null;
    failPending();
    setConnected(false);
    setTimeout(connect, 1000);
  };
}

/**
 * 서버에 요청 하나를 보내고 reply 를 기다린다.
 * [인자] type: submit_order | operator_command | request_scan | estop / data: 요청 필드
 * [반환] Promise → {code, reason, data}. 실패도 예외가 아니라 code 로 알린다.
 *        서버가 5초 안에 못 받으면 code 206 '응답 없음'이 온다 (D11 9.2).
 *        그 reply 조차 오지 않으면 1초 더 기다린 뒤 같은 값으로 끝낸다.
 */
KD.request = function (type, data) {
  return new Promise(function (resolve) {
    if (!KD.connected || !KD._ws) {
      resolve({ code: 206, reason: "", data: { timeout: true } });
      return;
    }
    const reqId = KD._nextReqId++;
    const waitMs = (((KD.config && KD.config.service_timeout_s) || 5) + 1) * 1000;
    const timer = setTimeout(function () {
      finish({ code: 206, reason: "", data: { timeout: true } });
    }, waitMs);
    function finish(reply) {
      clearTimeout(timer);
      delete KD._pending[reqId];
      resolve(reply);
    }
    KD._pending[reqId] = finish;
    KD._ws.send(JSON.stringify({ type: type, req_id: reqId, data: data }));
  });
};

// ---------------- 영상 주소와 연결 확인 (D11 2.3, 3.2, 5.1) ----------------
/** web_video_server 의 주소. 대시보드를 연 호스트 이름에 영상 포트를 붙인다. */
KD.videoBase = function () {
  const v = KD.config.video;
  return location.protocol + "//" + location.hostname + ":" + v.port;
};

/** 토픽 하나의 MJPEG 주소 (640×360 이하로 받는다, D11 2.3). */
KD.streamUrl = function (topic) {
  const v = KD.config.video;
  return (
    KD.videoBase() + "/stream?topic=" + encodeURIComponent(topic) + "&type=mjpeg" +
    "&width=" + v.width + "&height=" + v.height + "&quality=" + v.quality
  );
};

/**
 * 영상이 들어오는지 1초마다 확인한다. /snapshot 은 다음 영상 한 장이 올 때 응답하므로,
 * 응답이 오면 '영상이 들어온다'고 본다. alive_timeout_s(2초) 안에 온 적이 없으면 끊김이다.
 */
function startCameraProbes() {
  const v = KD.config.video;
  const cams = [
    { key: "d435", topic: v.d435_topic, seenAt: 0, busySince: 0, img: null },
    { key: "webcam", topic: v.webcam_topic, seenAt: 0, busySince: 0, img: null },
  ];
  setInterval(function () {
    const now = Date.now();
    let changed = false;
    cams.forEach(function (cam) {
      const alive = now - cam.seenAt < v.alive_timeout_s * 1000;
      if (alive !== KD.cameras[cam.key]) {
        KD.cameras[cam.key] = alive;
        changed = true;
      }
      if (document.hidden || !cam.topic) return; // 창이 가려져 있으면 확인을 쉰다
      if (cam.busySince && now - cam.busySince < 5000) return; // 앞선 확인이 아직 안 끝남
      if (cam.img) cam.img.src = ""; // 5초 넘게 답이 없는 확인은 버린다
      const img = new Image();
      cam.img = img;
      cam.busySince = now;
      img.onload = function () {
        cam.seenAt = Date.now();
        cam.busySince = 0;
      };
      img.onerror = function () {
        cam.busySince = 0;
      };
      img.src = KD.videoBase() + "/snapshot?topic=" + encodeURIComponent(cam.topic) +
        "&width=160&height=90&t=" + now; // t: 캐시된 그림을 쓰지 않게 매번 다른 주소로
    });
    if (changed) {
      renderDots();
      KD.emit("cameras", KD.cameras);
    }
  }, 1000);
}

// ---------------- 시작 ----------------
/**
 * 화면을 시작한다. main.js 가 모든 화면 파일을 읽은 뒤 한 번 부른다.
 * [순서] 1) 설정 읽기 (실패하면 2초 뒤 다시) → 2) 화면들 준비("ready") → 3) 첫 화면은
 *        작업 현황 (D11 3.3) → 4) WebSocket 연결 → 5) 영상 확인 시작
 */
KD.start = function () {
  KD.$("estop").addEventListener("click", onEstop);
  document.querySelectorAll(".tab-btn").forEach(function (button) {
    button.addEventListener("click", function () {
      KD.showTab(button.dataset.tab);
    });
  });
  setInterval(renderDots, 1000);

  function loadConfig() {
    KD.fetchJson("/api/config")
      .then(function (config) {
        KD.config = config;
        KD.texts = config.texts;
        KD.emit("ready", config);
        KD.showTab("status");
        connect();
        startCameraProbes();
      })
      .catch(function (e) {
        console.error("설정을 읽지 못했습니다", e);
        setTimeout(loadConfig, 2000);
      });
  }
  loadConfig();
};
