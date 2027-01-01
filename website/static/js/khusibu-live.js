/* Khusibu live simulation mode.
   Draws the actual site plots (building footprints as plot proxies) and steps
   the Mesa buyer/seller/broker market through the stateless
   /api/khusibu/step endpoint: every request carries seed + scenario + scope +
   round and the server replays deterministically, so the same seed always
   gives the same sales. All prices are SYNTHETIC priors (see the warning on
   the page); buyer competition is off by design. */
(function () {
  "use strict";
  var canvas = document.getElementById("liveCanvas");
  var wrap = document.getElementById("liveCanvasWrap");
  if (!canvas || !wrap) return;

  var els = {
    play: document.getElementById("livePlay"),
    step: document.getElementById("liveStep"),
    reset: document.getElementById("liveReset"),
    seed: document.getElementById("liveSeed"),
    scenario: document.getElementById("liveScenario"),
    scope: document.getElementById("liveScope"),
    status: document.getElementById("liveStatus"),
    stats: document.getElementById("liveStats"),
  };
  var ROUNDS_MAX = 4;
  var state = {
    inited: false,
    meta: null,
    plots: [],
    context: [],
    soldById: new Map(),
    round: 0,
    playing: false,
    timer: null,
    busy: false,
    bounds: null,
  };

  function setStatus(text) {
    if (els.status) els.status.textContent = text;
  }

  function scenarioLabel() {
    var opt = els.scenario && els.scenario.selectedOptions[0];
    return opt ? opt.textContent : els.scenario.value;
  }

  function plotCount() {
    if (!state.meta) return 0;
    return els.scope.value === "khusibu" ? state.meta.scopes.khusibu : state.meta.scopes.entire;
  }

  function updateStats(median) {
    var sold = state.soldById.size;
    var text =
      "Round " + state.round + " of " + ROUNDS_MAX +
      " · Sold " + sold + " of " + plotCount() +
      (median != null ? " · Median sold NPR " + Math.round(median).toLocaleString("en-IN") + "/m²" : "") +
      " · " + scenarioLabel() + " · SYNTHETIC";
    if (els.stats) els.stats.textContent = text;
    canvas.setAttribute(
      "aria-label",
      "Khusibu live simulation map. " + text + ". Prices are synthetic priors, not observed values."
    );
  }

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

  function coordsBounds(features) {
    var minLon = Infinity, minLat = Infinity, maxLon = -Infinity, maxLat = -Infinity;
    function walk(c) {
      if (typeof c[0] === "number") {
        if (c[0] < minLon) minLon = c[0];
        if (c[0] > maxLon) maxLon = c[0];
        if (c[1] < minLat) minLat = c[1];
        if (c[1] > maxLat) maxLat = c[1];
      } else {
        c.forEach(walk);
      }
    }
    features.forEach(function (f) { if (f.geometry) walk(f.geometry.coordinates); });
    return [minLon, minLat, maxLon, maxLat];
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
    if (geometry.type === "MultiPolygon") {
      var out = [];
      geometry.coordinates.forEach(function (p) { out.push(p[0]); });
      return out;
    }
    return [];
  }

  function soldColour(price, min, max) {
    var t = max > min ? (price - min) / (max - min) : 0.5;
    var lo = [216, 211, 200], hi = [15, 107, 99];
    var rgb = lo.map(function (v, i) { return Math.round(v + (hi[i] - v) * t); });
    return "rgb(" + rgb.join(",") + ")";
  }

  function draw() {
    var width = wrap.clientWidth || 800;
    var height = Math.max(280, Math.min(520, Math.round(width * 0.62)));
    var dpr = window.devicePixelRatio || 1;
    canvas.style.height = height + "px";
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!state.bounds || !state.plots.length) {
      ctx.fillStyle = "#5b564c";
      ctx.font = "14px system-ui, sans-serif";
      ctx.fillText("Loading the site…", 16, 28);
      return;
    }
    var b = state.bounds;
    var midLat = (b[1] + b[3]) / 2;
    var lonScale = Math.cos(midLat * Math.PI / 180);
    var pad = 14;
    var spanX = Math.max(1e-9, (b[2] - b[0]) * lonScale);
    var spanY = Math.max(1e-9, b[3] - b[1]);
    var scale = Math.min((width - pad * 2) / spanX, (height - pad * 2) / spanY);
    var ox = pad + (width - pad * 2 - spanX * scale) / 2;
    var oy = pad + (height - pad * 2 - spanY * scale) / 2;
    function X(lon) { return ox + ((lon - b[0]) * lonScale) * scale; }
    function Y(lat) { return oy + ((b[3] - lat)) * scale; }

    function strokeLines(features, colour, lw, dash) {
      ctx.strokeStyle = colour;
      ctx.lineWidth = lw;
      ctx.setLineDash(dash || []);
      features.forEach(function (f) {
        linesOf(f.geometry).forEach(function (line) {
          ctx.beginPath();
          line.forEach(function (pt, i) {
            if (i === 0) ctx.moveTo(X(pt[0]), Y(pt[1])); else ctx.lineTo(X(pt[0]), Y(pt[1]));
          });
          ctx.stroke();
        });
      });
      ctx.setLineDash([]);
    }

    var context = state.context;
    function byLayer(name) {
      return context.filter(function (f) { return f.properties && f.properties.layer === name; });
    }
    strokeLines(byLayer("local_roads"), "#cfc9bb", 1);
    strokeLines(byLayer("major_roads"), "#a8a294", 1.6);
    strokeLines(byLayer("river"), "#68818a", 2);

    var minP = Infinity, maxP = -Infinity;
    state.soldById.forEach(function (row) {
      if (row.price_per_m2 < minP) minP = row.price_per_m2;
      if (row.price_per_m2 > maxP) maxP = row.price_per_m2;
    });

    state.plots.forEach(function (f) {
      var props = f.properties;
      var inScope = els.scope.value === "entire" || props.khusibu === "yes";
      ringsOf(f.geometry).forEach(function (ring) {
        ctx.beginPath();
        ring.forEach(function (pt, i) {
          if (i === 0) ctx.moveTo(X(pt[0]), Y(pt[1])); else ctx.lineTo(X(pt[0]), Y(pt[1]));
        });
        ctx.closePath();
        if (!inScope) {
          ctx.fillStyle = "rgba(251,250,247,0.35)";
        } else if (state.soldById.has(props.plot_id)) {
          ctx.fillStyle = soldColour(state.soldById.get(props.plot_id).price_per_m2, minP, maxP);
        } else {
          ctx.fillStyle = "#ece8df";
        }
        ctx.fill();
      });
    });

    // Boundaries last so they stay readable over the plots.
    function strokePolys(features, colour, lw, dash) {
      ctx.strokeStyle = colour;
      ctx.lineWidth = lw;
      ctx.setLineDash(dash || []);
      features.forEach(function (f) {
        ringsOf(f.geometry).forEach(function (ring) {
          ctx.beginPath();
          ring.forEach(function (pt, i) {
            if (i === 0) ctx.moveTo(X(pt[0]), Y(pt[1])); else ctx.lineTo(X(pt[0]), Y(pt[1]));
          });
          ctx.closePath();
          ctx.stroke();
        });
      });
      ctx.setLineDash([]);
    }
    strokePolys(byLayer("study_boundary"), "#0f6b63", 1.6, [7, 4]);
    strokePolys(byLayer("pooling_boundary"), "#1a1916", 1.8, []);
  }

  function setBusy(busy) {
    state.busy = busy;
    [els.play, els.step, els.reset, els.seed, els.scenario, els.scope].forEach(function (el) {
      if (el) el.disabled = busy;
    });
    if (els.play) els.play.textContent = state.playing ? "Pause" : "Play";
  }

  function stopPlay() {
    state.playing = false;
    if (state.timer) { clearTimeout(state.timer); state.timer = null; }
    if (els.play) els.play.textContent = "Play";
  }

  function seedsOk() {
    var v = parseInt(els.seed.value, 10);
    if (!Number.isInteger(v) || v < 0 || v > 2147483647) {
      setStatus("Seed must be a whole number from 0 to 2147483647.");
      return false;
    }
    return true;
  }

  function requestStep(targetRound) {
    if (state.busy || !seedsOk()) return Promise.resolve(false);
    setBusy(true);
    setStatus("Running round " + targetRound + "…");
    return apiFetch("/api/khusibu/step", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        seed: parseInt(els.seed.value, 10),
        scenario: els.scenario.value,
        scope: els.scope.value,
        round: targetRound,
      }),
    }).then(function (data) {
      state.soldById = new Map();
      (data.sold || []).forEach(function (row) { state.soldById.set(row.plot_id, row); });
      state.round = data.round;
      draw();
      updateStats(data.median_sold_price_per_m2);
      setStatus(
        "Round " + data.round + " complete — " + data.sold_count +
        " sold of " + data.plots + " plots (SYNTHETIC prices)."
      );
      return true;
    }).catch(function (err) {
      stopPlay();
      setStatus("Live simulation unavailable: " + err.message);
      return false;
    }).finally(function () {
      setBusy(false);
      if (els.play) els.play.textContent = state.playing ? "Pause" : "Play";
    });
  }

  function scheduleNext() {
    if (!state.playing) return;
    state.timer = setTimeout(function () {
      if (!state.playing) return;
      if (state.round >= ROUNDS_MAX) { stopPlay(); return; }
      requestStep(state.round + 1).then(function (ok) {
        if (ok && state.playing && state.round < ROUNDS_MAX) scheduleNext();
        else stopPlay();
      });
    }, 800);
  }

  function resetRun() {
    stopPlay();
    state.soldById = new Map();
    state.round = 0;
    draw();
    updateStats(null);
    setStatus("Reset — unsold. Press Play or Step to run the bargaining rounds.");
  }

  function init() {
    if (state.inited) { draw(); return; }
    state.inited = true;
    setStatus("Loading the Khusibu site…");
    Promise.all([
      apiFetch("/api/khusibu/meta"),
      apiFetch("/static/media/khusibu/site/site-plots.geojson"),
      apiFetch("/static/media/khusibu/site/site-context.geojson"),
    ]).then(function (results) {
      state.meta = results[0];
      state.plots = (results[1] && results[1].features) || [];
      state.context = (results[2] && results[2].features) || [];
      state.bounds = coordsBounds(state.context.concat(state.plots));
      var scenSel = els.scenario;
      scenSel.innerHTML = "";
      (state.meta.scenarios || []).forEach(function (s) {
        var opt = document.createElement("option");
        opt.value = s.name;
        opt.textContent = s.label;
        scenSel.appendChild(opt);
      });
      draw();
      updateStats(null);
      setStatus("Site loaded — synthetic prices on actual building footprints. Press Play to bargain.");
    }).catch(function (err) {
      setStatus("Live simulation unavailable: " + err.message);
    });
  }

  if (els.play) els.play.addEventListener("click", function () {
    if (state.playing) { stopPlay(); setBusy(false); return; }
    if (!seedsOk()) return;
    state.playing = true;
    els.play.textContent = "Pause";
    if (state.round >= ROUNDS_MAX) {
      requestStep(0).then(function (ok) { if (ok) scheduleNext(); else stopPlay(); });
    } else {
      scheduleNext();
    }
  });
  if (els.step) els.step.addEventListener("click", function () {
    stopPlay();
    if (state.round >= ROUNDS_MAX) { setStatus("Already at round " + ROUNDS_MAX + " — reset to run again."); return; }
    requestStep(state.round + 1);
  });
  if (els.reset) els.reset.addEventListener("click", resetRun);
  [els.scenario, els.scope].forEach(function (el) {
    if (el) el.addEventListener("change", resetRun);
  });
  if (els.seed) els.seed.addEventListener("change", resetRun);

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(draw, 120);
  });

  draw();
  window.KhusibuLive = { init: init, draw: draw };
})();
