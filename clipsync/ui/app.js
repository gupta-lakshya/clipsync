"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
let api = null;
let view = "history";
let source = "all";
let items = [];
let sel = -1;
let pairTimer = null;

const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const ICON = { pc: "", iphone: "", pin: "", unpin: "", del: "", pinned: "" };

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.remove("show"), 1600);
}

// ---------------- status ----------------
async function loadState() {
  const s = await api.get_state();
  document.documentElement.style.setProperty("--accent", s.accent);
  const st = $("#status");
  st.className = "status " + s.level;
  $("#status-text").textContent = { ok: "Ready", paused: "Paused", problem: "Not reachable" }[s.level];
  st.title = s.issue || (s.level === "ok" ? `Listening at ${s.host_url}` : "");
  $("#pause-ic").textContent = s.paused ? "" : "";
  $("#pause-btn").title = s.paused ? "Resume sync" : "Pause sync";
  $("#device-text").textContent = s.phone_seen ? `iPhone ${s.phone_seen}` : "iPhone hasn't connected yet";
  $("#device").title = s.phone_action || "";
  $("#net-text").textContent = s.network ? `${s.network}${s.category ? " · " + s.category : ""}` : (s.ip ? s.ip : "Offline");
  $("#banner").hidden = !s.issue;
  $("#banner-text").textContent = s.issue || "";
  $("#hotkey").textContent = s.hotkey;
  renderTailscale(s.tailscale || {});
}

// Tailscale: chip in the status line + the Settings section.
function renderTailscale(ts) {
  const ok = ts.running && ts.rule;
  $("#ts-chip").hidden = !ok;
  let title = "Tailscale", caption, button = null;
  if (!ts.installed) {
    caption = "Not installed. It lets the iPhone sync securely from any network.";
    button = "Get Tailscale";
  } else if (!ts.running) {
    caption = ts.state === "NeedsLogin" ? "Installed, but not signed in. Open Tailscale to sign in." : "Installed, but not connected. Open Tailscale to connect.";
  } else if (!ts.rule) {
    caption = "Connected, but the firewall rule is missing. Run scripts\\install.ps1 once.";
  } else {
    title = "Tailscale connected";
    caption = ts.url || "";
  }
  $("#ts-title").textContent = title;
  $("#ts-caption").textContent = caption;
  $("#ts-btn").hidden = !button;
  if (button) $("#ts-btn").textContent = button;
  const only = $("#ts-only");
  only.disabled = !ok && !only.checked;  // can always switch it off; only switch it on when it'll work
  only.closest(".row").title = only.disabled ? "Connect Tailscale first" : "";
}
$("#ts-btn").addEventListener("click", () => api.open_tailscale_download());

// ---------------- history ----------------
async function loadItems() {
  items = await api.list_items($("#q").value, source);
  render();
}

function render() {
  const list = $("#list");
  if (!items.length) {
    const searching = $("#q").value || source !== "all";
    list.innerHTML = searching
      ? `<div class="empty"><i class="ic"></i><b>No matches</b>Try another search or filter.</div>`
      : `<div class="empty"><i class="ic"></i><b>Nothing here yet</b>Copy something on this PC, or triple-tap the back of your iPhone.</div>`;
    sel = -1;
    return;
  }
  sel = Math.min(sel, items.length - 1);
  list.innerHTML = items.map((it, i) => {
    const who = it.source === "iphone" ? "iPhone" : "This PC";
    const body = it.type === "image"
      ? `<img src="${it.thumb}" alt=""><div class="dims">${esc(it.preview.replace(/^\S+\s/, ""))}</div>`
      : `<div class="body">${esc(it.text || it.preview)}</div>`;
    return `<div class="item${i === sel ? " sel" : ""}" data-i="${i}">
      <div class="meta"><i class="ic">${ICON[it.source] || ICON.pc}</i>${who} · ${esc(it.age)}
        ${it.pinned ? `<i class="ic pin-mark" title="Pinned">${ICON.pinned}</i>` : ""}</div>
      ${body}
      <div class="actions">
        <button class="icon-btn" data-act="pin" title="${it.pinned ? "Unpin" : "Pin"}"><i class="ic">${it.pinned ? ICON.unpin : ICON.pin}</i></button>
        <button class="icon-btn" data-act="del" title="Delete"><i class="ic">${ICON.del}</i></button>
      </div></div>`;
  }).join("");
}

async function copyAt(i) {
  const it = items[i];
  if (!it) return;
  const el = $(`.item[data-i="${i}"]`);
  await api.copy_item(it.id);
  el && el.classList.add("copied");
  setTimeout(() => api.hide(), 450);
}

$("#list").addEventListener("click", async (e) => {
  const card = e.target.closest(".item");
  if (!card) return;
  const i = +card.dataset.i;
  const it = items[i];
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (act === "pin") {
    await api.toggle_pin(it.id, !it.pinned);
    toast(it.pinned ? "Unpinned" : "Pinned. It won't expire");
  } else if (act === "del") {
    await api.delete_item(it.id);
    toast("Deleted");
  } else {
    sel = i;
    return copyAt(i);
  }
  loadItems();
});

let qTimer;
$("#q").addEventListener("input", () => { clearTimeout(qTimer); qTimer = setTimeout(() => { sel = 0; loadItems(); }, 120); });

$$(".chip").forEach((c) => c.addEventListener("click", () => {
  $$(".chip").forEach((x) => x.classList.toggle("active", x === c));
  source = c.dataset.src;
  sel = 0;
  loadItems();
}));

// keyboard: type to search, arrows to move, Enter to copy, Delete to remove, Esc to close
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { e.preventDefault(); return api.hide(); }
  if (view !== "history") return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!items.length) return;
    sel = Math.max(0, Math.min(items.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
    render();
    $(`.item[data-i="${sel}"]`)?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter" && sel >= 0) {
    e.preventDefault();
    copyAt(sel);
  } else if (e.key === "Delete" && sel >= 0 && document.activeElement !== $("#q")) {
    api.delete_item(items[sel].id).then(loadItems);
  }
});

// ---------------- pair ----------------
async function loadPair() {
  const p = await api.get_pairing();
  $("#qr").src = p.qr;
  $("#f-host").textContent = p.host_url;
  $("#f-ip").textContent = p.ip_url;
  $("#f-token").textContent = p.token;
  $("#ts-field").hidden = !p.tailscale_url;
  $("#f-ts").textContent = p.tailscale_url || "";
  setPairState(p.paired, p.expires_in);
  clearInterval(pairTimer);
  pairTimer = setInterval(async () => {
    if (view !== "pair") return clearInterval(pairTimer);
    const s = await api.pairing_status();
    if (s.expires_in < 30) return loadPair();
    setPairState(s.paired, s.expires_in);
  }, 1500);
}

function setPairState(paired, expiresIn) {
  const el = $("#pair-state");
  el.classList.toggle("done", paired);
  el.innerHTML = paired
    ? `<i class="ic"></i>iPhone connected`
    : `<span class="spinner"></span>Waiting for your iPhone…`;
  $("#pair-expiry").textContent = `Code refreshes in ${Math.floor(expiresIn / 60)}:${String(expiresIn % 60).padStart(2, "0")}`;
  if (paired) loadState();
}

$$("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
  await api.copy_text($("#" + b.dataset.copy).textContent);
  toast("Copied");
}));
$("#reveal").addEventListener("click", () => {
  const t = $("#f-token");
  t.classList.toggle("secret");
  $("#reveal i").textContent = t.classList.contains("secret") ? "" : "";
});

// ---------------- settings ----------------
async function loadSettings() {
  const s = await api.get_settings();
  $$("[data-setting]").forEach((el) => {
    const v = s[el.dataset.setting];
    if (el.type === "checkbox") el.checked = !!v;
    else el.value = String(Number(v));
  });
  $("#data-dir").textContent = s.data_dir;
  $("#about").textContent = `Listening on port ${s.port} · ${s.hostname}.local`;
  renderTailscale(await api.refresh_tailscale());
}

$$("[data-setting]").forEach((el) => el.addEventListener("change", async () => {
  const value = el.type === "checkbox" ? el.checked : Number(el.value);
  await api.set_setting(el.dataset.setting, value);
  toast("Saved");
}));

function confirmBtn(btn, label, action) {
  btn.addEventListener("click", async () => {
    if (!btn.dataset.armed) {
      btn.dataset.armed = "1";
      const old = btn.textContent;
      btn.textContent = label;
      setTimeout(() => { delete btn.dataset.armed; btn.textContent = old; }, 3000);
      return;
    }
    delete btn.dataset.armed;
    await action();
  });
}
confirmBtn($("#clear-btn"), "Confirm", async () => { await api.clear_history(); $("#clear-btn").textContent = "Clear"; toast("History cleared"); });
confirmBtn($("#rotate-btn"), "Confirm", async () => { await api.rotate_token(); $("#rotate-btn").textContent = "Rotate"; toast("New token created"); });
$("#folder-btn").addEventListener("click", () => api.open_data_folder());
$("#quit-btn").addEventListener("click", () => api.quit());

$("#pause-btn").addEventListener("click", async () => {
  const paused = await api.set_paused(!$("#status").classList.contains("paused"));
  toast(paused ? "Sync paused" : "Sync resumed");
  loadState();
});

// ---------------- navigation ----------------
function go(v) {
  view = v;
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === v));
  $$(".view").forEach((s) => (s.hidden = s.id !== "view-" + v));
  if (v === "history") { loadItems(); $("#q").focus(); }
  if (v === "pair") loadPair();
  if (v === "settings") loadSettings();
}
$$(".tab").forEach((t) => t.addEventListener("click", () => go(t.dataset.view)));

// ---------------- called from Python ----------------
window.onShow = (tab) => {
  sel = 0;
  $("#q").value = "";
  loadState();
  go(tab || "history");
};
window.refresh = () => {
  loadState();
  if (view === "history") loadItems();
};

window.addEventListener("blur", () => api && api.hide());
window.addEventListener("pywebviewready", () => {
  api = window.pywebview.api;
  loadState();
  go("history");
});
