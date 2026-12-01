/* 화면 조작만 담당한다. 숫자는 서버(빌드)에서 계산되어 HTML에 이미 들어 있다.
   이 파일이 하는 일: 테마·색 규칙 전환, 표 정렬, 일지 필터. 그 외 없음. */
(function () {
  "use strict";
  var root = document.documentElement;

  function store(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 무시 */ } }
  function read(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }

  function sync() {
    var t = root.dataset.theme === "dark" ? "dark" : "light";
    var c = root.dataset.colors === "global" ? "global" : "kr";
    document.querySelectorAll('[data-act="theme"]').forEach(function (b) {
      b.setAttribute("aria-pressed", t === "dark" ? "true" : "false");
      b.textContent = t === "dark" ? "라이트" : "다크";
      b.setAttribute("aria-label", t === "dark" ? "라이트 테마로 전환" : "다크 테마로 전환");
    });
    document.querySelectorAll('[data-act="colors"]').forEach(function (b) {
      b.setAttribute("aria-pressed", c === "global" ? "true" : "false");
      b.textContent = c === "global" ? "색 · 글로벌" : "색 · 한국식";
      b.setAttribute("aria-label", c === "global" ? "상승·하락 색을 한국식(빨강 상승)으로 전환" : "상승·하락 색을 글로벌(초록 상승)로 전환");
    });
  }

  document.addEventListener("click", function (ev) {
    var el = ev.target.closest("[data-act]");
    if (el) {
      var act = el.dataset.act;
      if (act === "theme") {
        var next = root.dataset.theme === "dark" ? "light" : "dark";
        root.dataset.theme = next; store("dl.theme", next); sync();
      } else if (act === "colors") {
        var cn = root.dataset.colors === "global" ? "kr" : "global";
        root.dataset.colors = cn; store("dl.colors", cn); sync();
      }
      return;
    }

    var chip = ev.target.closest("[data-series-toggle]");
    if (chip) {
      var key = chip.dataset.seriesToggle;
      var on = chip.getAttribute("aria-pressed") !== "true";
      chip.setAttribute("aria-pressed", on ? "true" : "false");
      document.querySelectorAll(".chart-wrap").forEach(function (w) {
        w.classList.toggle("off-" + key, !on);
      });
      document.querySelectorAll("[data-chart]").forEach(function (w) {
        if (w._chartRefresh) w._chartRefresh();
      });
      return;
    }

    var sort = ev.target.closest("[data-sort]");
    if (sort) {
      var table = document.querySelector(sort.dataset.target);
      if (!table) return;
      var key = sort.dataset.sort;
      var body = table.tBodies[0];
      var rows = Array.prototype.slice.call(body.rows);
      var desc = sort.dataset.dir !== "asc";
      rows.sort(function (a, b) {
        return (parseFloat(a.dataset[key]) - parseFloat(b.dataset[key])) * (desc ? -1 : 1);
      });
      rows.forEach(function (r) { body.appendChild(r); });
      document.querySelectorAll("[data-sort]").forEach(function (b) { b.setAttribute("aria-pressed", "false"); });
      sort.setAttribute("aria-pressed", "true");
      sort.dataset.dir = desc ? "asc" : "desc";
      var note = document.getElementById("sort-note");
      if (note) note.textContent = sort.dataset.label + (desc ? " 높은 순" : " 낮은 순");
      return;
    }

    var filter = ev.target.closest("[data-filter]");
    if (filter) {
      var kind = filter.dataset.filter;
      document.querySelectorAll("[data-filter]").forEach(function (b) { b.setAttribute("aria-pressed", "false"); });
      filter.setAttribute("aria-pressed", "true");
      var n = 0;
      document.querySelectorAll("[data-kind]").forEach(function (item) {
        var show = kind === "전체" || item.dataset.kind === kind;
        item.hidden = !show;
        if (show && item.dataset.kind !== "회고") n++;
      });
      var empty = document.getElementById("filter-empty");
      if (empty) empty.hidden = n > 0 || kind === "회고";
    }
  });

  if (read("dl.theme")) root.dataset.theme = read("dl.theme");
  if (read("dl.colors")) root.dataset.colors = read("dl.colors");
  sync();

  /* ── 누적 차트: 커서·툴팁 ─────────────────────────────────────────────
     숫자는 HTML에 이미 있고, 여기서는 어느 날짜를 가리키는지만 계산한다. */
  function nfmt(v) {
    return v.toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function pcls(p) { return p > 0 ? "up" : (p < 0 ? "down" : "flat"); }
  function ptxt(p) { return (p > 0 ? "+" : (p < 0 ? "-" : "")) + Math.abs(p).toFixed(2) + "%"; }

  document.querySelectorAll("[data-chart]").forEach(function (wrap) {
    var dataEl = wrap.querySelector(".chart-data");
    var canvas = wrap.querySelector(".chart-canvas");
    var cursor = wrap.querySelector(".chart-cursor");
    var tip = wrap.querySelector(".chart-tip");
    var focus = wrap.querySelector(".chart-focus");
    if (!dataEl || !canvas || !cursor || !tip) return;
    var data;
    try { data = JSON.parse(dataEl.textContent); } catch (e) { return; }
    var n = data.dates.length;
    if (n < 2) return;
    var last = -1, hideTimer = null;

    function visible(k) { return !wrap.classList.contains("off-" + k); }
    function yp(v) { return (data.domain[1] - v) / (data.domain[1] - data.domain[0]) * 100; }

    function render(i) {
      last = i;
      var x = (i / (n - 1)) * 100;
      cursor.hidden = false;
      cursor.style.left = x + "%";

      var dots = "", rows = "", nav = null;
      data.rows.forEach(function (r) {
        var v = r.v[i], p = r.p[i];
        if (v === null || v === undefined) return;
        if (r.nav && r.nav[i] !== null && r.nav[i] !== undefined) nav = r.nav[i];
        if (!visible(r.key)) return;
        dots += '<i class="' + r.sw + '" style="left:' + x + '%;top:' + yp(v).toFixed(2) + '%"></i>';
        rows += '<div class="tip-row"><i class="tip-sw ' + r.sw + '"></i>' +
                '<span class="tip-k">' + r.label + '</span>' +
                '<b>' + nfmt(v) + '</b><em class="' + pcls(p) + '">' + ptxt(p) + '</em></div>';
      });
      if (focus) focus.innerHTML = dots;
      tip.innerHTML = '<div class="tip-h"><span>' + data.labels[i] + '</span>' +
                      (nav !== null ? '<span>NAV ' + nav.toLocaleString("ko-KR") + '원</span>' : '') +
                      '</div>' + rows;
      tip.hidden = false;
      // 커서 반대쪽 모서리에 앉힌다 — 그래프 선을 가리지 않게
      if (x > 55) { tip.style.left = "0"; tip.style.right = "auto"; }
      else { tip.style.left = "auto"; tip.style.right = "0"; }
      tip.style.transform = "none";
    }

    function hide() {
      cursor.hidden = true;
      tip.hidden = true;
      if (focus) focus.innerHTML = "";
      last = -1;
    }

    function idxAt(clientX) {
      var r = canvas.getBoundingClientRect();
      var f = r.width ? (clientX - r.left) / r.width : 0;
      return Math.max(0, Math.min(n - 1, Math.round(f * (n - 1))));
    }

    canvas.addEventListener("pointerdown", function (e) {
      clearTimeout(hideTimer);
      render(idxAt(e.clientX));
    });
    canvas.addEventListener("pointermove", function (e) {
      clearTimeout(hideTimer);
      render(idxAt(e.clientX));
    }, { passive: true });
    canvas.addEventListener("pointerleave", function (e) {
      if (e.pointerType === "mouse") hide();
      else hideTimer = setTimeout(hide, 2800);
    });
    canvas.addEventListener("pointerup", function (e) {
      if (e.pointerType !== "mouse") hideTimer = setTimeout(hide, 2800);
    });

    wrap._chartRefresh = function () { if (last >= 0 && !tip.hidden) render(last); };
  });
})();
