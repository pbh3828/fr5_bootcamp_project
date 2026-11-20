/*
  ==============================================================================
  prompt.js
  화면 이름: 관리자 버튼 창, 재고 위험 팝업 (D11 6절, 7.4) — 모든 화면 위에 뜨는 창 두 개

  로봇이 멈추면 버튼 창을 띄워 관리자의 판단을 받는다. 창 내용은 /task/prompt 그대로다.

  [쓰는 API] WebSocket 요청 operator_command {prompt_id, command, area_clear_confirmed}
             → reply {code, reason}
  [쓰는 토픽] /task/prompt (버튼 창 전체), /task/event (popup=true 인 이벤트 → 팝업),
              /robot/status (fault, estop 안내). 서버가 /operator/command (C)을 대신 부른다
  [주의] 버튼 창 규칙 (D11 6.2, 11/18 확정 · RESET 은 11/19 확정)
         1) 버튼은 allowed 에 있는 것만, D11 6.1 표의 순서로 보인다 (NFR-10)
         2) need_area_clear_check 가 true 면 확인란을 체크해야 버튼이 눌린다.
            체크는 창이 새로 뜰 때마다(prompt_id 가 바뀔 때마다) 비운다
         3) allowed 가 비어 오면 버튼 대신 "티칭 펜던트에서 로봇 오류를 해제하세요."
         4) 버튼을 누르면 응답이 올 때까지 모든 버튼을 막는다. OK 면 창이 닫히기를
            기다리고, 404 면 reason 을 창 안에 빨간 글자로 보인다
         5) 다른 화면이 먼저 눌러 active=false 가 오면 "다른 화면에서 처리했습니다." 를
            잠깐 보이고 닫는다
         6) 닫기 버튼이 없다. 상황을 처리하지 않고 창만 닫는 일을 막기 위해서다
         7) 창이 떠 있어도 윗줄의 [E-STOP] 은 가려지지 않는다 (style.css 의 .overlay)
  [근거] D11 6.1~6.3, 3.3, 7.4, D06 3.2, FR-502·503, FR-203, NFR-10, 시험 GT-3·GT-5·GT-9
  [설계서와의 차이] 확인란이 없는 창(need_area_clear_check=false)에서는
      area_clear_confirmed 를 false 로 보낸다. 관리자가 확인하지 않은 것을 화면이 대신
      확인했다고 보내지 않기 위해서다 (D11에 없음, 제안).
  ==============================================================================
*/
"use strict";

(function () {
  /** 지금 창에 보이는 prompt_id. 창이 닫혀 있으면 "" */
  let shownId = "";
  /** 버튼 응답을 기다리는 중인가 */
  let pending = false;
  /** 이 화면에서 누른 버튼이 OK 를 받은 prompt_id (그 창은 안내 없이 닫는다) */
  let acceptedId = "";
  /** "다른 화면에서 처리했습니다." 를 보이는 시간 (ms) */
  const HANDLED_NOTE_MS = 2000;
  let closeTimer = null;
  /** OK 를 받고도 창이 이 시간 안에 닫히지 않으면 버튼을 다시 연다 (ms, 제안) */
  const UNLOCK_AFTER_OK_MS = 5000;

  /** 아직 확인하지 않은 재고 위험 팝업의 문장들 (앞이 지금 보이는 것) */
  let popupQueue = [];

  // ---------------- 버튼 창 (D11 6.2) ----------------
  function setError(text) {
    KD.$("pm-error").textContent = text || "";
  }

  /** 버튼들을 다시 그린다. allowed 에 있는 것만 D11 6.1 순서로. */
  function renderButtons() {
    const p = KD.prompt;
    const holder = KD.clear(KD.$("pm-buttons"));
    if (!p || !p.active) return;
    const allowed = p.allowed || [];
    const needCheck = !!p.need_area_clear_check;
    const checked = KD.$("pm-check").checked;
    KD.texts.buttons.forEach(function (b) {
      if (allowed.indexOf(b.command) < 0) return;
      const button = KD.el("button", { type: "button", class: "primary", text: b.label });
      button.disabled = pending || !KD.connected || (needCheck && !checked);
      button.onclick = function () {
        send(b.command);
      };
      holder.appendChild(KD.el("div", { class: "prompt-button" }, [
        button,
        KD.el("span", { class: "hint", text: b.description }),
      ]));
    });
    // allowed 가 비었으면 버튼 대신 안내 (로봇 오류가 풀리지 않은 경우, D10 6.1)
    const pendant = KD.$("pm-pendant");
    pendant.hidden = allowed.length > 0;
    pendant.textContent = KD.texts.pendant_message;
    KD.$("pm-check-row").hidden = !needCheck || allowed.length === 0;
  }

  /** 로봇 오류나 비상정지가 남아 있으면 창 안에 알린다 (/robot/status, D11 9.1). */
  function renderRobotNote() {
    const note = KD.$("pm-robot-note");
    const r = KD.robot;
    const texts = [];
    if (r && r.estop) texts.push("로봇 비상정지 버튼이 눌려 있습니다.");
    if (r && r.fault) texts.push("로봇 오류가 남아 있습니다 (" + r.main_error + "/" + r.sub_error + ").");
    if (texts.length) texts.push("풀기 전에는 버튼을 받지 않습니다.");
    note.textContent = texts.join(" ");
    note.hidden = texts.length === 0;
  }

  function openOrUpdate(p) {
    clearTimeout(closeTimer);
    if (p.prompt_id !== shownId) {
      // 창이 새로 뜬다: 체크와 오류 글자를 비운다 (11/18 확정)
      shownId = p.prompt_id;
      pending = false;
      KD.$("pm-check").checked = false;
      setError("");
    } else if (acceptedId === p.prompt_id) {
      // OK 를 받았는데 같은 창이 다시 왔다: C가 닫지 않았으므로 버튼을 다시 연다
      acceptedId = "";
      pending = false;
    }
    KD.$("pm-title").textContent = KD.texts.prompt_title;
    KD.$("pm-check-label").textContent = KD.texts.area_clear_check;
    KD.$("pm-text").textContent = p.text; // 세 줄을 그대로 (style.css 의 pre-line 이 줄을 나눈다)
    KD.$("pm-handled").hidden = true;
    renderRobotNote();
    renderButtons();
    KD.$("prompt-modal").hidden = false;
  }

  function close() {
    shownId = "";
    pending = false;
    KD.$("prompt-modal").hidden = true;
    KD.$("pm-handled").hidden = true;
  }

  function onPrompt(p) {
    if (!KD.config) return;
    if (p.active) {
      openOrUpdate(p);
      return;
    }
    if (!shownId) return; // 떠 있는 창이 없다
    if (acceptedId === shownId) {
      close(); // 이 화면에서 누른 버튼이 받아들여졌다
      return;
    }
    // 다른 화면이 먼저 처리했다: 잠깐 알리고 닫는다
    KD.clear(KD.$("pm-buttons"));
    KD.$("pm-check-row").hidden = true;
    KD.$("pm-pendant").hidden = true;
    setError("");
    const note = KD.$("pm-handled");
    note.textContent = KD.texts.handled_elsewhere;
    note.hidden = false;
    clearTimeout(closeTimer);
    closeTimer = setTimeout(close, HANDLED_NOTE_MS);
  }

  /** 버튼 하나를 보낸다. 응답이 올 때까지 모든 버튼을 막는다. */
  function send(command) {
    const p = KD.prompt;
    if (!p || pending) return;
    const promptId = p.prompt_id;
    pending = true;
    setError("");
    renderButtons();
    KD.request("operator_command", {
      prompt_id: promptId,
      command: command,
      area_clear_confirmed: !!p.need_area_clear_check && KD.$("pm-check").checked,
    }).then(function (reply) {
      if (shownId !== promptId) return; // 그 사이 창이 바뀌었다
      pending = false;
      if (reply.code === 0) {
        acceptedId = promptId; // OK: 창이 닫히기(active=false)를 기다린다
        if (!KD.prompt || !KD.prompt.active || KD.prompt.prompt_id !== promptId) close();
        else {
          pending = true; // 닫힐 때까지 버튼을 계속 막는다 (두 번 누르지 않게)
          renderButtons();
          // 그래도 창이 닫히지 않으면 버튼을 다시 연다 (창이 영영 막히지 않게)
          setTimeout(function () {
            if (shownId === promptId && acceptedId === promptId) {
              acceptedId = "";
              pending = false;
              renderButtons();
            }
          }, UNLOCK_AFTER_OK_MS);
        }
        return;
      }
      if (reply.data && reply.data.timeout) setError(KD.texts.no_reply);
      else setError(reply.reason || "버튼을 받을 수 없습니다 (" + reply.code + ")"); // 404
      renderButtons();
    });
  }

  // ---------------- 재고 위험 팝업 (D11 7.4, FR-203) ----------------
  function renderPopup() {
    const box = KD.$("stock-popup");
    if (!popupQueue.length) {
      box.hidden = true;
      return;
    }
    KD.$("sp-text").textContent = popupQueue[0]; // 이벤트 문장을 그대로 담는다
    KD.$("sp-more").textContent = popupQueue.length > 1 ? "외 " + (popupQueue.length - 1) + "건" : "";
    box.hidden = false;
  }

  // ---------------- 연결 ----------------
  KD.on("ready", function () {
    KD.$("pm-check").addEventListener("change", renderButtons);
    KD.$("sp-ok").addEventListener("click", function () {
      popupQueue.shift(); // [확인] 을 누를 때까지 남는다. 확인한 사실은 화면에만 기억한다
      renderPopup();
    });
    if (KD.prompt) onPrompt(KD.prompt);
  });
  KD.on("prompt", onPrompt);
  KD.on("robot", function () {
    if (shownId) renderRobotNote();
  });
  KD.on("connection", function () {
    if (shownId) renderButtons();
  });
  KD.on("event", function (e) {
    if (e.popup) {
      popupQueue.push(e.text);
      renderPopup();
    }
  });
})();
