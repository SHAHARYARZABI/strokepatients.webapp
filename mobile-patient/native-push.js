/* Native FCM bridge for the Capacitor caregiver app.
 * Loaded only in the mobile build. Registers the FCM token with the backend and
 * opens the matching patient when a notification is tapped.
 */
(function () {
  function getCapacitorPush() {
    const cap = window.Capacitor;
    if (cap && cap.Plugins && cap.Plugins.PushNotifications) return cap.Plugins.PushNotifications;
    return null;
  }

  async function setupPush() {
    const PushNotifications = getCapacitorPush();
    if (!PushNotifications) return;
    try {
      PushNotifications.addListener("registration", async (token) => {
        if (token && token.value && typeof window.SP_CAREGIVER_REGISTER_PUSH === "function") {
          await window.SP_CAREGIVER_REGISTER_PUSH(token.value);
        }
      });
      PushNotifications.addListener("registrationError", () => {
        /* Token registration failed; the web UI still works over WebSocket. */
      });
      PushNotifications.addListener("pushNotificationActionPerformed", (action) => {
        const data = (action && action.notification && action.notification.data) || {};
        window.dispatchEvent(new CustomEvent("sp:open-patient", { detail: data }));
      });
      let perm = await PushNotifications.checkPermissions();
      if (perm.receive === "prompt" || perm.receive === "prompt-with-rationale") {
        perm = await PushNotifications.requestPermissions();
      }
      if (perm.receive !== "granted") return;
      try {
        await PushNotifications.createChannel({
          id: "urgent_requests", name: "Urgent requests", description: "Urgent patient requests",
          importance: 5, visibility: 1, vibration: true,
        });
        await PushNotifications.createChannel({
          id: "general_requests", name: "General requests", description: "General patient requests",
          importance: 3, visibility: 1,
        });
      } catch (_) { /* Android < 8 has no channels */ }
      await PushNotifications.register();
    } catch (_) {
      /* Never break the caregiver UI because push failed. */
    }
  }

  window.addEventListener("sp:caregiver-ready", setupPush);
})();
