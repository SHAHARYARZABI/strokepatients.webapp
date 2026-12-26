import { startLocalTracker } from "/static/tracker.js";

const elLang = document.getElementById("language");
const elMethod = document.getElementById("selectionMethod");
const elSpeed = document.getElementById("scanSpeedSec");
const elGesture = document.getElementById("faceGesture");
const elTh = document.getElementById("faceThreshold");
const elThVal = document.getElementById("thVal");
const elMsg = document.getElementById("calibMsg");
const elVideo = document.getElementById("calibVideo");
const elCamBtn = document.getElementById("camCalibBtn");

let tracker = null;
let liveSignal = 0.2;

const token = () => localStorage.getItem("sp_patient_session") || "";

const API_BASE = (window.SP_API_BASE || "").replace(/\/$/, "");

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (token()) headers["X-Patient-Session"] = token();
  if (opts.body) headers["Content-Type"] = "application/json";
  const res = await fetch(`${API_BASE}${path}`, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (!res.ok) {
    let msg = "Request failed";
    try { const d = await res.json(); if (typeof d.detail === "string") msg = d.detail; } catch (_) {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

function applySettings(s) {
  if (!s) return;
  elLang.value = s.language || "en";
  elMethod.value = s.selectionMethod || "pointer_dwell";
  elSpeed.value = String(s.scanSpeedSec || 3);
  elGesture.value = s.faceGesture || "smile";
  elTh.value = String(s.faceThreshold ?? 0.45);
  elThVal.textContent = Number(s.faceThreshold ?? 0.45).toFixed(2);
}

elTh.addEventListener("input", () => {
  elThVal.textContent = Number(elTh.value).toFixed(2);
});

document.getElementById("saveBtn").addEventListener("click", async () => {
  try {
    const res = await api("/api/patient/preferences", {
      method: "PATCH",
      body: {
        language: elLang.value,
        selectionMethod: elMethod.value,
        scanSpeedSec: Number(elSpeed.value),
        faceGesture: elGesture.value,
        faceThreshold: Number(elTh.value),
      },
    });
    applySettings(res.settings);
    elMsg.textContent = "Settings saved for this patient profile and synced to connected screens.";
  } catch (err) {
    elMsg.textContent = `Could not save: ${err.message}`;
  }
});

document.getElementById("resetBtn").addEventListener("click", async () => {
  try {
    await api("/api/patient/order/reset", { method: "POST" });
    elMsg.textContent = "Learned need ordering reset. Communication history is kept.";
  } catch (err) {
    elMsg.textContent = `Could not reset: ${err.message}`;
  }
});

elCamBtn.addEventListener("click", async () => {
  if (tracker) {
    tracker.stop();
    tracker = null;
    elVideo.style.display = "none";
    elCamBtn.textContent = "Enable Webcam";
    return;
  }
  elVideo.style.display = "block";
  elCamBtn.textContent = "Stop Webcam";
  tracker = await startLocalTracker({
    videoEl: elVideo,
    onStatus: (_s, detail) => { elMsg.textContent = detail; },
    onSignals: (sig) => { liveSignal = sig[elGesture.value] || 0; },
  });
});

document.getElementById("autoCalibBtn").addEventListener("click", () => {
  if (!token()) { elMsg.textContent = "Pair this device from the Patient screen first."; return; }
  const neutral = [];
  const gesture = [];
  elMsg.textContent = "Step 1/2: Keep a neutral face for 2.5 seconds...";
  const t1 = setInterval(() => neutral.push(liveSignal), 100);
  setTimeout(() => {
    clearInterval(t1);
    const nAvg = neutral.reduce((a, b) => a + b, 0) / Math.max(1, neutral.length);
    elMsg.textContent = `Step 2/2: Hold "${elGesture.value}" gesture for 2.5 seconds...`;
    const t2 = setInterval(() => gesture.push(liveSignal), 100);
    setTimeout(async () => {
      clearInterval(t2);
      const peak = gesture.reduce((m, v) => Math.max(m, v), nAvg + 0.2);
      const computed = Math.max(0.18, Math.min(0.92, Number((nAvg + (peak - nAvg) * 0.55).toFixed(2))));
      elTh.value = String(computed);
      elThVal.textContent = computed.toFixed(2);
      try {
        const res = await api("/api/patient/preferences", { method: "PATCH", body: { faceThreshold: computed } });
        applySettings(res.settings);
        elMsg.textContent = `Auto-set saved threshold ${computed.toFixed(2)}.`;
      } catch (err) {
        elMsg.textContent = `Threshold computed (${computed.toFixed(2)}) but not saved: ${err.message}`;
      }
    }, 2500);
  }, 2500);
});

(async function init() {
  if (!token()) {
    elMsg.innerHTML = 'This device is not paired. Open the <a href="/patient">Patient screen</a> first to pair it.';
    document.getElementById("saveBtn").disabled = true;
    return;
  }
  try {
    const me = await api("/api/patient/me");
    applySettings(me.settings);
    elMsg.textContent = `Paired to ${me.patient.displayName} (${me.patient.patientCode}).`;
  } catch (err) {
    elMsg.innerHTML = `Session not valid (${err.message}). Open the <a href="/patient">Patient screen</a> to pair again.`;
    document.getElementById("saveBtn").disabled = true;
  }
})();
