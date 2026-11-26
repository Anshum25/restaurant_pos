frappe.query_reports["RPOS Sales Analysis"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -6), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "outlet", label: __("Outlet"), fieldtype: "Link", options: "RPOS Outlet" },
		{
			fieldname: "group_by",
			label: __("Group By"),
			fieldtype: "Select",
			default: "Item",
			reqd: 1,
			options: ["Item", "Category", "Waiter", "Table", "Hour", "Order Type", "Date"].join("\n"),
		},
	],
};
