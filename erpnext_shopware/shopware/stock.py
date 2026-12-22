"""Pushes the stock the shop can sell to the Shopware products of the linked stock Items.

The shop lowers its stock itself when an order is placed. The number sent is absolute, so the shop
orders no submitted Sales Order reserves yet are subtracted, or the push would hand them back.
"""

import math

import frappe
from erpnext.stock.doctype.warehouse.warehouse import get_child_warehouses
from frappe import _
from frappe.utils import flt
from frappe.utils.synchronization import filelock

from erpnext_shopware.shopware import client, order
from erpnext_shopware.shopware.product import shop_prices

CHUNK_SIZE = 100
PUSH_JOB_ID = "shopware_push_stock"
LOCK_SECONDS = 120
# a submitted Sales Order counts through the Bin's reserved quantity
OPEN_ORDER_STATUSES = ("New", "Sales Order Created")


def scheduled_push():
	"""Runs the push itself: it is already in a worker."""
	try:
		push()
	except Exception:
		# a failed cron job leaves no Error Log; the chunks the shop has taken are kept
		frappe.log_error("Shopware: stock transfer failed")


def run_full_push():
	user = frappe.session.user
	try:
		sent, failed = push(force=True)
	except Exception:
		# not after the commit: the job rolls back, which drops after-commit callbacks
		frappe.publish_realtime(
			"msgprint", _("The stock transfer to the shop failed, see the Error Log."), user=user
		)
		raise

	message = _("Stock transferred to the shop for {0} products.").format(sent)
	if failed:
		message += "<br>" + _("{0} products were rejected; the Items show why.").format(failed)
	frappe.publish_realtime("msgprint", message, user=user, after_commit=True)


@client.log_as("Stock")
def push(force: bool = False) -> tuple[int, int]:
	"""Send every number that differs from the one last sent; `force` sends all.

	A rejected request is retried Item by Item. A network or server error, also of the order import,
	aborts the run; the next one retries. Returns how many numbers the shop took and how many it rejected.
	"""
	required_settings()
	# one transfer at a time: a second one could send an older count over a newer one
	with filelock("shopware_stock", timeout=LOCK_SECONDS):
		# the shop has already deducted an order that is not imported yet; counted without it, its
		# quantity would be handed back. A failed import stops the run for the same reason.
		order.sync_orders()
		return _send_changed(stock_numbers(), force)


def required_settings():
	"""The settings, or an error if a transfer would send wrong numbers."""
	settings = client.get_settings()
	# without the warehouses every number is 0; without the orders their stock is handed back
	if not (settings.shop_warehouses and settings.import_orders_from):
		frappe.throw(_("Set Shop Warehouses and Import Orders Placed From and save first."))
	return settings


def _send_changed(items: list[frappe._dict], force: bool) -> tuple[int, int]:
	pending = [
		item
		for item in items
		if force or item.custom_shop_stock_error or str(item.stock) != item.custom_shop_stock_sent
	]
	failed = 0
	for start in range(0, len(pending), CHUNK_SIZE):
		chunk = pending[start : start + CHUNK_SIZE]
		try:
			_sync(chunk)
		except client.ShopwareError as e:
			# the shop is down, not a product wrong
			if e.status >= 500:
				raise
			accepted = [_send_alone(item) for item in chunk]
			failed += accepted.count(False)
		else:
			for item in chunk:
				_mark_sent(item)
		# the shop has taken the chunk: keep its record even if the job dies later
		frappe.db.commit()  # nosemgrep
	return len(pending) - failed, failed


def stock_numbers() -> list[frappe._dict]:
	"""Every linked stock Item with the `stock` the shop can sell, in the unit of its shop price.

	An Item without exactly one price unit, or without a conversion for it, is left out.
	"""
	settings = frappe.get_single("Shopware Settings")
	warehouses = {
		warehouse for row in settings.shop_warehouses for warehouse in get_child_warehouses(row.warehouse)
	}

	items = frappe.get_all(
		"Item",
		# a template's stock is its variants'
		{"is_stock_item": 1, "has_variants": 0, "custom_shopware_id": ("is", "set")},
		["name", "stock_uom", "custom_shopware_id", "custom_shop_stock_sent", "custom_shop_stock_error"],
		order_by="name",
	)
	if not items:
		return []
	names = [item.name for item in items]

	prices = shop_prices(settings.price_list, names)
	factors = {
		(row.parent, row.uom): row.conversion_factor
		for row in frappe.get_all(
			"UOM Conversion Detail",
			{"parenttype": "Item", "parent": ("in", names)},
			["parent", "uom", "conversion_factor"],
		)
	}
	available = {}
	for row in frappe.get_all(
		"Bin",
		{"warehouse": ("in", warehouses), "item_code": ("in", names)},
		["item_code", "actual_qty", "reserved_qty"],
	):
		available[row.item_code] = available.get(row.item_code, 0) + row.actual_qty - row.reserved_qty
	# in the shop's unit
	ordered = {}
	for row in frappe.get_all(
		"Shopware Order",
		filters=[
			["status", "in", OPEN_ORDER_STATUSES],
			["Shopware Order Item", "type", "=", "product"],
			["Shopware Order Item", "item_code", "is", "set"],
		],
		fields=["items.item_code", "items.quantity"],
	):
		ordered[row.item_code] = ordered.get(row.item_code, 0) + row.quantity

	numbered = []
	for item in items:
		units = list(prices.get(item.name, {}))
		if len(units) != 1:
			continue
		factor = 1 if units[0] == item.stock_uom else factors.get((item.name, units[0]))
		if not factor:
			continue
		# rounded first, so that a float error below a whole number does not cost a pack
		sellable = flt(available.get(item.name, 0) / factor - ordered.get(item.name, 0), 6)
		item.stock = max(0, math.floor(sellable))
		numbered.append(item)
	return numbered


def _sync(items: list[frappe._dict]):
	client.sync(
		[
			{
				"entity": "product",
				"action": "upsert",
				"payload": [{"id": item.custom_shopware_id, "stock": item.stock} for item in items],
			}
		]
	)


def _send_alone(item) -> bool:
	try:
		_sync([item])
	except client.ShopwareError as e:
		if e.status >= 500:
			raise
		error = str(e)
		# a product the shop keeps rejecting is logged once, not on every run
		if error != item.custom_shop_stock_error:
			frappe.log_error(
				f"Shopware: stock transfer of {item.name} failed",
				reference_doctype="Item",
				reference_name=item.name,
			)
			frappe.db.set_value("Item", item.name, "custom_shop_stock_error", error, update_modified=False)
		return False
	_mark_sent(item)
	return True


def _mark_sent(item):
	frappe.db.set_value(
		"Item",
		item.name,
		{"custom_shop_stock_sent": str(item.stock), "custom_shop_stock_error": None},
		update_modified=False,
	)
