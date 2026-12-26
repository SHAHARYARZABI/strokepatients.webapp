/* Admin Dashboard client. Uses Supabase Auth (publishable key) + FastAPI admin API. */
const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtDate = (v) => { if (!v) return "—"; const d = new Date(v); return isNaN(d) ? String(v) : d.toLocaleString(); };

const SESSION_KEY = "sp_admin_session";
const API_BASE = (window.SP_API_BASE || "").replace(/\/$/, "");
let cfg = null;
let session = null;
let currentSection = "overview";
let patientsCache = [];
let caregiversCache = [];
let toastTimer = null;

function saveSession(next) {
  session = next;
  if (next) localStorage.setItem(SESSION_KEY, JSON.stringify(next));
  else localStorage.removeItem(SESSION_KEY);
}
function showToast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = `adm-toast${isError ? " err" : ""}`;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
}

async function refreshSession() {
  if (!session || !session.refreshToken) return false;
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
    try { const d = await res.json(); if (d && d.detail) msg = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail); } catch { /* ignore */ }
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

/* ---------------- auth ---------------- */
async function signIn(email, password) {
  const r = await fetch(`${cfg.supabaseUrl}/auth/v1/token?grant_type=password`, {
    method: "POST",
    headers: { apikey: cfg.supabasePublishableKey, "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!r.ok) throw new Error("Invalid email or password.");
  const d = await r.json();
  saveSession({ accessToken: d.access_token, refreshToken: d.refresh_token, profile: null });
  const me = await api("/api/auth/me");
  if (me.role !== "admin") {
    saveSession(null);
    throw new Error("This account is not an administrator.");
  }
  session.profile = me;
  saveSession(session);
}

async function enterApp() {
  $("#loginView").hidden = true;
  $("#bootView").hidden = true;
  $("#appView").hidden = false;
  $("#userName").textContent = `${session.profile.displayName || ""} · ${session.profile.email || ""}`;
  await navigate("overview");
}

function showLogin(message = "") {
  $("#bootView").hidden = true;
  $("#appView").hidden = true;
  $("#loginView").hidden = false;
  $("#loginError").textContent = message;
}

/* ---------------- modal / toast ---------------- */
function openModal(title, html) {
  $("#modalTitle").textContent = title;
  $("#modalBody").innerHTML = html;
  $("#modal").hidden = false;
}
function closeModal() { $("#modal").hidden = true; $("#modalBody").innerHTML = ""; }

/* ---------------- navigation ---------------- */
const SECTION_TITLES = {
  overview: "Overview", patients: "Patients", caregivers: "Caregivers", requests: "Requests",
  history: "Communication History", devices: "Devices & Pairing", notifications: "Notifications",
  audit: "Audit Logs", settings: "Settings",
};
const loaders = {
  overview: loadOverview, patients: loadPatients, caregivers: loadCaregivers, requests: loadRequests,
  history: loadHistory, devices: loadDevices, notifications: loadNotifications, audit: loadAudit, settings: loadSettings,
};

async function navigate(section) {
  currentSection = section;
  $("#pageTitle").textContent = SECTION_TITLES[section] || section;
  document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.section === section));
  Object.keys(SECTION_TITLES).forEach((s) => { $(`#section-${s}`).hidden = s !== section; });
  try { await loaders[section](); } catch (e) { showToast(e.message, true); }
}

async function ensurePatients(force = false) {
  if (!patientsCache.length || force) patientsCache = await api("/api/admin/patients");
  return patientsCache;
}
async function ensureCaregivers(force = false) {
  if (!caregiversCache.length || force) caregiversCache = await api("/api/admin/caregivers");
  return caregiversCache;
}
function statusBadge(status) {
  const s = String(status || "");
  return `<span class="adm-badge ${esc(s)}">${esc(s.replace("_", " "))}</span>`;
}
function patientOptions(selected = "") {
  return patientsCache.map((p) => `<option value="${esc(p.id)}" ${p.id === selected ? "selected" : ""}>${esc(p.displayName)} · ${esc(p.patientCode)}</option>`).join("");
}

/* ---------------- overview ---------------- */
async function loadOverview() {
  const data = await api("/api/admin/overview");
  const c = data.counts || {};
  const auditRows = (data.recentAudit || []).map((a) => `<tr>
      <td>${esc(fmtDate(a.createdAt))}</td><td>${esc(a.actorName || a.actorRole)}</td>
      <td><strong>${esc(a.action)}</strong></td><td>${esc(a.entityType)} ${a.entityId ? `· ${esc(String(a.entityId).slice(0, 8))}…` : ""}</td>
    </tr>`).join("") || `<tr><td colspan="4" class="adm-empty">No audit events yet.</td></tr>`;
  $("#section-overview").innerHTML = `
    <div class="adm-stats">
      <div class="adm-stat"><span>Patients</span><strong>${Number(c.patients || 0)}</strong></div>
      <div class="adm-stat"><span>Caregivers</span><strong>${Number(c.caregivers || 0)}</strong></div>
      <div class="adm-stat"><span>Active devices</span><strong>${Number(c.activeDevices || 0)}</strong></div>
      <div class="adm-stat"><span>Open requests</span><strong>${Number(c.openRequests || 0)}</strong></div>
      <div class="adm-stat"><span>Active assignments</span><strong>${Number(c.activeAssignments || 0)}</strong></div>
    </div>
    <div class="adm-card">
      <h3>Recent activity</h3>
      <div class="adm-table-wrap" style="box-shadow:none;">
        <table class="adm-table"><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th></tr></thead>
        <tbody>${auditRows}</tbody></table>
      </div>
    </div>`;
}

/* ---------------- patients ---------------- */
async function loadPatients() {
  await Promise.all([ensurePatients(true), ensureCaregivers(true)]);
  const rows = patientsCache.map((p) => `<tr>
      <td><strong>${esc(p.displayName)}</strong><div class="meta">${esc(p.patientCode)}</div></td>
      <td>${esc(p.preferredLanguage)}</td>
      <td>${statusBadge(p.status)}</td>
      <td>${(p.caregivers || []).map((c) => `<span class="adm-chip">${esc(c.displayName || c.email || "Caregiver")}</span>`).join("") || '<span class="adm-muted">Unassigned</span>'}</td>
      <td>${esc(fmtDate(p.createdAt))}</td>
      <td><button class="btn" data-view="${esc(p.id)}">View</button></td>
    </tr>`).join("") || `<tr><td colspan="6" class="adm-empty">No patient profiles yet. Create the first one.</td></tr>`;
  $("#section-patients").innerHTML = `
    <div class="adm-toolbar">
      <p class="adm-muted" style="margin:0;">Both Admin and Caregivers can create patient profiles. Caregiver-created profiles are auto-assigned to the creator.</p>
      <button id="newPatientBtn" class="btn btn-primary">New Patient</button>
    </div>
    <div class="adm-table-wrap"><table class="adm-table">
      <thead><tr><th>Patient</th><th>Language</th><th>Status</th><th>Caregivers</th><th>Created</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  $("#newPatientBtn").addEventListener("click", () => openCreatePatientModal());
  document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => openPatientDetail(b.dataset.view).catch((e) => showToast(e.message, true))));
}

function openCreatePatientModal() {
  const caregivers = caregiversCache.filter((c) => c.isActive);
  const checks = caregivers.map((c) => `<label><input type="checkbox" value="${esc(c.id)}" class="adm-cg-check" /> ${esc(c.displayName)} (${esc(c.email)})</label>`).join("") || '<span class="adm-muted">No active caregivers yet.</span>';
  openModal("Create Patient Profile", `
    <form id="createPatientForm" class="adm-list">
      <div class="adm-field"><label for="cpName">Patient name (required)</label><input id="cpName" class="adm-input" maxlength="100" required /></div>
      <div class="adm-form-row">
        <div class="adm-field"><label for="cpLang">Preferred language</label><select id="cpLang" class="adm-select"><option value="en">English</option><option value="ur">Roman Urdu</option></select></div>
        <div class="adm-field"><label for="cpMethod">Selection method</label><select id="cpMethod" class="adm-select">
          <option value="pointer_dwell">Hover Dwell</option><option value="blink_scan">Blink Scan</option><option value="eye_gaze">Eye Gaze</option>
          <option value="face_switch">Face Switch</option><option value="key_button">Key / Button</option><option value="voice">Voice</option></select></div>
      </div>
      <div class="adm-field"><label for="cpNotes">Communication notes (optional, non-medical)</label><textarea id="cpNotes" class="adm-textarea" maxlength="500"></textarea></div>
      <div><label class="adm-label">Assign caregiver(s) — optional</label><div class="adm-check-row">${checks}</div></div>
      <div class="adm-actions"><button type="submit" class="btn btn-primary">Create Patient</button></div>
    </form>`);
  $("#createPatientForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const caregiverIds = Array.from(document.querySelectorAll(".adm-cg-check:checked")).map((x) => x.value);
    try {
      await api("/api/admin/patients", { method: "POST", body: {
        displayName: $("#cpName").value.trim(), preferredLanguage: $("#cpLang").value,
        selectionMethod: $("#cpMethod").value, notes: $("#cpNotes").value.trim() || null, caregiverIds,
      }});
      closeModal(); showToast("Patient profile created."); await navigate("patients");
    } catch (err) { showToast(err.message, true); }
  });
}

async function openPatientDetail(patientId) {
  const d = await api(`/api/admin/patients/${patientId}`);
  const p = d.patient;
  const caregivers = await ensureCaregivers();
  await ensurePatients(true);
  const assignments = (d.assignments || []).map((a) => `
    <div class="adm-list-item">
      <strong>${esc(a.displayName || a.email)}</strong>
      <div class="meta">${esc(a.email)} · assigned ${esc(fmtDate(a.assignedAt))}</div>
      <div class="adm-check-row" data-assignment="${esc(a.caregiverId)}">
        <label><input type="checkbox" class="perm" data-perm="canReceiveRequests" ${a.permissions.canReceiveRequests ? "checked" : ""}/> Receive requests</label>
        <label><input type="checkbox" class="perm" data-perm="canReply" ${a.permissions.canReply ? "checked" : ""}/> Reply</label>
        <label><input type="checkbox" class="perm" data-perm="canAsk" ${a.permissions.canAsk ? "checked" : ""}/> Ask</label>
        <label><input type="checkbox" class="perm" data-perm="canManageDevices" ${a.permissions.canManageDevices ? "checked" : ""}/> Manage devices</label>
      </div>
      <div class="adm-actions">
        <button class="btn" data-save-assignment="${esc(a.caregiverId)}">Save permissions</button>
        <button class="btn btn-danger" data-remove-assignment="${esc(a.caregiverId)}">Remove</button>
      </div>
    </div>`).join("") || '<div class="adm-empty">No caregivers assigned yet. Requests will be stored but no caregiver is notified.</div>';
  const assignedIds = new Set((d.assignments || []).map((a) => a.caregiverId));
  const addOptions = caregivers.filter((c) => c.isActive && !assignedIds.has(c.id))
    .map((c) => `<option value="${esc(c.id)}">${esc(c.displayName)} · ${esc(c.email)}</option>`).join("");
  const devices = (d.devices || []).map((dev) => `<div class="adm-list-item">
      <strong>${esc(dev.deviceLabel)} <span class="adm-badge ${esc(dev.status)}">${esc(dev.status)}</span></strong>
      <div class="meta">Last seen: ${esc(fmtDate(dev.lastSeenAt))} · Created: ${esc(fmtDate(dev.createdAt))}</div>
      ${dev.status === "active" ? `<div class="adm-actions"><button class="btn btn-danger" data-revoke-device="${esc(dev.id)}">Revoke device</button></div>` : ""}
    </div>`).join("") || '<div class="adm-empty">No device paired yet.</div>';
  const requests = (d.requests || []).map((r) => `<div class="adm-list-item">
      <strong>${esc(r.needName?.en || "Request")} <span class="adm-badge ${esc(r.urgency)}">${esc(r.urgency)}</span> <span class="adm-badge">${esc(r.stage)}</span></strong>
      <div class="meta">${esc(fmtDate(r.timestamp))} · ${esc(r.language)} · ${esc(r.source)}</div>
      <p style="margin:0.35rem 0 0; font-size:0.9rem;">${esc(r.message)}</p>
    </div>`).join("") || '<div class="adm-empty">No requests yet.</div>';

  openModal(`Patient · ${p.displayName}`, `
    <div class="adm-list">
      <div class="adm-toolbar">
        <div><strong>${esc(p.patientCode)}</strong> ${statusBadge(p.status)}</div>
        <div class="adm-actions" style="margin:0;">
          <button class="btn" id="detailRequestsBtn">Open requests</button>
          <button class="btn" id="detailHistoryBtn">Open history</button>
          ${p.status !== "archived" ? `<button class="btn btn-danger" id="archivePatientBtn">Archive</button>` : ""}
        </div>
      </div>
      <div class="adm-card">
        <h3>Profile</h3>
        <form id="editPatientForm" class="adm-list">
          <div class="adm-form-row">
            <div class="adm-field"><label for="epName">Name</label><input id="epName" class="adm-input" maxlength="100" value="${esc(p.displayName)}" /></div>
            <div class="adm-field"><label for="epLang">Language</label><select id="epLang" class="adm-select">
              <option value="en" ${p.preferredLanguage === "en" ? "selected" : ""}>English</option>
              <option value="ur" ${p.preferredLanguage === "ur" ? "selected" : ""}>Roman Urdu</option></select></div>
            <div class="adm-field"><label for="epMethod">Selection method</label><select id="epMethod" class="adm-select">
              ${["pointer_dwell","voice","key_button","blink_scan","eye_gaze","face_switch"].map((m) => `<option value="${m}" ${p.selectionMethod === m ? "selected" : ""}>${m.replace("_"," ")}</option>`).join("")}
            </select></div>
          </div>
          <div class="adm-field"><label for="epNotes">Communication notes</label><textarea id="epNotes" class="adm-textarea" maxlength="500">${esc(p.notes || "")}</textarea></div>
          <div class="adm-actions"><button type="submit" class="btn btn-primary">Save profile</button></div>
        </form>
      </div>
      <div class="adm-card">
        <h3>Care team</h3>
        <div class="adm-list">${assignments}</div>
        ${addOptions ? `<div class="adm-form-row" style="margin-top:0.8rem;">
          <div class="adm-field"><label for="addCaregiverSelect">Add caregiver</label><select id="addCaregiverSelect" class="adm-select">${addOptions}</select></div>
          <button class="btn" id="addCaregiverBtn">Assign</button></div>` : ""}
      </div>
      <div class="adm-card">
        <h3>Device pairing</h3>
        <p class="adm-muted">Generate a one-time code valid for 15 minutes. The patient enters it on the Patient screen, or opens the pairing link/QR target.</p>
        <button class="btn btn-primary" id="genPairingBtn">Generate pairing code</button>
        <div id="pairingResult"></div>
        <div class="adm-list" style="margin-top:0.8rem;">${devices}</div>
      </div>
      <div class="adm-card"><h3>Recent requests</h3><div class="adm-list">${requests}</div></div>
    </div>`);

  $("#editPatientForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/admin/patients/${patientId}`, { method: "PATCH", body: {
        displayName: $("#epName").value.trim(), preferredLanguage: $("#epLang").value,
        selectionMethod: $("#epMethod").value, notes: $("#epNotes").value.trim() || null,
      }});
      showToast("Patient profile updated."); await openPatientDetail(patientId);
    } catch (err) { showToast(err.message, true); }
  });
  const archiveBtn = $("#archivePatientBtn");
  if (archiveBtn) archiveBtn.addEventListener("click", async () => {
    if (!confirm("Archive this patient? Devices and sessions will be revoked.")) return;
    try { await api(`/api/admin/patients/${patientId}/archive`, { method: "POST" }); showToast("Patient archived."); closeModal(); await navigate("patients"); }
    catch (err) { showToast(err.message, true); }
  });
  document.querySelectorAll("[data-save-assignment]").forEach((btn) => btn.addEventListener("click", async () => {
    const cgId = btn.dataset.saveAssignment;
    const row = document.querySelector(`[data-assignment="${cgId}"]`);
    const permissions = {};
    row.querySelectorAll(".perm").forEach((cb) => { permissions[cb.dataset.perm] = cb.checked; });
    try { await api(`/api/admin/patients/${patientId}/caregivers/${cgId}`, { method: "PATCH", body: { permissions } }); showToast("Permissions saved."); }
    catch (err) { showToast(err.message, true); }
  }));
  document.querySelectorAll("[data-remove-assignment]").forEach((btn) => btn.addEventListener("click", async () => {
    if (!confirm("Remove this caregiver's access to the patient?")) return;
    try { await api(`/api/admin/patients/${patientId}/caregivers/${btn.dataset.removeAssignment}`, { method: "DELETE" }); showToast("Caregiver removed."); await openPatientDetail(patientId); }
    catch (err) { showToast(err.message, true); }
  }));
  const addBtn = $("#addCaregiverBtn");
  if (addBtn) addBtn.addEventListener("click", async () => {
    try { await api(`/api/admin/patients/${patientId}/caregivers`, { method: "POST", body: { caregiverId: $("#addCaregiverSelect").value } }); showToast("Caregiver assigned."); await openPatientDetail(patientId); }
    catch (err) { showToast(err.message, true); }
  });
  $("#genPairingBtn").addEventListener("click", async () => {
    try {
      const r = await api(`/api/admin/patients/${patientId}/pairing-codes`, { method: "POST", body: { ttlMinutes: 15 } });
      const url = `${location.origin}${r.pairPath}`;
      $("#pairingResult").innerHTML = `<div class="adm-pairing">Pairing code: <code>${esc(r.code)}</code><br/>
        Expires: ${esc(fmtDate(r.expiresAt))}<br/>Patient link: <span style="overflow-wrap:anywhere;">${esc(url)}</span><br/>
        <button class="btn" id="copyPairLink" style="margin-top:0.5rem;">Copy link</button></div>`;
      $("#copyPairLink").addEventListener("click", async () => { try { await navigator.clipboard.writeText(url); showToast("Link copied."); } catch { showToast("Copy failed."); } });
    } catch (err) { showToast(err.message, true); }
  });
  document.querySelectorAll("[data-revoke-device]").forEach((btn) => btn.addEventListener("click", async () => {
    if (!confirm("Revoke this device? The patient session ends immediately.")) return;
    try { await api(`/api/admin/devices/${btn.dataset.revokeDevice}`, { method: "DELETE" }); showToast("Device revoked."); await openPatientDetail(patientId); }
    catch (err) { showToast(err.message, true); }
  }));
  $("#detailRequestsBtn").addEventListener("click", () => { closeModal(); stateRequestPatient = patientId; navigate("requests"); });
  $("#detailHistoryBtn").addEventListener("click", () => { closeModal(); stateRequestPatient = patientId; navigate("history"); });
}
let stateRequestPatient = "";

/* ---------------- caregivers ---------------- */
async function loadCaregivers() {
  caregiversCache = await api("/api/admin/caregivers");
  const rows = caregiversCache.map((c) => `<tr>
      <td><strong>${esc(c.displayName)}</strong><div class="meta">${esc(c.email)}</div></td>
      <td>${esc(c.phone || "—")}</td><td>${Number(c.patientCount || 0)} assigned</td>
      <td>${statusBadge(c.isActive ? "active" : "suspended")}</td>
      <td><div class="adm-actions" style="margin:0;">
        ${c.isActive ? `<button class="btn btn-danger" data-disable-cg="${esc(c.id)}">Disable</button>` : `<button class="btn" data-enable-cg="${esc(c.id)}">Enable</button>`}
      </div></td></tr>`).join("") || `<tr><td colspan="5" class="adm-empty">No caregiver accounts yet.</td></tr>`;
  $("#section-caregivers").innerHTML = `
    <div class="adm-card">
      <h3>Create caregiver account</h3>
      <form id="createCaregiverForm" class="adm-list">
        <div class="adm-form-row">
          <div class="adm-field"><label for="ccEmail">Email</label><input id="ccEmail" type="email" class="adm-input" required /></div>
          <div class="adm-field"><label for="ccName">Display name</label><input id="ccName" class="adm-input" maxlength="100" required /></div>
          <div class="adm-field"><label for="ccPhone">Phone (optional)</label><input id="ccPhone" class="adm-input" maxlength="30" /></div>
          <div class="adm-field"><label for="ccPass">Temporary password (min 8)</label><input id="ccPass" type="password" class="adm-input" minlength="8" required /></div>
        </div>
        <label style="display:inline-flex;gap:0.4rem;align-items:center;font-size:0.86rem;"><input id="ccCanCreate" type="checkbox" checked /> Allow this caregiver to create patient profiles</label>
        <div class="adm-actions"><button class="btn btn-primary" type="submit">Create Caregiver</button></div>
      </form>
    </div>
    <div class="adm-table-wrap"><table class="adm-table">
      <thead><tr><th>Caregiver</th><th>Phone</th><th>Patients</th><th>Status</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
  $("#createCaregiverForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const body = { email: $("#ccEmail").value.trim(), displayName: $("#ccName").value.trim(), phone: $("#ccPhone").value.trim() || null, temporaryPassword: $("#ccPass").value, canCreatePatients: $("#ccCanCreate").checked };
      await api("/api/admin/caregivers", { method: "POST", body });
      showToast("Caregiver account created.");
      await navigate("caregivers");
    } catch (err) { showToast(err.message, true); }
  });
  document.querySelectorAll("[data-disable-cg]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Disable this caregiver? Their sessions and device tokens are revoked.")) return;
    try { await api(`/api/admin/caregivers/${b.dataset.disableCg}/disable`, { method: "POST" }); showToast("Caregiver disabled."); await navigate("caregivers"); }
    catch (err) { showToast(err.message, true); }
  }));
  document.querySelectorAll("[data-enable-cg]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/admin/caregivers/${b.dataset.enableCg}/enable`, { method: "POST" }); showToast("Caregiver enabled."); await navigate("caregivers"); }
    catch (err) { showToast(err.message, true); }
  }));
}

/* ---------------- patient scoped sections ---------------- */
async function renderPatientScoped(section, onLoad) {
  await ensurePatients(true);
  if (!patientsCache.length) {
    $(`#section-${section}`).innerHTML = `<div class="adm-card adm-empty">No patients yet. Create a patient first.</div>`;
    return;
  }
  const selected = patientsCache.some((p) => p.id === stateRequestPatient) ? stateRequestPatient : patientsCache[0].id;
  stateRequestPatient = selected;
  $(`#section-${section}`).innerHTML = `
    <div class="adm-toolbar">
      <div class="adm-toolbar-left"><label class="adm-label" for="scopedPatient-${section}" style="margin:0;">Patient</label>
        <select id="scopedPatient-${section}" class="adm-select" style="max-width:340px;">${patientOptions(selected)}</select></div>
    </div>
    <div id="scopedBody-${section}" class="adm-list"></div>`;
  $(`#scopedPatient-${section}`).addEventListener("change", async (e) => { stateRequestPatient = e.target.value; await onLoad(stateRequestPatient); });
  await onLoad(selected);
}

function requestCards(requests) {
  return requests.map((r) => `<div class="adm-list-item">
      <strong>${esc(r.needName?.[r.language] || r.needName?.en || "Request")} · <span class="adm-badge ${esc(r.urgency)}">${esc(r.urgency)}</span> <span class="adm-badge">${esc(r.stage)}</span></strong>
      <div class="meta">${esc(fmtDate(r.timestamp))} · ${esc(r.language)} · ${esc(r.source)} · ${esc(r.selectionMethod || "")}</div>
      <p style="margin:0.35rem 0 0; font-size:0.9rem;">${esc(r.message)}</p>
      ${r.askPrompt ? `<p class="meta" style="margin:0.35rem 0 0;">Question: “${esc(r.askPrompt.question)}” — ${r.askPrompt.answer ? `Answered: ${esc(r.askPrompt.answer.toUpperCase())}` : "Waiting for patient"}</p>` : ""}
      ${r.replySent ? `<p class="meta" style="margin:0.35rem 0 0; color:#059669;">Replied: ${esc(r.replySent.text)}</p>` : ""}
    </div>`).join("") || '<div class="adm-empty">No requests for this patient.</div>';
}

async function loadRequests() {
  await renderPatientScoped("requests", async (pid) => {
    const rows = await api(`/api/admin/patients/${pid}/requests?limit=100`);
    $("#scopedBody-requests").innerHTML = requestCards(rows);
  });
}

async function loadHistory() {
  await renderPatientScoped("history", async (pid) => {
    const rows = await api(`/api/admin/patients/${pid}/history?limit=200`);
    const tr = rows.map((h) => `<tr><td>${esc(fmtDate(h.createdAt))}</td><td><strong>${esc(h.eventType)}</strong></td><td>${esc(h.actorType)}</td><td>${esc(h.requestId ? String(h.requestId).slice(0, 8) + "…" : "—")}</td><td class="meta">${esc(JSON.stringify(h.payload || {}))}</td></tr>`).join("") || `<tr><td colspan="5" class="adm-empty">No history events.</td></tr>`;
    $("#scopedBody-history").innerHTML = `<div class="adm-table-wrap"><table class="adm-table"><thead><tr><th>Time</th><th>Event</th><th>Actor</th><th>Request</th><th>Details</th></tr></thead><tbody>${tr}</tbody></table></div>`;
  });
}

async function loadDevices() {
  await renderPatientScoped("devices", async (pid) => {
    const [devices, patientDetail] = await Promise.all([
      api(`/api/admin/patients/${pid}/devices`),
      api(`/api/admin/patients/${pid}`),
    ]);
    const patient = patientDetail.patient;
    const list = devices.map((dev) => `<div class="adm-list-item">
        <strong>${esc(dev.deviceLabel)} <span class="adm-badge ${esc(dev.status)}">${esc(dev.status)}</span></strong>
        <div class="meta">Last seen: ${esc(fmtDate(dev.lastSeenAt))} · Created: ${esc(fmtDate(dev.createdAt))}</div>
        ${dev.status === "active" ? `<div class="adm-actions"><button class="btn btn-danger" data-revoke-device="${esc(dev.id)}">Revoke device</button></div>` : ""}
      </div>`).join("") || '<div class="adm-empty">No devices paired for this patient.</div>';
    $("#scopedBody-devices").innerHTML = `
      <div class="adm-card">
        <h3>${esc(patient.displayName)} · ${esc(patient.patientCode)} ${statusBadge(patient.status)}</h3>
        <p class="adm-muted">Generate a one-time pairing code (valid 15 minutes) or open the patient link on the patient device.</p>
        <button class="btn btn-primary" id="devGenPairing">Generate pairing code</button>
        <div id="devPairingResult"></div>
      </div>
      <div class="adm-card"><h3>Devices</h3><div class="adm-list">${list}</div></div>`;
    $("#devGenPairing").addEventListener("click", async () => {
      try {
        const r = await api(`/api/admin/patients/${pid}/pairing-codes`, { method: "POST", body: { ttlMinutes: 15 } });
        $("#devPairingResult").innerHTML = `<div class="adm-pairing">Pairing code: <code>${esc(r.code)}</code><br/>Expires: ${esc(fmtDate(r.expiresAt))}<br/>Link: ${esc(location.origin + r.pairPath)}</div>`;
      } catch (err) { showToast(err.message, true); }
    });
    document.querySelectorAll("[data-revoke-device]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Revoke this device? The patient session ends immediately.")) return;
      try { await api(`/api/admin/devices/${b.dataset.revokeDevice}`, { method: "DELETE" }); showToast("Device revoked."); await loadDevices(); }
      catch (err) { showToast(err.message, true); }
    }));
  });
}

/* ---------------- notifications / audit / settings ---------------- */
async function loadNotifications() {
  const rows = await api("/api/admin/notifications?limit=150");
  const tr = rows.map((n) => `<tr><td>${esc(fmtDate(n.createdAt))}</td><td>${esc(n.recipientName || n.recipientProfileId)}</td><td><strong>${esc(n.title)}</strong><div class="meta">${esc(n.body)}</div></td><td>${statusBadge(n.status)}</td><td>${esc(fmtDate(n.sentAt))}</td></tr>`).join("") || `<tr><td colspan="5" class="adm-empty">No notifications recorded yet.</td></tr>`;
  $("#section-notifications").innerHTML = `<div class="adm-table-wrap"><table class="adm-table"><thead><tr><th>Time</th><th>Recipient</th><th>Notification</th><th>Status</th><th>Sent</th></tr></thead><tbody>${tr}</tbody></table></div>
    <p class="adm-muted">Push delivery requires a configured Firebase service account on the backend. Without it, notifications are stored with status “skipped”.</p>`;
}

async function loadAudit() {
  const rows = await api("/api/admin/audit-logs?limit=200");
  const tr = rows.map((a) => `<tr><td>${esc(fmtDate(a.createdAt))}</td><td>${esc(a.actorName || a.actorEmail || "System")}<div class="meta">${esc(a.actorRole)}</div></td><td><strong>${esc(a.action)}</strong></td><td>${esc(a.entityType)} ${a.entityId ? `· ${esc(String(a.entityId).slice(0, 8))}…` : ""}</td><td class="meta">${esc(JSON.stringify(a.metadata || {}))}</td></tr>`).join("") || `<tr><td colspan="5" class="adm-empty">No audit events.</td></tr>`;
  $("#section-audit").innerHTML = `<div class="adm-table-wrap"><table class="adm-table"><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th></tr></thead><tbody>${tr}</tbody></table></div>`;
}

async function loadSettings() {
  const s = await api("/api/admin/settings");
  $("#section-settings").innerHTML = `
    <div class="adm-card" style="max-width:620px;">
      <h3>System settings</h3>
      <p class="adm-muted">Non-secret settings only. Changes are recorded in the audit log.</p>
      <form id="settingsForm" class="adm-list">
        <div class="adm-field"><label for="setLang">Default language</label>
          <select id="setLang" class="adm-select"><option value="en" ${s.default_language === "ur" ? "" : "selected"}>English</option><option value="ur" ${s.default_language === "ur" ? "selected" : ""}>Roman Urdu</option></select></div>
        <div class="adm-field"><label for="setRetention">History retention (days, advisory)</label>
          <input id="setRetention" type="number" min="1" max="3650" class="adm-input" value="${esc(s.history_retention_days ?? 365)}" /></div>
        <div class="adm-actions"><button class="btn btn-primary" type="submit">Save settings</button></div>
      </form>
    </div>`;
  $("#settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/settings", { method: "PATCH", body: { settings: { default_language: $("#setLang").value, history_retention_days: Number($("#setRetention").value) } } });
      showToast("Settings saved.");
    } catch (err) { showToast(err.message, true); }
  });
}

/* ---------------- boot ---------------- */
async function boot() {
  try {
    cfg = await (await fetch(`${API_BASE}/api/config`)).json();
    const stored = localStorage.getItem(SESSION_KEY);
    if (stored) {
      try { session = JSON.parse(stored); } catch { session = null; }
    }
    if (session?.accessToken) {
      try {
        const me = await api("/api/auth/me");
        if (me.role === "admin") { session.profile = me; saveSession(session); return enterApp(); }
        saveSession(null);
      } catch {
        if (!(await refreshSession())) {
          saveSession(null);
        } else {
          const me = await api("/api/auth/me");
          if (me.role === "admin") { session.profile = me; saveSession(session); return enterApp(); }
          saveSession(null);
        }
      }
    }
    showLogin();
  } catch {
    showLogin("Could not reach the server. Check that the backend is running.");
  }
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#loginError").textContent = "";
  const btn = $("#loginBtn");
  btn.disabled = true;
  try {
    await signIn($("#loginEmail").value.trim(), $("#loginPassword").value);
    await enterApp();
  } catch (err) {
    $("#loginError").textContent = err.message || "Sign in failed.";
  } finally { btn.disabled = false; }
});
$("#logoutBtn").addEventListener("click", async () => {
  try { await api("/api/auth/logout", { method: "POST" }); } catch { /* ignore */ }
  saveSession(null);
  showLogin();
});
$("#nav").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-section]");
  if (!btn) return;
  navigate(btn.dataset.section).catch((err) => showToast(err.message, true));
});
$("#refreshBtn").addEventListener("click", () => navigate(currentSection).catch((err) => showToast(err.message, true)));
$("#modalClose").addEventListener("click", closeModal);
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

boot();
