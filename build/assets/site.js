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

  /* ── 스크롤 엣지 페이드 ────────────────────────────────────────────────
     헤더 아래·탭바 위·가로 표 가장자리를 종이색으로 지운다. 스크롤 값은
     rAF 안에서 한 번만 읽고, 상태 객체(scrollState)에 마지막 값만 둔다. */
  var scrollState = { y: -1, raf: 0 };
  function scrollFrame() {
    scrollState.raf = 0;
    var y = window.pageYOffset || document.documentElement.scrollTop || 0;
    if ((y > 6) !== (scrollState.y > 6)) {
      root.classList.toggle("is-scrolled", y > 6);
    }
    scrollState.y = y;
  }
  window.addEventListener("scroll", function () {
    if (!scrollState.raf) scrollState.raf = requestAnimationFrame(scrollFrame);
  }, { passive: true });
  scrollFrame();

  document.querySelectorAll(".tbl-wrap").forEach(function (w) {
    var st = { raf: 0, left: -1, right: -1 };
    function frame() {
      st.raf = 0;
      var max = w.scrollWidth - w.clientWidth;
      var x = w.scrollLeft;
      var l = max > 4 && x > 4 ? 1 : 0;
      var r = max > 4 && x < max - 4 ? 1 : 0;
      if (l !== st.left) { st.left = l; w.classList.toggle("can-scroll-left", !!l); }
      if (r !== st.right) { st.right = r; w.classList.toggle("can-scroll-right", !!r); }
    }
    w.addEventListener("scroll", function () {
      if (!st.raf) st.raf = requestAnimationFrame(frame);
    }, { passive: true });
    frame();
  });

  /* ── 즉각 반응 · 중단 가능 모션 (Fluid Interfaces) ───────────────────────
     · pointerdown에서 눌림을 바로 칠한다(click을 기다리지 않음, 100ms 지연 제거).
     · scale은 rAF 안의 상태 객체(pressState)로만 만들고, 프레임마다
       getComputedStyle·getBoundingClientRect를 읽지 않는다(강제 스타일 재계산 방지).
     · 스크롤 리스트에서는 pointerup 대신 pointercancel이 온다 → up·cancel·leave·scroll
       모두에서 원복한다(찌그러진 채 멈추는 WebView 함정 차단).
     · 새 입력은 목표값이 아니라 현재값에서 다시 시작한다(중단 가능).
     · reduce-motion이면 scale을 만들지 않고 즉시 색 변화만 남긴다. */
  var reduceMotion = false;
  try { reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) { /* 무시 */ }

  var PRESS_SEL = ".seg, .chip, .chip-line, .sum-link, .tabbar a, .navtabs a, .brand, " +
                  "a.badge, a.hold-card, .tbl a.rowlink, .skip, [data-press]";
  var pressState = { el: null, current: 1, target: 1, raf: 0, last: 0 };

  function pressFrame(ts) {
    var s = pressState, el = s.el;
    if (!el) { s.raf = 0; return; }
    var dt = s.last ? Math.min(64, ts - s.last) : 16;
    s.last = ts;
    var tau = s.target < s.current ? 45 : 90;   // 누를 때 45ms · 뗄 때 90ms(오버슈트 없음)
    var k = 1 - Math.exp(-dt / tau);
    s.current += (s.target - s.current) * k;
    if (Math.abs(s.target - s.current) < 0.0015) s.current = s.target;
    el.style.transform = s.current === 1 ? "" : "scale(" + s.current.toFixed(4) + ")";
    if (s.current === s.target) {
      el.classList.remove("pressing", "is-release");
      if (s.current === 1) { el.style.transform = ""; s.el = null; }
      s.raf = 0; s.last = 0;
      return;
    }
    s.raf = requestAnimationFrame(pressFrame);
  }

  /* 즉시 끝내기 — 다른 요소를 새로 누를 때 이전 요소가 찌그러진 채 남지 않게 */
  function pressClear(el) {
    if (!el) return;
    el.classList.remove("is-press", "is-release", "pressing");
    el.style.transform = "";
  }

  function pressStart(el) {
    var s = pressState;
    if (s.el && s.el !== el) {
      pressClear(s.el);
      s.el = null; s.raf = 0; s.last = 0;
    }
    /* 같은 요소를 복귀 중에 다시 누르면 현재 화면값에서 이어간다(중단 가능) */
    var same = s.el === el;
    s.el = el;
    if (!same) s.current = 1;
    s.target = 0.97;
    el.classList.remove("is-release");
    el.classList.add("is-press", "pressing");
    if (reduceMotion) return;
    if (!s.raf) { s.last = 0; s.raf = requestAnimationFrame(pressFrame); }
  }

  function pressEnd() {
    var s = pressState;
    if (!s.el) return;
    var el = s.el;
    el.classList.remove("is-press");
    if (reduceMotion) { pressClear(el); s.el = null; return; }
    /* 복귀 중에는 .is-release로 색만 140ms에 걸쳐 되돌리고, scale은 rAF가 마저 줄인다 */
    el.classList.add("is-release");
    s.target = 1;
    if (!s.raf) { s.last = 0; s.raf = requestAnimationFrame(pressFrame); }
  }

  document.addEventListener("pointerdown", function (e) {
    if (e.button !== undefined && e.button > 0) return;
    var t = e.target;
    if (!t || !t.closest || t.closest(".chart-wrap")) return;   // 차트는 자체 제스처
    var el = t.closest(PRESS_SEL);
    if (!el || el.disabled) return;
    pressStart(el);
  }, { passive: true });
  ["pointerup", "pointercancel", "pointerleave"].forEach(function (type) {
    document.addEventListener(type, pressEnd, { passive: true });
  });
  /* scroll은 버블링하지 않는다 → 캡처 단계로 받아 .tbl-wrap 안쪽 스크롤에서도 원복 */
  document.addEventListener("scroll", pressEnd, { passive: true, capture: true });
  window.addEventListener("scroll", pressEnd, { passive: true });
  window.addEventListener("blur", pressEnd);
})();
