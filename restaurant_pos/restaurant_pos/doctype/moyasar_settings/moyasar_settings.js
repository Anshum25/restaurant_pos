// Copyright (c) 2026, Restaurant POS and contributors
frappe.ui.form.on("Moyasar Settings", {
	setup(frm) {
		frm.set_query("payment_account", () => ({
			filters: { company: frm.doc.company, is_group: 0, account_type: "Bank", account_currency: frm.doc.currency || "SAR" },
		}));
	},
	refresh(frm) {
		const call = (method, label) =>
			frappe.call({ method: `restaurant_pos.moyasar.api.${method}`, freeze: true, freeze_message: label }).then((r) => {
				const m = r.message || {};
				frappe.msgprint({ title: label, message: m.message || "", indicator: m.ok ? "green" : "orange" });
				frm.reload_doc();
			});
		frm.add_custom_button(__("Test Connection"), () => call("test_connection", __("Test Connection")));
		frm.add_custom_button(__("Register Webhook"), () =>
			frappe.confirm(
				__("Register (or replace) the Moyasar webhook for this site with the current secret?"),
				() => call("register_webhook", __("Register Webhook"))
			)
		);
		if (frm.doc.webhook_url) {
			frm.set_intro(
				__("Webhook URL: {0}", [`<code>${frappe.utils.escape_html(frm.doc.webhook_url)}</code>`]) +
					(frm.doc.connection_status ? ` · ${frappe.utils.escape_html(frm.doc.connection_status)}` : ""),
				frm.doc.enabled && (frm.doc.connection_status || "").startsWith("Connected") ? "green" : "blue"
			);
		}
	},
});
