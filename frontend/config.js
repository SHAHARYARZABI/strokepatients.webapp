/*
 * Public runtime configuration for split hosting.
 *
 * Empty values mean "same origin" (FastAPI serves the frontend, or Capacitor
 * injects window.SP_API_BASE itself).
 *
 * Vercel frontend + Render backend:
 *   window.SP_API_BASE = "https://<your-render-service>.onrender.com";
 *   window.SP_WS_BASE  = "";  // defaults to SP_API_BASE
 *
 * Only public URLs belong here. Never put secrets in this file.
 */
window.SP_API_BASE = window.SP_API_BASE || "";
window.SP_WS_BASE = window.SP_WS_BASE || window.SP_API_BASE || "";
