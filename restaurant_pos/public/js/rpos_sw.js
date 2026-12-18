/* Restaurant POS service worker, served at /rpos-sw.js (offline.ServiceWorkerRenderer) so it can cover /app/rpos.
   Its only job is to let a till that is reloaded while the internet is down open the POS again:
   - the /app/rpos page: from the network, falling back to the last copy kept here;
   - /assets (scripts, styles, fonts, icons) and menu images: the copy kept here, refreshed in the background.
   API calls are never answered from here: the POS itself decides what works offline (rpos_offline.js). */
const CACHE = "rpos-offline-v1";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => {
	e.waitUntil(
		caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("rpos-offline-") && k !== CACHE).map((k) => caches.delete(k))))
			.then(() => self.clients.claim())
	);
});

function is_page(url, req) {
	return req.mode === "navigate" && (url.pathname === "/app/rpos" || url.pathname.startsWith("/app/rpos/"));
}
function is_asset(url) {
	return url.pathname.startsWith("/assets/") || url.pathname.startsWith("/files/");
}

self.addEventListener("fetch", (e) => {
	const req = e.request;
	if (req.method !== "GET") return;
	const url = new URL(req.url);
	if (url.origin !== self.location.origin) return;
	if (is_page(url, req)) {
		e.respondWith(
			fetch(req)
				.then((res) => {
					if (res.ok) caches.open(CACHE).then((c) => c.put("/app/rpos", res.clone()));
					return res;
				})
				.catch(() => caches.open(CACHE).then((c) => c.match("/app/rpos")).then((r) => r || Response.error()))
		);
		return;
	}
	if (is_asset(url)) {
		e.respondWith(
			caches.open(CACHE).then((c) =>
				c.match(req).then((hit) => {
					const net = fetch(req)
						.then((res) => {
							if (res.ok) c.put(req, res.clone());
							return res;
						})
						.catch(() => hit || Response.error());
					return hit || net;
				})
			)
		);
	}
});
