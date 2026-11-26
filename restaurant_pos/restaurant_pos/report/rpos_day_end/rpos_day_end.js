frappe.query_reports["RPOS Day End"] = {
	filters: [
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), reqd: 1 },
		{ fieldname: "outlet", label: __("Outlet"), fieldtype: "Link", options: "RPOS Outlet" },
		{ fieldname: "shift", label: __("Shift"), fieldtype: "Link", options: "RPOS Shift" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		return data && data.bold ? `<b>${value}</b>` : value;
	},
};
