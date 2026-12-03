# Copyright (c) 2026, Restaurant POS and contributors
"""One row per Moyasar webhook event id: used to drop replays. Never stores the secret token or body."""

from frappe.model.document import Document


class MoyasarWebhookLog(Document):
	pass
