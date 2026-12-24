/* Personal Equity Record — Deep Dark v2 interactions (vanilla, no deps) */
(function () {
  "use strict";
  var VIEWS = ["summary", "holdings", "performance", "journal", "verify", "mandate", "about"];
  var TITLES = {
    summary: "요약", holdings: "보유", performance: "성과", journal: "원장",
    verify: "검증", mandate: "원칙", about: "소개"
  };
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var currentView = "summary";

  function $(s, root) { return (root || document).querySelector(s); }
  function $$(s, root) { return Array.prototype.slice.call((root || document).querySelectorAll(s)); }

  /* ---------- top bar / scroll progress ---------- */
  var topbar = $("#topbar");
  var bar = $("#scrollBar");
  function onScroll() {
    if (topbar) topbar.classList.toggle("is-scrolled", window.scrollY > 8);
    if (bar) {
      var max = document.documentElement.scrollHeight - window.innerHeight;
      var p = max > 0 ? Math.min(1, Math.max(0, window.scrollY / max)) : 0;
      bar.style.transform = "scaleX(" + p.toFixed(4) + ")";
    }
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll);
  onScroll();

  /* ---------- view routing ---------- */
  function parseHash() {
    var raw = location.hash.replace(/^#/, "");
    var view = "summary", sec = null;
    if (raw) {
      var parts = raw.split("@");
      view = parts[0];
      if (parts[1]) sec = parts[1];
      if (view.indexOf("holdings/") === 0) {
        sec = "sec-" + view.split("/")[1];
        view = "holdings";
      }
      /* 구 v1 주소 호환 — /ips/ 는 원칙(mandate) 탭으로 */
      if (view === "ips") view = "mandate";
    }
    if (VIEWS.indexOf(view) < 0) { view = "summary"; sec = null; }
    return { view: view, sec: sec };
  }

  function activateCharts(viewEl) {
    $$(".chart", viewEl).forEach(function (chart) {
      if (chart.classList.contains("is-drawn")) return;
      // 이미 화면에 그려진 라인 애니메이션은 한 번만
      setTimeout(function () { chart.classList.add("is-drawn"); }, 60);
    });
  }

  function show(view, sec, doScroll) {
    currentView = view;
    $$(".view").forEach(function (el) {
      var on = el.dataset.view === view;
      el.hidden = !on;
      el.classList.remove("is-entering");
      if (on) { void el.offsetWidth; el.classList.add("is-entering"); }
    });
    $$(".tab").forEach(function (a) {
      var on = a.dataset.tab === view;
      a.classList.toggle("is-active", on);
      if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    document.title = TITLES[view] + " — 이동훈 · 개인 계좌 운용 기록";
    var active = $(".view:not([hidden])");
    if (active) activateCharts(active);
    /* 딥링크(#view@sec-…)는 첫 로드에서도 상세 접기를 연다 — 구 /holdings/{ticker} 리다이렉트가 여기로 온다 */
    var secEl = sec ? document.getElementById(sec) : null;
    if (secEl && secEl.tagName === "DETAILS") secEl.open = true;
    if (doScroll) {
      if (secEl) {
        requestAnimationFrame(function () {
          secEl.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
        });
      } else {
        window.scrollTo({ top: 0, behavior: "auto" });
      }
    }
    onScroll();
  }

  function route(doScroll) {
    var r = parseHash();
    show(r.view, r.sec, doScroll !== false);
  }
  window.addEventListener("hashchange", function () { route(true); });

  // 내부 링크: 같은 해시여도 다시 눌리면 스크롤되도록
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest('a[href^="#"]');
    if (!a) return;
    var href = a.getAttribute("href") || "";
    if (href === location.hash) {
      e.preventDefault();
      route(true);
    }
  });

  /* ---------- chart interactivity ---------- */
  function fmtNum(v, d) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    return Number(v).toLocaleString("ko-KR", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });
  }
  function fmtPct(v, d) {
    if (v === null || v === undefined || isNaN(v)) return "—";
    var n = Number(v);
    var sign = n > 0 ? "+" : (n < 0 ? "−" : "");
    return sign + Math.abs(n).toFixed(d === undefined ? 2 : d) + "%";
  }
  function pctClass(v) { return v > 0 ? "up" : (v < 0 ? "down" : "flat"); }

  function initCharts() {
    $$(".chart").forEach(function (chart) {
      var payloadEl = $(".chart-data", chart);
      if (!payloadEl) return;
      var data;
      try { data = JSON.parse(payloadEl.textContent); } catch (err) { return; }
      var canvas = $(".chart-canvas", chart);
      var cross = $(".chart-cross", chart);
      var tip = $(".chart-tip", chart);
      var dotsWrap = $(".chart-cross-dots", chart);
      if (!canvas || !cross || !tip) return;

      function activeRows() {
        return data.rows.filter(function (r) {
          return r.always || !chart.classList.contains("off-" + r.key);
        });
      }
      function yPos(v) {
        return (data.domain[1] - v) / (data.domain[1] - data.domain[0]) * 100;
      }
      function hide() {
        cross.hidden = true;
        tip.hidden = true;
        if (dotsWrap) dotsWrap.innerHTML = "";
      }
      function move(e) {
        var rect = canvas.getBoundingClientRect();
        if (!rect.width) return;
        var ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
        var i = Math.round(ratio * (data.n - 1));
        var xp = data.n > 1 ? i / (data.n - 1) * 100 : 0;
        cross.hidden = false;
        cross.style.left = xp + "%";
        var rows = activeRows();
        var html = '<b class="date">' + data.labels[i] + "</b>";
        rows.forEach(function (r) {
          var v = r.v[i], p = r.p[i];
          var no = (v === null || v === undefined);
          html += '<div class="row"><span><i style="background:' + r.color + '"></i>' + r.label + "</span>" +
            '<b>' + (no ? "—" : fmtNum(v, 2)) + ' <em class="' + pctClass(p) + '">' + fmtPct(p) + "</em></b></div>";
        });
        var navRow = data.rows[0];
        if (navRow && navRow.nav && navRow.nav[i] !== null && navRow.nav[i] !== undefined) {
          html += '<div class="row total"><span>NAV</span><b>' + fmtNum(navRow.nav[i], 0) + "원</b></div>";
        }
        tip.innerHTML = html;
        tip.hidden = false;
        var leftPct = Math.min(78, Math.max(22, xp));
        tip.style.left = leftPct + "%";
        tip.style.transform = "translateX(-50%)";
        if (dotsWrap) {
          var dh = "";
          rows.forEach(function (r) {
            var v = r.v[i];
            if (v === null || v === undefined) return;
            dh += '<i class="chart-cross-dot" style="left:' + xp + '%;top:' + yPos(v) + '%;background:' + r.color + '"></i>';
          });
          dotsWrap.innerHTML = dh;
        }
      }
      canvas.addEventListener("pointermove", move);
      canvas.addEventListener("pointerdown", move);
      canvas.addEventListener("pointerleave", function (e) { if (e.pointerType !== "touch") hide(); });
      canvas.addEventListener("pointercancel", hide);
      document.addEventListener("pointerdown", function (e) {
        if (!canvas.contains(e.target)) hide();
      });
      // 터치로 차트를 만졌다 떼면 잠시 뒤 숨김
      canvas.addEventListener("pointerup", function (e) {
        if (e.pointerType === "touch") setTimeout(hide, 2200);
      });
    });

    $$("[data-series-toggle]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var block = btn.closest(".chart-block") || btn.closest(".chart-card") || document;
        var chart = $(".chart", block);
        if (!chart) return;
        var key = btn.dataset.seriesToggle;
        var on = btn.getAttribute("aria-pressed") === "true";
        btn.setAttribute("aria-pressed", on ? "false" : "true");
        chart.classList.toggle("off-" + key, on);
      });
    });
  }

  /* ---------- holdings table sorting ---------- */
  function initSort() {
    var table = $("[data-sortable]");
    if (!table) return;
    var tbody = $("tbody", table);
    var rows = $$("tr.hrow", tbody);
    var cash = $$("tr.row-cash", tbody);
    $$("[data-sort-btn]", table.closest(".card") || document).forEach(function (btn) {
      btn.addEventListener("click", function () {
        var key = btn.dataset.sortBtn;
        $$("[data-sort-btn]", btn.closest(".chips")).forEach(function (b) {
          b.setAttribute("aria-pressed", b === btn ? "true" : "false");
        });
        rows.sort(function (a, b) {
          var av = parseFloat(a.dataset[key] || "0");
          var bv = parseFloat(b.dataset[key] || "0");
          return bv - av;
        });
        rows.forEach(function (r) { tbody.appendChild(r); });
        cash.forEach(function (r) { tbody.appendChild(r); });
      });
    });
  }

  /* ---------- journal filter ---------- */
  function initFilter() {
    var btns = $$("[data-filter]");
    if (!btns.length) return;
    var items = $$(".filterable");
    var note = $("#filterNote");
    btns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var f = btn.dataset.filter;
        btns.forEach(function (b) { b.setAttribute("aria-pressed", b === btn ? "true" : "false"); });
        var shown = 0;
        items.forEach(function (it) {
          var kinds = (it.dataset.kinds || "").split(/\s+/);
          var on = f === "전체" || kinds.indexOf(f) >= 0;
          it.hidden = !on;
          if (on) shown++;
        });
        if (note) note.hidden = shown > 0;
      });
    });
  }

  /* ---------- copy buttons ---------- */
  function initCopy() {
    $$("[data-copy]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var text = btn.getAttribute("data-copy") || "";
        function done() {
          var old = btn.textContent;
          btn.setAttribute("data-copied", "1");
          btn.textContent = "복사됨";
          setTimeout(function () { btn.removeAttribute("data-copied"); btn.textContent = old; }, 1400);
        }
        function fallback() {
          try {
            var ta = document.createElement("textarea");
            ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
            document.body.appendChild(ta); ta.select();
            document.execCommand("copy"); document.body.removeChild(ta); done();
          } catch (err) { /* noop */ }
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(done).catch(fallback);
        } else fallback();
      });
    });
  }

  /* ---------- boot ---------- */
  initCharts();
  initSort();
  initFilter();
  initCopy();
  route(false);
  // 첫 화면 진입 애니메이션
  requestAnimationFrame(function () { document.body.classList.add("is-ready"); });
})();
