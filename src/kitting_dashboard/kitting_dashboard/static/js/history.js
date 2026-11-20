/*
  ==============================================================================
  history.js
  화면 이름: 기록 (D11 8절) — 주문 이력, 오류 이력, 통계, 내려받기

  SQLite 와 보고서 파일만 읽는다. 이 화면은 로봇에 아무 요청도 보내지 않는다.

  [쓰는 API] GET /api/orders?from=&to=&result=       주문 목록 (8.1)
             GET /api/orders/{order_id}               주문 상세: 구멍, 시도, 영상 목록
             GET /api/events?level=WARN&from=&to=&case_id=   오류 이력 (8.2)
             GET /api/stats?from=&to=                 통계 (8.3)
             GET /api/reports/{order_id}.json | .csv  보고서 내려받기 (8.4)
             GET /api/export.csv?from=&to=            기간 내보내기 (8.4)
             GET /images/{order_id}/{file}            검사·실패 영상
  [쓰는 토픽] /task/order_report (서버를 거쳐 "report" 로 옴 → 목록 새로 고침)
  [주의] 1) 날짜 입력은 한국 날짜다. 날짜만 보내면 서버가 한국 시간의 그 날로 본다.
         2) 통계 값은 서버가 SQL로 구한 값을 그대로 보인다. 화면에서 다시 계산하지 않는다
            (QA Sheet 에 적는 값과 같아야 한다, 시험 GT-7).
  [근거] D11 8.1~8.4, FR-601~605, NFR-11, 시험 GT-7
  [설계서와의 차이] 없음 (구성은 모두 제안이다)
  ==============================================================================
*/
"use strict";

(function () {
  /** 지금 보이는 작은 탭: orders | errors | stats */
  let sub = "orders";
  /** 상세를 열어 둔 주문 번호. 없으면 "" */
  let openOrder = "";
  /** 새 보고서가 왔는데 이 탭을 보고 있지 않아 아직 새로 고치지 않았나 */
  let dirty = true;

  function cell(text, cls) {
    return KD.el("td", { text: text === null || text === undefined ? "-" : String(text), class: cls });
  }

  function failRow(body, columns, error) {
    console.error(error);
    KD.clear(body).appendChild(
      KD.el("tr", {}, [KD.el("td", { colspan: columns, class: "c-red", text: "기록을 읽지 못했습니다." })])
    );
  }

  function emptyRow(body, columns) {
    body.appendChild(KD.el("tr", {}, [KD.el("td", { colspan: columns, class: "hint", text: "기록이 없습니다." })]));
  }

  /** 주문 결과 글자. 수동 처리 구멍이 있으면 "완료 (수동 1)" 처럼 붙인다 (D11 8.1). */
  function resultText(result, nManual) {
    let text = KD.texts.result[result] || result;
    if (nManual > 0) text += KD.fmt(KD.texts.result_manual_suffix, { n: nManual });
    return text;
  }

  // ---------------- 8.1 주문 이력 ----------------
  function loadOrders() {
    const body = KD.$("ho-rows");
    let url = "/api/orders?" + KD.rangeQuery(KD.$("ho-from").value, KD.$("ho-to").value);
    if (KD.$("ho-result").value) url += "&result=" + encodeURIComponent(KD.$("ho-result").value);
    KD.fetchJson(url)
      .then(function (orders) {
        KD.clear(body);
        if (!orders.length) emptyRow(body, 7);
        orders.forEach(function (o) {
          const start = KD.kst(o.started_at);
          const row = KD.el("tr", { class: "clickable" + (o.order_id === openOrder ? " selected" : "") }, [
            cell(o.order_id),
            cell(o.box_type),
            cell(resultText(o.result, o.n_manual)),
            cell(start.date + " " + start.time),
            cell(KD.mmss(o.duration_s)),
            cell(o.n_attempts),
            cell(o.n_buttons),
          ]);
          row.onclick = function () {
            openDetail(o.order_id);
          };
          body.appendChild(row);
        });
        dirty = false;
      })
      .catch(function (e) {
        failRow(body, 7, e);
      });
  }

  /** 표 하나를 만든다. heads: 열 이름 목록, rows: 칸 글자 목록의 목록. */
  function simpleTable(heads, rows) {
    const head = KD.el("tr", {}, heads.map(function (h) {
      return KD.el("th", { text: h });
    }));
    const body = rows.map(function (cells) {
      return KD.el("tr", {}, cells.map(function (c) {
        return cell(c);
      }));
    });
    return KD.el("table", { class: "grid" }, [KD.el("thead", {}, [head]), KD.el("tbody", {}, body)]);
  }

  /** 주문 상세: 구멍별 품목과 상태, 시도 기록 표, 영상 작은 그림, 내려받기 (D11 8.1). */
  function openDetail(orderId) {
    openOrder = orderId;
    const panel = KD.$("ho-detail");
    document.querySelectorAll("#ho-rows tr").forEach(function (row) {
      row.classList.toggle("selected", row.firstChild && row.firstChild.textContent === orderId);
    });
    KD.fetchJson("/api/orders/" + encodeURIComponent(orderId))
      .then(function (d) {
        KD.clear(panel);
        const o = d.order;
        const nManual = d.holes.filter(function (h) {
          return h.status === "MANUAL";
        }).length;
        panel.appendChild(KD.el("div", { class: "panel-title", text:
          o.order_id + " · " + o.box_type + " · " + resultText(o.result, nManual) +
          " · " + KD.kst(o.started_at).date + " " + KD.kst(o.started_at).time +
          " · " + KD.mmss(o.duration_s) }));
        // 내려받기: recorder 가 만든 파일을 그대로 받는다 (D11 8.4)
        const base = "/api/reports/" + encodeURIComponent(o.order_id);
        panel.appendChild(KD.el("div", { class: "row" }, [
          KD.el("a", { class: "button", href: base + ".json", download: true, text: "JSON 내려받기" }),
          KD.el("a", { class: "button", href: base + ".csv", download: true, text: "CSV 내려받기" }),
        ]));
        panel.appendChild(KD.el("div", { class: "panel-title", text: "구멍" }));
        panel.appendChild(simpleTable(["구멍", "품목", "상태", "검사 코드"], d.holes.map(function (h) {
          return [h.hole_index, KD.productName(h.item_code),
            KD.texts.hole_status[h.status] || h.status, h.inspect_code];
        })));
        if (d.images.length) {
          panel.appendChild(KD.el("div", { class: "panel-title", text: "검사·실패 영상" }));
          panel.appendChild(KD.el("div", { class: "thumbs" }, d.images.map(function (name) {
            const src = "/images/" + encodeURIComponent(o.order_id) + "/" + encodeURIComponent(name);
            return KD.el("a", { href: src, target: "_blank", title: name }, [
              KD.el("img", { src: src, alt: name }),
            ]);
          })));
        }
        panel.appendChild(KD.el("div", { class: "panel-title", text: "시도 기록" }));
        panel.appendChild(simpleTable(
          ["시각", "구멍", "품목", "시도", "단계", "코드", "사례", "버튼"],
          d.attempts.map(function (a) {
            return [KD.kst(a.stamp).time, a.hole_index, KD.productName(a.item_code), a.attempt,
              a.stage, a.code, a.case_id || "-", a.operator_action || "-"];
          })
        ));
      })
      .catch(function (e) {
        console.error(e);
        KD.clear(panel).appendChild(KD.el("span", { class: "c-red", text: "상세를 읽지 못했습니다." }));
      });
  }

  // ---------------- 8.2 오류 이력 (WARN 이상) ----------------
  function loadErrors() {
    const body = KD.$("he-rows");
    let url = "/api/events?level=WARN&limit=1000&" +
      KD.rangeQuery(KD.$("he-from").value, KD.$("he-to").value);
    const caseId = KD.$("he-case").value.trim();
    if (caseId) url += "&case_id=" + encodeURIComponent(caseId);
    KD.fetchJson(url)
      .then(function (events) {
        KD.clear(body);
        if (!events.length) emptyRow(body, 6);
        events.forEach(function (e) {
          const when = KD.kst(e.stamp);
          const order = KD.el("td", {});
          if (e.order_id) {
            // 주문 번호를 누르면 8.1의 상세로 간다
            order.appendChild(KD.el("a", { class: "link", text: e.order_id, onclick: function () {
              showSub("orders");
              openDetail(e.order_id);
            } }));
          } else {
            order.textContent = "-";
          }
          body.appendChild(KD.el("tr", { class: "ev-" + String(e.level).toLowerCase() }, [
            cell(when.date + " " + when.time),
            cell(KD.texts.level[e.level] || e.level),
            order,
            cell(e.case_id || "-"),
            cell(e.code),
            cell(e.text),
          ]));
        });
      })
      .catch(function (e) {
        failRow(body, 6, e);
      });
  }

  // ---------------- 8.3 통계, 8.4 기간 내려받기 ----------------
  /** 고른 기간을 {from, to} 한국 날짜로 돌려준다. '전체'면 둘 다 "". */
  function statsRange() {
    const period = KD.$("hs-period").value;
    if (period === "today") return { from: KD.kstToday(), to: KD.kstToday() };
    if (period === "custom") return { from: KD.$("hs-from").value, to: KD.$("hs-to").value };
    return { from: "", to: "" };
  }

  /** 값 하나를 숫자와 막대로 보이는 칸. percent 가 null 이면 막대를 그리지 않는다. */
  function statBox(title, value, note, percent) {
    const children = [
      KD.el("div", { class: "hint", text: title }),
      KD.el("div", { class: "value", text: value }),
      KD.el("div", { class: "hint", text: note || "" }),
    ];
    if (percent !== null && percent !== undefined) {
      const fill = KD.el("span", {});
      fill.style.width = Math.max(0, Math.min(100, percent)) + "%";
      children.push(KD.el("div", { class: "bar" }, [fill]));
    }
    return KD.el("div", { class: "stat" }, children);
  }

  function pct(value) {
    return value === null || value === undefined ? "-" : value + " %";
  }

  function loadStats() {
    const range = statsRange();
    const query = KD.rangeQuery(range.from, range.to);
    KD.$("hs-export").setAttribute("href", "/api/export.csv" + (query ? "?" + query : ""));
    const values = KD.$("hs-values");
    const cases = KD.$("hs-cases");
    KD.fetchJson("/api/stats" + (query ? "?" + query : ""))
      .then(function (s) {
        KD.clear(values);
        KD.clear(cases);
        const by = s.by_result || {};
        values.appendChild(statBox(
          "성공률 (완료 주문 ÷ 전체 주문)", pct(s.success_rate_pct),
          "전체 " + (s.n_orders || 0) + "건 · 완료 " + (by.COMPLETE || 0) + " · 부분 완료 " +
            (by.PARTIAL || 0) + " · 중단 " + (by.ABORTED || 0) + " · 실패 " + (by.FAILED || 0),
          s.success_rate_pct
        ));
        values.appendChild(statBox(
          "사이클 시간 (주문 평균)", KD.mmss(s.avg_order_duration_s),
          "구멍 하나 평균 " + KD.mmss(s.avg_hole_duration_s) + " (끼운 구멍 " + (s.n_done_holes || 0) + "개)",
          null
        ));
        values.appendChild(statBox(
          "자동 복구율 (NFR-06)", pct(s.auto_recovery_pct),
          "1xx가 난 구멍 " + (s.n_retry_holes || 0) + "개 가운데 관리자 버튼 없이 끝난 " +
            (s.n_auto_recovered || 0) + "개",
          s.auto_recovery_pct
        ));
        // 사례별 횟수: 많은 순서, 가장 많은 것을 막대 100 % 로
        const list = s.case_counts || [];
        if (!list.length) cases.appendChild(KD.el("div", { class: "hint", text: "오류 기록이 없습니다." }));
        const top = list.length ? list[0].count : 1;
        list.forEach(function (c) {
          const fill = KD.el("span", {});
          fill.style.width = (100 * c.count) / top + "%";
          cases.appendChild(KD.el("div", { class: "case-row" }, [
            KD.el("span", { text: c.case_id }),
            KD.el("div", { class: "bar" }, [fill]),
            KD.el("span", { text: c.count + "회" }),
          ]));
        });
      })
      .catch(function (e) {
        console.error(e);
        KD.clear(values).appendChild(KD.el("span", { class: "c-red", text: "통계를 읽지 못했습니다." }));
      });
  }

  // ---------------- 작은 탭 ----------------
  function showSub(name) {
    sub = name;
    ["orders", "errors", "stats"].forEach(function (key) {
      KD.$("hist-" + key).hidden = key !== name;
    });
    document.querySelectorAll(".sub-btn").forEach(function (button) {
      button.classList.toggle("active", button.dataset.sub === name);
    });
    reload();
  }

  function reload() {
    if (KD.tab !== "history") return;
    if (sub === "orders") loadOrders();
    else if (sub === "errors") loadErrors();
    else loadStats();
  }

  // ---------------- 연결 ----------------
  KD.on("ready", function () {
    const results = KD.$("ho-result");
    Object.keys(KD.texts.result).forEach(function (key) {
      results.appendChild(KD.el("option", { value: key, text: KD.texts.result[key] }));
    });
    document.querySelectorAll(".sub-btn").forEach(function (button) {
      button.addEventListener("click", function () {
        showSub(button.dataset.sub);
      });
    });
    KD.$("ho-search").addEventListener("click", loadOrders);
    KD.$("he-search").addEventListener("click", loadErrors);
    KD.$("hs-search").addEventListener("click", loadStats);
    KD.$("hs-period").addEventListener("change", function () {
      const custom = KD.$("hs-period").value === "custom";
      KD.$("hs-from").disabled = !custom;
      KD.$("hs-to").disabled = !custom;
      loadStats();
    });
    showSub("orders");
  });
  KD.on("tab", function (name) {
    if (name === "history") reload(); // 이 탭을 열 때마다 새로 읽는다
  });
  KD.on("report", function () {
    // 주문이 끝났다: recorder 가 저장할 틈(1초)을 준 뒤 목록을 새로 고친다
    dirty = true;
    setTimeout(function () {
      if (dirty) reload();
    }, 1000);
  });
})();
