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
  var SECTION_ICONS = {
    "Dashboard": "🗂️",
    "Literature": "📚",
    "Case Studies": "🏙️",
    "Simulation": "🧪",
    "Analysis": "📊"
  };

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
  function isSectionName(name) {
    var n = (name || "").toLowerCase();
    return SECTIONS.some(function (s) { return s.toLowerCase() === n; });
  }
  function iconFor(name) {
    if (SECTION_ICONS[name]) return SECTION_ICONS[name];
    var key = (name || "").toLowerCase();
    if (key.indexOf("reference") !== -1 || key.indexOf("paper") !== -1) return "🔖";
    if (key.indexOf("extra") !== -1) return "✨";
    if (key.indexOf("note") !== -1) return "📝";
    if (key.indexOf("figure") !== -1) return "🖼️";
    if (key.indexOf("doc") !== -1) return "📄";
    if (key.indexOf("data") !== -1) return "🗃️";
    if (key.indexOf("report") !== -1) return "📑";
    return "📁";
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
    if (!authed) $("password").value = "";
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

  function setPageHead(title, sub) {
    $("pageTitle").textContent = title;
    $("pageSub").textContent = sub;
  }

  function render() {
    renderCategories();
    var inSection = current !== "";
    $("dashView").hidden = inSection;
    $("sectionView").hidden = !inSection;
    if (inSection) {
      var col = collections().filter(function (c) { return c.id === current; })[0];
      setPageHead(col ? col.name : "Section",
        (col && col.description) ||
        "Everything filed under " + (col ? col.name : "this section") + " - upload, open or edit each item.");
      renderSection();
    } else {
      setPageHead("Dashboard", "Overview of the thesis, its study sections and collections.");
      renderDashboard();
    }
  }

  function renderCategories() {
    var nav = $("categories");
    nav.textContent = "";
    function addLabel(text) {
      var l = document.createElement("div");
      l.className = "sb-label";
      l.textContent = text;
      nav.appendChild(l);
    }
    function addItem(label, id, icon, disabled) {
      var b = document.createElement("button");
      b.type = "button";
      b.className = "sb-item";
      b.dataset.id = id;
      var ic = document.createElement("span");
      ic.className = "ic";
      ic.setAttribute("aria-hidden", "true");
      ic.textContent = icon;
      var tx = document.createElement("span");
      tx.className = "sb-tx";
      tx.textContent = label;
      b.appendChild(ic);
      b.appendChild(tx);
      if (id === current) {
        b.classList.add("active");
        b.setAttribute("aria-current", "true");
      }
      if (disabled) b.disabled = true;
      b.addEventListener("click", function () {
        if (id.indexOf("missing:") === 0) return;
        if (id !== current) closeEdit();
        current = id;
        render();
      });
      nav.appendChild(b);
    }
    addLabel("Study");
    addItem("Dashboard", "", iconFor("Dashboard"), false);
    SECTIONS.forEach(function (n) {
      var c = byName(n);
      addItem(n, c ? c.id : "missing:" + n, iconFor(n), !c);
    });
    var other = collections().filter(function (c) { return !isSectionName(c.name); });
    if (other.length) {
      addLabel("Archive");
      other.forEach(function (c) { addItem(c.name, c.id, iconFor(c.name), false); });
    }
  }

  function card(title, meta, count, onOpen) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "dashCard";
    var top = document.createElement("span");
    top.className = "dc-top";
    var ic = document.createElement("span");
    ic.className = "dc-icon";
    ic.setAttribute("aria-hidden", "true");
    ic.textContent = iconFor(title);
    var arrow = document.createElement("span");
    arrow.className = "dc-arrow";
    arrow.setAttribute("aria-hidden", "true");
    arrow.textContent = "→";
    top.appendChild(ic);
    top.appendChild(arrow);
    var c = document.createElement("span");
    c.className = "dc-count";
    c.textContent = count;
    var t = document.createElement("span");
    t.className = "dc-title";
    t.textContent = title;
    var m = document.createElement("span");
    m.className = "dc-meta";
    m.textContent = meta;
    b.appendChild(top);
    b.appendChild(c);
    b.appendChild(t);
    b.appendChild(m);
    if (onOpen) {
      b.setAttribute("aria-label", title + ", " + count + (count === "1" ? " item" : " items") + ", " + meta);
      b.addEventListener("click", onOpen);
    } else {
      b.disabled = true;
      b.setAttribute("aria-label", title + ", not available yet");
    }
    return b;
  }

  function renderDashboard() {
    var thesis = (snapshot && snapshot.thesis) || {};
    var card1 = $("thesisCard");
    card1.textContent = "";
    var kicker = document.createElement("div");
    kicker.className = "eyebrow";
    kicker.textContent = "Thesis on record";
    card1.appendChild(kicker);
    var h = document.createElement("h2");
    h.textContent = thesis.title || "Thesis archive";
    card1.appendChild(h);
    var sub = document.createElement("p");
    sub.className = "sub";
    var chapterCount = (thesis.chapters || []).length;
    sub.textContent = (thesis.subtitle || "The living archive of the study - documents, data and outputs, now and as it grows.") +
      " " + chapterCount + (chapterCount === 1 ? " chapter" : " chapters") + " on record.";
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
        ? (fmtSize(bytesOf(list)) + (latest ? " · latest " + fmtDate(latest) : " · no files yet"))
        : "not available yet";
      grid.appendChild(card(name, meta, col ? String(list.length) : "–", col ? function () {
        closeEdit();
        current = col.id;
        render();
      } : null));
    });

    var other = collections().filter(function (c) { return !isSectionName(c.name); });
    var og = $("otherGrid");
    og.textContent = "";
    other.forEach(function (c) {
      var list = itemsIn(c.id);
      totalItems += list.length; totalBytes += bytesOf(list);
      og.appendChild(card(c.name, fmtSize(bytesOf(list)), String(list.length), function () {
        closeEdit();
        current = c.id;
        render();
      }));
    });

    var snap = snapshot || {};
    var totalBits = [totalItems + (totalItems === 1 ? " item" : " items"), fmtSize(totalBytes)];
    if (snap.updated_at) totalBits.push("updated " + fmtDate(snap.updated_at));
    totalBits.push("storage " + (((snap.storage || {}).kind) || "unknown"));
    $("dashTotal").textContent = totalBits.join(" · ");
  }

  function renderSection() {
    var list = itemsIn(current);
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
        b.type = "button";
        b.textContent = label;
        b.className = "btn btn-sm " + (cls === "danger" ? "btn-danger" : "btn-ghost");
        b.addEventListener("click", fn);
        actions.appendChild(b);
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
          if (editing && editing.id === item.id) closeEdit();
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
    if (current !== "") {
      closeEdit();
      current = "";
      render();
      form.hidden = false;
      $("newCollectionName").focus();
      return;
    }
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
      closeEdit();
      current = ""; snapshot = null;
      $("newCollectionForm").hidden = true;
      $("loginErr").textContent = "";
      say("");
      show(false);
    }).catch(function (err) { say(err.message); });
  });

  check();
})();
