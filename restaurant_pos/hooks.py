app_name = "restaurant_pos"
app_title = "Restaurant POS"
app_publisher = "Restaurant POS contributors"
app_description = "Touch-friendly Restaurant POS for ERPNext v16"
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

# POS users land directly on /app/rpos after logging in at /login
on_session_creation = "restaurant_pos.api.on_session_creation"

before_install = "restaurant_pos.install.before_install"
after_install = "restaurant_pos.install.after_install"
after_migrate = "restaurant_pos.install.after_migrate"
before_uninstall = "restaurant_pos.install.before_uninstall"

# Our only link to standard documents: if someone cancels a Sales Invoice created
# by the POS from the standard desk, mark our bill as cancelled (read-only hook, no core change).
doc_events = {
	"Sales Invoice": {
		"on_cancel": "restaurant_pos.api.on_sales_invoice_cancel",
	}
}
