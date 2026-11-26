// Kitchen Display Screen (/app/rpos-kds). Tap a ticket to move it: New → Preparing → Ready → Served.
frappe.pages["rpos-kds"].on_page_load = function (wrapper) {
	frappe.require("/assets/restaurant_pos/css/rpos.css", () => {
		wrapper.kds = new RPOSKDS(wrapper);
	});
};
frappe.pages["rpos-kds"].on_page_show = function (wrapper) {
	if (wrapper.kds) wrapper.kds.load();
};

class RPOSKDS {
	constructor(wrapper) {
		const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
		this.esc = esc;
		try {
			this.station = localStorage.getItem("rpos_kds_station") || "";
		} catch (e) {
			this.station = "";
		}
		this.$root = $(`<div class="rpos"></div>`).appendTo($(wrapper).empty());
		this.$root.html(`<div class="rpos-top"><div class="rpos-brand">👨‍🍳 ${__("Kitchen Display")}</div>
			<div class="rp-tabs rp-st" style="padding:0"></div>
			<button class="rp-btn" data-a="home">🏠 ${__("POS Home")}</button>
			<button class="rp-btn" data-a="pos">${__("Take Order")}</button></div>
			<div class="rpos-body rpos-scroll" style="display:block"><div class="rp-kds"></div></div>`);
		this.$root.on("click", "[data-a=pos]", () => frappe.set_route("rpos"));
		this.$root.on("click", "[data-a=home]", () => frappe.set_route("Workspaces", "Restaurant POS"));
		this.$root.on("click", "[data-st]", (e) => {
			this.station = e.currentTarget.dataset.st;
			try {
				localStorage.setItem("rpos_kds_station", this.station);
			} catch (err) {
				/* ignore */
			}
			this.load();
		});
		this.$root.on("click", "[data-k]", (e) => this.advance(e.currentTarget.dataset.k, e.currentTarget.dataset.next));
		frappe.realtime.on("rpos_update", (d) => {
			if (d.event === "kot" || d.event === "tables") {
				clearTimeout(this._t);
				this._t = setTimeout(() => this.load(true), 300);
			}
		});
		frappe.call("frappe.client.get_list", { doctype: "RPOS Kitchen Station", fields: ["name"], limit_page_length: 50 }).then((r) => {
			this.stations = (r.message || []).map((s) => s.name);
			this.load();
		});
		setInterval(() => this.load(true), 30000); // safety net if the socket drops
		setInterval(() => this.tick(), 15000);
	}

	async load(from_event) {
		const r = await frappe.call({ method: "restaurant_pos.api.get_kds", args: { station: this.station || null } });
		const data = r.message;
		this.delay = data.delay;
		this.offset = moment(data.server_time).diff(moment());
		const before = new Set((this.kots || []).map((k) => k.name));
		this.kots = data.kots;
		if (from_event && this.kots.some((k) => !before.has(k.name) && k.status === "New")) {
			frappe.utils.play_sound && frappe.utils.play_sound("incoming-call");
		}
		this.render();
	}

	render() {
		const esc = this.esc;
		this.$root.find(".rp-st").html(
			["", ...(this.stations || [])]
				.map((s) => `<button class="rp-tab ${this.station === s ? "on" : ""}" data-st="${esc(s)}">${esc(s || __("All stations"))}</button>`)
				.join("")
		);
		const next = { New: ["Preparing", __("Start cooking")], Preparing: ["Ready", __("Mark ready")], Ready: ["Served", __("Served")] };
		this.$root.find(".rp-kds").html(
			this.kots.length
				? this.kots
						.map((k) => {
							const [n, label] = next[k.status];
							return `<div class="rp-kot ${k.status}" data-created="${esc(k.creation)}">
							<div class="rp-kot-h"><div><b>${esc(k.table_name || k.order_type)}</b><br><small>${esc(k.name)} · ${__("Round")} ${k.round_no} · ${esc(k.waiter_name || "")}</small></div>
							<div style="text-align:right"><span class="timer"></span><br><span class="rp-chip">${esc(k.station || "")}</span></div></div>
							${k.items
								.map(
									(i) => `<div class="rp-kot-i ${i.voided ? "v" : ""}"><span class="q">${i.qty}×</span><b>${esc(i.item_name)}</b>${i.variant ? ` (${esc(i.variant)})` : ""}
								${i.modifiers ? `<div class="s">+ ${esc(i.modifiers)}</div>` : ""}${i.notes ? `<div class="nt">⚠ ${esc(i.notes)}</div>` : ""}</div>`
								)
								.join("")}
							<div class="rp-kot-f"><button class="rp-btn ${k.status === "Preparing" ? "green" : "primary"} big block" data-k="${esc(k.name)}" data-next="${n}">${label}</button></div></div>`;
						})
						.join("")
				: `<div class="rp-empty" style="grid-column:1/-1;font-size:20px">✅ ${__("All caught up – no pending orders")}</div>`
		);
		this.tick();
	}

	tick() {
		const now = moment().add(this.offset || 0, "ms");
		this.$root.find(".rp-kot").each((i, el) => {
			const mins = Math.floor(now.diff(moment(el.dataset.created), "seconds") / 60);
			$(el).find(".timer").text(`⏱ ${mins} ${__("min")}`);
			el.classList.toggle("late", mins >= (this.delay || 15) && !el.classList.contains("Ready"));
		});
	}

	async advance(kot, status) {
		await frappe.call({ method: "restaurant_pos.api.set_kot_status", args: { kot, status }, freeze: true });
		this.load();
	}
}
