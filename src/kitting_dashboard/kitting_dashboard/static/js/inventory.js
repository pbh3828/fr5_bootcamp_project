/*
  ==============================================================================
  inventory.js
  화면 이름: 재고 (D11 7절)

  자리별 개수와 수준을 표로 보이고, 재고파악을 실행하고, 확인할 것을 모은다.

  [쓰는 API] WebSocket 요청 request_scan {slot_ids, area_clear_confirmed} → reply {code, reason}
             설정: KD.config.products (자리와 품목 이름), stock_offset_warn_mm (어긋남 기준)
  [쓰는 토픽] /inventory/state (표 전체, full_scan, stray_blocks),
              /task/state (보충 안내 문구, [재고파악] 막기),
              /task/event (stock_snapshot 이 있으면 그 값으로 표를 바로 고침)
              서버가 /inventory/request_scan (C)을 대신 부른다
  [주의] 1) [재고파악] 과 [다시 보기] 는 셀 상태가 IDLE 이고 '작업 영역에 사람 없음'을
            체크했을 때만 눌린다 (11/18 확정, FR-205). 로봇이 움직이는 요청이기 때문이다.
         2) 체크는 요청을 한 번 보낼 때마다 비운다 (다음 요청 때 다시 확인하게, 제안).
         3) 보충은 로봇이 멈춰 있을 때만 하도록 셀 상태에 따라 표 위 문구를 바꾼다 (FR-208).
  [근거] D11 7.1~7.4, 3.3, FR-203~208, 시험 GT-5
  [설계서와의 차이] '확인할 것'의 문장(맨 위 블록 다름, 기울어짐, 어긋남, 자리 밖 블록)은
      D11 7절 그림의 예를 따라 여기서 지었다 (제안).
  ==============================================================================
*/
"use strict";

(function () {
  /** 응답을 기다리는 중인가 */
  let pending = false;
  /** 마지막으로 표를 그릴 때 보충 대기(WAITING_RESTOCK)였나 */
  let lastWaiting = false;

  /** 자리 이름의 번호로 정렬한다 (S1, S2, ... S10). */
  function bySlotNumber(a, b) {
    return (parseInt(a.slot_id.slice(1), 10) || 0) - (parseInt(b.slot_id.slice(1), 10) || 0);
  }

  /** 표에 그릴 자리 목록. 재고표를 아직 못 받았으면 products.yaml 로 '확인 전' 줄을 만든다. */
  function slots() {
    if (KD.inventory && KD.inventory.slots && KD.inventory.slots.length) {
      return KD.inventory.slots.slice().sort(bySlotNumber);
    }
    return KD.config.products
      .map(function (p) {
        return {
          slot_id: p.slot_id, item_code: p.item_code, count: 0, capacity: p.capacity,
          level_name: "UNKNOWN", item_matches: true, detected_item: "", offset_mm: 0,
          tilted: false, measured_at: "", source: "",
        };
      })
      .sort(bySlotNumber);
  }

  /** 지금 요청을 보낼 수 있나: IDLE + 체크 + 연결 + 기다리는 요청 없음 (D11 7.2). */
  function canScan() {
    return (
      KD.stateName() === "IDLE" && KD.$("inv-area-check").checked && KD.connected && !pending
    );
  }

  // ---------------- 표 위: 버튼, 안내 문구 (D11 7.2, 7.3) ----------------
  function renderControls() {
    if (!KD.config) return;
    const state = KD.stateName();
    const enabled = canScan();
    KD.$("inv-scan").disabled = !enabled;
    document.querySelectorAll(".inv-rescan").forEach(function (button) {
      button.disabled = !enabled;
    });
    let block = "";
    if (state !== "IDLE") {
      block = KD.fmt(KD.texts.scan_blocked, { state: KD.stateText(state).text }); // 이유를 적는다
    } else if (!KD.$("inv-area-check").checked) {
      block = KD.texts.scan_need_check;
    }
    KD.$("inv-block").textContent = block;

    // 보충 안내: 셀 상태에 따라 문구를 바꾼다 (FR-208)
    const guide = KD.texts.restock_guide[state] || { text: "", color: "" };
    const product = KD.state ? KD.product(KD.state.current_item) : null;
    const box = KD.$("inv-guide");
    box.textContent = KD.fmt(guide.text, { slot: product ? product.slot_id : "빈" });
    box.className = "guide" + (guide.color ? " c-" + guide.color : "");

    const last = KD.inventory && KD.inventory.last_full_scan;
    KD.$("inv-last-scan").textContent =
      "마지막 재고파악 " + (last ? KD.kst(last).hm + " (전체)" : "-");
  }

  // ---------------- 표 (D11 7.1) ----------------
  function renderTable() {
    if (!KD.config) return;
    const t = KD.texts;
    const body = KD.clear(KD.$("inv-rows"));
    const waitingRestock = KD.stateName() === "WAITING_RESTOCK";
    slots().forEach(function (s) {
      const level = t.stock_level[s.level_name] || { text: s.level_name, color: "" };
      const unknown = s.level_name === "UNKNOWN";
      const measured = !!s.measured_at;
      let top = "-";
      if (measured && s.level_name !== "EMPTY") {
        top = s.item_matches ? t.top_match
          : KD.fmt(t.top_mismatch, { item: s.detected_item ? KD.productName(s.detected_item) : "?" });
      }
      let offset = "-";
      if (measured && s.level_name !== "EMPTY") {
        offset = s.tilted ? t.tilted : Math.round(s.offset_mm) + " mm";
      }
      const rescan = KD.el("button", { type: "button", class: "small inv-rescan", text: "다시 보기" });
      rescan.onclick = function () {
        requestScan([s.slot_id]); // 그 자리만 slot_ids 에 넣어 부른다 (제안, D11 7.2)
      };
      const row = KD.el("tr", {}, [
        KD.el("td", { text: s.slot_id }),
        KD.el("td", { text: KD.productName(s.item_code) }),
        KD.el("td", { text: (unknown ? "?" : s.count) + "/" + s.capacity }),
        KD.el("td", { class: level.color ? "c-" + level.color : "", text: level.text }),
        KD.el("td", { class: measured && !s.item_matches ? "c-red" : "", text: top }),
        KD.el("td", { text: offset }),
        KD.el("td", { text: KD.kst(s.measured_at).hm }),
        KD.el("td", { text: t.source[s.source] || s.source || "-" }),
        KD.el("td", {}, [rescan]),
      ]);
      // 보충 대기 중에는 빈 자리 행을 굵은 빨간 테두리로 (D11 7.3)
      if (waitingRestock && s.level_name === "EMPTY") row.className = "restock-here";
      body.appendChild(row);
    });
    renderIssues();
    renderControls();
  }

  /** 표 아래 "확인할 것": 맨 위 블록 불일치, 어긋남, 자리 밖 블록 (FR-206). */
  function renderIssues() {
    const list = KD.clear(KD.$("inv-issues"));
    const limit = KD.config.stock_offset_warn_mm;
    const issues = [];
    slots().forEach(function (s) {
      if (!s.measured_at || s.level_name === "EMPTY") return;
      if (!s.item_matches) {
        issues.push(s.slot_id + " 맨 위 블록이 다릅니다" +
          (s.detected_item ? " (" + KD.productName(s.detected_item) + ")" : ""));
      }
      if (s.tilted) issues.push(s.slot_id + " 맨 위 블록이 기울었습니다");
      else if (s.offset_mm > limit) {
        issues.push(s.slot_id + " 더미가 자리 중심에서 " + Math.round(s.offset_mm) + " mm 어긋났습니다");
      }
    });
    const stray = (KD.inventory && KD.inventory.stray_blocks) || [];
    if (stray.length) issues.push("자리 밖 블록 " + stray.length + "개");
    if (!issues.length) {
      list.appendChild(KD.el("li", { class: "none", text: "없음" }));
      return;
    }
    issues.forEach(function (text) {
      list.appendChild(KD.el("li", { text: text }));
    });
  }

  // ---------------- 재고파악 실행 (D11 7.2) ----------------
  function showMessage(text, bad) {
    const line = KD.$("inv-message");
    line.textContent = text;
    line.className = "message " + (bad ? "bad" : "good");
  }

  /** RequestInventoryScan 을 부른다. slotIds 를 비우면 전체 자리다. */
  function requestScan(slotIds) {
    if (!canScan()) return;
    pending = true;
    renderControls();
    KD.request("request_scan", { slot_ids: slotIds, area_clear_confirmed: true }).then(
      function (reply) {
        pending = false;
        KD.$("inv-area-check").checked = false; // 다음 요청 때 다시 확인하게 비운다
        const template = KD.texts.scan_reply[String(reply.code)] || KD.texts.no_reply;
        showMessage(KD.fmt(template, { reason: reply.reason || "" }), reply.code !== 0);
        renderControls();
      }
    );
  }

  /** 이벤트에 재고표가 붙어 왔으면 그 값으로 표를 바로 고친다 (D11 7.4). */
  function applySnapshot(e) {
    if (!e.stock_snapshot || !e.stock_snapshot.length || !KD.inventory) return;
    const byId = {};
    e.stock_snapshot.forEach(function (s) {
      byId[s.slot_id] = s;
    });
    KD.inventory.slots = KD.inventory.slots.map(function (s) {
      return byId[s.slot_id] || s;
    });
    KD.emit("inventory", KD.inventory); // 주문 화면의 남은 개수도 함께 고쳐진다
  }

  // ---------------- 연결 ----------------
  KD.on("ready", function () {
    KD.$("inv-area-label").textContent = KD.texts.scan_area_check;
    KD.$("inv-scan").addEventListener("click", function () {
      requestScan([]);
    });
    KD.$("inv-area-check").addEventListener("change", renderControls);
    renderTable();
  });
  KD.on("inventory", renderTable); // full_scan=true 든 아니든 표 전체를 새로 그린다
  KD.on("state", function () {
    // 매초 오는 상태 갱신에는 표를 다시 만들지 않는다. 보충 대기 표시가 바뀔 때만 만든다
    const waiting = KD.stateName() === "WAITING_RESTOCK";
    if (waiting !== lastWaiting) {
      lastWaiting = waiting;
      renderTable();
    } else {
      renderControls();
    }
  });
  KD.on("connection", renderControls);
  KD.on("event", applySnapshot);
})();
