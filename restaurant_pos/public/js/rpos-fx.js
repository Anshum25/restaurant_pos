// RPOS theme "Ember & Cream": optional effects layer (see public/css/rpos-theme/motion.css).
// Decoration only. It sets data-fx-in, --i, and the classes fx-added / fx-bump / fx-pop, writes
// in-between numbers while a total counts up (the final text is always the one RPOS rendered), and makes one
// aria-hidden, fixed, click-through ghost image for fly-to-cart that removes itself. It reads no data and calls
// nothing in RPOS. If this file fails to load, RPOS works exactly the same, just without these effects.
(function () {
	if (window.rp_fx) return;
	window.rp_fx = 1;
	const reduced = () => window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
	const later = (fn, ms) => setTimeout(fn, ms || 0);
	const flash = (el, cls) => {
		if (!el) return;
		el.classList.remove(cls);
		void el.offsetWidth; // restart the animation
		el.classList.add(cls);
		el.addEventListener("animationend", () => el.classList.remove(cls), { once: true });
	};
	let root = null;
	let enter_until = 0;

	// 1. entrances: only after a user changes screen, category, floor, station or view, never on polls
	const ENTER = "[data-a='nav'], .rp-menu .rp-pill, .rp-fcard, .rp-kdsbar .rp-seg button, .rp-viewseg button";
	const LISTS = ".rp-items, .rp-kds, .rp-tgrid, .rp-minis, .rp-kstrip, .rp-dgrid";
	function mark_enter() {
		if (!root || performance.now() > enter_until || reduced()) return;
		root.querySelectorAll(LISTS).forEach((list) => {
			for (let i = 0; i < list.children.length; i++) list.children[i].style.setProperty("--i", Math.min(i, 12));
		});
		root.setAttribute("data-fx-in", "");
		clearTimeout(mark_enter.t);
		mark_enter.t = later(() => root && root.removeAttribute("data-fx-in"), 1100);
	}

	// 2. add to cart: ring on the card, ghost flies to the cart, counts bump
	function fly(from, to) {
		if (!from || !to || reduced() || !document.body.animate) return;
		const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
		if (!a.width || !b.width) return;
		const bg = getComputedStyle(from).backgroundColor; // initial-letter tiles have no photo
		const g = from.cloneNode(false);
		g.setAttribute("aria-hidden", "true");
		g.removeAttribute("class");
		Object.assign(g.style, { position: "fixed", left: a.left + "px", top: a.top + "px", width: a.width + "px", height: a.height + "px", margin: "0",
			background: bg, zIndex: "1070", pointerEvents: "none", objectFit: "cover", borderRadius: "14px", boxShadow: "0 12px 28px -10px rgba(36,24,21,.45)" });
		root.appendChild(g);
		const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
		const lift = Math.min(120, Math.abs(dx) * 0.25 + 40);
		g.animate(
			[
				{ transform: "translate(0,0) scale(1)", opacity: 0.95 },
				{ transform: `translate(${dx * 0.5}px,${dy * 0.5 - lift}px) scale(.55)`, opacity: 0.9, offset: 0.5 },
				{ transform: `translate(${dx}px,${dy}px) scale(.14)`, opacity: 0.2 },
			],
			{ duration: 500, easing: "cubic-bezier(.65,0,.35,1)" }
		).onfinish = () => {
			g.remove();
			flash(to, "fx-bump");
		};
	}
	function after_add(id, before) {
		const card = root && root.querySelector(`.rp-item[data-i="${CSS.escape(id)}"]`);
		if (!card) return;
		const q = card.querySelector(".qtyb");
		if (!q || Number(q.textContent) <= before) return; // options dialog opened instead, or nothing added
		flash(card, "fx-added");
		flash(q, "fx-bump");
		const target = root.querySelector(root.classList.contains("rp-phone") ? ".rp-mbar .n" : ".rp-cart .rp-total b");
		fly(card.querySelector("img.ph, .ph"), target);
	}

	// 3. total: counts from the old value to the new one, then pops
	const NUM = /^(\D*?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(\D*)$/;
	let last_total = null;
	let last_order = null; // the cart title: a different table or order never counts up
	let counting = false;
	function count(el, from_text) {
		const a = NUM.exec(from_text), b = NUM.exec(el.textContent);
		if (!a || !b || reduced()) return flash(el, "fx-pop");
		const v0 = Number((a[2] + (a[3] || "")).replace(/,/g, ""));
		const v1 = Number((b[2] + (b[3] || "")).replace(/,/g, ""));
		const final = el.textContent;
		const dec = b[3] ? b[3].length - 1 : 0;
		const comma = b[2].includes(",") || v1 >= 1000;
		const show = (v) => {
			const s = v.toFixed(dec).split(".");
			if (comma) s[0] = s[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
			return b[1] + s.join(".") + b[4];
		};
		const t0 = performance.now();
		counting = true;
		(function step(now) {
			if (!el.isConnected) return (counting = false);
			const k = Math.min(1, (now - t0) / 300);
			el.textContent = k < 1 ? show(v0 + (v1 - v0) * (1 - Math.pow(1 - k, 3))) : final;
			if (k < 1) requestAnimationFrame(step);
			else {
				counting = false;
				flash(el, "fx-pop");
			}
		})(t0);
	}
	function check_total() {
		if (counting || !root) return;
		const el = root.querySelector(".rp-cart .rp-total b");
		const h = root.querySelector(".rp-cart-h h3");
		const text = el ? el.textContent : null, order = h ? h.textContent : null;
		if (el && last_total !== null && order === last_order && text !== last_total) count(el, last_total);
		last_total = text;
		last_order = order;
	}

	// wiring: one observer on the RPOS root, found once it exists
	const watch = new MutationObserver(() => {
		mark_enter();
		check_total();
	});
	function attach() {
		const r = document.querySelector(".rpos");
		if (!r || r === root) return;
		root = r;
		watch.disconnect();
		watch.observe(root, { childList: true, subtree: true });
		last_total = null;
		check_total();
	}
	setInterval(attach, 1000);
	attach();
	// capture phase: runs before RPOS's own click handler re-renders the grid; window (bubble): runs after it
	let pending = null;
	document.addEventListener("click", (e) => {
		const t = e.target && e.target.closest ? e.target : null;
		if (!t || !root || !root.contains(t)) return;
		if (t.closest(ENTER)) enter_until = performance.now() + 1500;
		const item = t.closest(".rp-item[data-a='add']:not(.na)");
		const q = item && item.querySelector(".qtyb");
		pending = item ? { id: item.dataset.i, before: q ? Number(q.textContent) : 0 } : null;
	}, true);
	window.addEventListener("click", () => {
		if (!pending || !root) return;
		const p = pending; pending = null;
		// the rebuilt card under the finger must not replay its hover lift: hold its transitions for two frames
		const card = root.querySelector(`.rp-item[data-i="${CSS.escape(p.id)}"]`);
		if (card) {
			card.classList.add("fx-new");
			requestAnimationFrame(() => requestAnimationFrame(() => card.classList.remove("fx-new")));
		}
		after_add(p.id, p.before);
	});
})();
