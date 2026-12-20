/* Private thesis archive - file manager front end (strict CSP: no inline code). */
(function () {
  "use strict";
  var current = "";
  var $ = function (id) { return document.getElementById(id); };
  var loginView = $("loginView"), browserView = $("browserView");
  var fileList = $("fileList"), crumbs = $("crumbs"), note = $("note");

  function say(text) { note.textContent = text || ""; }
  function fmtSize(n) {
    if (n > 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + " MB";
    if (n > 1024) return Math.round(n / 1024) + " KB";
    return n + " B";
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

  function check() {
    return api("/admin/api/session").then(function (s) {
      show(!!s.authenticated);
      if (s.authenticated) return list("");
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
      return list("");
    }).catch(function (err) {
      $("loginErr").textContent = err.message;
    }).finally(function () { $("loginBtn").disabled = false; });
  });

  $("logoutBtn").addEventListener("click", function () {
    api("/admin/api/logout", { method: "POST" }).then(function () {
      current = "";
      show(false);
    }).catch(function (err) { say(err.message); });
  });

  function renderCrumbs() {
    crumbs.textContent = "";
    var parts = current ? current.split("/") : [];
    function crumb(label, target) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.addEventListener("click", function () { list(target); });
      crumbs.appendChild(b);
    }
    crumb("Archive", "");
    parts.forEach(function (part, i) {
      var sep = document.createElement("span");
      sep.className = "sep"; sep.textContent = "/";
      crumbs.appendChild(sep);
      crumb(part, parts.slice(0, i + 1).join("/"));
    });
  }

  function rowActions(entry) {
    var wrap = document.createElement("span");
    wrap.className = "row-actions";
    function action(label, fn, cls) {
      var b = document.createElement("button");
      b.type = "button"; b.textContent = label;
      if (cls) b.className = cls;
      b.addEventListener("click", fn);
      wrap.appendChild(b);
    }
    if (!entry.dir) {
      action("View", function () {
        window.open("/admin/api/view?path=" + encodeURIComponent(entry.path), "_blank", "noopener");
      });
      action("Download", function () {
        var a = document.createElement("a");
        a.href = "/admin/api/download?path=" + encodeURIComponent(entry.path);
        a.download = entry.name;
        document.body.appendChild(a); a.click(); a.remove();
      });
    }
    action("Delete", function () {
      var what = entry.dir ? "folder" : "file";
      if (!window.confirm("Delete the " + what + " \"" + entry.name + "\"? This cannot be undone.")) return;
      api("/admin/api/delete", { method: "POST", json: { path: entry.path } }).then(function () {
        say("Deleted " + entry.path);
        return list(current);
      }).catch(function (err) { say(err.message); });
    }, "danger");
    return wrap;
  }

  function list(path) {
    say("Loading...");
    return api("/admin/api/files?path=" + encodeURIComponent(path)).then(function (data) {
      current = data.path || "";
      renderCrumbs();
      fileList.textContent = "";
      data.entries.forEach(function (entry) {
        var li = document.createElement("li");
        var name = document.createElement("span");
        name.className = "name" + (entry.dir ? " folder" : "");
        name.textContent = entry.name;
        if (entry.dir) name.addEventListener("click", function () { list(entry.path); });
        var meta = document.createElement("span");
        meta.className = "meta";
        meta.textContent = entry.dir ? "folder" : fmtSize(entry.size);
        li.appendChild(name); li.appendChild(meta); li.appendChild(rowActions(entry));
        fileList.appendChild(li);
      });
      $("emptyNote").hidden = data.entries.length > 0;
      say("");
    }).catch(function (err) { say(err.message); });
  }

  $("mkdirBtn").addEventListener("click", function () {
    var form = $("mkdirForm");
    form.hidden = !form.hidden;
    if (!form.hidden) $("mkdirName").focus();
  });
  $("mkdirForm").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var name = $("mkdirName").value.trim();
    if (!name) return;
    var target = current ? current + "/" + name : name;
    api("/admin/api/mkdir", { method: "POST", json: { path: target } }).then(function () {
      $("mkdirName").value = "";
      $("mkdirForm").hidden = true;
      return list(current);
    }).catch(function (err) { say(err.message); });
  });

  function uploadFiles(files) {
    if (!files || !files.length) return;
    var queue = Array.prototype.slice.call(files);
    function next() {
      if (!queue.length) return list(current);
      var file = queue.shift();
      say("Uploading " + file.name + " (" + fmtSize(file.size) + ")...");
      return api("/admin/api/upload?path=" + encodeURIComponent(current) +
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

  check();
})();
