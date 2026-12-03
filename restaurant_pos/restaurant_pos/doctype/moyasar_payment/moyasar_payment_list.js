frappe.listview_settings["Moyasar Payment"] = {
	add_fields: ["status", "needs_attention"],
	get_indicator(doc) {
		if (doc.needs_attention) return [__("Needs Attention"), "red", "needs_attention,=,1"];
		const colors = {
			Paid: "green", Captured: "green", Authorized: "blue", Initiated: "orange", Pending: "gray",
			Failed: "red", "Amount Mismatch": "red", Refunded: "purple", Voided: "gray", Expired: "gray", Cancelled: "gray",
		};
		return [__(doc.status), colors[doc.status] || "gray", `status,=,${doc.status}`];
	},
};
