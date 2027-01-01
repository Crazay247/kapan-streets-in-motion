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
    $("stage").hidden = !map;
    $("chartsPane").hidden = map;
    if (map) draw(); else drawHistogram();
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
    resizeTimer = setTimeout(draw, 120);
  });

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
      state.bounds = coordsBounds(state.context.concat(state.plots));
      ROUNDS_MAX = state.meta.rounds_max || 4;
      buildCases();
      buildLegend();
      draw();
      updateStats(null);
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
