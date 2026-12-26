/* Private thesis archive - formal dashboard over the library API.
   Strict CSP: no inline code. */
(function () {
  "use strict";
  var current = "";  // "" = Dashboard, otherwise a collection id
  var $ = function (id) { return document.getElementById(id); };
  var loginView = $("loginView"), browserView = $("browserView");
  var fileList = $("fileList"), note = $("note");
  var snapshot = null, editing = null;
  var lightbox = $("lightbox"), lbList = [], lbIndex = 0, lbOpener = null;

  // The study's sections, in the study's own order: the archive's map from
  // today into its future. Each is a collection of the same name; the
  // Dashboard is the overview of all of them.
  var SECTIONS = ["Literature", "Case Studies", "Simulation", "Analysis"];
  var SECTION_DESC = {
    "Literature": "Papers, theses and background reading.",
    "Case Studies": "Precedents, sites and comparative studies.",
    "Simulation": "Model code, scenarios and experiment runs.",
    "Analysis": "Results, tables and statistical outputs."
  };
  var SECTION_ICONS = {
    "Dashboard": "🗂️",
    "Literature": "📚",
    "Case Studies": "🏙️",
    "Simulation": "🧪",
    "Analysis": "📊"
  };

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

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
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
  function fileType(item) {
    var name = String(item.filename || item.title || "");
    var dot = name.lastIndexOf(".");
    var ext = dot > 0 ? name.slice(dot + 1).replace(/[^A-Za-z0-9]/g, "") : "";
    if (!ext || ext.length > 5) return "FILE";
    return ext.toUpperCase();
  }

  // Only raster images the file endpoint can serve inline get a thumbnail.
  var IMAGE_EXT = /\.(png|jpe?g|webp|gif)$/i;
  function isImage(item) {
    var mime = String((item && item.mime) || "").toLowerCase();
    if (mime.indexOf("image/") !== 0) return false;
    return IMAGE_EXT.test(String((item && item.filename) || ""));
  }
  function itemUrl(item, inline, thumb) {
    var url = "/admin/api/items/" + encodeURIComponent(item.id) + "/file";
    if (inline) url += "?inline=1";
    if (inline && thumb) url += "&thumb=1";
    return url;
  }
  function openItem(item) {
    window.open(itemUrl(item, true), "_blank", "noopener");
  }
  function downloadItem(item) {
    var a = document.createElement("a");
    a.href = itemUrl(item, false);
    a.download = item.filename || "item";
    document.body.appendChild(a); a.click(); a.remove();
  }
  function deleteItem(item) {
    if (!window.confirm("Delete \"" + (item.title || item.filename) + "\"? This cannot be undone.")) return;
    api("/admin/api/items/" + encodeURIComponent(item.id) + "/delete", { method: "POST" }).then(function () {
      if (editing && editing.id === item.id) closeEdit();
      if (!lightbox.hidden) closeLightbox(false);
      say("Deleted " + (item.title || item.filename));
      return refresh();
    }).catch(function (err) { say(err.message); });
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
  function otherCollections() {
    return collections().filter(function (c) { return !isSectionName(c.name); });
  }

  function go(id) {
    if (id === current) return;
    if (!lightbox.hidden) closeLightbox(false);
    closeEdit();
    current = id;
    render();
    if (window.scrollTo) window.scrollTo(0, 0);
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

  function setPageHead(kicker, title, sub) {
    $("pageKicker").textContent = kicker;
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
      var name = col ? col.name : "Section";
      setPageHead(isSectionName(name) ? "Study section" : "Archive collection", name,
        (col && col.description) || SECTION_DESC[name] ||
        "Everything filed under " + name + " - upload, open or edit each item.");
      renderSection();
    } else {
      setPageHead("Thesis archive", "Dashboard", "Overview of the thesis, its study sections and collections.");
      renderDashboard();
    }
  }

  function renderCategories() {
    var nav = $("categories");
    nav.textContent = "";
    function addLabel(text) {
      nav.appendChild(el("div", "sb-label", text));
    }
    function addItem(label, id, icon, disabled) {
      var b = el("button", "sb-item");
      b.type = "button";
      b.dataset.id = id;
      var ic = el("span", "ic", icon);
      ic.setAttribute("aria-hidden", "true");
      b.appendChild(ic);
      b.appendChild(el("span", "sb-tx", label));
      if (id === current) {
        b.classList.add("active");
        b.setAttribute("aria-current", "true");
      }
      if (disabled) b.disabled = true;
      b.addEventListener("click", function () {
        if (id.indexOf("missing:") === 0) return;
        go(id);
      });
      nav.appendChild(b);
    }
    addLabel("Study");
    addItem("Dashboard", "", iconFor("Dashboard"), false);
    SECTIONS.forEach(function (n) {
      var c = byName(n);
      addItem(n, c ? c.id : "missing:" + n, iconFor(n), !c);
    });
    var other = otherCollections();
    if (other.length) {
      addLabel("Archive");
      other.forEach(function (c) { addItem(c.name, c.id, iconFor(c.name), false); });
    }
  }

  function card(title, meta, count, onOpen) {
    var b = el("button", "dashCard");
    b.type = "button";
    var top = el("span", "dc-top");
    var ic = el("span", "dc-icon", iconFor(title));
    ic.setAttribute("aria-hidden", "true");
    var arrow = el("span", "dc-arrow", "→");
    arrow.setAttribute("aria-hidden", "true");
    top.appendChild(ic);
    top.appendChild(arrow);
    b.appendChild(top);
    b.appendChild(el("span", "dc-count", count));
    b.appendChild(el("span", "dc-title", title));
    b.appendChild(el("span", "dc-meta", meta));
    if (onOpen) {
      b.setAttribute("aria-label", title + ", " + count + (count === "1" ? " item" : " items") + ", " + meta);
      b.addEventListener("click", onOpen);
    } else {
      b.disabled = true;
      b.setAttribute("aria-label", title + ", not available yet");
    }
    return b;
  }

  function summaryItem(label, value, title) {
    var s = el("span", "sum");
    s.appendChild(el("span", "sum-k", label));
    s.appendChild(el("span", "sum-v", value));
    if (title) s.title = title;
    return s;
  }

  function renderDashboard() {
    var thesis = (snapshot && snapshot.thesis) || {};
    var card1 = $("thesisCard");
    card1.textContent = "";
    card1.appendChild(el("div", "eyebrow", "Thesis on record"));
    card1.appendChild(el("h2", "", thesis.title || "Thesis archive"));
    var chapterCount = (thesis.chapters || []).length;
    var subText = thesis.subtitle ||
      "The living archive of the study - documents, data and outputs, now and as it grows.";
    if (chapterCount > 0) {
      subText += " " + chapterCount + (chapterCount === 1 ? " chapter" : " chapters") + " on record.";
    }
    card1.appendChild(el("p", "sub", subText));

    var snap = snapshot || {};
    var all = items();
    var storageKind = (snap.storage || {}).kind || "unknown";
    var strip = $("dashTotal");
    strip.textContent = "";
    strip.appendChild(summaryItem("Items", String(all.length)));
    strip.appendChild(summaryItem("Collections", String(collections().length)));
    strip.appendChild(summaryItem("Storage", fmtSize(bytesOf(all)), "Storage backend: " + storageKind));
    strip.appendChild(summaryItem("Updated", snap.updated_at ? fmtDate(snap.updated_at) : "\u2014"));

    var grid = $("dashGrid");
    grid.textContent = "";
    SECTIONS.forEach(function (name) {
      var col = byName(name);
      var list = col ? itemsIn(col.id) : [];
      var latest = list.map(function (i) { return i.added_at || ""; }).sort().pop();
      var meta = col
        ? (fmtSize(bytesOf(list)) + (latest ? " \u00B7 latest " + fmtDate(latest) : " \u00B7 no files yet"))
        : "not available yet";
      grid.appendChild(card(name, meta, col ? String(list.length) : "\u2013", col ? function () { go(col.id); } : null));
    });

    var other = otherCollections();
    $("otherCount").textContent = other.length + (other.length === 1 ? " collection" : " collections");
    var og = $("otherGrid");
    og.textContent = "";
    other.forEach(function (c) {
      var list = itemsIn(c.id);
      og.appendChild(card(c.name, fmtSize(bytesOf(list)), String(list.length), function () { go(c.id); }));
    });
  }

  // ---- gallery + lightbox ---------------------------------------------------
  function renderGallery(images) {
    var gallery = $("gallery");
    gallery.textContent = "";
    $("galleryWrap").hidden = images.length === 0;
    if (!images.length) return;
    $("galleryCount").textContent = images.length + (images.length === 1 ? " image" : " images");
    images.forEach(function (item, index) {
      var li = document.createElement("li");
      li.className = "g-item";
      var b = el("button", "g-card");
      b.type = "button";
      b.setAttribute("aria-haspopup", "dialog");
      b.setAttribute("aria-label", "Preview " + (item.title || item.filename || "image"));
      var thumb = el("span", "g-thumb");
      var img = document.createElement("img");
      img.setAttribute("loading", "lazy");
      img.setAttribute("decoding", "async");
      img.alt = "";
      img.src = itemUrl(item, true, true);
      thumb.appendChild(img);
      b.appendChild(thumb);
      b.appendChild(el("span", "g-title", item.title || item.filename || item.id));
      b.appendChild(el("span", "g-meta",
        (item.filename ? item.filename + " \u00B7 " : "") + fmtSize(item.size) + " \u00B7 " + fmtDate(item.added_at)));
      b.addEventListener("click", function () { openLightbox(images, index, b); });
      li.appendChild(b);
      gallery.appendChild(li);
    });
  }

  function lbItem() { return lbList[lbIndex]; }
  function showLightboxItem() {
    var item = lbItem();
    if (!item) return;
    var title = item.title || item.filename || "Image";
    $("lbTitle").textContent = title;
    var bits = [];
    if (item.filename) bits.push(item.filename);
    bits.push(fmtSize(item.size));
    var d = fmtDate(item.added_at);
    if (d) bits.push(d);
    $("lbMeta").textContent = bits.join(" \u00B7 ");
    $("lbCount").textContent = lbList.length > 1 ? (lbIndex + 1) + " of " + lbList.length : "";
    var img = $("lbImg");
    img.src = itemUrl(item, true);
    img.alt = title;
    $("lbPrev").hidden = lbList.length < 2;
    $("lbNext").hidden = lbList.length < 2;
  }
  function openLightbox(list, index, opener) {
    lbList = list.slice();
    lbIndex = index;
    lbOpener = opener || null;
    showLightboxItem();
    lightbox.hidden = false;
    document.body.classList.add("lb-open");
    $("lbClose").focus();
  }
  function closeLightbox(restoreFocus) {
    if (lightbox.hidden) return;
    var opener = lbOpener;
    lightbox.hidden = true;
    document.body.classList.remove("lb-open");
    $("lbImg").removeAttribute("src");
    lbList = [];
    lbIndex = 0;
    lbOpener = null;
    if (restoreFocus !== false && opener && document.body.contains(opener)) opener.focus();
  }
  function stepLightbox(delta) {
    if (lbList.length < 2) return;
    lbIndex = (lbIndex + delta + lbList.length) % lbList.length;
    showLightboxItem();
  }
  $("lbClose").addEventListener("click", function () { closeLightbox(true); });
  $("lbPrev").addEventListener("click", function () { stepLightbox(-1); });
  $("lbNext").addEventListener("click", function () { stepLightbox(1); });
  lightbox.addEventListener("click", function (ev) {
    if (ev.target === lightbox) closeLightbox(true);
  });
  $("lbOpen").addEventListener("click", function () { var item = lbItem(); if (item) openItem(item); });
  $("lbDownload").addEventListener("click", function () { var item = lbItem(); if (item) downloadItem(item); });
  $("lbEdit").addEventListener("click", function () {
    var item = lbItem();
    if (!item) return;
    closeLightbox(false);
    openEdit(item);
    if ($("editBox").scrollIntoView) $("editBox").scrollIntoView({ block: "nearest" });
  });
  $("lbDelete").addEventListener("click", function () { var item = lbItem(); if (item) deleteItem(item); });
  document.addEventListener("keydown", function (ev) {
    if (lightbox.hidden) return;
    if (ev.key === "Escape") { ev.preventDefault(); closeLightbox(true); return; }
    if (ev.key === "ArrowLeft") { ev.preventDefault(); stepLightbox(-1); return; }
    if (ev.key === "ArrowRight") { ev.preventDefault(); stepLightbox(1); return; }
    if (ev.key === "Tab") {
      var focusables = Array.prototype.filter.call(
        lightbox.querySelectorAll("button"),
        function (b) { return !b.hidden && !b.disabled; }
      );
      if (!focusables.length) return;
      var first = focusables[0], last = focusables[focusables.length - 1];
      if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
      else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
    }
  });

  function renderSection() {
    var list = itemsIn(current);
    var images = list.filter(isImage);
    var files = list.filter(function (i) { return !isImage(i); });
    renderGallery(images);
    fileList.textContent = "";
    files.forEach(function (item) {
      var li = document.createElement("li");
      li.appendChild(el("span", "ftag", fileType(item)));
      li.appendChild(el("span", "name", item.title || item.filename || item.id));
      li.appendChild(el("span", "meta",
        (item.filename ? item.filename + " \u00B7 " : "") + fmtSize(item.size) + " \u00B7 " + fmtDate(item.added_at)));
      var actions = el("span", "row-actions");
      function action(label, fn, cls) {
        var b = el("button", "btn btn-sm " + (cls || "btn-ghost"), label);
        b.type = "button";
        b.addEventListener("click", fn);
        actions.appendChild(b);
      }
      action("Open", function () { openItem(item); }, "btn-open");
      action("Download", function () { downloadItem(item); });
      action("Edit", function () { openEdit(item); });
      action("Delete", function () { deleteItem(item); }, "btn-danger");
      li.appendChild(actions);
      fileList.appendChild(li);
    });
    var mixed = images.length > 0 && files.length > 0;
    $("filesHead").hidden = !mixed;
    $("filesCount").textContent = files.length + (files.length === 1 ? " file" : " files");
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
