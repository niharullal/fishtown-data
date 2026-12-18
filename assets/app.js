(function () {
  var script = document.currentScript;
  var root = (script && script.getAttribute("data-root")) || "";

  // Address search on the home page
  var input = document.getElementById("addr-search");
  var list = document.getElementById("addr-results");
  if (input && list) {
    var index = null;
    var loading = null;
    function load() {
      if (!loading) {
        loading = fetch(root + "search.json").then(function (r) { return r.json(); }).then(function (d) {
          index = d.map(function (row) { return [row[0], row[1], row[1].toLowerCase()]; });
        });
      }
      return loading;
    }
    function render() {
      var q = input.value.trim().toLowerCase().replace(/\s+/g, " ");
      list.innerHTML = "";
      if (q.length < 2 || !index) return;
      var hits = [];
      for (var i = 0; i < index.length && hits.length < 12; i++) {
        if (index[i][2].indexOf(q) !== -1) hits.push(index[i]);
      }
      if (!hits.length) {
        list.innerHTML = '<li class="muted">No matching address in ZIP 19125.</li>';
        return;
      }
      list.innerHTML = hits.map(function (h) {
        var safe = h[1].replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
        return '<li><a href="' + root + "p/" + h[0] + '.html">' + safe + "</a></li>";
      }).join("");
    }
    input.addEventListener("focus", load);
    input.addEventListener("input", function () { load().then(render); });
    Array.prototype.forEach.call(document.querySelectorAll(".chip[data-q]"), function (chip) {
      chip.addEventListener("click", function () {
        input.value = chip.getAttribute("data-q");
        input.focus();
        load().then(render);
      });
    });
    var q0 = new URLSearchParams(location.search).get("q");
    if (q0) { input.value = q0; load().then(render); }
    document.addEventListener("click", function (e) {
      if (!e.target.closest(".search-wrap") && !e.target.closest(".chip")) list.innerHTML = "";
    });
  }

  // Name filter on the restaurants page
  var filter = document.getElementById("rest-filter");
  var rest = document.getElementById("rest-list");
  if (filter && rest) {
    filter.addEventListener("input", function () {
      var q = filter.value.trim().toLowerCase();
      Array.prototype.forEach.call(rest.children, function (li) {
        li.style.display = !q || li.getAttribute("data-name").indexOf(q) !== -1 ? "" : "none";
      });
    });
  }
})();
