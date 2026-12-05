// Web push without Firebase (LLD 12.1): VAPID key from /api/session, subscription posted to the server.

export function pushSupported() {
  return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
}

function urlBase64ToUint8Array(base64) {
  const padding = '='.repeat((4 - (base64.length % 4)) % 4);
  const b64 = (base64 + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(b64);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

// Must be called from a tap: the permission prompt needs a user gesture.
export async function enablePush(sessionId, vapidPublicKey) {
  if (!pushSupported() || !vapidPublicKey) throw new Error('unsupported');
  const permission = await Notification.requestPermission();
  if (permission !== 'granted') throw new Error('denied');
  const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
  await navigator.serviceWorker.ready;
  const options = { userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(vapidPublicKey) };
  let sub = await reg.pushManager.getSubscription();
  if (sub) {
    try {
      // Re-subscribe so the subscription always matches the current server key.
      await sub.unsubscribe();
    } catch {
      /* ignore */
    }
  }
  sub = await reg.pushManager.subscribe(options);
  const res = await fetch('/api/push/subscribe', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: sessionId, subscription: sub.toJSON() }),
  });
  if (!res.ok) throw new Error('subscribe_failed');
  return true;
}
