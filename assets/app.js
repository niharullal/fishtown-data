(function () {
  var script = document.currentScript;
  var root = (script && script.getAttribute("data-root")) || "";
  var ver = (script && script.getAttribute("data-v")) || "";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  var cache = {};
  function getJSON(name) {
    if (!cache[name]) cache[name] = fetch(root + name + (ver ? "?v=" + ver : "")).then(function (r) { return r.json(); });
    return cache[name];
  }

  // ---------- distance helpers ----------

  var M_LAT = 110574;
  function project(lat0, lon0) {
    var kx = 111320 * Math.cos(lat0 * Math.PI / 180);
    return function (lon, lat) { return [(lon - lon0) * kx, (lat - lat0) * M_LAT]; };
  }
  function inRing(x, y, ring) {
    var inside = false;
    for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      var xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  // Distance in meters from (lat, lon) to a place, plus the closest point on it.
  function placeDist(lat, lon, p) {
    var pr = project(lat, lon);
    if (!p.p) {
      var q = pr(p.x, p.y);
      return { m: Math.sqrt(q[0] * q[0] + q[1] * q[1]), at: [p.y, p.x] };
    }
    var best = { m: Infinity, at: [p.y, p.x] };
    p.p.forEach(function (poly) {
      var outer = poly[0].map(function (c) { return pr(c[0], c[1]); });
      if (inRing(0, 0, outer)) { best = { m: 0, at: [lat, lon] }; return; }
      for (var i = 1; i < outer.length; i++) {
        var a = outer[i - 1], b = outer[i];
        var dx = b[0] - a[0], dy = b[1] - a[1];
        var len = dx * dx + dy * dy;
        var t = len ? Math.max(0, Math.min(1, -(a[0] * dx + a[1] * dy) / len)) : 0;
        var px = a[0] + t * dx, py = a[1] + t * dy;
        var m = Math.sqrt(px * px + py * py);
        if (m < best.m) {
          var c0 = poly[0][i - 1], c1 = poly[0][i];
          best = { m: m, at: [c0[1] + t * (c1[1] - c0[1]), c0[0] + t * (c1[0] - c0[0])] };
        }
      }
    });
    return best;
  }
  function fmtDist(m) {
    if (m === 0) return "You're in it";
    var mi = m / 1609.34;
    if (mi < 0.1) return Math.max(50, Math.round(m * 3.281 / 50) * 50) + " ft";
    return (mi < 10 ? mi.toFixed(1) : Math.round(mi)) + " mi";
  }
  // Straight-line distance, about 25% extra for the street grid, at 80 m per minute (3 mph).
  function walkMin(m) { return Math.max(1, Math.round(m * 1.25 / 80)); }
  function walk(m) { return walkMin(m) + " min walk"; }

  var CATS = [
    { c: "grocery", label: "Grocery stores", one: "Grocery store", n: 3 },
    { c: "pharmacy", label: "Pharmacies", one: "Pharmacy", n: 3 },
    { c: "gym", label: "Gyms", one: "Gym", n: 3 },
    { c: "transit", label: "Transit", one: "El or subway", n: 0 },
    { c: "park", label: "Parks", one: "Park", n: 3 },
    { c: "school", label: "Schools", one: "School", n: 4 },
    { c: "daycare", label: "Daycares", one: "Daycare", n: 3 }
  ];
  var MODES = ["El", "Subway", "Trolley", "Bus", "Regional Rail"];

  function nearest(places, lat, lon) {
    var by = {};
    places.forEach(function (p) {
      var d = placeDist(lat, lon, p);
      (by[p.c] = by[p.c] || []).push({ p: p, m: d.m, at: d.at });
    });
    Object.keys(by).forEach(function (k) { by[k].sort(function (a, b) { return a.m - b.m; }); });
    var modes = {};
    (by.transit || []).forEach(function (h) { if (!modes[h.p.k]) modes[h.p.k] = h; });
    var routes = {};
    (by.transit || []).forEach(function (h) {
      if (h.p.k === "Bus" && h.m <= 400) (h.p.d || "").split(", ").forEach(function (r) { if (r) routes[r] = 1; });
    });
    var rail = [modes.El, modes.Subway].filter(Boolean).sort(function (a, b) { return a.m - b.m; })[0];
    var busRoutes = Object.keys(routes).sort(function (a, b) { return (parseInt(a, 10) || 999) - (parseInt(b, 10) || 999) || a.localeCompare(b); });
    return { by: by, modes: modes, rail: rail, busRoutes: busRoutes };
  }

  // ---------- address search ----------

  var input = document.getElementById("addr-search");
  var list = document.getElementById("addr-results");
  var nearbyMode = input && input.getAttribute("data-mode") === "nearby";
  var index = null;
  function loadIndex() {
    return getJSON("search.json").then(function (d) {
      if (!index) index = d.r.map(function (row) { return { pid: row[0], title: row[1], lat: row[2], lon: row[3], hood: d.h[row[4]], key: row[1].toLowerCase() }; });
      return index;
    });
  }
  var onPick = null;
  if (input && list) {
    var hits = [];
    function render() {
      var q = input.value.trim().toLowerCase().replace(/\s+/g, " ");
      list.innerHTML = "";
      hits = [];
      if (q.length < 2 || !index) return;
      for (var i = 0; i < index.length && hits.length < 12; i++) {
        if (index[i].key.indexOf(q) !== -1 && (!nearbyMode || index[i].lat != null)) hits.push(index[i]);
      }
      if (!hits.length) {
        list.innerHTML = '<li class="muted">No matching address in Fishtown, Northern Liberties or East Kensington.</li>';
        return;
      }
      list.innerHTML = hits.map(function (h, i) {
        var inner = esc(h.title) + ' <span class="muted">' + esc(h.hood) + "</span>";
        return nearbyMode
          ? '<li><button type="button" data-i="' + i + '">' + inner + "</button></li>"
          : '<li><a href="' + root + "p/" + h.pid + '.html">' + inner + "</a></li>";
      }).join("");
    }
    input.addEventListener("focus", loadIndex);
    input.addEventListener("input", function () { loadIndex().then(render); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && hits.length) {
        e.preventDefault();
        if (nearbyMode && onPick) { onPick(hits[0]); list.innerHTML = ""; input.blur(); }
        else location.href = root + "p/" + hits[0].pid + ".html";
      }
    });
    list.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-i]");
      if (b && onPick) {
        var h = hits[+b.getAttribute("data-i")];
        input.value = h.title;
        onPick(h);
        list.innerHTML = "";
        input.blur();
      }
    });
    Array.prototype.forEach.call(document.querySelectorAll(".chip[data-q]"), function (chip) {
      chip.addEventListener("click", function () {
        input.value = chip.getAttribute("data-q");
        input.focus();
        loadIndex().then(render);
      });
    });
    var q0 = new URLSearchParams(location.search).get("q");
    if (q0) { input.value = q0; loadIndex().then(render); }
    document.addEventListener("click", function (e) {
      if (!e.target.closest(".search-wrap") && !e.target.closest(".chip")) list.innerHTML = "";
    });
  }

  // ---------- nearby (home page) ----------

  var nb = document.getElementById("nearby");
  if (nb) {
    var map = null, layer = null, spots = {};
    var MARK = { radius: 7, color: "#ffffff", weight: 2, fillColor: "#e8664a", fillOpacity: 1 };
    if (window.L) {
      map = L.map("nb-map", { scrollWheelZoom: false, zoomSnap: 0.25 }).setView([39.968, -75.133], 14);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
      }).addTo(map);
      layer = L.layerGroup().addTo(map);
      getJSON("boundaries.json").then(function (bs) {
        var all = null;
        bs.forEach(function (b) {
          var shape = L.polygon(b.polygons.map(function (poly) { return poly.map(function (ring) { return ring.map(function (c) { return [c[1], c[0]]; }); }); }),
            { color: "#0f2a3f", weight: 2, dashArray: "5 5", fillOpacity: 0.04 }).addTo(map);
          shape.bindTooltip(b.name, { sticky: true });
          all = all ? all.extend(shape.getBounds()) : shape.getBounds();
        });
        if (!nb.getAttribute("data-picked") && all) { map.invalidateSize(); map.fitBounds(all, { padding: [4, 4], animate: false }); }
      });
    }

    var summary = document.getElementById("nb-summary");
    var headEl = document.getElementById("nb-head");
    var lists = document.getElementById("nb-lists");

    function tile(c, h, name, extra) {
      var el = summary.querySelector('[data-cat="' + c + '"]');
      if (!el) return;
      el.querySelector(".spot-walk").textContent = !h ? "Nothing close by" : h.m > 0 ? walk(h.m) : "You're in it";
      el.querySelector(".spot-sub").textContent = !h ? "" : (h.m > 0 ? "to " : "") + name + (h.m > 0 ? ", " + fmtDist(h.m).replace(" ", "\u00a0") : "");
      el.querySelector(".spot-extra").textContent = extra || "";
    }
    function icon(c) {
      var svg = summary.querySelector('[data-cat="' + c + '"] svg');
      return svg ? svg.outerHTML : "";
    }
    function item(h, key) {
      var d = h.p.d;
      if (h.p.k === "Regional Rail" && d) { var n = d.split(", ").length; d = n > 2 ? n + " lines" : d; }
      var extra = [h.p.k, d].filter(Boolean).join(", ");
      return '<li><button type="button" class="nb-item" data-key="' + esc(key) + '">' +
        '<span class="nb-name">' + esc(h.p.n) + '</span><span class="nb-meta">' + esc(extra) + "</span>" +
        '<span class="nb-dist"><b>' + esc(fmtDist(h.m)) + "</b>" + (h.m > 0 ? esc(walk(h.m)) : "") + "</span></button></li>";
    }
    // Each listed place keeps its marker info; only the closest per type is drawn up front.
    function marker(key) {
      var s = spots[key];
      if (!s || !layer) return null;
      if (!s.mk) {
        s.mk = L.circleMarker(s.h.at, MARK).bindTooltip(esc(s.label) + ": " + esc(s.h.p.n) + " (" + esc(fmtDist(s.h.m)) + ")");
        layer.addLayer(s.mk);
      }
      return s.mk;
    }

    // ---------- who lives here (census tract of the address) ----------
    var peopleEl = document.getElementById("nb-people");
    function demoFmt(v, kind) {
      if (v == null) return "n/a";
      if (kind === "money") return "$" + Math.round(v).toLocaleString("en-US");
      if (kind === "pct") return Math.round(v) + "%";
      return Math.round(v).toLocaleString("en-US");
    }
    function people(spot) {
      if (!peopleEl) return;
      getJSON("demographics.json").then(function (d) {
        var tract = null;
        (d.tracts || []).forEach(function (t) {
          if (tract) return;
          t.p.forEach(function (poly) {
            if (!tract && inRing(spot.lon, spot.lat, poly[0]) && !poly.slice(1).some(function (h) { return inRing(spot.lon, spot.lat, h); })) tract = t;
          });
        });
        if (!tract) { peopleEl.hidden = true; return; }
        var hood = spot.hood && d.hoods[spot.hood] ? spot.hood : tract.h;
        var hd = d.hoods[hood] || {}, city = d.city || {};
        var cells = d.rows.map(function (row) {
          var k = row[0], label = row[1], kind = row[2], v = tract.d[k];
          if (v == null) return "";
          var moe = tract.d[k + "_moe"];
          var rough = moe && v && moe / v > 0.3 ? ' <span class="ppl-rough" title="Margin of error: plus or minus ' + demoFmt(moe, kind) + '">rough estimate</span>' : "";
          var bar = kind === "pct"
            ? '<div class="ppl-bar" aria-hidden="true"><span class="ppl-fill" style="width:' + Math.min(100, v) + '%"></span>' +
              (city[k] != null ? '<span class="ppl-tick" style="left:' + Math.min(100, city[k]) + '%"></span>' : "") + "</div>"
            : "";
          var cmp = k === "pop" ? "in this census tract" :
            esc(hood) + " " + demoFmt(hd[k], kind) + " · Philadelphia " + demoFmt(city[k], kind);
          return '<div class="ppl"><div class="ppl-label">' + esc(label) + '</div><div class="ppl-value">' + demoFmt(v, kind) + rough + "</div>" +
            bar + '<div class="ppl-cmp">' + cmp + "</div></div>";
        }).join("");
        peopleEl.innerHTML = '<p class="eyebrow dark">Who lives around here</p><h2>' + esc(tract.n) + "</h2>" +
          '<p class="muted">The census tract this address is in, compared with ' + esc(hood) + " and Philadelphia. " +
          "On the bars, the dark tick marks Philadelphia.</p>" +
          '<div class="ppl-grid">' + cells + "</div>" +
          '<p class="muted small-note">American Community Survey ' + esc(d.years) + " 5-year estimates from the U.S. Census Bureau. " +
          "One tract is a few thousand people, so treat small differences loosely. Race and ethnicity are left out on purpose.</p>";
        peopleEl.hidden = false;
      });
    }

    function show(spot) {
      nb.setAttribute("data-picked", "1");
      getJSON("places.json").then(function (places) {
        var r = nearest(places, spot.lat, spot.lon);
        spots = {};
        if (layer) layer.clearLayers();
        var html = "";
        var pts = [[spot.lat, spot.lon]];
        var close = 0, checked = 0;
        function keep(key, h, label, draw) {
          spots[key] = { h: h, label: label };
          // Frame the map on the walkable results; far stations stay listed and marked.
          if (draw) { marker(key); if (h.m < 1000 && label !== "Regional Rail" && label !== "Subway") pts.push(h.at); }
        }
        CATS.forEach(function (cat) {
          if (cat.c === "transit") {
            var t = r.rail;
            var near = r.modes.Trolley && r.modes.Trolley.m < 800 ? "Trolley at " + r.modes.Trolley.p.n + ". " : "";
            tile("transit", t, t ? t.p.n + " (" + t.p.k + ")" : "",
              near + (r.busRoutes.length ? "Buses within 5 minutes: " + r.busRoutes.join(", ") : "No bus stop within 5 minutes"));
            if (t) { checked++; if (walkMin(t.m) <= 10) close++; }
            var rows = MODES.filter(function (m) { return r.modes[m] && r.modes[m].m < 3000; }).map(function (m) {
              keep("t-" + m, r.modes[m], m, true);
              return item(r.modes[m], "t-" + m);
            }).join("");
            var bus = r.busRoutes.length
              ? '<p class="nb-routes"><b>Bus routes within a 5-minute walk:</b> ' + r.busRoutes.map(esc).join(", ") + "</p>"
              : '<p class="nb-routes muted">No bus stops within a 5-minute walk.</p>';
            html += '<div class="nb-card"><h3>' + icon("transit") + 'Transit <span class="count">closest stop of each type</span></h3><ol>' + rows + "</ol>" + bus + "</div>";
            return;
          }
          var top = (r.by[cat.c] || []).slice(0, cat.n);
          checked++;
          if (!top.length) { tile(cat.c, null); return; }
          tile(cat.c, top[0], top[0].p.n);
          if (walkMin(top[0].m) <= 10) close++;
          top.forEach(function (h, i) { keep(cat.c + "-" + i, h, cat.one, i === 0); });
          html += '<div class="nb-card"><h3>' + icon(cat.c) + esc(cat.label) + "</h3><ol>" +
            top.map(function (h, i) { return item(h, cat.c + "-" + i); }).join("") + "</ol></div>";
        });
        lists.innerHTML = html;
        people(spot);
        headEl.innerHTML = '<p class="eyebrow dark">' + esc(spot.hood || "Near you") + "</p><h2>" + esc(spot.title) + "</h2>" +
          '<p class="nb-verdict">' + (close === checked ? "Everything on this list is" : close + " of " + checked + " everyday spots are") +
          " within a 10-minute walk.</p>" +
          (spot.pid ? '<p class="nb-links"><a href="' + root + "p/" + spot.pid + '.html">See the property record for this address</a>' +
            '<button type="button" class="linkish" id="nb-copy" data-pid="' + esc(spot.pid) + '">Copy a link to these results</button></p>' : "");
        if (layer) {
          layer.addLayer(L.circleMarker([spot.lat, spot.lon], { radius: 9, color: "#ffffff", weight: 3, fillColor: "#0f2a3f", fillOpacity: 1 })
            .bindTooltip(esc(spot.title), { permanent: true, direction: "top", offset: [0, -8], className: "home-tip" }));
          // Mirror each point around the address so the address stays centered.
          var framed = pts.concat(pts.map(function (q) { return [2 * spot.lat - q[0], 2 * spot.lon - q[1]]; }));
          map.invalidateSize();
          map.fitBounds(L.latLngBounds(framed), { padding: [24, 24], maxZoom: 17, animate: false });
        }
      });
    }
    onPick = show;

    lists.addEventListener("click", function (e) {
      var b = e.target.closest(".nb-item");
      if (!b || !map) return;
      var mk = marker(b.getAttribute("data-key"));
      if (!mk) return;
      map.panTo(mk.getLatLng());
      mk.openTooltip();
      document.getElementById("nb-map").scrollIntoView({ behavior: "smooth", block: "nearest" });
    });

    Array.prototype.forEach.call(document.querySelectorAll(".chip[data-pid]"), function (chip) {
      chip.addEventListener("click", function () {
        var pid = chip.getAttribute("data-pid");
        loadIndex().then(function (ix) {
          var s = ix.filter(function (x) { return x.pid === pid; })[0];
          if (s) { input.value = s.title; show(s); }
        });
      });
    });

    var locate = document.getElementById("locate");
    if (locate && navigator.geolocation) {
      locate.addEventListener("click", function () {
        locate.disabled = true;
        navigator.geolocation.getCurrentPosition(function (pos) {
          locate.disabled = false;
          var lat = pos.coords.latitude, lon = pos.coords.longitude;
          if (lat < 39.94 || lat > 40.0 || lon < -75.17 || lon > -75.1) {
            headEl.innerHTML = '<p class="eyebrow dark">Outside the area</p><h2>You look to be outside Fishtown, Northern Liberties and East Kensington</h2>' +
              '<p class="muted">This site only covers those three neighborhoods. Try searching an address instead.</p>';
            return;
          }
          show({ lat: lat, lon: lon, title: "Your location", hood: "Near you" });
        }, function () {
          locate.disabled = false;
          headEl.innerHTML = '<p class="eyebrow dark">Location unavailable</p><h2>We couldn\'t get your location</h2><p class="muted">Search an address above instead.</p>';
        }, { enableHighAccuracy: true, timeout: 10000 });
      });
    } else if (locate) {
      locate.style.display = "none";
    }

    var a0 = new URLSearchParams(location.search).get("a");
    if (a0) {
      loadIndex().then(function (ix) {
        var s = ix.filter(function (x) { return x.pid === a0; })[0];
        if (s && s.lat != null) { input.value = s.title; show(s); }
      });
      // Shared links open the address once; a reload starts from an empty search.
      if (history.replaceState) history.replaceState(null, "", location.pathname);
    }
    headEl.addEventListener("click", function (e) {
      var b = e.target.closest("#nb-copy");
      if (!b) return;
      var url = location.origin + location.pathname + "?a=" + b.getAttribute("data-pid");
      var done = function () { b.textContent = "Link copied"; setTimeout(function () { b.textContent = "Copy a link to these results"; }, 2000); };
      if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, function () { prompt("Copy this link:", url); });
      else prompt("Copy this link:", url);
    });
  }

  // ---------- nearby summary on property pages ----------

  var mini = document.querySelector(".nearby-mini");
  if (mini) {
    var lat = parseFloat(mini.getAttribute("data-lat")), lon = parseFloat(mini.getAttribute("data-lon"));
    getJSON("places.json").then(function (places) {
      var r = nearest(places, lat, lon);
      var rows = CATS.map(function (cat) {
        var h = cat.c === "transit" ? r.rail : (r.by[cat.c] || [])[0];
        if (!h) return "";
        return '<div class="mini-row"><span class="mini-cat">' + esc(cat.one) + '</span><span class="mini-name">' + esc(h.p.n) +
          '</span><span class="mini-dist"><b>' + esc(fmtDist(h.m)) + "</b> " + (h.m > 0 ? esc(walk(h.m)) : "") + "</span></div>";
      }).join("");
      var bus = r.busRoutes.length ? '<p class="nb-routes"><b>Bus routes within a 5-minute walk:</b> ' + r.busRoutes.map(esc).join(", ") + "</p>" : "";
      mini.innerHTML = '<div class="mini-grid">' + rows + "</div>" + bus;
    });
  }

  // ---------- restaurant directory filters ----------

  var filter = document.getElementById("rest-filter");
  var rest = document.getElementById("rest-list");
  var seg = document.getElementById("hood-filter");
  if (filter && rest) {
    var hood = "";
    function apply() {
      var q = filter.value.trim().toLowerCase();
      Array.prototype.forEach.call(rest.children, function (li) {
        var ok = (!q || li.getAttribute("data-name").indexOf(q) !== -1) && (!hood || li.getAttribute("data-hood") === hood);
        li.style.display = ok ? "" : "none";
      });
    }
    filter.addEventListener("input", apply);
    if (seg) {
      seg.addEventListener("click", function (e) {
        var b = e.target.closest("button");
        if (!b) return;
        hood = b.getAttribute("data-hood");
        Array.prototype.forEach.call(seg.children, function (x) { x.classList.toggle("on", x === b); });
        apply();
      });
    }
  }
  // ---------- restaurant search ----------

  var rIn = document.getElementById("rest-search");
  var rList = document.getElementById("rest-results");
  if (rIn && rList) {
    var rIndex = null, rHits = [];
    function rLoad() {
      return getJSON("restaurants.json").then(function (d) {
        if (!rIndex) rIndex = d.r.map(function (r) {
          return { id: r[0], name: r[1], addr: r[2], hood: d.h[r[3]], active: r[4] === 1, key: (r[1] + " " + r[2]).toLowerCase() };
        });
        return rIndex;
      });
    }
    function rRender() {
      var q = rIn.value.trim().toLowerCase().replace(/\s+/g, " ");
      rHits = [];
      rList.innerHTML = "";
      if (q.length < 2 || !rIndex) return;
      var words = q.split(" ");
      for (var i = 0; i < rIndex.length && rHits.length < 12; i++) {
        var key = rIndex[i].key;
        if (words.every(function (w) { return key.indexOf(w) !== -1; })) rHits.push(rIndex[i]);
      }
      if (!rHits.length) { rList.innerHTML = '<li class="muted">No food business by that name or street.</li>'; return; }
      rList.innerHTML = rHits.map(function (h) {
        return '<li><a href="' + root + "r/" + h.id + '.html">' + esc(h.name) +
          ' <span class="muted">' + esc(h.addr) + ", " + esc(h.hood) + (h.active ? "" : ", no longer active") + "</span></a></li>";
      }).join("");
    }
    rIn.addEventListener("focus", rLoad);
    rIn.addEventListener("input", function () { rLoad().then(rRender); });
    rIn.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && rHits.length) { e.preventDefault(); location.href = root + "r/" + rHits[0].id + ".html"; }
    });
    document.addEventListener("click", function (e) { if (!e.target.closest(".search-wrap")) rList.innerHTML = ""; });
    var rq = new URLSearchParams(location.search).get("q");
    if (rq) { rIn.value = rq; rLoad().then(rRender); }
  }
})();
