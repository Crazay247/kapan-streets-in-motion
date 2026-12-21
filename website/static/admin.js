/* Private thesis archive - section dashboard over the library API.
   Strict CSP: no inline code. */
(function () {
  "use strict";
  var current = "";  // "" = Dashboard, otherwise a collection id
  var $ = function (id) { return document.getElementById(id); };
  var loginView = $("loginView"), browserView = $("browserView");
  var fileList = $("fileList"), note = $("note");
  var snapshot = null, editing = null;

  // The study's sections, in the study's own order: the archive's map from
  // today into its future. Each is a collection of the same name; the
  // Dashboard is the overview of all of them.
  var SECTIONS = ["Literature", "Case Studies", "Simulation", "Analysis"];

  function say(text) { note.textContent = text || ""; }
  function fmtSize(n) {
    n = Number(n) || 0;
    if (n > 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + " MB";
    if (n > 1024) return Math.round(n / 1024) + " KB";
    return n + " B";
  }
  function fmtDate(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }

  function api(path, options) {
    options = options || {};
    var headers = options.headers || {};
    if ((options.method || "GET") !== "GET") headers["X-Thesis-Admin"] = "1";
    if (options.json !== undefined) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.json);
      delete options.json;
    }
    options.headers = headers;
    options.credentials = "same-origin";
    return fetch(path, options).then(function (r) {
      var type = r.headers.get("content-type") || "";
      var body = type.indexOf("application/json") !== -1 ? r.json() : r.text();
      return body.then(function (data) {
        if (!r.ok) {
          var detail = data && data.detail ? data.detail : "Request failed (" + r.status + ")";
          throw new Error(detail);
        }
        return data;
      });
    });
  }

  function show(authed) {
    loginView.hidden = authed;
    browserView.hidden = !authed;
  }

  function collections() { return (snapshot && snapshot.collections) || []; }
  function items() { return (snapshot && snapshot.items) || []; }
  function byName(name) {
    var want = name.toLowerCase();
    return collections().filter(function (c) { return (c.name || "").toLowerCase() === want; })[0];
  }
  function itemsIn(id) {
    return items().filter(function (i) { return i.collection === id; });
  }
  function bytesOf(list) {
    return list.reduce(function (s, i) { return s + (Number(i.size) || 0); }, 0);
  }

  function refresh() {
    say("Loading...");
    return api("/admin/api/library").then(function (snap) {
      snapshot = snap;
      say("");
      return ensureSections();
    }).then(function () {
      render();
    }).catch(function (err) {
      say(err.message);
      if (!snapshot) { render(); }
    });
  }

  // A fresh archive has the default collections but not the study's sections:
  // create the missing ones once, so the dashboard always has its four rooms.
  function ensureSections() {
    var missing = SECTIONS.filter(function (n) { return !byName(n); });
    if (!missing.length) return null;
    return missing.reduce(function (p, name) {
      return p.then(function () {
        return api("/admin/api/collections", { method: "POST", json: { name: name } });
      });
    }, Promise.resolve()).then(function () {
      return api("/admin/api/library").then(function (snap) { snapshot = snap; });
    });
  }

  function render() {
    renderCategories();
    var inSection = current !== "";
    $("dashView").hidden = inSection;
    $("sectionView").hidden = !inSection;
    if (inSection) renderSection(); else renderDashboard();
  }

  function renderCategories() {
    var nav = $("categories");
    nav.textContent = "";
    [{ label: "Dashboard", id: "" }].concat(SECTIONS.map(function (n) {
      var c = byName(n);
      return { label: n, id: c ? c.id : "missing:" + n };
    })).forEach(function (c) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = c.label;
      if (c.id === current) b.setAttribute("aria-current", "true");
      b.addEventListener("click", function () {
        if (c.id.indexOf("missing:") === 0) return;
        current = c.id;
        render();
      });
      nav.appendChild(b);
    });
  }

  function card(title, meta, extra, onOpen) {
    var el = document.createElement("div");
    el.className = "dashCard";
    var t = document.createElement("button");
    t.type = "button"; t.className = "dashTitle"; t.textContent = title;
    if (onOpen) t.addEventListener("click", onOpen);
    var m = document.createElement("p");
    m.className = "meta"; m.textContent = meta;
    el.appendChild(t); el.appendChild(m);
    if (extra) el.appendChild(extra);
    return el;
  }

  function renderDashboard() {
    var thesis = (snapshot && snapshot.thesis) || {};
    var card1 = $("thesisCard");
    card1.textContent = "";
    var h = document.createElement("h2");
    h.textContent = thesis.title || "Thesis archive";
    card1.appendChild(h);
    var sub = document.createElement("p");
    sub.className = "sub";
    sub.textContent = (thesis.subtitle || "The living archive of the study - documents, data and outputs, now and as it grows.") +
      " " + ((thesis.chapters || []).length) + " chapters on record.";
    card1.appendChild(sub);

    var grid = $("dashGrid");
    grid.textContent = "";
    var totalItems = 0, totalBytes = 0;
    SECTIONS.forEach(function (name) {
      var col = byName(name);
      var list = col ? itemsIn(col.id) : [];
      var latest = list.map(function (i) { return i.added_at || ""; }).sort().pop();
      totalItems += list.length; totalBytes += bytesOf(list);
      var meta = col
        ? (list.length + (list.length === 1 ? " item" : " items") + " · " + fmtSize(bytesOf(list)) +
           (latest ? " · latest " + fmtDate(latest) : ""))
        : "not available yet";
      grid.appendChild(card(name, meta, null, col ? function () { current = col.id; render(); } : null));
    });

    var other = collections().filter(function (c) { return SECTIONS.indexOf(c.name) === -1; });
    var og = $("otherGrid");
    og.textContent = "";
    other.forEach(function (c) {
      var list = itemsIn(c.id);
      totalItems += list.length; totalBytes += bytesOf(list);
      og.appendChild(card(c.name, list.length + (list.length === 1 ? " item" : " items") + " · " + fmtSize(bytesOf(list)),
        null, function () { current = c.id; render(); }));
    });

    $("dashTotal").textContent = totalItems + " items · " + fmtSize(totalBytes) +
      " · updated " + fmtDate(snapshot && snapshot.updated_at) +
      " · storage " + (((snapshot || {}).storage || {}).kind || "unknown");
  }

  function renderSection() {
    var col = collections().filter(function (c) { return c.id === current; })[0];
    var list = itemsIn(current);
    $("sectionTitle").textContent = col ? col.name : "Section";
    $("sectionSub").textContent = (col && col.description) ||
      "Everything filed under " + (col ? col.name : "this section") + " - upload, open or edit each item.";
    fileList.textContent = "";
    list.forEach(function (item) {
      var li = document.createElement("li");
      var name = document.createElement("span");
      name.className = "name";
      name.textContent = item.title || item.filename || item.id;
      var meta = document.createElement("span");
      meta.className = "meta";
      meta.textContent = (item.filename ? item.filename + " · " : "") + fmtSize(item.size) + " · " + fmtDate(item.added_at);
      var actions = document.createElement("span");
      actions.className = "row-actions";
      function action(label, fn, cls) {
        var b = document.createElement("button");
        b.type = "button"; b.textContent = label; if (cls) b.className = cls;
        b.addEventListener("click", fn); actions.appendChild(b);
      }
      action("View", function () {
        window.open("/admin/api/items/" + encodeURIComponent(item.id) + "/file?inline=1", "_blank", "noopener");
      });
      action("Download", function () {
        var a = document.createElement("a");
        a.href = "/admin/api/items/" + encodeURIComponent(item.id) + "/file";
        a.download = item.filename || "item";
        document.body.appendChild(a); a.click(); a.remove();
      });
      action("Edit", function () { openEdit(item); });
      action("Delete", function () {
        if (!window.confirm("Delete \"" + (item.title || item.filename) + "\"? This cannot be undone.")) return;
        api("/admin/api/items/" + encodeURIComponent(item.id) + "/delete", { method: "POST" }).then(function () {
          say("Deleted " + (item.title || item.filename));
          return refresh();
        }).catch(function (err) { say(err.message); });
      }, "danger");
      li.appendChild(name); li.appendChild(meta); li.appendChild(actions);
      fileList.appendChild(li);
    });
    $("emptyNote").hidden = list.length > 0;
  }

  // ---- item editing -------------------------------------------------------
  function openEdit(item) {
    editing = item;
    $("editTitle").value = item.title || "";
    $("editDesc").value = item.description || "";
    $("editTags").value = (item.tags || []).join(", ");
    $("editPinned").checked = !!item.pinned;
    var sel = $("editCollection");
    sel.textContent = "";
    collections().forEach(function (c) {
      var o = document.createElement("option");
      o.value = c.id; o.textContent = c.name;
      if (c.id === item.collection) o.selected = true;
      sel.appendChild(o);
    });
    $("editBox").hidden = false;
    $("editTitle").focus();
  }
  function closeEdit() { editing = null; $("editBox").hidden = true; }
  $("editCancel").addEventListener("click", closeEdit);
  $("editSave").addEventListener("click", function () {
    if (!editing) return;
    var id = editing.id;
    api("/admin/api/items/" + encodeURIComponent(id), { method: "POST", json: {
      title: $("editTitle").value.trim(),
      description: $("editDesc").value.trim(),
      tags: $("editTags").value.split(",").map(function (t) { return t.trim(); }).filter(Boolean),
      collection: $("editCollection").value,
      pinned: $("editPinned").checked
    } }).then(function () {
      closeEdit(); say("Saved."); return refresh();
    }).catch(function (err) { say(err.message); });
  });

  // ---- uploads --------------------------------------------------------------
  function uploadFiles(files) {
    if (!files || !files.length || !current) return;
    var queue = Array.prototype.slice.call(files);
    function next() {
      if (!queue.length) return refresh();
      var file = queue.shift();
      say("Uploading " + file.name + " (" + fmtSize(file.size) + ")...");
      return api("/admin/api/upload?collection=" + encodeURIComponent(current) +
                 "&name=" + encodeURIComponent(file.name), {
        method: "POST", body: file,
      }).then(next).catch(function (err) { say(err.message); });
    }
    next();
  }
  $("fileInput").addEventListener("change", function (ev) {
    uploadFiles(ev.target.files);
    ev.target.value = "";
  });
  var drop = $("dropzone");
  ["dragenter", "dragover"].forEach(function (type) {
    drop.addEventListener(type, function (ev) { ev.preventDefault(); drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (type) {
    drop.addEventListener(type, function (ev) { ev.preventDefault(); drop.classList.remove("over"); });
  });
  drop.addEventListener("drop", function (ev) {
    if (ev.dataTransfer) uploadFiles(ev.dataTransfer.files);
  });

  // ---- collections ----------------------------------------------------------
  $("newCollectionBtn").addEventListener("click", function () {
    var form = $("newCollectionForm");
    form.hidden = !form.hidden;
    if (!form.hidden) $("newCollectionName").focus();
  });
  $("newCollectionForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var name = $("newCollectionName").value.trim();
    if (!name) return;
    api("/admin/api/collections", { method: "POST", json: { name: name } }).then(function () {
      $("newCollectionName").value = "";
      $("newCollectionForm").hidden = true;
      return refresh();
    }).catch(function (err) { say(err.message); });
  });

  // ---- auth -----------------------------------------------------------------
  function check() {
    return api("/admin/api/session").then(function (s) {
      show(!!s.authenticated);
      if (s.authenticated) return refresh();
      return null;
    }).catch(function () { show(false); });
  }

  $("loginForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    $("loginErr").textContent = "";
    $("loginBtn").disabled = true;
    api("/admin/api/login", { method: "POST", json: {
      username: $("username").value, password: $("password").value,
    } }).then(function () {
      $("password").value = "";
      show(true);
      return refresh();
    }).catch(function (err) {
      $("loginErr").textContent = err.message;
    }).finally(function () { $("loginBtn").disabled = false; });
  });

  $("logoutBtn").addEventListener("click", function () {
    api("/admin/api/logout", { method: "POST" }).then(function () {
      current = ""; snapshot = null;
      show(false);
    }).catch(function (err) { say(err.message); });
  });

  check();
})();
