"""The one scheduled job of the shop connection: runs each transfer when its interval has passed."""

import frappe
from frappe.utils import now_datetime, time_diff_in_seconds

from erpnext_shopware.shopware import order, product, stock

# the scheduler wakes every 4 minutes on the clock: a transfer runs at the wake-up nearest to its
# interval. Half a minute off the middle, so that no interval ends exactly on a wake-up.
SLACK_SECONDS = 150


def run_due():
	settings = frappe.get_single("Shopware Settings")
	if not (settings.enabled and settings.site_name == frappe.local.site):
		return

	now = now_datetime()
	if settings.push_stock and _is_due(settings, "stock", now):
		# the stock transfer imports the orders itself, before it counts
		_mark_run(now, "orders", "stock")
		stock.scheduled_push()
	elif settings.import_orders_from and _is_due(settings, "orders", now):
		_mark_run(now, "orders")
		order.scheduled_sync()
	if settings.push_products and _is_due(settings, "products", now):
		_mark_run(now, "products")
		product.scheduled_push()


def _is_due(settings, job: str, now) -> bool:
	last_run = settings.get(f"{job}_last_run")
	if not last_run:
		return True
	interval_seconds = settings.get(f"{job}_interval") * 60
	return time_diff_in_seconds(now, last_run) >= interval_seconds - SLACK_SECONDS


def _mark_run(now, *jobs: str):
	frappe.db.set_single_value(
		"Shopware Settings", {f"{job}_last_run": now for job in jobs}, update_modified=False
	)
	# before the run: it may take long, and until a commit the settings cannot be saved
	frappe.db.commit()  # nosemgrep
