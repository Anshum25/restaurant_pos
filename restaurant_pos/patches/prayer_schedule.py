"""Fill the 30-day prayer-time cache (AlAdhan, Umm al-Qura) after install / upgrade, in the background
so `bench migrate` never waits on the network."""

import frappe


def execute():
	frappe.enqueue("restaurant_pos.prayer.refresh_schedule", queue="long", enqueue_after_commit=True)
