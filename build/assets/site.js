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
})();
