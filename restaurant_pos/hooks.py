app_name = "restaurant_pos"
app_title = "Restaurant POS"
app_publisher = "Restaurant POS contributors"
app_description = "Restaurant management and POS for ERPNext v16: floors, orders, kitchen, purchasing, reports"
app_email = "support@example.com"
app_license = "mit"
required_apps = ["erpnext"]

# Shows a "Restaurant POS" tile on the /apps screen
add_to_apps_screen = [
	{
		"name": "restaurant_pos",
		"logo": "/assets/restaurant_pos/images/logo.svg",
		"title": "Restaurant POS",
		"route": "/app/rpos",
		"has_permission": "restaurant_pos.api.has_app_permission",
	}
]

# POS users (Admin / Manager / Staff) stay inside the POS portal and never see the ERPNext desk
app_include_js = ["/assets/restaurant_pos/js/rpos_guard.js?v=3"]
app_include_css = ["/assets/restaurant_pos/css/rpos_guard.css"]

# POS users land directly on /app/rpos after logging in at /login
on_session_creation = "restaurant_pos.api.on_session_creation"
get_website_user_home_page = "restaurant_pos.api.get_home_page"

before_install = "restaurant_pos.install.before_install"
after_install = "restaurant_pos.install.after_install"
after_migrate = "restaurant_pos.install.after_migrate"
before_uninstall = "restaurant_pos.install.before_uninstall"

# Our only link to standard documents: if someone cancels a Sales Invoice created
# by the POS from the standard desk, mark our bill as cancelled (read-only hook, no core change).
doc_events = {
	"Sales Invoice": {
		"on_cancel": "restaurant_pos.api.on_sales_invoice_cancel",
	},
	"Payment Entry": {
		"on_cancel": "restaurant_pos.operations.on_payment_entry_cancel",
	},
}
# Head office (blueprint 3.1): changes to master records go to RPOS Audit Log as "Master Data Change" (multioutlet.py)
_AUDITED = ("RPOS Menu Item", "RPOS Menu Category", "RPOS Modifier Group", "RPOS Outlet", "RPOS Staff", "RPOS Settings", "RPOS Table",
			"RPOS Floor", "RPOS Kitchen Station", "RPOS Discount Reason", "RPOS Coupon", "RPOS Delivery Zone", "RPOS Approval Rule",
			"RPOS Raw Material", "RPOS Checklist Template", "RPOS Brand", "RPOS Region", "RPOS Area Zone", "Item Price", "Supplier",
			"Mode of Payment")
for _dt in _AUDITED:
	doc_events.setdefault(_dt, {}).update({e: "restaurant_pos.multioutlet.audit_change" for e in ("on_update", "on_trash")})

# Prayer-time automation: release held delivery tickets after each prayer; keep 30 days of prayer times cached
# Online orders (Deliverect, Grubtech): retry queued status/availability calls
# Eat App: send queued updates / retry (drain), reconciliation poll (runs every poll_interval_minutes), PDPL purge
# Moyasar: every 15 minutes re-check unfinished card payments so a missed webhook heals by itself
scheduler_events = {
	"cron": {
		"* * * * *": [
			"restaurant_pos.prayer.fire_due_all",
			"restaurant_pos.eatapp.outbound.drain",
			"restaurant_pos.eatapp.inbound.reconcile",
			"restaurant_pos.channels.queue.drain",
			# items switched off for a few hours come back on the menu
			"restaurant_pos.stock_ops.restore_due",
		],
		"*/15 * * * *": ["restaurant_pos.moyasar.reconcile.run"],
	},
	# Stock: retry bills whose recipe ingredients could not be taken out of stock (consumption.py)
	# Head office: scheduled menu publications (multioutlet.py)
	"hourly": ["restaurant_pos.consumption.retry_failed_all", "restaurant_pos.multioutlet.publish_due"],
	"daily": ["restaurant_pos.prayer.refresh_schedule", "restaurant_pos.eatapp.inbound.purge_pii",
			  "restaurant_pos.channels.queue.purge", "restaurant_pos.crm.run_due_campaigns",
			  "restaurant_pos.finance.send_consolidated", "restaurant_pos.staffops.daily"],
}

# Grubtech posts to <our base URL>/orders and /orders/{id}/cancelled, so /grubtech/... is served by our own handler
page_renderer = ["restaurant_pos.channels.grubtech.GrubtechRenderer", "restaurant_pos.offline.ServiceWorkerRenderer"]

# version stamp for the POS asset URLs (see api.extend_bootinfo)
extend_bootinfo = "restaurant_pos.api.extend_bootinfo"
