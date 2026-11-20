/*
  ==============================================================================
  order.js
  화면 이름: 주문 (D11 4절)

  키트를 고르고, 구멍마다 색(품목)을 고르고, 주문을 넣는다.

  [쓰는 API] WebSocket 요청 submit_order {box_type, items} → reply {code, reason, data.order_id}
             설정: KD.config.boxes (구멍 위치·크기·고를 수 있는 품목), products (이름·색)
  [쓰는 토픽] /inventory/state (남은 개수와 수준), /task/state (IDLE 일 때만 주문)
              서버가 /order/submit (C)을 대신 부른다
  [순서] build() : 키트를 고르거나 [다시 고르기] 를 누르면 표와 그림을 새로 만든다
         refresh(): 재고나 셀 상태가 바뀌면 바뀌는 부분만 고친다 (열어 둔 목록이 닫히지 않게)
  [주의] 선택 제한 규칙은 서버의 order_form.py 와 같다. 한쪽을 고치면 다른 쪽도 고친다.
         규칙 시험(GT-1)은 order_form.py 쪽 pytest 가 한다.
           1) 품목 목록에는 그 구멍 크기의 품목만 있다 (FR-102)
           2) EMPTY 품목은 고를 수 없다. UNKNOWN 은 "확인 전" 으로 보이고 고를 수 있다
           3) 모든 구멍을 고르고 셀 상태가 IDLE 일 때만 [주문 넣기] 가 눌린다 (FR-104)
           4) 고른 합계가 남은 개수보다 많으면 주문은 되고 노란 경고만 보인다
  [근거] D11 4.1~4.3, 3.3, FR-101~104, 시험 GT-1·GT-2
  [설계서와의 차이] 402 응답에서 '해당 구멍'을 가리는 필드가 응답에 없다. 고른 품목의
      재고가 0이거나, 품목 이름·코드·자리 이름이 reason 에 들어 있는 구멍을 빨간
      테두리로 표시한다 (제안).
  ==============================================================================
*/
"use strict";

// (function () { ... })(): 이 파일의 이름들이 다른 파일과 겹치지 않게 함수 안에 가둔다.
(function () {
  /** 고른 키트 이름 (BASIC | PREMIUM) */
  let boxType = "";
  /** 구멍 번호 → 고른 품목 코드. 안 골랐으면 "" */
  let selection = {};
  /** 빨간 테두리로 표시할 구멍 번호 → true (402 응답 뒤) */
  let badHoles = {};
  /** 응답을 기다리는 중인가 (그동안 [주문 넣기] 를 막는다) */
  let pending = false;
  /** 구멍 번호 → 그 줄의 요소들 {row, select, swatch, remain} */
  let rows = {};

  function box() {
    return KD.config.boxes[boxType];
  }

  // ---------------- 규칙 (order_form.py 와 같은 이름) ----------------
  /** 그 품목을 고를 수 있나. EMPTY 만 고를 수 없다 (D11 4.1). */
  function isSelectable(slot) {
    return !slot || slot.level_name !== "EMPTY";
  }

  /** 남은 개수 칸의 글자. 예: "3/4", UNKNOWN 이면 "확인 전". */
  function remainingText(slot) {
    if (!slot || slot.level_name === "UNKNOWN") return KD.texts.stock_unknown;
    return slot.count + "/" + slot.capacity;
  }

  /** 낱말 뒤에 '을' 또는 '를' 을 붙인다 (texts.py 의 with_object_particle 과 같다). */
  function withObjectParticle(word) {
    const last = word.charCodeAt(word.length - 1);
    const hasFinal = last >= 0xac00 && last <= 0xd7a3 && (last - 0xac00) % 28 !== 0;
    return word + (hasFinal ? "을" : "를");
  }

  /** 고른 합계가 남은 개수보다 많은 품목의 경고 문장들 (D11 4.2). */
  function shortageWarnings() {
    const chosen = {};
    Object.keys(selection).forEach(function (hole) {
      const code = selection[hole];
      if (code) chosen[code] = (chosen[code] || 0) + 1;
    });
    const warnings = [];
    Object.keys(chosen).forEach(function (code) {
      const slot = KD.slotOfItem(code);
      if (!slot || slot.level_name === "UNKNOWN") return; // 개수를 모르면 경고하지 않는다
      if (chosen[code] > slot.count) {
        warnings.push(KD.fmt(KD.texts.shortage_warning, {
          name_obj: withObjectParticle(KD.productName(code)),
          chosen: chosen[code],
          count: slot.count,
        }));
      }
    });
    return warnings;
  }

  /** 모든 구멍을 골랐나. */
  function isComplete() {
    return box().holes.every(function (h) {
      return !!selection[h.hole_index];
    });
  }

  // ---------------- 그리기 ----------------
  /** 키트 선택 라디오 버튼을 만든다. 예: (●) BASIC 9구 */
  function buildKits() {
    const holder = KD.clear(KD.$("order-kits"));
    Object.keys(KD.config.boxes).forEach(function (name) {
      const radio = KD.el("input", { type: "radio", name: "kit", value: name });
      radio.checked = name === boxType;
      radio.onchange = function () {
        boxType = name;
        resetSelection();
      };
      const count = KD.config.boxes[name].holes.length;
      holder.appendChild(KD.el("label", {}, [radio, document.createTextNode(" " + name + " " + count + "구")]));
    });
  }

  /** 구멍 목록 표를 새로 만든다 (키트를 바꾸거나 다시 고를 때만). */
  function build() {
    const body = KD.clear(KD.$("order-holes"));
    rows = {};
    box().holes.forEach(function (h) {
      const select = KD.el("select", {});
      select.appendChild(KD.el("option", { value: "", text: "고르기" }));
      h.choices.forEach(function (code) {
        select.appendChild(KD.el("option", { value: code, text: KD.productName(code) }));
      });
      select.value = selection[h.hole_index] || "";
      select.onchange = function () {
        selection[h.hole_index] = select.value;
        delete badHoles[h.hole_index];
        showMessage("", "");
        refresh();
      };
      const swatch = KD.el("span", { class: "swatch" });
      const remain = KD.el("td", {});
      const row = KD.el("tr", {}, [
        KD.el("td", { text: String(h.hole_index) }),
        KD.el("td", { text: KD.screenSize(h.hole_size) }),
        KD.el("td", {}, [swatch, select]),
        remain,
      ]);
      rows[h.hole_index] = { row: row, select: select, swatch: swatch, remain: remain };
      body.appendChild(row);
    });
    refresh();
  }

  /** 바뀌는 부분만 고친다: 고를 수 없는 품목, 남은 개수, 색, 그림, 경고, 버튼. */
  function refresh() {
    if (!KD.config || !boxType) return;
    box().holes.forEach(function (h) {
      const r = rows[h.hole_index];
      const code = selection[h.hole_index] || "";
      // 1) 목록: EMPTY 품목은 고를 수 없게 막는다
      Array.prototype.forEach.call(r.select.options, function (option) {
        if (!option.value) return;
        const ok = isSelectable(KD.slotOfItem(option.value));
        const label = KD.productName(option.value) + (ok ? "" : " (재고 없음)");
        // 바뀐 때만 고친다. 매초 오는 상태 갱신이 열어 둔 목록을 건드리지 않게 한다
        if (option.disabled !== !ok) option.disabled = !ok;
        if (option.textContent !== label) option.textContent = label;
      });
      // 2) 색 견본과 남은 개수
      const product = KD.product(code);
      r.swatch.style.background = product ? KD.texts.color_swatch[product.color] || "" : "";
      const slot = code ? KD.slotOfItem(code) : null;
      KD.clear(r.remain);
      if (code) {
        const level = slot ? slot.level_name : "UNKNOWN";
        const info = KD.texts.stock_level[level] || {};
        let text = remainingText(slot);
        if (level === "WARN" || level === "CRITICAL" || level === "EMPTY") text += " " + info.text;
        r.remain.appendChild(KD.el("span", { class: "lv-" + level.toLowerCase(), text: text }));
      }
      r.row.classList.toggle("bad-hole", !!badHoles[h.hole_index]);
    });

    // 3) 상자 그림: 고른 색으로 칠한다. 구멍을 누르면 그 구멍의 품목 목록으로 간다
    KD.drawBox(KD.$("order-box"), box(), {
      fill: function (h) {
        const product = KD.product(selection[h.hole_index]);
        return product ? KD.texts.color_swatch[product.color] : null;
      },
      cls: function (h) {
        return badHoles[h.hole_index] ? "bad" : "";
      },
      onclick: function (h) {
        rows[h.hole_index].select.focus();
      },
    });

    // 4) 노란 경고 (D11 4.2)
    const warnBox = KD.clear(KD.$("order-warnings"));
    shortageWarnings().forEach(function (text) {
      warnBox.appendChild(KD.el("div", { class: "warning", text: "경고: " + text }));
    });

    // 5) [주문 넣기]: 모든 구멍을 고르고 셀 상태가 IDLE 일 때만 (D11 4.1, 3.3)
    const idle = KD.stateName() === "IDLE";
    const complete = isComplete();
    KD.$("order-submit").disabled = !(idle && complete && KD.connected && !pending);
    let reason = "";
    if (!idle) {
      reason = KD.fmt(KD.texts.order_blocked, { state: KD.stateText(KD.stateName()).text });
    } else if (!complete) {
      reason = KD.texts.order_incomplete;
    }
    KD.$("order-block").textContent = reason;
  }

  function showMessage(text, kind) {
    const line = KD.$("order-message");
    line.textContent = text ? "메시지: " + text : "";
    line.className = "message " + (kind || "");
  }

  function resetSelection() {
    selection = {};
    badHoles = {};
    build();
  }

  // ---------------- 주문 넣기 (D11 4.3) ----------------
  /** 402 응답에서 표시할 구멍을 고른다 (머리말 [설계서와의 차이]). */
  function markEmptyHoles(reason) {
    badHoles = {};
    box().holes.forEach(function (h) {
      const code = selection[h.hole_index];
      const slot = KD.slotOfItem(code);
      const product = KD.product(code);
      const named =
        reason &&
        code &&
        (reason.indexOf(code) >= 0 ||
          (product && (reason.indexOf(product.name) >= 0 || reason.indexOf(product.slot_id) >= 0)));
      if ((slot && slot.level_name === "EMPTY") || named) badHoles[h.hole_index] = true;
    });
  }

  function submit() {
    const items = box().holes.map(function (h) {
      return { hole_index: h.hole_index, item_code: selection[h.hole_index] };
    });
    pending = true;
    refresh();
    KD.request("submit_order", { box_type: boxType, items: items }).then(function (reply) {
      pending = false;
      const template = KD.texts.order_reply[String(reply.code)] || KD.texts.no_reply;
      const text = KD.fmt(template, {
        order_id: (reply.data && reply.data.order_id) || "",
        reason: reply.reason || "",
      });
      if (reply.code === 0) {
        // 0 OK: 메시지를 남기고 작업 현황으로 옮긴다. 선택은 다음 주문을 위해 비운다
        selection = {};
        badHoles = {};
        build();
        showMessage(text, "good");
        KD.showTab("status");
        return;
      }
      if (reply.code === 402) markEmptyHoles(reply.reason || ""); // 해당 구멍을 빨간 테두리로
      showMessage(text, "bad"); // 401, 402, 403, 응답 없음: 선택을 그대로 둔다
      refresh();
    });
  }

  // ---------------- 연결 ----------------
  KD.on("ready", function () {
    boxType = Object.keys(KD.config.boxes)[0];
    buildKits();
    build();
    KD.$("order-submit").addEventListener("click", submit);
    KD.$("order-reset").addEventListener("click", function () {
      showMessage("", "");
      resetSelection();
    });
  });
  KD.on("inventory", refresh);
  KD.on("state", refresh);
  KD.on("connection", refresh);
})();
