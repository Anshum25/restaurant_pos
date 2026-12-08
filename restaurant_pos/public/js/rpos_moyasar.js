// Restaurant POS: "Pay by Card (Moyasar)" and "QR / payment link". Mixed into the RPOS class.
// Card data goes from this page straight to Moyasar through the official Moyasar Form; our server only
// ever receives the payment id and re-checks it with the Moyasar API. Server side: restaurant_pos/moyasar/.
(function () {
const esc = window.rp_esc;
const icon = window.rp_icon;
const POLL_MS = 2000;
const POLL_MAX_MS = 60000;
const LINK_POLL_MAX_MS = 15 * 60000;
const STORE_KEY = "rpos_moyasar_pending";
let assets_promise = null;

function load_form_assets(form) {
	// The official Moyasar Form, pinned to one version with Subresource Integrity hashes.
	if (window.Moyasar) return Promise.resolve();
	if (assets_promise) return assets_promise;
	assets_promise = new Promise((resolve, reject) => {
		const css = document.createElement("link");
		css.rel = "stylesheet";
		css.href = form.css;
		css.integrity = form.css_sri;
		css.crossOrigin = "anonymous";
		document.head.appendChild(css);
		const js = document.createElement("script");
		js.src = form.js;
		js.integrity = form.js_sri;
		js.crossOrigin = "anonymous";
		js.onload = () => resolve();
		js.onerror = () => {
			assets_promise = null;
			js.remove();
			reject(new Error("moyasar form"));
		};
		document.head.appendChild(js);
	});
	return assets_promise;
}

const is_rtl = () => (frappe.boot.lang || "en").startsWith("ar");
const remember = (v) => {
	try {
		v ? sessionStorage.setItem(STORE_KEY, JSON.stringify(v)) : sessionStorage.removeItem(STORE_KEY);
	} catch (e) {
		/* private mode: the ?moyasar_payment= return parameter still works */
	}
};
const recall = () => {
	try {
		return JSON.parse(sessionStorage.getItem(STORE_KEY) || "null");
	} catch (e) {
		return null;
	}
};

window.RPOSMoyasar = {
	moyasar_on() {
		return !!(this.boot && this.boot.moyasar && this.boot.moyasar.enabled);
	},

	// buttons under the payment tiles (nothing at all when the gateway is off: the POS behaves as before)
	moyasar_buttons(b) {
		if (!this.moyasar_on()) return "";
		const mz = this.boot.moyasar;
		return `<div class="rp-mysr-actions">
			<button class="rp-btn green" data-moyasar="card">${icon("card")} ${__("Pay by Card (Moyasar)")}
				${mz.mode === "Test" ? `<span class="rp-badge warn">${__("Test")}</span>` : ""}</button>
			${mz.payment_links ? `<button class="rp-btn" data-moyasar="link">${icon("link")} ${__("QR / payment link")}</button>` : ""}
		</div>`;
	},

	moyasar_bind(m, get_bill) {
		if (!this.moyasar_on()) return;
		m.$.on("click", "[data-moyasar]", async (e) => {
			const btn = e.currentTarget;
			if (btn.disabled) return;
			m.$.find("[data-moyasar]").prop("disabled", true);
			const kind = btn.dataset.moyasar;
			const b = get_bill();
			try {
				const method = kind === "link" ? "moyasar.api.create_payment_link" : "moyasar.api.get_checkout_config";
				const cfg = await this.call(method, { reference_doctype: "RPOS Bill", reference_name: b.name });
				if (cfg.already_paid) {
					m.close(true);
					return this.moyasar_verify({ name: null, bill: b.name, already_paid: true });
				}
				m.close(true); // keep the draft bill: the card flow owns it now
				if (kind === "link") this.moyasar_link_modal(b, cfg);
				else await this.moyasar_card_modal(b, cfg);
			} catch (err) {
				m.$.find("[data-moyasar]").prop("disabled", false);
			}
		});
	},

	async moyasar_back_to_bill(bill_name) {
		try {
			const b = await this.call("get_bill", { bill: bill_name }, false);
			if (b.status === "Draft") this.payment_modal(b);
			else if (b.status === "Paid") this.receipt_preview(b, 0);
		} catch (e) {
			/* bill gone: nothing to reopen */
		}
	},

	// ---------------------------------------------------------------- card form
	async moyasar_card_modal(b, cfg) {
		const rtl = is_rtl();
		let done = false;
		const m = this.modal({
			title: __("Card payment · {0}", [this.fmt(cfg.amount)]),
			body: `${cfg.mode === "Test" ? `<div class="rp-balance warn" style="margin:0 0 12px">${__("Test mode: use Moyasar test cards only.")}</div>` : ""}
				<div class="rp-mysr-wrap" dir="${rtl ? "rtl" : "ltr"}"><div class="rp-mysr-form"></div></div>
				<div class="rp-mysr-msg rp-muted" style="margin-top:10px"></div>`,
			footer: `<span class="rp-muted grow">${esc(b.name)} · ${esc(cfg.name)}</span><button class="rp-btn" data-x>${__("Back to bill")}</button>`,
			on_close: () => {
				if (done) return;
				this.call("moyasar.api.abandon_checkout", { moyasar_payment_name: cfg.name }, false).catch(() => {});
				remember(null);
				this.moyasar_back_to_bill(b.name);
			},
		});
		const $msg = m.$.find(".rp-mysr-msg");
		try {
			await load_form_assets(cfg.form);
		} catch (e) {
			$msg.text(__("Could not load the Moyasar payment form. Check the internet connection and try again."));
			return;
		}
		remember({ name: cfg.name, bill: b.name, at: Date.now() });
		window.Moyasar.init({
			element: m.$.find(".rp-mysr-form")[0],
			amount: cfg.amount_halalas, // integer halalas, computed on the server
			currency: cfg.currency,
			description: cfg.description,
			publishable_api_key: cfg.publishable_key,
			callback_url: cfg.callback_url,
			given_id: cfg.given_id, // idempotency key = the Moyasar payment id
			metadata: cfg.metadata,
			methods: cfg.methods,
			supported_networks: cfg.supported_networks,
			language: rtl ? "ar" : "en",
			fixed_width: false,
			credit_card: cfg.manual_capture ? { manual: true } : undefined,
			on_completed: async (payment) => {
				// saved before any 3-D Secure redirect, so a closed browser still reconciles
				await this.call("moyasar.api.attach_payment", { moyasar_payment_name: cfg.name, payment_id: payment.id }, false).catch(() => {});
			},
			on_redirect: async () => {
				// no 3-D Secure step: stay on this page and verify here instead of leaving the POS
				done = true;
				m.close(true);
				this.moyasar_verify({ name: cfg.name, bill: b.name });
			},
			on_failure: async (error) => {
				$msg.text(typeof error === "string" ? error : __("The payment could not be completed. Try again or use another method."));
			},
		});
	},

	// ---------------------------------------------------------------- QR / payment link
	moyasar_link_modal(b, cfg) {
		let stop = false;
		const m = this.modal({
			title: __("Scan to pay · {0}", [this.fmt(cfg.amount)]),
			body: `<div style="text-align:center">
				<img src="${esc(cfg.qr)}" alt="QR" style="width:260px;max-width:80%;image-rendering:pixelated">
				<p class="rp-muted" style="word-break:break-all;margin:8px 0">${esc(cfg.url)}</p>
				<p class="rp-mysr-msg">${__("Waiting for the guest to pay. This link expires in {0} minutes.", [cfg.expires_in_minutes])}</p></div>`,
			footer: `<span class="rp-muted grow">${esc(cfg.name)}</span>
				<button class="rp-btn" data-copy>${icon("link")} ${__("Copy link")}</button>
				${this.paylink_send ? `<button class="rp-btn" data-send-link>${icon("send")} ${__("Send to guest")}</button>` : ""}
				<button class="rp-btn" data-cancel-link>${__("Cancel link")}</button>`,
			on_close: () => {
				stop = true;
			},
		});
		m.$.on("click", "[data-copy]", () => frappe.utils.copy_to_clipboard(cfg.url));
		m.$.on("click", "[data-send-link]", () => this.paylink_send(cfg)); // SMS / WhatsApp / e-mail (rpos_cash.js)
		m.$.on("click", "[data-cancel-link]", async () => {
			const st = await this.call("moyasar.api.cancel_payment_link", { moyasar_payment_name: cfg.name });
			stop = true;
			m.close(true);
			if (st.settled) return this.moyasar_show_paid(st);
			this.moyasar_back_to_bill(b.name);
		});
		const started = Date.now();
		const tick = async () => {
			if (stop) return;
			let st = null;
			try {
				st = await this.call("moyasar.api.get_payment_status", { moyasar_payment_name: cfg.name }, false);
			} catch (e) {
				/* keep polling */
			}
			if (st && st.final) {
				stop = true;
				m.close(true);
				return st.settled ? this.moyasar_show_paid(st) : this.moyasar_show_failed(st, b.name);
			}
			if (Date.now() - started < LINK_POLL_MAX_MS) setTimeout(tick, 3000);
			else m.$.find(".rp-mysr-msg").text(__("Still waiting. Close this window; the payment is matched automatically when it arrives."));
		};
		setTimeout(tick, 3000);
	},

	// ---------------------------------------------------------------- after 3DS / verify
	moyasar_resume() {
		const params = new URLSearchParams(window.location.search);
		const name = params.get("moyasar_payment");
		const saved = recall();
		if (name) {
			params.delete("moyasar_payment");
			const q = params.toString();
			window.history.replaceState(null, "", window.location.pathname + (q ? `?${q}` : ""));
		}
		const target = name || (saved && Date.now() - saved.at < 30 * 60000 ? saved.name : null);
		if (!target) return;
		this.moyasar_verify({ name: target, bill: saved && saved.name === target ? saved.bill : null });
	},

	moyasar_verify({ name, bill, already_paid }) {
		remember(null);
		if (already_paid) {
			this.toast(__("This bill is already paid."));
			return this.moyasar_back_to_bill(bill);
		}
		let stop = false;
		const m = this.modal({
			title: __("Card payment"),
			body: `<div class="rp-center" style="padding:24px 8px">
				<div class="rp-mysr-spin"></div>
				<h3 class="rp-mysr-title">${__("Verifying payment…")}</h3>
				<p class="rp-muted rp-mysr-msg">${__("Checking the payment with Moyasar. Do not charge the guest again.")}</p></div>`,
			footer: `<span class="rp-muted grow">${esc(name)}</span><button class="rp-btn" data-again style="display:none">${icon("refresh")} ${__("Check again")}</button>`,
			on_close: () => {
				stop = true;
			},
		});
		const started = Date.now();
		const finish = (st) => {
			stop = true;
			m.close(true);
			if (st.settled) this.moyasar_show_paid(st);
			else this.moyasar_show_failed(st, bill || st.reference_name);
		};
		const tick = async () => {
			if (stop) return;
			let st = null;
			try {
				st = await this.call("moyasar.api.get_payment_status", { moyasar_payment_name: name }, false);
			} catch (e) {
				/* network blip: keep polling */
			}
			if (st && st.final) return finish(st);
			if (Date.now() - started < POLL_MAX_MS) return setTimeout(tick, POLL_MS);
			m.$.find(".rp-mysr-spin").hide();
			m.$.find(".rp-mysr-title").text(__("Still verifying"));
			m.$.find(".rp-mysr-msg").text(
				st && st.status === "Authorized"
					? __("The card is authorized but not captured yet.")
					: __("Moyasar has not confirmed this payment yet. Check again, or wait: it is matched automatically.")
			);
			m.$.find("[data-again]").show();
		};
		m.$.on("click", "[data-again]", async (e) => {
			e.currentTarget.disabled = true;
			try {
				const st = await this.call("moyasar.api.refresh_payment_status", { moyasar_payment_name: name });
				if (st.final) return finish(st);
				if (st.status === "Authorized" && this.boot.moyasar && this.boot.moyasar.manual_capture) {
					stop = true;
					m.close(true);
					return this.moyasar_capture_modal(st);
				}
				this.toast(__("Status: {0}", [__(st.status)]));
			} finally {
				e.currentTarget.disabled = false;
			}
		});
		setTimeout(tick, 500);
	},

	moyasar_capture_modal(st) {
		const m = this.modal({
			title: __("Capture card payment"),
			body: `<p>${__("The card is authorized for {0}. Capture it to close the bill.", [this.fmt(st.amount)])}</p>
				${st.card_scheme ? `<p class="rp-muted">${esc(st.card_scheme)} ····${esc(st.last4 || "")}</p>` : ""}`,
			footer: `<button class="rp-btn" data-x>${__("Later")}</button><button class="rp-btn green big" data-capture>${__("Capture {0}", [this.fmt(st.amount)])}</button>`,
		});
		m.$.on("click", "[data-capture]", async (e) => {
			e.currentTarget.disabled = true;
			try {
				const res = await this.call("moyasar.api.capture_payment", { moyasar_payment_name: st.name });
				m.close(true);
				if (res.settled) this.moyasar_show_paid(res);
				else this.moyasar_verify({ name: st.name, bill: st.reference_name });
			} catch (err) {
				e.currentTarget.disabled = false;
			}
		});
	},

	async moyasar_show_paid(st) {
		if (st.status === "Authorized") return this.moyasar_capture_modal(st);
		if (st.order && st.order.status === "Paid") await this.go_tables();
		else if (st.order) this.show_order(st.order);
		if (st.bill) this.receipt_preview(st.bill, 0);
		if (st.needs_attention) frappe.msgprint({ title: __("Card payment needs attention"), message: esc(st.message || ""), indicator: "orange" });
	},

	moyasar_show_failed(st, bill_name) {
		if (st.status === "Authorized" && this.boot.moyasar && this.boot.moyasar.manual_capture) return this.moyasar_capture_modal(st);
		const paid_unposted = ["Paid", "Captured"].includes(st.status);
		const m = this.modal({
			title: paid_unposted ? __("Card payment needs attention") : __("Card payment not completed"),
			body: `<div class="rp-balance ${paid_unposted ? "warn" : "bad"}" style="margin:0 0 12px">${esc(__(st.status))}</div>
				<p>${esc(st.message || (paid_unposted ? "" : __("The payment was not completed. You can try again or use another method.")))}</p>`,
			footer: `<button class="rp-btn" data-x>${__("Close")}</button>
				${bill_name && !paid_unposted ? `<button class="rp-btn primary" data-retry>${__("Back to bill")}</button>` : ""}`,
		});
		m.$.on("click", "[data-retry]", () => {
			m.close(true);
			this.moyasar_back_to_bill(bill_name);
		});
	},
};
})();
