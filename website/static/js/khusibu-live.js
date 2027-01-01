/* Khusibu live simulation viewer — Kapan-style shell.
   Stateless replay against /api/khusibu/step: every request carries seed +
   scenario + scope + round and the server replays the seeded Mesa market, so
   the same seed always gives the same sales. All prices are SYNTHETIC priors;
   buyer competition is off by design (see AGENTS.md). */
(function () {
  "use strict";
  function $(id) { return document.getElementById(id); }
  var canvas = $("flat2d");
  var stage = $("stage");
  if (!canvas || !stage) return;

  var ROUNDS_MAX = 4;
  var PLAY_SVG = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 1.5v9l8-4.5z"/></svg>';
  var PAUSE_SVG = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 1.8h2.6v8.4H2.5zM7 1.8h2.6v8.4H7z"/></svg>';
  var BRIEFS = {
    baseline: "Current roads, services, open space, river corridor and sunlight (synthetic priors).",
    wider_road: "Road widths increased on primary roads (+2 m affected lanes in the paired rebuild).",
    new_service: "A new or improved service lowers the distance to services by 100 m in the paired rebuild.",
    new_open_space: "New open space at the demonstration site point (study-boundary centroid).",
    river_improved: "River corridor access and amenity improved (distance to river -50 m in the rebuild).",
    river_degraded: "River corridor access and amenity worsened (distance to river +50 m in the rebuild).",
    reduced_sunlight: "Sunlight was dropped from the synthetic fit (no building heights), so this changes no price yet.",
  };

  var state = {
    meta: null,
    plots: [],
    context: [],
    bounds: null,
    soldById: new Map(),
    history: new Map(),
    round: 0,
    scenario: "baseline",
    scope: "entire",
    playing: false,
    busy: false,
    timer: null,
    view: { k: 1, x: 0, y: 0 },
    fit: { scale: 1, ox: 0, oy: 0, lonScale: 1 },
    pinnedId: null,
    hoverId: null,
  };

  function fmtNpr(v) { return v == null ? "–" : Math.round(v).toLocaleString("en-IN"); }
  function fmtShort(v) {
    if (v == null) return "–";
    return v >= 100000 ? Math.round(v / 1000) + "k" : Math.round(v).toLocaleString("en-IN");
  }

  function showFailure(msg) {
    var strip = $("failureStrip");
    $("failureText").textContent = msg;
    strip.hidden = false;
  }
  function hideFailure() { $("failureStrip").hidden = true; }
  $("failureClose").addEventListener("click", hideFailure);

  function apiFetch(path, options) {
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, 90000);
    return fetch(path, Object.assign({}, options, { signal: controller.signal }))
      .then(function (res) {
        return res.text().then(function (text) {
          var data = null;
          try { data = JSON.parse(text); } catch (e) { /* leave null */ }
          if (!res.ok) {
            var detail = data && data.detail ? data.detail : "request failed (" + res.status + ")";
            throw new Error(detail);
          }
          return data;
        });
      })
      .finally(function () { clearTimeout(timer); });
  }

  function plotCount() {
    if (!state.meta) return 0;
    return state.scope === "khusibu" ? state.meta.scopes.khusibu : state.meta.scopes.entire;
  }

  function setRunState() {
    var el = $("runState");
    var clock = $("clock");
    clock.textContent = "Round " + state.round + "/" + ROUNDS_MAX;
    var label = "Ready", mode = "ready";
    if (state.round >= ROUNDS_MAX) { label = "Done"; mode = "done"; }
    else if (state.playing || state.busy) { label = "Running"; mode = "running"; }
    else if (state.round > 0) { label = "Paused"; mode = "paused"; }
    el.textContent = label;
    el.dataset.state = mode;
    $("runLed").style.background = mode === "running" ? "#1a8f4c" : (mode === "done" ? "#0f6b63" : "#5d584e");
  }

  function updateStats(median) {
    var sold = state.soldById.size;
    var total = plotCount();
    $("resRound").innerHTML = state.round + "<small>/" + ROUNDS_MAX + "</small>";
    $("resSold").textContent = total ? sold.toLocaleString("en-IN") : "–";
    $("resUnsold").textContent = total ? (total - sold).toLocaleString("en-IN") : "–";
    $("resMedian").innerHTML = median == null ? "–" : fmtNpr(median) + "<small> NPR/m²</small>";
    $("stRound").textContent = state.round + "/" + ROUNDS_MAX;
    $("stSold").textContent = total ? sold.toLocaleString("en-IN") : "–";
    $("stUnsold").textContent = total ? (total - sold).toLocaleString("en-IN") : "–";
    $("stMedian").textContent = fmtShort(median);
    // Legend counts: one buyer per plot, one purchase each; sellers mirror sales.
    var rows = document.querySelectorAll("#legend .legendRow");
    if (rows.length >= 2 && total) {
      rows[0].children[2].textContent = (total - sold).toLocaleString("en-IN");
      rows[0].children[3].textContent = sold.toLocaleString("en-IN");
      rows[0].children[4].textContent = fmtShort(median);
      rows[1].children[2].textContent = (total - sold).toLocaleString("en-IN");
      rows[1].children[3].textContent = sold.toLocaleString("en-IN");
      rows[1].children[4].textContent = fmtShort(median);
    }
    setRunState();
    updateRunDone(median);
    drawHistogram();
  }

  function updateRunDone(median) {
    var box = $("runDone");
    if (state.round < ROUNDS_MAX) { box.hidden = true; return; }
    box.innerHTML =
      '<span class="summaryState">Run complete</span>' +
      '<span class="summarySold">Round ' + ROUNDS_MAX + "/" + ROUNDS_MAX +
      " · Sold " + state.soldById.size.toLocaleString("en-IN") + " of " + plotCount().toLocaleString("en-IN") + "</span>" +
      (median != null ? '<span class="summaryMedian">Median <b>NPR ' + fmtNpr(median) + "/m²</b></span>" : "") +
      '<button type="button" class="summaryReplay" id="runReplay">Replay</button>' +
      '<button type="button" id="runDismiss" aria-label="Dismiss run summary">×</button>';
    box.hidden = false;
    $("runReplay").addEventListener("click", function () {
      resetRun();
      startPlay();
    });
    $("runDismiss").addEventListener("click", function () { box.hidden = true; });
  }

  /* ---------------- geometry helpers ---------------- */
  function coordsBounds(features) {
    var minLon = Infinity, minLat = Infinity, maxLon = -Infinity, maxLat = -Infinity;
    function walk(c) {
      if (typeof c[0] === "number") {
        if (c[0] < minLon) minLon = c[0];
        if (c[0] > maxLon) maxLon = c[0];
        if (c[1] < minLat) minLat = c[1];
        if (c[1] > maxLat) maxLat = c[1];
      } else { c.forEach(walk); }
    }
    features.forEach(function (f) { if (f.geometry) walk(f.geometry.coordinates); });
    return [minLon, minLat, maxLon, maxLat];
  }
  function geomBbox(geometry) {
    var b = coordsBounds([{ geometry: geometry }]);
    return b;
  }
  function linesOf(geometry) {
    if (!geometry) return [];
    if (geometry.type === "LineString") return [geometry.coordinates];
    if (geometry.type === "MultiLineString") return geometry.coordinates;
    return [];
  }
  function ringsOf(geometry) {
    if (!geometry) return [];
    if (geometry.type === "Polygon") return geometry.coordinates;
    if (geometry.type === "MultiPolygon") return geometry.coordinates.map(function (p) { return p[0]; });
    return [];
  }
  function pointInRing(lon, lat, ring) {
    var inside = false;
    for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      var xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
      if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  function soldColour(price, min, max) {
    var t = max > min ? (price - min) / (max - min) : 0.5;
    var lo = [216, 211, 200], hi = [15, 107, 99];
    var rgb = lo.map(function (v, i) { return Math.round(v + (hi[i] - v) * t); });
    return "rgb(" + rgb.join(",") + ")";
  }

  function computeFit(width, height) {
    var b = state.bounds;
    var midLat = (b[1] + b[3]) / 2;
    var lonScale = Math.cos(midLat * Math.PI / 180);
    var pad = 16;
    var spanX = Math.max(1e-9, (b[2] - b[0]) * lonScale);
    var spanY = Math.max(1e-9, b[3] - b[1]);
    var scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
    state.fit = {
      scale: scale, lonScale: lonScale,
      ox: pad + (width - pad * 2 - spanX * scale) / 2,
      oy: pad + (height - pad * 2 - spanY * scale) / 2,
    };
    return state.fit;
  }
  function toScreen(lon, lat) {
    var f = state.fit, b = state.bounds;
    var x = f.ox + ((lon - b[0]) * f.lonScale) * f.scale;
    var y = f.oy + (b[3] - lat) * f.scale;
    return [x * state.view.k + state.view.x, y * state.view.k + state.view.y];
  }
  function toLonLat(px, py) {
    var f = state.fit, b = state.bounds;
    var x = (px - state.view.x) / state.view.k;
    var y = (py - state.view.y) / state.view.k;
    var lon = b[0] + ((x - f.ox) / f.scale) / f.lonScale;
    var lat = b[3] - (y - f.oy) / f.scale;
    return [lon, lat];
  }

  function byLayer(name) {
    return state.context.filter(function (f) { return f.properties && f.properties.layer === name; });
  }
  function layerOn(id, fallback) {
    var el = $(id);
    return el ? el.checked : fallback;
  }

  function draw() {
    if (!stage || stage.clientWidth === 0) return;
    var width = stage.clientWidth, height = stage.clientHeight;
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!state.bounds || !state.plots.length) return;
    computeFit(width, height);
    if (state.viewMode === "3d") {
      recolourSite();
      syncSatellite();
      return;
    }

    function strokeLines(features, colour, lw, dash) {
      ctx.strokeStyle = colour; ctx.lineWidth = lw; ctx.setLineDash(dash || []);
      features.forEach(function (f) {
        linesOf(f.geometry).forEach(function (line) {
          ctx.beginPath();
          line.forEach(function (pt, i) {
            var s = toScreen(pt[0], pt[1]);
            if (i === 0) ctx.moveTo(s[0], s[1]); else ctx.lineTo(s[0], s[1]);
          });
          ctx.stroke();
        });
      });
      ctx.setLineDash([]);
    }
    if (layerOn("showSurroundings", true)) {
      ctx.fillStyle = "#e7e2d5";
      byLayer("surroundings").forEach(function (f) {
        ringsOf(f.geometry).forEach(function (ring) {
          ctx.beginPath();
          ring.forEach(function (pt, i) {
            var s = toScreen(pt[0], pt[1]);
            if (i === 0) ctx.moveTo(s[0], s[1]); else ctx.lineTo(s[0], s[1]);
          });
          ctx.closePath();
          ctx.fill();
        });
      });
      strokeLines(byLayer("surrounding_roads"), "#ddd6c8", 1);
    }
    if (layerOn("showRoads", true)) {
      strokeLines(byLayer("local_roads"), "#cfc9bb", 1);
      strokeLines(byLayer("major_roads"), "#a8a294", 1.6);
    }
    if (layerOn("showRiver", true)) strokeLines(byLayer("river"), "#68818a", 2);

    var minP = Infinity, maxP = -Infinity;
    state.soldById.forEach(function (row) {
      if (row.price_per_m2 < minP) minP = row.price_per_m2;
      if (row.price_per_m2 > maxP) maxP = row.price_per_m2;
    });
    var heatOn = layerOn("showHeat", true);
    state.plots.forEach(function (f) {
      var props = f.properties;
      var inScope = state.scope === "entire" || props.khusibu === "yes";
      var sold = state.soldById.get(props.plot_id);
      ringsOf(f.geometry).forEach(function (ring) {
        ctx.beginPath();
        ring.forEach(function (pt, i) {
          var s = toScreen(pt[0], pt[1]);
          if (i === 0) ctx.moveTo(s[0], s[1]); else ctx.lineTo(s[0], s[1]);
        });
        ctx.closePath();
        if (!inScope) ctx.fillStyle = "rgba(251,250,247,0.35)";
        else if (sold) ctx.fillStyle = heatOn ? soldColour(sold.price_per_m2, minP, maxP) : "#0f6b63";
        else ctx.fillStyle = "#ece8df";
        ctx.fill();
        if (state.pinnedId === props.plot_id || state.hoverId === props.plot_id) {
          ctx.strokeStyle = "#1a1916"; ctx.lineWidth = 1.4; ctx.stroke();
        }
      });
    });

    if (layerOn("showBoundaries", true)) {
      function strokePolys(features, colour, lw, dash) {
        ctx.strokeStyle = colour; ctx.lineWidth = lw; ctx.setLineDash(dash || []);
        features.forEach(function (f) {
          ringsOf(f.geometry).forEach(function (ring) {
            ctx.beginPath();
            ring.forEach(function (pt, i) {
              var s = toScreen(pt[0], pt[1]);
              if (i === 0) ctx.moveTo(s[0], s[1]); else ctx.lineTo(s[0], s[1]);
            });
            ctx.closePath(); ctx.stroke();
          });
        });
        ctx.setLineDash([]);
      }
      strokePolys(byLayer("study_boundary"), "#0f6b63", 1.6, [7, 4]);
      strokePolys(byLayer("pooling_boundary"), "#1a1916", 1.8, []);
    }
    updateScaleBar(width);
    updateHeatLegend(minP, maxP);
    syncSatellite();
  }

  function updateScaleBar(width) {
    // fit.scale is px per degree of latitude; 1 degree of latitude is 110540 m.
    var step = (state.fit.scale * state.view.k) / 110540; // px per metre
    var steps = [10, 20, 50, 100, 200, 500, 1000];
    var chosen = 100;
    for (var i = 0; i < steps.length; i++) {
      if (steps[i] * step <= 110) chosen = steps[i];
    }
    $("scaleBarLine").style.width = Math.round(chosen * step) + "px";
    $("scaleBarLabel").textContent = chosen + " m";
  }

  function updateHeatLegend(minP, maxP) {
    var legend = $("heatLegend");
    if (!state.soldById.size) { legend.hidden = true; return; }
    legend.hidden = false;
    $("heatMin").textContent = "NPR " + fmtShort(minP) + "/m²";
    $("heatMax").textContent = "NPR " + fmtShort(maxP) + "/m²";
  }

  function drawHistogram() {
    var c = $("histCanvas");
    if (!c) return;
    var ctx = c.getContext("2d");
    var W = c.width, H = c.height;
    ctx.clearRect(0, 0, W, H);
    $("histRound").textContent = state.round;
    var prices = [];
    state.soldById.forEach(function (r) { prices.push(r.price_per_m2); });
    ctx.font = "11px system-ui, sans-serif";
    ctx.fillStyle = "#5b564c";
    if (!prices.length) {
      ctx.fillText("No sales yet — press Play or Step round.", 12, 24);
      return;
    }
    var min = Math.min.apply(null, prices), max = Math.max.apply(null, prices);
    var bins = 10, counts = new Array(bins).fill(0);
    prices.forEach(function (p) {
      var idx = max > min ? Math.min(bins - 1, Math.floor(((p - min) / (max - min)) * bins)) : 0;
      counts[idx]++;
    });
    var padL = 44, padB = 26, padT = 12;
    var plotW = W - padL - 12, plotH = H - padT - padB;
    var peak = Math.max.apply(null, counts);
    ctx.strokeStyle = "#d3cfc5"; ctx.beginPath();
    ctx.moveTo(padL, padT); ctx.lineTo(padL, padT + plotH); ctx.lineTo(padL + plotW, padT + plotH); ctx.stroke();
    var bw = plotW / bins;
    ctx.fillStyle = "#0f6b63";
    counts.forEach(function (n, i) {
      var h = peak ? (n / peak) * plotH : 0;
      ctx.fillRect(padL + i * bw + 1, padT + plotH - h, bw - 2, h);
    });
    ctx.fillStyle = "#5b564c";
    ctx.fillText(fmtShort(min), padL, H - 8);
    var maxText = fmtShort(max) + " NPR/m²";
    ctx.fillText(maxText, padL + plotW - ctx.measureText(maxText).width, H - 8);
    ctx.fillText(String(peak), 10, padT + 4);
  }

  function renderRoundsTable() {
    var body = $("roundsBody");
    if (!state.history.size) {
      body.innerHTML = '<tr><td colspan="4">No rounds run yet — press Play or Step.</td></tr>';
      return;
    }
    var html = "";
    var prevSold = 0;
    Array.from(state.history.keys()).sort(function (a, b) { return a - b; }).forEach(function (r) {
      var row = state.history.get(r);
      html += "<tr><td>" + r + "</td><td>" + row.sold + "</td><td>+" + (row.sold - prevSold) +
        "</td><td>" + (row.median == null ? "–" : fmtNpr(row.median)) + "</td></tr>";
      prevSold = row.sold;
    });
    body.innerHTML = html;
  }

  /* ---------------- run control ---------------- */
  function seedValue() {
    var v = parseInt($("liveSeed").value, 10);
    if (!Number.isInteger(v) || v < 0 || v > 2147483647) {
      showFailure("Seed must be a whole number from 0 to 2147483647.");
      return null;
    }
    return v;
  }

  function setBusy(busy) {
    state.busy = busy;
    ["playBtn", "stepBtn", "resetBtn", "simSpeedSel", "liveSeed", "scopeEntire", "scopeKhusibu"].forEach(function (id) {
      var el = $(id);
      if (el) el.disabled = busy;
    });
    document.querySelectorAll("#caseList .case").forEach(function (el) { el.disabled = busy; });
    if (!state.playing) $("playBtn").innerHTML = PLAY_SVG;
  }

  function stopPlay() {
    state.playing = false;
    if (state.timer) { clearTimeout(state.timer); state.timer = null; }
    $("playBtn").innerHTML = PLAY_SVG;
    $("playBtn").setAttribute("aria-label", "Play");
    setRunState();
  }

  function requestStep(targetRound) {
    var seed = seedValue();
    if (seed === null || state.busy) return Promise.resolve(false);
    setBusy(true);
    hideFailure();
    return apiFetch("/api/khusibu/step", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seed: seed, scenario: state.scenario, scope: state.scope, round: targetRound }),
    }).then(function (data) {
      state.soldById = new Map();
      (data.sold || []).forEach(function (row) { state.soldById.set(row.plot_id, row); });
      state.round = data.round;
      state.history.set(data.round, { sold: data.sold_count, median: data.median_sold_price_per_m2 });
      renderRoundsTable();
      draw();
      updateStats(data.median_sold_price_per_m2);
      return true;
    }).catch(function (err) {
      stopPlay();
      showFailure("Live simulation unavailable: " + err.message);
      return false;
    }).finally(function () {
      setBusy(false);
      if (state.playing) $("playBtn").innerHTML = PAUSE_SVG;
      setRunState();
    });
  }

  function scheduleNext() {
    if (!state.playing) return;
    var delay = Math.round(950 / parseFloat($("simSpeedSel").value || "1"));
    state.timer = setTimeout(function () {
      if (!state.playing) return;
      if (state.round >= ROUNDS_MAX) { stopPlay(); return; }
      requestStep(state.round + 1).then(function (ok) {
        if (ok && state.playing && state.round < ROUNDS_MAX) scheduleNext();
        else stopPlay();
      });
    }, delay);
  }

  function startPlay() {
    state.playing = true;
    $("playBtn").innerHTML = PAUSE_SVG;
    $("playBtn").setAttribute("aria-label", "Pause");
    setRunState();
    if (state.round >= ROUNDS_MAX) {
      requestStep(1).then(function (ok) { if (ok) scheduleNext(); else stopPlay(); });
    } else {
      scheduleNext();
    }
  }

  function resetRun() {
    stopPlay();
    state.soldById = new Map();
    state.history = new Map();
    state.round = 0;
    state.pinnedId = null;
    hideTooltip();
    renderRoundsTable();
    draw();
    updateStats(null);
  }

  function downloadCsv() {
    if (!state.soldById.size) {
      showFailure("Run the simulation first — there are no sold plots to download yet.");
      return;
    }
    var rows = [["plot_id", "price_npr_m2", "sale_round", "area_m2", "road_width_m", "corner", "dist_river_m", "khusibu"]];
    var byId = {};
    state.plots.forEach(function (f) { byId[f.properties.plot_id] = f.properties; });
    Array.from(state.soldById.values()).sort(function (a, b) { return a.plot_id < b.plot_id ? -1 : 1; }).forEach(function (r) {
      var p = byId[r.plot_id] || {};
      rows.push([r.plot_id, r.price_per_m2, r.round, p.area_m2 || "", p.road_width_m || "", p.corner || "", p.dist_river_m == null ? "" : p.dist_river_m, p.khusibu || ""]);
    });
    var csv = rows.map(function (r) { return r.join(","); }).join("\n") + "\n";
    var blob = new Blob([csv], { type: "text/csv" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "khusibu-sold-" + state.scenario + "-" + state.scope + "-round" + state.round + ".csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
  }

  /* ---------------- cases / scope / legend ---------------- */
  function buildCases() {
    var list = $("caseList");
    list.innerHTML = "";
    (state.meta.scenarios || []).forEach(function (s, i) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "case" + (s.name === state.scenario ? " active" : "");
      btn.setAttribute("aria-pressed", s.name === state.scenario ? "true" : "false");
      btn.dataset.scenario = s.name;
      btn.innerHTML = '<span class="no" aria-hidden="true">' + String(i + 1).padStart(2, "0") + '</span>' +
        '<span class="ct"><b>' + s.label + "</b></span>";
      btn.addEventListener("click", function () { selectScenario(s.name); });
      list.appendChild(btn);
    });
    $("caseBrief").textContent = BRIEFS[state.scenario] || "";
  }

  function selectScenario(name) {
    if (state.busy) return;
    state.scenario = name;
    document.querySelectorAll("#caseList .case").forEach(function (el) {
      var on = el.dataset.scenario === name;
      el.classList.toggle("active", on);
      el.setAttribute("aria-pressed", on ? "true" : "false");
    });
    $("caseBrief").textContent = BRIEFS[name] || "";
    resetRun();
  }

  function selectScope(scope) {
    if (state.busy || state.scope === scope) return;
    state.scope = scope;
    $("scopeEntire").classList.toggle("active", scope === "entire");
    $("scopeEntire").setAttribute("aria-pressed", scope === "entire" ? "true" : "false");
    $("scopeKhusibu").classList.toggle("active", scope === "khusibu");
    $("scopeKhusibu").setAttribute("aria-pressed", scope === "khusibu" ? "true" : "false");
    resetRun();
  }

  function buildLegend() {
    var rows = [
      { dot: "#0f6b63", name: "Buyer", sub: "budget · preferences · max price" },
      { dot: "#1a1916", name: "Seller", sub: "minimum price · concession" },
      { dot: "#68818a", name: "Broker", sub: "noisy quotes between sides" },
    ];
    $("legend").innerHTML = rows.map(function (r) {
      return '<div class="legendRow" role="listitem"><span class="dot" style="background:' + r.dot + '"></span>' +
        '<span class="nm">' + r.name + "<small>" + r.sub + "</small></span>" +
        '<span class="n">–</span><span class="n">–</span><span class="n">–</span></div>';
    }).join("");
    var broker = document.querySelectorAll("#legend .legendRow")[2];
    if (broker) {
      broker.children[2].textContent = "1 active";
      broker.children[3].textContent = "—";
      broker.children[4].textContent = "noisy";
    }
  }

  /* ---------------- tooltip / hit testing ---------------- */
  var tooltip = $("tooltip");
  function hideTooltip() { tooltip.hidden = true; }
  function showTooltip(plotId, clientX, clientY) {
    var f = state.plots.find(function (p) { return p.properties.plot_id === plotId; });
    if (!f) { hideTooltip(); return; }
    var p = f.properties;
    var sold = state.soldById.get(plotId);
    tooltip.innerHTML =
      "<b>" + plotId + "</b> · " + (p.khusibu === "yes" ? "Khusibu" : "Nayabazar (other)") +
      "<br>Area " + Math.round(p.area_m2) + " m² · Road " + p.road_width_m + " m · " +
      (p.corner === "yes" ? "Corner" : "Mid-block") +
      "<br>River " + (p.dist_river_m == null ? "–" : Math.round(p.dist_river_m) + " m") +
      "<br>" + (sold
        ? "Sold round " + sold.round + " at NPR " + fmtNpr(sold.price_per_m2) + "/m² (SYNTHETIC)"
        : "Unsold · ref NPR " + fmtNpr(p.ref_price_npr_m2) + "/m² (SYNTHETIC)");
    tooltip.hidden = false;
    var rect = stage.getBoundingClientRect();
    var x = Math.min(clientX - rect.left + 14, rect.width - 290);
    var y = Math.min(clientY - rect.top + 14, rect.height - 110);
    tooltip.style.left = Math.max(8, x) + "px";
    tooltip.style.top = Math.max(8, y) + "px";
  }
  function plotBbox(f) {
    if (!f._bbox) f._bbox = geomBbox(f.geometry);
    return f._bbox;
  }
  function pickPlot(lon, lat) {
    for (var i = 0; i < state.plots.length; i++) {
      var f = state.plots[i];
      var b = plotBbox(f);
      if (lon < b[0] || lon > b[2] || lat < b[1] || lat > b[3]) continue;
      var rings = ringsOf(f.geometry);
      for (var r = 0; r < rings.length; r++) {
        if (pointInRing(lon, lat, rings[r])) return f.properties.plot_id;
      }
    }
    return null;
  }
  function canvasPos(ev) {
    var rect = canvas.getBoundingClientRect();
    return [ev.clientX - rect.left, ev.clientY - rect.top];
  }

  /* ---------------- pan / zoom / keys ---------------- */
  var pointers = new Map();
  var pinchDist = 0;
  canvas.addEventListener("pointerdown", function (ev) {
    canvas.setPointerCapture(ev.pointerId);
    pointers.set(ev.pointerId, canvasPos(ev));
    if (pointers.size === 2) {
      var pts = Array.from(pointers.values());
      pinchDist = Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]);
    }
  });
  canvas.addEventListener("pointermove", function (ev) {
    var pos = canvasPos(ev);
    if (pointers.has(ev.pointerId)) {
      var prev = pointers.get(ev.pointerId);
      pointers.set(ev.pointerId, pos);
      if (pointers.size === 1) {
        state.view.x += pos[0] - prev[0];
        state.view.y += pos[1] - prev[1];
        draw();
      } else if (pointers.size === 2) {
        var pts = Array.from(pointers.values());
        var d = Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]);
        if (pinchDist > 0 && d > 0) {
          zoomAt((pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2, d / pinchDist);
        }
        pinchDist = d;
      }
      return;
    }
    if (state.pinnedId) return;
    var ll = toLonLat(pos[0], pos[1]);
    var id = pickPlot(ll[0], ll[1]);
    state.hoverId = id;
    if (id) showTooltip(id, ev.clientX, ev.clientY); else hideTooltip();
    draw();
  });
  function endPointer(ev) {
    var wasDrag = pointers.size > 0;
    pointers.delete(ev.pointerId);
    pinchDist = 0;
    if (wasDrag && pointers.size === 0 && ev.type === "pointerup") {
      var pos = canvasPos(ev);
      var ll = toLonLat(pos[0], pos[1]);
      var id = pickPlot(ll[0], ll[1]);
      state.pinnedId = state.pinnedId === id ? null : id;
      if (id) showTooltip(id, ev.clientX, ev.clientY); else hideTooltip();
      draw();
    }
  }
  canvas.addEventListener("pointerup", endPointer);
  canvas.addEventListener("pointercancel", endPointer);
  canvas.addEventListener("pointerleave", function () {
    if (!state.pinnedId) hideTooltip();
    state.hoverId = null;
  });
  function zoomAt(px, py, factor) {
    var oldK = state.view.k;
    var newK = Math.max(0.7, Math.min(14, oldK * factor));
    if (newK === oldK) return;
    state.view.x = px - ((px - state.view.x) * newK) / oldK;
    state.view.y = py - ((py - state.view.y) * newK) / oldK;
    state.view.k = newK;
    draw();
  }
  canvas.addEventListener("wheel", function (ev) {
    ev.preventDefault();
    var pos = canvasPos(ev);
    zoomAt(pos[0], pos[1], ev.deltaY < 0 ? 1.15 : 1 / 1.15);
  }, { passive: false });
  canvas.addEventListener("dblclick", function () {
    state.view = { k: 1, x: 0, y: 0 };
    draw();
  });
  canvas.addEventListener("keydown", function (ev) {
    var step = 64;
    if (ev.key === "ArrowLeft" || ev.key === "a" || ev.key === "A") { state.view.x += step; }
    else if (ev.key === "ArrowRight" || ev.key === "d" || ev.key === "D") { state.view.x -= step; }
    else if (ev.key === "ArrowUp" || ev.key === "w" || ev.key === "W") { state.view.y += step; }
    else if (ev.key === "ArrowDown" || ev.key === "s" || ev.key === "S") { state.view.y -= step; }
    else if (ev.key === "+" || ev.key === "=") { zoomAt(canvas.clientWidth / 2, canvas.clientHeight / 2, 1.2); }
    else if (ev.key === "-" || ev.key === "_") { zoomAt(canvas.clientWidth / 2, canvas.clientHeight / 2, 1 / 1.2); }
    else if (ev.key === "r" || ev.key === "R") { state.view = { k: 1, x: 0, y: 0 }; }
    else return;
    ev.preventDefault();
    draw();
  });

  /* ---------------- wiring ---------------- */
  $("playBtn").addEventListener("click", function () {
    if (state.playing) { stopPlay(); return; }
    if (seedValue() === null) return;
    startPlay();
  });
  $("stepBtn").addEventListener("click", function () {
    stopPlay();
    closePops();
    if (state.round >= ROUNDS_MAX) { showFailure("Already at round " + ROUNDS_MAX + " — press Reset or Replay to run again."); return; }
    requestStep(state.round + 1);
  });
  $("resetBtn").addEventListener("click", resetRun);
  $("resetViewBtn").addEventListener("click", function () {
    state.view = { k: 1, x: 0, y: 0 };
    draw();
    closePops();
  });
  $("exportBtn").addEventListener("click", function () { closePops(); downloadCsv(); });
  $("anExport").addEventListener("click", downloadCsv);
  $("scopeEntire").addEventListener("click", function () { selectScope("entire"); });
  $("scopeKhusibu").addEventListener("click", function () { selectScope("khusibu"); });
  $("liveSeed").addEventListener("change", resetRun);
  ["showRoads", "showRiver", "showBoundaries", "showHeat"].forEach(function (id) {
    $(id).addEventListener("change", draw);
  });

  function closePops() {
    $("togglesGroup").hidden = true;
    $("moreMenu").hidden = true;
    $("layersBtn").setAttribute("aria-expanded", "false");
    $("moreBtn").setAttribute("aria-expanded", "false");
  }
  $("layersBtn").addEventListener("click", function () {
    var open = $("togglesGroup").hidden;
    closePops();
    $("togglesGroup").hidden = !open;
    $("layersBtn").setAttribute("aria-expanded", open ? "true" : "false");
  });
  $("moreBtn").addEventListener("click", function () {
    var open = $("moreMenu").hidden;
    closePops();
    $("moreMenu").hidden = !open;
    $("moreBtn").setAttribute("aria-expanded", open ? "true" : "false");
  });
  document.addEventListener("click", function (ev) {
    var dock = document.querySelector(".dock");
    if (dock && !dock.contains(ev.target)) closePops();
  });
  document.addEventListener("keydown", function (ev) {
    var tag = (ev.target && ev.target.tagName) || "";
    var inField = tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA";
    if (ev.key === "Escape") {
      closePops();
      state.pinnedId = null;
      hideTooltip();
      draw();
      return;
    }
    if (inField || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === " " || ev.key === "p" || ev.key === "P") {
      if (tag === "BUTTON") return; // let focused buttons use Space themselves
      ev.preventDefault();
      if (state.playing) stopPlay();
      else if (seedValue() !== null) startPlay();
    }
  });

  function showView(name) {
    var map = name === "map";
    $("tabMap").setAttribute("aria-selected", map ? "true" : "false");
    $("tabCharts").setAttribute("aria-selected", map ? "false" : "true");
    // Toggle the whole stage row (map + satellite pane) against the charts:
    // the charts pane is a flex sibling of the stage row, so it gets the
    // stage's height and scrolls internally instead of pushing the dock out.
    $("stageRow").hidden = !map;
    $("chartsPane").hidden = map;
    if (map) {
      requestAnimationFrame(function () {
        draw();
        if (state.viewMode === "3d") startLoop();
      });
    } else {
      stopLoop();
      if (isSplit()) closeSatPane();
      drawHistogram();
    }
  }
  $("tabMap").addEventListener("click", function () { showView("map"); });
  $("tabCharts").addEventListener("click", function () { showView("charts"); });

  /* Mobile bottom sheet: tap cycles peek -> half -> full; drag snaps by direction. */
  var sidebar = $("sidebar");
  var handle = $("sheetHandle");
  function cycleSheet() {
    var cur = sidebar.dataset.sheet || "peek";
    var next = cur === "peek" ? "half" : cur === "half" ? "full" : "peek";
    sidebar.dataset.sheet = next;
    handle.setAttribute("aria-expanded", next === "peek" ? "false" : "true");
    setTimeout(draw, 240);
  }
  handle.addEventListener("click", cycleSheet);
  var dragStartY = null;
  handle.addEventListener("pointerdown", function (ev) {
    dragStartY = ev.clientY;
    handle.setPointerCapture(ev.pointerId);
  });
  handle.addEventListener("pointerup", function (ev) {
    if (dragStartY == null) return;
    var dy = ev.clientY - dragStartY;
    dragStartY = null;
    var cur = sidebar.dataset.sheet || "peek";
    var next = cur;
    if (dy < -60) next = cur === "peek" ? "half" : "full";
    else if (dy > 60) next = cur === "full" ? "half" : "peek";
    if (next !== cur) {
      sidebar.dataset.sheet = next;
      handle.setAttribute("aria-expanded", next === "peek" ? "false" : "true");
      setTimeout(draw, 240);
    }
  });

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () {
      if (state.viewMode === "3d") resizeThree();
      draw();
    }, 120);
  });

  /* ---------------- 3D view (mirrors Kapan) ----------------
     Merged prism buildings from the same footprints as the 2D map: one mesh
     for the site plots (vertex colours carry the sold-price heat), one for the
     surroundings, ribbon meshes for roads/river. Heights are illustrative
     (6 m, or 9 m over 140 m2 footprint) - no surveyed heights were supplied,
     exactly as the page data note states. Camera: damped orbit goals with
     Orbit/Plan/Block presets and Q/E tilt, like sim.js. */
  var three = {
    inited: false, failed: false, renderer: null, scene: null, camera: null,
    siteMesh: null, siteRanges: [], siteKinds: null, colourKey: "",
    raf: 0, origin: null, pointers: new Map(), pinchDist: 0, dragMoved: 0,
    cam: { theta: 0.72, phi: 0.94, radius: 1050, tx: 0, tz: 0, gTheta: 0.72, gPhi: 0.94, gRadius: 1050, gtx: 0, gtz: 0 },
    groups: {},
  };
  state.viewMode = initialViewMode();

  function initialViewMode() {
    try {
      var v = localStorage.getItem("khusibuViewMode");
      if (v === "2d" || v === "3d") return v;
    } catch (e) { /* private mode: no persistence */ }
    return typeof THREE !== "undefined" ? "3d" : "2d";
  }
  function lonLatToLocal3(lon, lat) {
    var o = three.origin;
    return [(lon - o[0]) * 111320 * Math.cos(o[1] * Math.PI / 180), -((lat - o[1]) * 110540)];
  }
  function localToLonLat3(x, z) {
    var o = three.origin;
    return [o[0] + x / (111320 * Math.cos(o[1] * Math.PI / 180)), o[1] + (-z) / 110540];
  }
  function hexRgb(hex) {
    return [parseInt(hex.slice(1, 3), 16) / 255, parseInt(hex.slice(3, 5), 16) / 255, parseInt(hex.slice(5, 7), 16) / 255];
  }
  function heatRgb(price, min, max) {
    var t = max > min ? (price - min) / (max - min) : 0.5;
    var lo = [216, 211, 200], hi = [15, 107, 99];
    return lo.map(function (v, i) { return (v + (hi[i] - v) * t) / 255; });
  }
  function decimateRing(pts) {
    if (pts.length <= 14) return pts;
    var step = Math.ceil(pts.length / 12);
    var out = [];
    for (var i = 0; i < pts.length - 1; i += step) out.push(pts[i]);
    if (out[out.length - 1] !== pts[pts.length - 2]) out.push(pts[pts.length - 2]);
    return out;
  }
  function pushTri(out, a, b, c, rgb, kind) {
    var ux = b[0] - a[0], uy = b[1] - a[1], uz = b[2] - a[2];
    var vx = c[0] - a[0], vy = c[1] - a[1], vz = c[2] - a[2];
    var nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    var len = Math.hypot(nx, ny, nz) || 1;
    [a, b, c].forEach(function (p) {
      out.pos.push(p[0], p[1], p[2]);
      out.nor.push(nx / len, ny / len, nz / len);
      out.col.push(rgb[0], rgb[1], rgb[2]);
      if (out.kinds) out.kinds.push(kind);
    });
  }
  function prismInto(out, ringLocal, height, roofRgb, wallRgb) {
    var pts = decimateRing(ringLocal.slice());
    if (pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) pts.pop();
    if (pts.length < 3) return;
    var signed = 0;
    for (var i = 0; i < pts.length; i++) {
      var a = pts[i], b = pts[(i + 1) % pts.length];
      signed += a[0] * b[1] - b[0] * a[1];
    }
    if (signed > 0) pts.reverse(); // clockwise in XZ -> upward roof normals
    var contour = pts.map(function (p) { return new THREE.Vector2(p[0], p[1]); });
    var tris = THREE.ShapeUtils.triangulateShape(contour, []);
    tris.forEach(function (t) {
      pushTri(out, [pts[t[0]][0], height, pts[t[0]][1]], [pts[t[1]][0], height, pts[t[1]][1]], [pts[t[2]][0], height, pts[t[2]][1]], roofRgb, 0);
    });
    for (var j = 0; j < pts.length; j++) {
      var p0 = pts[j], p1 = pts[(j + 1) % pts.length];
      pushTri(out, [p0[0], 0, p0[1]], [p1[0], 0, p1[1]], [p1[0], height, p1[1]], wallRgb, 1);
      pushTri(out, [p0[0], 0, p0[1]], [p1[0], height, p1[1]], [p0[0], height, p0[1]], wallRgb, 1);
    }
  }
  function ringAreaLocal(ring) {
    var s = 0;
    for (var i = 0; i < ring.length; i++) {
      var a = ring[i], b = ring[(i + 1) % ring.length];
      s += a[0] * b[1] - b[0] * a[1];
    }
    return Math.abs(s / 2);
  }
  function ribbonInto(out, lines, widthM, rgb, y) {
    lines.forEach(function (line) {
      for (var i = 0; i < line.length - 1; i++) {
        var a = lonLatToLocal3(line[i][0], line[i][1]);
        var b = lonLatToLocal3(line[i + 1][0], line[i + 1][1]);
        var dx = b[0] - a[0], dz = b[1] - a[1];
        var len = Math.hypot(dx, dz);
        if (!len) continue;
        var px = (-dz / len) * widthM / 2, pz = (dx / len) * widthM / 2;
        pushTri(out, [a[0] - px, y, a[1] - pz], [a[0] + px, y, a[1] + pz], [b[0] + px, y, b[1] + pz], rgb, 2);
        pushTri(out, [a[0] - px, y, a[1] - pz], [b[0] + px, y, b[1] + pz], [b[0] - px, y, b[1] - pz], rgb, 2);
      }
    });
  }
  function newArrays() { return { pos: [], nor: [], col: [], kinds: [] }; }
  function geometryFrom(out) {
    var g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(out.pos, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(out.nor, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(out.col, 3));
    return g;
  }
  function buildingHeight(area) { return area > 140 ? 9 : 6; }

  function initThree() {
    if (three.inited) return true;
    if (three.failed) return false;
    if (typeof THREE === "undefined") {
      three.failed = true;
      showFailure("3D view unavailable (Three.js could not load) — showing the 2D map.");
      setViewMode("2d");
      return false;
    }
    try {
      var host = $("gl3d");
      three.origin = [(state.bounds[0] + state.bounds[2]) / 2, (state.bounds[1] + state.bounds[3]) / 2];
      var renderer = new THREE.WebGLRenderer({ antialias: true });
      renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
      renderer.domElement.setAttribute("tabindex", "0");
      renderer.domElement.setAttribute("aria-label", "3D view of the Khusibu site. Drag to orbit, scroll to zoom, shift-drag to pan, Q and E tilt, 1 2 3 camera presets, R resets. Hover or tap a building plot to read its details.");
      host.appendChild(renderer.domElement);
      three.renderer = renderer;
      var scene = new THREE.Scene();
      scene.background = new THREE.Color("#f1efea");
      scene.fog = new THREE.Fog(0xf1efea, 2600, 7500);
      three.scene = scene;
      three.camera = new THREE.PerspectiveCamera(40, 1, 1, 9000);
      scene.add(new THREE.HemisphereLight(0xfff6e8, 0x8a8578, 0.95));
      var sun = new THREE.DirectionalLight(0xffffff, 0.75);
      sun.position.set(700, 1200, 450);
      scene.add(sun);
      three.groups = {
        surroundings: new THREE.Group(), roads: new THREE.Group(),
        river: new THREE.Group(), boundaries: new THREE.Group(),
      };
      Object.keys(three.groups).forEach(function (k) { scene.add(three.groups[k]); });

      var ground = new THREE.Mesh(
        new THREE.PlaneGeometry(6000, 6000),
        new THREE.MeshLambertMaterial({ color: "#f6f3ec" })
      );
      ground.rotation.x = -Math.PI / 2;
      ground.position.y = -0.08;
      scene.add(ground);

      var ribbonSpecs = [
        ["surrounding_roads", byLayer("surrounding_roads"), 3, "#d8d2c4", 0.04],
        ["local_roads", byLayer("local_roads"), 3, "#c9c2b2", 0.06],
        ["major_roads", byLayer("major_roads"), 7, "#b3ab9c", 0.06],
      ];
      ribbonSpecs.forEach(function (spec) {
        var out = newArrays();
        spec[1].forEach(function (f) { ribbonInto(out, linesOf(f.geometry), spec[2], hexRgb(spec[3]), spec[4]); });
        if (out.pos.length) {
          var mesh = new THREE.Mesh(geometryFrom(out), new THREE.MeshLambertMaterial({ vertexColors: true }));
          (spec[0] === "surrounding_roads" ? three.groups.surroundings : three.groups.roads).add(mesh);
        }
      });
      var riverOut = newArrays();
      byLayer("river").forEach(function (f) { ribbonInto(riverOut, linesOf(f.geometry), 12, hexRgb("#68818a"), 0.04); });
      if (riverOut.pos.length) {
        three.groups.river.add(new THREE.Mesh(geometryFrom(riverOut), new THREE.MeshLambertMaterial({ vertexColors: true })));
      }

      var surrOut = newArrays();
      byLayer("surroundings").forEach(function (f) {
        ringsOf(f.geometry).forEach(function (ringLonLat) {
          var local = ringLonLat.map(function (pt) { return lonLatToLocal3(pt[0], pt[1]); });
          prismInto(surrOut, local, buildingHeight(ringAreaLocal(local)), hexRgb("#ddd6c8"), hexRgb("#cfc9bb"));
        });
      });
      if (surrOut.pos.length) {
        three.groups.surroundings.add(new THREE.Mesh(
          geometryFrom(surrOut),
          new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide })
        ));
      }

      var siteOut = newArrays();
      three.ranges = [];
      state.plots.forEach(function (f) {
        var start = siteOut.pos.length / 3;
        var props = f.properties;
        ringsOf(f.geometry).forEach(function (ringLonLat) {
          var local = ringLonLat.map(function (pt) { return lonLatToLocal3(pt[0], pt[1]); });
          prismInto(siteOut, local, buildingHeight(props.area_m2 || 120), hexRgb("#ece8df"), hexRgb("#d8d3c8"));
        });
        three.ranges.push({ start: start, count: siteOut.pos.length / 3 - start });
      });
      var siteGeo = geometryFrom(siteOut);
      three.siteKinds = new Uint8Array(siteOut.kinds);
      three.siteMesh = new THREE.Mesh(
        siteGeo,
        new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide })
      );
      scene.add(three.siteMesh);

      function boundaryLine(features, colour, dashed) {
        features.forEach(function (f) {
          ringsOf(f.geometry).forEach(function (ring) {
            var pts = ring.map(function (pt) {
              var l = lonLatToLocal3(pt[0], pt[1]);
              return new THREE.Vector3(l[0], 0.5, l[1]);
            });
            var geo = new THREE.BufferGeometry().setFromPoints(pts);
            var mat = dashed
              ? new THREE.LineDashedMaterial({ color: colour, dashSize: 9, gapSize: 6 })
              : new THREE.LineBasicMaterial({ color: colour });
            var line = new THREE.Line(geo, mat);
            if (dashed) line.computeLineDistances();
            three.groups.boundaries.add(line);
          });
        });
      }
      boundaryLine(byLayer("pooling_boundary"), "#1a1916", false);
      boundaryLine(byLayer("study_boundary"), "#0f6b63", true);

      three.inited = true;
      bindThreeInput();
      resizeThree();
      applyLayerVisibility();
      return true;
    } catch (err) {
      three.failed = true;
      showFailure("3D view unavailable (" + (err && err.message ? err.message : err) + ") — showing the 2D map.");
      setViewMode("2d");
      return false;
    }
  }

  function resizeThree() {
    if (!three.renderer) return;
    var w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) return;
    three.renderer.setSize(w, h);
    three.camera.aspect = w / h;
    three.camera.updateProjectionMatrix();
  }

  function applyLayerVisibility() {
    if (!three.inited) return;
    three.groups.surroundings.visible = layerOn("showSurroundings", true);
    three.groups.roads.visible = layerOn("showRoads", true);
    three.groups.river.visible = layerOn("showRiver", true);
    three.groups.boundaries.visible = layerOn("showBoundaries", true);
    three.colourKey = "";
    recolourSite();
  }

  function recolourSite() {
    if (!three.inited || !three.siteMesh) return;
    var key = [state.round, state.scenario, state.scope, layerOn("showHeat", true) ? "heat" : "flat"].join("|");
    if (key === three.colourKey) return;
    three.colourKey = key;
    var prices = [];
    state.soldById.forEach(function (r) { prices.push(r.price_per_m2); });
    var minP = prices.length ? Math.min.apply(null, prices) : 0;
    var maxP = prices.length ? Math.max.apply(null, prices) : 1;
    var heatOn = layerOn("showHeat", true);
    var unsoldRoof = hexRgb("#ece8df");
    var attr = three.siteMesh.geometry.getAttribute("color");
    state.plots.forEach(function (f, idx) {
      var range = three.ranges[idx];
      if (!range) return;
      var sold = state.soldById.get(f.properties.plot_id);
      var roof = sold ? (heatOn ? heatRgb(sold.price_per_m2, minP, maxP) : hexRgb("#0f6b63")) : unsoldRoof;
      for (var v = range.start; v < range.start + range.count; v++) {
        var shade = three.siteKinds[v] === 1 ? 0.82 : 1.0;
        attr.setXYZ(v, roof[0] * shade, roof[1] * shade, roof[2] * shade);
      }
    });
    attr.needsUpdate = true;
  }

  function applyPreset(name) {
    var c = three.cam;
    document.querySelectorAll(".camPresets button").forEach(function (b) { b.classList.remove("active"); });
    var btn = $(name === "orbit" ? "viewOrbit" : name === "plan" ? "viewTop" : "viewStreet");
    if (btn) btn.classList.add("active");
    if (name === "orbit") { c.gTheta = 0.72; c.gPhi = 0.94; c.gRadius = 1050; }
    else if (name === "plan") { c.gTheta = 0.72; c.gPhi = 0.12; c.gRadius = 1500; }
    else { c.gTheta = 0.72; c.gPhi = 1.22; c.gRadius = 420; }
  }

  function startLoop() {
    if (!three.inited || three.raf) return;
    function tick() {
      three.raf = 0;
      if (state.viewMode !== "3d" || !$("chartsPane").hidden) return;
      var c = three.cam, a = 0.16;
      c.theta += (c.gTheta - c.theta) * a;
      c.phi += (c.gPhi - c.phi) * a;
      c.radius += (c.gRadius - c.radius) * a;
      c.tx += (c.gtx - c.tx) * a;
      c.tz += (c.gtz - c.tz) * a;
      var sp = Math.sin(c.phi);
      three.camera.position.set(
        c.tx + c.radius * sp * Math.sin(c.theta),
        c.radius * Math.cos(c.phi),
        c.tz + c.radius * sp * Math.cos(c.theta)
      );
      three.camera.lookAt(c.tx, 0, c.tz);
      three.renderer.render(three.scene, three.camera);
      syncSatellite();
      three.raf = requestAnimationFrame(tick);
    }
    three.raf = requestAnimationFrame(tick);
  }
  function stopLoop() {
    if (three.raf) { cancelAnimationFrame(three.raf); three.raf = 0; }
  }

  function frustumLonLatBounds() {
    if (!three.inited) return viewLonLatBounds();
    var raycaster = new THREE.Raycaster();
    var plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    var minLon = Infinity, minLat = Infinity, maxLon = -Infinity, maxLat = -Infinity;
    [[-1, -1], [1, -1], [-1, 1], [1, 1]].forEach(function (ndc) {
      raycaster.setFromCamera(new THREE.Vector2(ndc[0], ndc[1]), three.camera);
      var hit = new THREE.Vector3();
      if (raycaster.ray.intersectPlane(plane, hit)) {
        var ll = localToLonLat3(hit.x, hit.z);
        minLon = Math.min(minLon, ll[0]); maxLon = Math.max(maxLon, ll[0]);
        minLat = Math.min(minLat, ll[1]); maxLat = Math.max(maxLat, ll[1]);
      }
    });
    if (!isFinite(minLon)) return viewLonLatBounds();
    return [minLon, minLat, maxLon, maxLat];
  }

  function bindThreeInput() {
    var el = three.renderer.domElement;
    var pointers = three.pointers;
    function pos(ev) {
      var r = el.getBoundingClientRect();
      return [ev.clientX - r.left, ev.clientY - r.top];
    }
    el.addEventListener("contextmenu", function (ev) { ev.preventDefault(); });
    el.addEventListener("pointerdown", function (ev) {
      el.setPointerCapture(ev.pointerId);
      pointers.set(ev.pointerId, { p: pos(ev), pan: ev.shiftKey || ev.button === 2 });
      three.dragMoved = 0;
      if (pointers.size === 2) {
        var pts = Array.from(pointers.values()).map(function (v) { return v.p; });
        three.pinchDist = Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]);
      }
    });
    el.addEventListener("pointermove", function (ev) {
      var p = pos(ev);
      if (pointers.has(ev.pointerId)) {
        var entry = pointers.get(ev.pointerId);
        var dx = p[0] - entry.p[0], dy = p[1] - entry.p[1];
        three.dragMoved += Math.abs(dx) + Math.abs(dy);
        pointers.set(ev.pointerId, { p: p, pan: entry.pan });
        var c = three.cam;
        if (pointers.size === 2) {
          var pts = Array.from(pointers.values()).map(function (v) { return v.p; });
          var d = Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]);
          if (three.pinchDist > 0 && d > 0) c.gRadius = Math.max(120, Math.min(4000, c.gRadius * three.pinchDist / d));
          three.pinchDist = d;
        } else if (entry.pan) {
          var mPerPx = (2 * c.gRadius * Math.tan(THREE.MathUtils.degToRad(20))) / Math.max(1, el.clientHeight);
          var rx = Math.cos(c.gTheta), rz = -Math.sin(c.gTheta);
          var fx = -Math.sin(c.gTheta), fz = -Math.cos(c.gTheta);
          // Pan: the ground follows the drag, so the target moves opposite it
          // along the camera right/forward ground axes.
          c.gtx = clampPanTarget(c.gtx - (rx * dx + fx * dy) * mPerPx);
          c.gtz = clampPanTarget(c.gtz - (rz * dx + fz * dy) * mPerPx);
        } else {
          c.gTheta -= dx * 0.005;
          c.gPhi = Math.max(0.08, Math.min(1.45, c.gPhi - dy * 0.005));
        }
        document.querySelectorAll(".camPresets button").forEach(function (b) { b.classList.remove("active"); });
        return;
      }
      if (state.pinnedId) return;
      var ll = toLonLat(p[0], p[1]);
      // Pick by ground footprint (ray to y=0 plane via the 2D transform is
      // wrong in 3D; use the inverse orbit ground point instead).
      var ground = groundPointAt(p[0], p[1]);
      if (ground) {
        var id = pickPlot(ground[0], ground[1]);
        state.hoverId = id;
        if (id) showTooltip(id, ev.clientX, ev.clientY); else hideTooltip();
      }
    });
    function endPointer(ev) {
      var wasActive = pointers.has(ev.pointerId);
      var moved = three.dragMoved;
      pointers.delete(ev.pointerId);
      three.pinchDist = 0;
      if (wasActive && moved < 5 && ev.type === "pointerup") {
        var ground = groundPointAt.apply(null, pos(ev));
        var id = ground ? pickPlot(ground[0], ground[1]) : null;
        state.pinnedId = state.pinnedId === id ? null : id;
        if (id) showTooltip(id, ev.clientX, ev.clientY); else hideTooltip();
      }
    }
    el.addEventListener("pointerup", endPointer);
    el.addEventListener("pointercancel", endPointer);
    el.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      three.cam.gRadius = Math.max(120, Math.min(4000, three.cam.gRadius * Math.exp(ev.deltaY * 0.0011)));
    }, { passive: false });
    el.addEventListener("dblclick", function () { applyPreset("orbit"); });
    el.addEventListener("keydown", function (ev) {
      var c = three.cam;
      var key = ev.key;
      var panStep = Math.max(20, c.gRadius * 0.08);
      var rx = Math.cos(c.gTheta), rz = -Math.sin(c.gTheta);
      var fx = -Math.sin(c.gTheta), fz = -Math.cos(c.gTheta);
      if (key === "ArrowLeft" || key === "a" || key === "A") { c.gtx -= rx * panStep; c.gtz -= rz * panStep; }
      else if (key === "ArrowRight" || key === "d" || key === "D") { c.gtx += rx * panStep; c.gtz += rz * panStep; }
      else if (key === "ArrowUp" || key === "w" || key === "W") { c.gtx += fx * panStep; c.gtz += fz * panStep; }
      else if (key === "ArrowDown" || key === "s" || key === "S") { c.gtx -= fx * panStep; c.gtz -= fz * panStep; }
      else if (key === "q" || key === "Q") { c.gPhi = Math.max(0.08, c.gPhi - 0.08); }
      else if (key === "e" || key === "E") { c.gPhi = Math.min(1.45, c.gPhi + 0.08); }
      else if (key === "+" || key === "=") { c.gRadius = Math.max(120, c.gRadius / 1.2); }
      else if (key === "-" || key === "_") { c.gRadius = Math.min(4000, c.gRadius * 1.2); }
      else if (key === "r" || key === "R") { applyPreset("orbit"); return; }
      else if (key === "1") { applyPreset("orbit"); return; }
      else if (key === "2") { applyPreset("plan"); return; }
      else if (key === "3") { applyPreset("block"); return; }
      else return;
      ev.preventDefault();
      c.gtx = clampPanTarget(c.gtx);
      c.gtz = clampPanTarget(c.gtz);
    });
  }
  function clampPanTarget(v) { return Math.max(-1400, Math.min(1400, v)); }
  function groundPointAt(px, py) {
    if (!three.inited) return null;
    var rect = three.renderer.domElement.getBoundingClientRect();
    var ndc = new THREE.Vector2(((px / rect.width) * 2) - 1, -((py / rect.height) * 2) + 1);
    var raycaster = new THREE.Raycaster();
    raycaster.setFromCamera(ndc, three.camera);
    var hit = new THREE.Vector3();
    if (!raycaster.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), hit)) return null;
    return localToLonLat3(hit.x, hit.z);
  }

  function setViewMode(mode) {
    state.viewMode = mode;
    document.body.classList.toggle("view2d", mode === "2d");
    $("flat2d").hidden = mode === "3d";
    $("gl3d").hidden = mode !== "3d";
    $("view3dBtn").classList.toggle("active", mode === "3d");
    $("view3dBtn").setAttribute("aria-pressed", mode === "3d" ? "true" : "false");
    $("view2dBtn").classList.toggle("active", mode === "2d");
    $("view2dBtn").setAttribute("aria-pressed", mode === "2d" ? "true" : "false");
    try { localStorage.setItem("khusibuViewMode", mode); } catch (e) { /* private mode */ }
    if (mode === "3d") {
      if (initThree()) {
        resizeThree();
        recolourSite();
        startLoop();
      }
    } else {
      stopLoop();
      draw();
    }
  }
  $("view3dBtn").addEventListener("click", function () { setViewMode("3d"); });
  $("view2dBtn").addEventListener("click", function () { setViewMode("2d"); });
  $("viewOrbit").addEventListener("click", function () { applyPreset("orbit"); });
  $("viewTop").addEventListener("click", function () { applyPreset("plan"); });
  $("viewStreet").addEventListener("click", function () { applyPreset("block"); });
  $("tiltUpBtn").addEventListener("click", function () { three.cam.gPhi = Math.max(0.08, three.cam.gPhi - 0.12); });
  $("tiltDownBtn").addEventListener("click", function () { three.cam.gPhi = Math.min(1.45, three.cam.gPhi + 0.12); });
  $("camBtn").addEventListener("click", function () {
    var open = document.body.classList.toggle("cam-open");
    $("camBtn").setAttribute("aria-expanded", open ? "true" : "false");
  });
  $("resetViewBtn").addEventListener("click", function () {
    if (state.viewMode === "3d") applyPreset("orbit");
    else { state.view = { k: 1, x: 0, y: 0 }; draw(); }
  });

  /* ---------------- satellite: mini-map + 3D Earth split pane ----------------
     Mirrors the Kapan viewer: one Cesium viewer (Esri imagery, z<=19) is moved
     between the inset and the split pane, lazy-loaded, and synced north-up to
     this 2D map's centre and visible ground width every draw. Sources cycle
     3D Earth -> Google 2D (keyless embed) -> Esri canvas tiles. */
  var TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
  var satSource = "3d";
  var cesiumViewer = null, cesiumLoading = null, cesiumSizeKey = "", cesiumFailed = false;
  var tileCache = new Map();
  var satGoogleKey = "", satGoogleTimer = null;
  var miniOpen = true;

  function isSplit() { return document.body.classList.contains("splitView"); }
  function viewLonLatBounds() {
    var w = stage.clientWidth || 1, h = stage.clientHeight || 1;
    var c1 = toLonLat(0, 0), c2 = toLonLat(w, h);
    return [Math.min(c1[0], c2[0]), Math.min(c1[1], c2[1]), Math.max(c1[0], c2[0]), Math.max(c1[1], c2[1])];
  }
  function centreLonLat() {
    var b = viewLonLatBounds();
    return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
  }
  function groundWidthM() {
    var b = viewLonLatBounds();
    var midLat = (b[1] + b[3]) / 2;
    return Math.hypot((b[2] - b[0]) * 111320 * Math.cos(midLat * Math.PI / 180), (b[3] - b[1]) * 110540);
  }
  function lonLatToWorldPx(lon, lat, z) {
    var n = Math.pow(2, z);
    var x = ((lon + 180) / 360) * n * 256;
    var latRad = lat * Math.PI / 180;
    var y = (1 - Math.log(Math.tan(latRad) + 1 / Math.cos(latRad)) / Math.PI) / 2 * n * 256;
    return [x, y];
  }
  function drawSatTiles(ctx, W, H, frustum) {
    var centre = centreLonLat();
    var gw = groundWidthM();
    if (!gw || !isFinite(gw) || !W || !H) return;
    var mpp = gw / Math.max(1, W);
    var cosLat = Math.cos(centre[1] * Math.PI / 180);
    var z = Math.max(3, Math.min(19, Math.floor(Math.log2(156543.03392 * cosLat / Math.max(1e-9, mpp)))));
    var n = Math.pow(2, z);
    var mppZ = 156543.03392 * cosLat / n;
    var ratio = mppZ / mpp;
    var tileScreen = 256 * ratio;
    var cw = lonLatToWorldPx(centre[0], centre[1], z);
    var tx0 = Math.floor((cw[0] - (W / 2) / ratio) / 256);
    var tx1 = Math.floor((cw[0] + (W / 2) / ratio) / 256);
    var ty0 = Math.floor((cw[1] - (H / 2) / ratio) / 256);
    var ty1 = Math.floor((cw[1] + (H / 2) / ratio) / 256);
    for (var tx = tx0; tx <= tx1; tx++) {
      for (var ty = ty0; ty <= ty1; ty++) {
        if (ty < 0 || ty >= n) continue;
        var wrappedX = ((tx % n) + n) % n;
        var key = z + "/" + wrappedX + "/" + ty;
        var img = tileCache.get(key);
        if (!img) {
          img = new Image();
          img.src = TILE_URL.replace("{z}", z).replace("{y}", ty).replace("{x}", wrappedX);
          img.addEventListener("load", function () { drawSatelliteSurfaces(); });
          tileCache.set(key, img);
          if (tileCache.size > 240) tileCache.delete(tileCache.keys().next().value);
        }
        if (img.complete && img.naturalWidth) {
          ctx.drawImage(img, W / 2 + (tx * 256 - cw[0]) * ratio, H / 2 + (ty * 256 - cw[1]) * ratio, tileScreen, tileScreen);
        }
      }
    }
    if (frustum) {
      function toSatPx(lon, lat) {
        var w = lonLatToWorldPx(lon, lat, z);
        return [W / 2 + (w[0] - cw[0]) * ratio, H / 2 + (w[1] - cw[1]) * ratio];
      }
      var p1 = toSatPx(frustum[0], frustum[3]);
      var p2 = toSatPx(frustum[2], frustum[1]);
      ctx.strokeStyle = "rgba(255,255,255,0.9)";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(p1[0], p1[1], p2[0] - p1[0], p2[1] - p1[1]);
      ctx.beginPath();
      ctx.moveTo(W / 2 - 8, H / 2); ctx.lineTo(W / 2 + 8, H / 2);
      ctx.moveTo(W / 2, H / 2 - 8); ctx.lineTo(W / 2, H / 2 + 8);
      ctx.stroke();
    }
  }
  function sizeSatCanvas(c) {
    var w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return null;
    var dpr = window.devicePixelRatio || 1;
    var targetW = Math.round(w * dpr), targetH = Math.round(h * dpr);
    if (c.width !== targetW || c.height !== targetH) { c.width = targetW; c.height = targetH; }
    var ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx: ctx, w: w, h: h };
  }
  function syncSatGoogle() {
    if (satSource !== "google" || !isSplit()) return;
    var frame = $("satGoogle");
    var c = centreLonLat();
    var mpp = groundWidthM() / Math.max(1, stage.clientWidth || 1);
    var z = Math.max(12, Math.min(20, Math.round(Math.log2(156543.03392 * Math.cos(c[1] * Math.PI / 180) / Math.max(1e-9, mpp)))));
    var key = c[1].toFixed(4) + "," + c[0].toFixed(4) + "@" + z;
    if (key === satGoogleKey) return;
    satGoogleKey = key;
    var url = "https://maps.google.com/maps?q=" + c[1].toFixed(5) + "," + c[0].toFixed(5) + "&z=" + z + "&t=k&hl=en&output=embed";
    if (!frame.src) { frame.src = url; return; }
    clearTimeout(satGoogleTimer);
    satGoogleTimer = setTimeout(function () { frame.src = url; }, 450);
  }
  function initCesium() {
    var wrapEl = $("cesiumWrap");
    var viewer = new Cesium.Viewer(wrapEl, {
      animation: false, timeline: false, baseLayerPicker: false, geocoder: false,
      homeButton: false, sceneModePicker: false, navigationHelpButton: false,
      fullscreenButton: false, infoBox: false, selectionIndicator: false,
      imageryProvider: false,
    });
    viewer.imageryLayers.removeAll();
    viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
      url: TILE_URL, credit: "Esri, Maxar, Earthstar Geographics", maximumLevel: 19,
    }));
    viewer.scene.screenSpaceCameraController.enableInputs = false;
    viewer.scene.globe.enableLighting = false;
    viewer.scene.requestRenderMode = true;
    viewer.scene.maximumRenderTimeChange = Infinity;
    cesiumViewer = viewer;
    window.__cesiumViewer = viewer;
    return viewer;
  }
  function ensureCesium() {
    if (cesiumViewer) return Promise.resolve(cesiumViewer);
    if (cesiumLoading) return cesiumLoading;
    cesiumLoading = new Promise(function (resolve, reject) {
      function done() { try { resolve(initCesium()); } catch (e) { reject(e); } }
      if (window.Cesium) { done(); return; }
      window.CESIUM_BASE_URL = "https://cdn.jsdelivr.net/npm/cesium@1.128.0/Build/Cesium/";
      var s = document.createElement("script");
      s.src = "https://cdn.jsdelivr.net/npm/cesium@1.128.0/Build/Cesium/Cesium.js";
      s.onload = done;
      s.onerror = function () { reject(new Error("Cesium load failed")); };
      document.head.appendChild(s);
    });
    return cesiumLoading;
  }
  function kickCesium() {
    if (cesiumFailed || cesiumViewer) { if (cesiumViewer) syncCesium(); return; }
    ensureCesium().then(function () { mountCesiumHost(); syncCesium(); }).catch(function (err) {
      cesiumFailed = true;
      setSatSource("esri");
      showFailure("3D Earth could not load here (" + (err && err.message ? err.message : err) + ") — showing Esri satellite tiles instead.");
    });
  }
  function mountCesiumHost() {
    var wrapEl = $("cesiumWrap");
    if (!wrapEl) return;
    var wantMini = satSource === "3d" && miniOpen && !isSplit();
    var host = wantMini ? $("miniCesiumHost") : $("satPaneBody");
    if (host && wrapEl.parentElement !== host) {
      host.appendChild(wrapEl);
      cesiumSizeKey = "";
      if (cesiumViewer) { try { cesiumViewer.resize(); } catch (e) { /* ignore */ } }
    }
  }
  function syncCesium() {
    if (!cesiumViewer || satSource !== "3d" || !window.Cesium) return;
    if (!state.bounds) return; // kicked before the site finished loading; draw() will sync
    var wrapEl = $("cesiumWrap");
    var sizeKey = (wrapEl.clientWidth || 0) + "x" + (wrapEl.clientHeight || 0);
    if (sizeKey !== cesiumSizeKey) {
      cesiumSizeKey = sizeKey;
      // Cesium's resize() can leave the canvas at its 300x150 creation size
      // after the viewer moves between hosts (verified in isolation);
      // size the canvas explicitly to the container, then let Cesium resize.
      var cv = wrapEl.querySelector("canvas");
      if (cv && wrapEl.clientWidth && wrapEl.clientHeight) {
        var dpr = window.devicePixelRatio || 1;
        cv.width = Math.round(wrapEl.clientWidth * dpr);
        cv.height = Math.round(wrapEl.clientHeight * dpr);
        cv.style.width = "100%";
        cv.style.height = "100%";
      }
      try { cesiumViewer.resize(); } catch (e) { /* ignore */ }
    }
    if (state.viewMode === "3d" && three.inited) {
      var tc = three.cam;
      var target = localToLonLat3(tc.tx, tc.tz);
      var height3d = Math.max(30, tc.radius * Math.cos(tc.phi));
      cesiumViewer.camera.setView({
        destination: Cesium.Cartesian3.fromDegrees(target[0], target[1], height3d),
        orientation: { heading: -tc.theta, pitch: tc.phi - Math.PI / 2, roll: 0 },
      });
      cesiumViewer.scene.requestRender();
      return;
    }
    var c = centreLonLat();
    var aspect = Math.max(0.2, (wrapEl.clientWidth || 1) / Math.max(1, wrapEl.clientHeight || 1));
    var fovy = (cesiumViewer.camera.frustum && cesiumViewer.camera.frustum.fovy) || Math.PI / 3;
    var height = Math.max(30, groundWidthM() / (2 * Math.tan(fovy / 2) * aspect));
    cesiumViewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(c[0], c[1], height),
      orientation: { heading: 0, pitch: -Math.PI / 2, roll: 0 },
    });
    cesiumViewer.scene.requestRender();
  }
  function setSatAttr() {
    var text = satSource === "google"
      ? "Google satellite · as captured, not live — © Google"
      : satSource === "esri"
        ? "Satellite · follows your view · © Esri, Maxar, Earthstar Geographics — as captured, not live"
        : "3D Earth · Esri imagery · live sync · © Esri, Maxar, Earthstar Geographics";
    var attr = $("satPaneAttrText");
    if (attr) attr.textContent = text;
    var miniAttr = $("miniMapAttr");
    if (miniAttr) {
      miniAttr.textContent = satSource === "3d" ? text
        : "Satellite imagery © Esri, Maxar, Earthstar Geographics — as captured, not live";
    }
  }
  function setSatSource(src) {
    satSource = ["3d", "google", "esri"].indexOf(src) >= 0 ? src : "3d";
    $("cesiumWrap").hidden = satSource !== "3d";
    $("satCanvas").style.display = satSource === "3d" ? "none" : "block";
    $("satGoogle").hidden = satSource !== "google";
    var btn = $("satSourceBtn");
    var label = satSource === "3d" ? "3D Earth" : satSource === "google" ? "Google 2D" : "Esri";
    btn.textContent = label;
    btn.title = "Satellite source - click to switch";
    btn.setAttribute("aria-label", "Switch satellite source (currently " + label + ")");
    setSatAttr();
    mountCesiumHost();
    satGoogleKey = "";
    drawSatelliteSurfaces();
    if (satSource === "3d") kickCesium();
  }
  function drawSatelliteSurfaces() {
    if (!state.bounds) return;
    var cesiumInMini = satSource === "3d" && cesiumViewer && $("miniCesiumHost").contains($("cesiumWrap"));
    if (miniOpen && !cesiumInMini) {
      var m = sizeSatCanvas($("miniMap"));
      if (m) drawSatTiles(m.ctx, m.w, m.h, null);
    }
    if (isSplit()) {
      if (satSource === "3d") syncCesium();
      else if (satSource === "google") syncSatGoogle();
      else {
        var s = sizeSatCanvas($("satCanvas"));
        if (s) drawSatTiles(s.ctx, s.w, s.h, (state.viewMode === "3d" && three.inited) ? frustumLonLatBounds() : viewLonLatBounds());
      }
    } else if (satSource === "3d" && cesiumViewer && cesiumInMini) {
      syncCesium();
    }
  }
  function syncSatellite() {
    if (!state.bounds) return;
    drawSatelliteSurfaces();
  }
  function openSatPane() {
    document.body.classList.add("splitView");
    $("satPane").hidden = false;
    $("miniExpand").setAttribute("aria-expanded", "true");
    mountCesiumHost();
    if (satSource === "3d") kickCesium();
    requestAnimationFrame(function () { draw(); });
    setTimeout(function () { cesiumSizeKey = ""; syncCesium(); }, 350);
  }
  function closeSatPane() {
    document.body.classList.remove("splitView");
    $("satPane").hidden = true;
    $("miniExpand").setAttribute("aria-expanded", "false");
    mountCesiumHost();
    requestAnimationFrame(function () { draw(); });
  }
  $("satSourceBtn").addEventListener("click", function () {
    setSatSource(satSource === "3d" ? "google" : satSource === "google" ? "esri" : "3d");
  });
  $("satClose").addEventListener("click", closeSatPane);
  $("miniExpand").addEventListener("click", openSatPane);
  $("miniClose").addEventListener("click", function () {
    miniOpen = false;
    $("miniMapWrap").hidden = true;
    $("miniToggleBtn").setAttribute("aria-pressed", "false");
    mountCesiumHost();
  });
  $("miniToggleBtn").addEventListener("click", function () {
    miniOpen = !miniOpen;
    $("miniMapWrap").hidden = !miniOpen;
    $("miniToggleBtn").setAttribute("aria-pressed", miniOpen ? "true" : "false");
    mountCesiumHost();
    drawSatelliteSurfaces();
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && isSplit()) closeSatPane();
  });
  ["showSurroundings"].forEach(function (id) {
    var el = $(id);
    if (el) el.addEventListener("change", draw);
  });
  setSatSource("3d");

  /* ---------------- init ---------------- */
  function init() {
    if (state.meta) { draw(); return; }
    $("loading").hidden = false;
    Promise.all([
      apiFetch("/api/khusibu/meta"),
      apiFetch("/static/media/khusibu/site/site-plots.geojson"),
      apiFetch("/static/media/khusibu/site/site-context.geojson"),
    ]).then(function (results) {
      state.meta = results[0];
      state.plots = (results[1] && results[1].features) || [];
      state.context = (results[2] && results[2].features) || [];
      // Fit to the pooling site itself; surroundings are context beyond it.
      var siteContext = state.context.filter(function (f) {
        var layer = f.properties && f.properties.layer;
        return layer !== "surroundings" && layer !== "surrounding_roads";
      });
      state.bounds = coordsBounds(siteContext.concat(state.plots));
      ROUNDS_MAX = state.meta.rounds_max || 4;
      buildCases();
      buildLegend();
      draw();
      updateStats(null);
      setViewMode(initialViewMode());
      // Deferred like Kapan: the 3D Earth loads after first paint, not during it.
      setTimeout(function () { if (miniOpen && satSource === "3d") kickCesium(); }, 600);
    }).catch(function (err) {
      showFailure("Live simulation unavailable: " + err.message);
    }).finally(function () {
      $("loading").hidden = true;
    });
  }

  if ($("skipToView")) {
    $("skipToView").addEventListener("click", function () {
      canvas.focus();
    });
  }
  buildLegend();
  setRunState();
  init();
})();
