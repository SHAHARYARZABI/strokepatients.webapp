/* Caregiver client (web + Capacitor). Talks only to the shared FastAPI backend. */
const API_BASE = (window.SP_API_BASE || "").replace(/\/$/, "");
const WS_BASE = (window.SP_WS_BASE || API_BASE || location.origin).replace(/\/$/, "").replace(/^http/i, "ws");
const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = (v) => { if (!v) return "—"; const d = new Date(v); return isNaN(d) ? "" : d.toLocaleTimeString(); };

const SESSION_KEY = "sp_caregiver_session";
let cfg = null;
let session = null;
let dataset = null;
let patients = [];
let activePatientId = "";
let requests = [];
let activeAsk = null;
let settings = { language: "en", soundEnabled: true, vibrationEnabled: true };
let ws = null;
let wsPatientId = "";
let reconnectTimer = null;

const elFeed = $("#feed");
const elConn = $("#connInfo");
const elChips = $("#quickChips");
const elStats = $("#statsLine");
const elPatientSelect = $("#patientSelect");
const elPatientMeta = $("#patientMeta");
const elPairResult = $("#pairResult");
const elAskStatus = $("#askStatus");

function saveSession(next) {
  session = next;
  if (next) localStorage.setItem(SESSION_KEY, JSON.stringify(next));
  else localStorage.removeItem(SESSION_KEY);
}

async function refreshSession() {
  if (!session || !session.refreshToken) return false;
  if (!cfg) { try { cfg = await getConfig(); } catch { return false; } }
  try {
    const r = await fetch(`${cfg.supabaseUrl}/auth/v1/token?grant_type=refresh_token`, {
      method: "POST",
      headers: { apikey: cfg.supabasePublishableKey, "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refreshToken }),
    });
    if (!r.ok) return false;
    const d = await r.json();
    session.accessToken = d.access_token;
    if (d.refresh_token) session.refreshToken = d.refresh_token;
    saveSession(session);
    return true;
  } catch { return false; }
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (session?.accessToken) headers.Authorization = `Bearer ${session.accessToken}`;
  let body = opts.body;
  if (body && typeof body !== "string" && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  let res = await fetch(`${API_BASE}${path}`, { ...opts, headers, body });
  if (res.status === 401 && (await refreshSession())) {
    headers.Authorization = `Bearer ${session.accessToken}`;
    res = await fetch(`${API_BASE}${path}`, { ...opts, headers, body });
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try { const d = await res.json(); if (d?.detail) msg = typeof d.detail === "string" ? d.detail : msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

async function getConfig() {
  const r = await fetch(`${API_BASE}/api/config`);
  if (!r.ok) throw new Error("config");
  return r.json();
}

function beep() {
  if (!settings.soundEnabled) return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator();
    osc.frequency.value = 720;
    osc.connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.16);
  } catch { /* ignore */ }
  if (settings.vibrationEnabled && navigator.vibrate) navigator.vibrate([150, 80, 150]);
}

function wsSend(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload));
  else elConn.textContent = "Not connected — reconnecting...";
}

/* ---------------- rendering ---------------- */
function renderChips() {
  if (!dataset) return;
  elChips.innerHTML = "";
  const lang = settings.language || "en";
  dataset.quickAskPrompts.forEach((chip) => {
    const btn = document.createElement("button");
    btn.className = "btn";
    btn.type = "button";
    btn.textContent = chip[lang] || chip.en;
    btn.addEventListener("click", () => {
      sendAsk(chip[lang] || chip.en);
    });
    elChips.appendChild(btn);
  });
}

function sendAsk(question) {
  const q = String(question || "").trim();
  if (!activePatientId || !q) return false;
  if (!(ws && ws.readyState === WebSocket.OPEN)) {
    elConn.textContent = "Not connected — reconnecting...";
    return false;
  }
  wsSend({ type: "ask", patientId: activePatientId, question: q, language: settings.language || "en" });
  elAskStatus.textContent = `Question sent — waiting for the patient's Yes/No answer: "${q}"`;
  elAskStatus.style.display = "block";
  return true;
}

function renderFeed() {
  const openCount = requests.filter((r) => r.stage === "created" || r.stage === "delivered").length;
  const ansCount = requests.filter((r) => r.stage === "answered" || r.stage === "closed").length;
  elStats.textContent = `${openCount} open · ${ansCount} answered · ${requests.length} total`;

  if (!activePatientId) {
    elFeed.innerHTML = `<div class="card muted">No patient selected. Create a patient or select an assigned patient.</div>`;
    return;
  }
  if (!requests.length) {
    elFeed.innerHTML = `<div class="card muted">Waiting for patient requests... Requests from this patient appear here in real time.</div>`;
    return;
  }
  elFeed.innerHTML = "";
  requests.forEach((req) => {
    const isUrgent = req.urgency === "urgent";
    const isAsk = req.isSomethingElse || req.type === "ask";
    const isDone = req.stage === "answered" || req.stage === "closed";
    const card = document.createElement("div");
    card.className = `card${isUrgent ? " urgent" : isAsk ? " ask" : ""}${isDone ? " done" : ""}`;

    const lang = req.language || settings.language || "en";
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `${isUrgent ? "Urgent" : isAsk ? "Yes/No Ask" : req.urgency} · ${String(req.level || "").replace("_", " ")} · ${fmtTime(req.timestamp)} · ${req.source} · ${req.stage}`;
    card.appendChild(meta);

    const title = document.createElement("h3");
    title.style.cssText = "margin:0.45rem 0 0.25rem;font-size:1.25rem;color:var(--primary);";
    title.textContent = (req.needName && (req.needName[lang] || req.needName.en)) || "Request";
    card.appendChild(title);

    const msg = document.createElement("p");
    msg.style.cssText = "margin:0;font-size:1.02rem;";
    msg.textContent = req.message;
    card.appendChild(msg);

    if (req.askPrompt) {
      const askLine = document.createElement("p");
      askLine.className = "meta";
      askLine.style.color = "#6D28D9";
      askLine.textContent = `Question: "${req.askPrompt.question}" — ${req.askPrompt.answer ? `Answered: ${String(req.askPrompt.answer).toUpperCase()}` : "Waiting for patient..."}`;
      card.appendChild(askLine);
    }
    if (req.replySent) {
      const sent = document.createElement("p");
      sent.className = "meta";
      sent.style.color = "#059669";
      sent.textContent = `Replied: ${req.replySent.text}`;
      card.appendChild(sent);
    }

    const row = document.createElement("div");
    row.className = "reply-row";
    if (Array.isArray(req.replies)) {
      req.replies.forEach((text) => {
        const b = document.createElement("button");
        b.className = "btn";
        b.type = "button";
        b.textContent = text;
        b.addEventListener("click", () => wsSend({ type: "reply", patientId: activePatientId, requestId: req.id, replyText: text }));
        row.appendChild(b);
      });
    }
    if (req.stage !== "closed") {
      const closeBtn = document.createElement("button");
      closeBtn.className = "btn btn-danger";
      closeBtn.type = "button";
      closeBtn.textContent = "Close";
      closeBtn.addEventListener("click", () => wsSend({ type: "request:close", patientId: activePatientId, requestId: req.id }));
      row.appendChild(closeBtn);
    }
    if (row.children.length) card.appendChild(row);
    elFeed.appendChild(card);
  });
}

function upsert(item) {
  if (!item || !item.id) return;
  const idx = requests.findIndex((r) => r.id === item.id);
  if (idx === -1) requests.unshift(item);
  else requests[idx] = item;
  requests = requests.slice(0, 50);
}

function renderPatientMeta() {
  const p = patients.find((x) => x.id === activePatientId);
  if (!p) { elPatientMeta.textContent = ""; return; }
  elPatientMeta.textContent = `${p.patientCode} · ${p.preferredLanguage === "ur" ? "Roman Urdu" : "English"} · ${String(p.status || "").replace("_", " ")}`;
}

/* ---------------- data + realtime ---------------- */
async function loadPatients(selectId = "") {
  patients = await api("/api/caregiver/patients");
  elPatientSelect.innerHTML = "";
  if (!patients.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No patients yet";
    elPatientSelect.appendChild(opt);
    elPatientSelect.disabled = true;
    activePatientId = "";
    requests = [];
    renderPatientMeta();
    renderFeed();
    return;
  }
  elPatientSelect.disabled = false;
  patients.forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `${p.displayName} · ${p.patientCode}`;
    elPatientSelect.appendChild(opt);
  });
  const wanted = selectId && patients.some((p) => p.id === selectId) ? selectId : (patients.some((p) => p.id === activePatientId) ? activePatientId : patients[0].id);
  elPatientSelect.value = wanted;
  await selectPatient(wanted);
}

async function selectPatient(patientId) {
  if (!patientId) return;
  if (ws && wsPatientId && wsPatientId !== patientId) wsSend({ type: "unsubscribe", patientId: wsPatientId });
  activePatientId = patientId;
  elPatientSelect.value = patientId;
  elPairResult.style.display = "none";
  if (elAskStatus) { elAskStatus.style.display = "none"; elAskStatus.textContent = ""; }
  renderPatientMeta();
  try {
    const state = await api(`/api/caregiver/patients/${patientId}/state`);
    requests = state.requests || [];
    activeAsk = state.activeAsk || null;
    settings = { ...settings, ...(state.settings || {}) };
    renderChips();
    renderFeed();
  } catch (e) {
    elConn.textContent = e.message;
  }
  connectWs(patientId);
}

function closeWs() {
  clearTimeout(reconnectTimer);
  if (ws) {
    try { ws.onclose = null; ws.close(); } catch { /* ignore */ }
  }
  ws = null;
}

async function connectWs(patientId) {
  if (!session || !patientId) return;
  closeWs();
  wsPatientId = patientId;
  let ticket;
  try {
    const r = await api("/api/ws/ticket", { method: "POST" });
    ticket = r.ticket;
  } catch {
    elConn.textContent = "Could not authenticate realtime. Reconnecting...";
    reconnectTimer = setTimeout(() => { if (session && activePatientId === patientId) connectWs(patientId); }, 3000);
    return;
  }
  ws = new WebSocket(`${WS_BASE}/ws?ticket=${encodeURIComponent(ticket)}`);
  ws.onopen = () => {
    ws.send(JSON.stringify({ type: "join" }));
    ws.send(JSON.stringify({ type: "subscribe", patientId }));
    elConn.textContent = "Live · real-time alerts enabled.";
  };
  ws.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.type === "sync" && msg.patient && msg.patient.id === patientId) {
      requests = msg.requests || [];
      activeAsk = msg.activeAsk || null;
      settings = { ...settings, ...(msg.settings || {}) };
      renderChips();
      renderFeed();
    } else if (msg.type === "request:new" && msg.request && msg.request.patientId === patientId) {
      upsert(msg.request);
      beep();
      renderFeed();
    } else if ((msg.type === "request:update" || msg.type === "reply:new") && msg.request && msg.request.patientId === patientId) {
      upsert(msg.request);
      renderFeed();
    } else if (msg.type === "answer:new" && msg.ask && (!msg.ask.patientId || msg.ask.patientId === patientId)) {
      if (msg.request && msg.request.patientId === patientId) {
        upsert(msg.request);
        renderFeed();
      }
      const answerText = String(msg.ask.answer || "").toUpperCase() || "—";
      elAskStatus.textContent = `Patient answered ${answerText}: "${msg.ask.question || ""}"`;
      elAskStatus.style.display = "block";
    } else if (msg.type === "ask:new" && msg.request && msg.request.patientId === patientId) {
      upsert(msg.request);
      renderFeed();
    } else if (msg.type === "settings:update" && msg.settings) {
      settings = { ...settings, ...msg.settings };
      renderChips();
      renderFeed();
      renderPatientMeta();
    } else if (msg.type === "presence") {
      const p = msg.presence || {};
      if (Number(p.caretakerCount || 0) > 0) elConn.textContent = "Live · real-time alerts enabled.";
    } else if (msg.type === "error") {
      elConn.textContent = `Realtime: ${msg.message}`;
    } else if (msg.type === "access:revoked") {
      elConn.textContent = "Your access to this patient changed.";
      loadPatients().catch(() => {});
    }
  };
  ws.onclose = () => {
    if (session && activePatientId === patientId) {
      elConn.textContent = "Reconnecting...";
      reconnectTimer = setTimeout(() => { if (session && activePatientId === patientId) connectWs(patientId); }, 2500);
    }
  };
}

async function registerPushToken(token) {
  if (!session || !token) return;
  try {
    await api("/api/caregiver/device-tokens", { method: "POST", body: { token, platform: "android" } });
  } catch { console.warn("Push token registration failed."); }
}

/* ---------------- release checking ---------------- */
const RELEASE_CHECK_URL = `${API_BASE}/api/releases/latest.json`;
const APP_VERSION = String(window.SP_APP_VERSION || "0");
const APP_BUILD = String(window.SP_APP_BUILD || "0");
let latestRelease = null;
let updateCheckTimer = null;

function setUpdateStatus(text, isError) {
  const node = document.getElementById("updateStatus");
  if (!node) return;
  node.textContent = text || "";
  node.style.color = isError ? "#B91C1C" : "";
}

function showUpdateCard(manifest) {
  const card = document.getElementById("updateCard");
  const text = document.getElementById("updateText");
  const dl = document.getElementById("downloadUpdateBtn");
  if (!card || !text) return;
  latestRelease = manifest;
  card.style.display = "block";
  const ver = `${manifest.versionName} (${manifest.versionCode})`;
  const notes = manifest.releaseNotesPath || "";
  text.innerHTML = `Installed: ${esc(APP_VERSION || "web")} � Latest: ${esc(ver)}<br/>` +
    (notes ? `Notes: ${esc(notes)}<br/>` : "");
  if (dl) dl.style.display = "inline-block";
  setUpdateStatus("");
}

function hideUpdateCard() {
  const card = document.getElementById("updateCard");
  if (card) card.style.display = "none";
  latestRelease = null;
}

function parseInstalledVersion() {
  let code = APP_BUILD ? Number(APP_BUILD) : 0;
  let name = APP_VERSION || "0";
  try {
    if (window.Capacitor && typeof window.Capacitor.getAppVersion === "function") {
      const v = window.Capacitor.getAppVersion();
      if (v && v.versionCode) { code = Number(v.versionCode) || code; name = String(v.versionName || name); }
    }
  } catch { /* keep web values */ }
  return { code, name };
}

async function checkForUpdates({ silent = false } = {}) {
  const btn = document.getElementById("checkUpdateBtn");
  if (btn) btn.disabled = true;
  if (!silent) setUpdateStatus("Checking for updates...");
  try {
    const res = await fetch(RELEASE_CHECK_URL, { cache: "no-store" });
    if (!res.ok) throw new Error(`Release check failed (${res.status})`);
    const manifest = await res.json();
    const problems = [];
    if (!manifest || typeof manifest !== "object") problems.push("manifest is not an object");
    if (manifest.packageId !== "com.strokepatients.caregiver") problems.push("package id mismatch");
    if (!/^[0-9a-f]{64}$/.test(String((manifest.apk || {}).sha256 || ""))) problems.push("apk.sha256 missing or invalid");
    if (problems.length) throw new Error(problems.join("; "));
    const installed = parseInstalledVersion();
    const latest = { versionCode: Number(manifest.versionCode || 0), versionName: String(manifest.versionName || "") };
    if (!latest.versionCode) throw new Error("Manifest has no versionCode");
    if (latest.versionCode <= installed.code) {
      hideUpdateCard();
      if (!silent) setUpdateStatus(`You are up to date (${installed.name}).`);
      return { status: "current", installed, latest };
    }
    showUpdateCard(manifest);
    if (!silent) setUpdateStatus(`Version ${latest.versionName} is available.`);
    return { status: "update", installed, latest, manifest };
  } catch (err) {
    hideUpdateCard();
    if (!silent) setUpdateStatus(`Update check unavailable: ${err.message || err}`, true);
    return { status: "error", message: err.message || String(err) };
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function downloadUpdate() {
  if (!latestRelease) return;
  const dl = document.getElementById("downloadUpdateBtn");
  const st = document.getElementById("updateStatus");
  const apk = latestRelease.apk || {};
  const url = apk.downloadUrl || `${API_BASE}/api/releases/download/stable/${apk.storagePath || ""}`;
  const sha = String(apk.sha256 || "").toLowerCase();
  if (dl) dl.disabled = true;
  if (st) st.textContent = "Downloading...";
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`Download failed (${res.status})`);
    const servedSha = (res.headers.get("x-content-sha256") || "").toLowerCase();
    if (!sha || !servedSha || servedSha !== sha) {
      throw new Error("Checksum could not be verified for this download");
    }
    const blob = await res.blob();
    if (st) st.textContent = `Downloaded ${Math.round(blob.size / 1024)} KB. SHA-256 matches.`;
    const nativeDl = window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.DownloadAndInstall;
    if (nativeDl && typeof nativeDl.download === "function") {
      const result = await nativeDl.download({ url, sha256: sha, fileName: "stroke-patients-caregiver.apk" });
      if (st) st.textContent = (result && result.message) || "Download finished. Opening the install prompt...";
      if (result && result.install && typeof window.SP_APK_INSTALL === "function") await window.SP_APK_INSTALL();
    } else {
      const a = document.createElement("a");
      a.href = url;
      a.download = "stroke-patients-caregiver.apk";
      document.body.appendChild(a);
      a.click();
      a.remove();
      if (st) st.textContent = "Download started. Check the SHA-256, then open the file and choose Install.";
    }
  } catch (err) {
    if (st) st.textContent = `Download failed: ${err.message || err}`;
    if (dl) dl.disabled = false;
  }
}

/* ---------------- actions ---------------- */
function showPairing(result) {
  const url = `${location.origin}${result.pairPath}`;
  const expires = new Date(result.expiresAt).toLocaleTimeString();
  elPairResult.innerHTML = `<strong>Pairing code: <span style="font-size:1.35rem;letter-spacing:0.18em;color:var(--deep-blue);">${esc(result.code)}</span></strong><br/>
    Valid until ${esc(expires)}. On the patient device, open <strong>/patient</strong> and enter this code, or open:<br/>
    <span style="overflow-wrap:anywhere;">${esc(url)}</span><br/>
    <button class="btn" id="copyPairBtn" type="button" style="margin-top:0.5rem;">Copy link</button>`;
  elPairResult.style.display = "block";
  const copyBtn = $("#copyPairBtn");
  if (copyBtn) copyBtn.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(url); elConn.textContent = "Pairing link copied."; } catch { /* ignore */ }
  });
}

async function enterApp() {
  $("#loginView").hidden = true;
  $("#appView").hidden = false;
  $("#profilePill").style.display = "inline";
  $("#profilePill").textContent = session.profile.displayName || session.profile.email || "";
  $("#logoutBtn").style.display = "inline-flex";
  dataset = await api("/api/needs");
  renderChips();
  window.SP_CAREGIVER_REGISTER_PUSH = registerPushToken;
  window.addEventListener("sp:open-patient", (ev) => {
    const id = ev.detail && ev.detail.patientId;
    if (id && patients.some((p) => p.id === id)) selectPatient(id).catch(() => {});
  });
  await loadPatients();
  if (patients.length && activePatientId) await selectPatient(activePatientId);
  try { window.dispatchEvent(new CustomEvent("sp:caregiver-ready")); } catch { /* ignore */ }
  checkForUpdates().then((res) => {
    if (res.status === "update") {
      clearInterval(updateCheckTimer);
      updateCheckTimer = setInterval(() => checkForUpdates({ silent: true }), 6 * 60 * 60 * 1000);
    }
  });
}

function showLogin(message = "") {
  $("#appView").hidden = true;
  $("#loginView").hidden = false;
  $("#profilePill").style.display = "none";
  $("#logoutBtn").style.display = "none";
  $("#loginError").textContent = message;
  closeWs();
}

/* ---------------- events ---------------- */
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#loginError").textContent = "";
  const btn = $("#loginBtn");
  btn.disabled = true;
  try {
    const r = await fetch(`${cfg.supabaseUrl}/auth/v1/token?grant_type=password`, {
      method: "POST",
      headers: { apikey: cfg.supabasePublishableKey, "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("#loginEmail").value.trim(), password: $("#loginPassword").value }),
    });
    if (!r.ok) throw new Error("Invalid email or password.");
    const d = await r.json();
    saveSession({ accessToken: d.access_token, refreshToken: d.refresh_token, profile: null });
    const me = await api("/api/auth/me");
    if (me.role !== "caregiver") { saveSession(null); throw new Error("This account is not a caregiver account."); }
    session.profile = me;
    saveSession(session);
    await enterApp();
  } catch (err) {
    showLogin(err.message || "Sign in failed.");
  } finally { btn.disabled = false; }
});

$("#logoutBtn").addEventListener("click", async () => {
  try { await api("/api/auth/logout", { method: "POST" }); } catch { /* ignore */ }
  closeWs();
  saveSession(null);
  patients = [];
  requests = [];
  activePatientId = "";
  showLogin();
});

elPatientSelect.addEventListener("change", () => selectPatient(elPatientSelect.value).catch((e) => { elConn.textContent = e.message; }));
$("#refreshBtn").addEventListener("click", () => loadPatients().catch((e) => { elConn.textContent = e.message; }));

$("#newPatientBtn").addEventListener("click", () => {
  const card = $("#createPatientCard");
  card.style.display = card.style.display === "none" ? "block" : "none";
  $("#createPatientError").textContent = "";
  if (card.style.display === "block") $("#newPatientName").focus();
});
$("#cancelCreateBtn").addEventListener("click", () => { $("#createPatientCard").style.display = "none"; });
$("#createPatientForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#createPatientError").textContent = "";
  const name = $("#newPatientName").value.trim();
  if (!name) return;
  try {
    const created = await api("/api/caregiver/patients", {
      method: "POST",
      body: { displayName: name, preferredLanguage: $("#newPatientLang").value },
    });
    $("#newPatientName").value = "";
    $("#createPatientCard").style.display = "none";
    await loadPatients(created.patient.id);
    elConn.textContent = `Patient created: ${created.patient.patientCode}. Generate a pairing code to connect the device.`;
  } catch (err) { $("#createPatientError").textContent = err.message; }
});

$("#pairBtn").addEventListener("click", async () => {
  if (!activePatientId) { elConn.textContent = "Select or create a patient first."; return; }
  try {
    const result = await api(`/api/caregiver/patients/${activePatientId}/pairing-codes`, { method: "POST", body: { ttlMinutes: 15 } });
    showPairing(result);
  } catch (err) { elConn.textContent = err.message; }
});

$("#checkUpdateBtn").addEventListener("click", () => checkForUpdates());
$("#downloadUpdateBtn").addEventListener("click", downloadUpdate);

$("#askForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("#askInput");
  const q = input.value.trim();
  if (!q) return;
  if (sendAsk(q)) input.value = "";
});

/* ---------------- boot ---------------- */
(async function boot() {
  try {
    cfg = await getConfig();
  } catch {
    showLogin("Could not reach the server. Check that the backend is running.");
    return;
  }
  const stored = localStorage.getItem(SESSION_KEY);
  if (stored) {
    try { session = JSON.parse(stored); } catch { session = null; }
  }
  if (session?.accessToken) {
    try {
      const me = await api("/api/auth/me");
      if (me.role === "caregiver") { session.profile = me; saveSession(session); await enterApp(); return; }
      saveSession(null);
    } catch {
      if (await refreshSession()) {
        try {
          const me = await api("/api/auth/me");
          if (me.role === "caregiver") { session.profile = me; saveSession(session); await enterApp(); return; }
        } catch { /* ignore */ }
      }
      saveSession(null);
    }
  }
  showLogin();
})();
