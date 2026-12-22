# Copyright (c) 2026, ALYF GmbH and contributors
# For license information, please see license.txt

"""Connection to the Shopware shop, bound to the site it was enabled on."""

import erpnext
import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils.background_jobs import is_job_enqueued

from erpnext_shopware.shopware import client, payment, stock

LINK_JOB_ID = "shopware_link_products"
COMPARE_JOB_ID = "shopware_compare_products"


class ShopwareSettings(Document):
	def validate(self):
		# a database restored elsewhere keeps the old name, so the copy cannot reach the shop
		if self.enabled and self.has_value_changed("enabled"):
			self.site_name = frappe.local.site
		if self.shop_url:
			self.shop_url = self.shop_url.rstrip("/")
		# the scheduler wakes every 4 minutes, so a finer step than 5 would promise too much
		intervals = (self.orders_interval, self.products_interval, self.stock_interval)
		if any(not interval or interval % 5 for interval in intervals):
			frappe.throw(_("An interval must be a multiple of 5 minutes."))
		# without the warehouses nothing counts; without the orders their stock is handed back
		if self.push_stock and not (self.shop_warehouses and self.import_orders_from):
			frappe.throw(
				_("Transfer Stock Automatically needs Shop Warehouses and Import Orders Placed From.")
			)
		self.validate_languages()
		self.validate_taxes()
		self.validate_modes_of_payment()

	def validate_languages(self):
		for values in ([row.language for row in self.languages], [row.locale for row in self.languages]):
			if len(values) != len(set(values)):
				frappe.throw(_("Supported Languages: each language and each locale only once."))
		# the texts of the records are sent in the default language
		if self.enabled and len([row for row in self.languages if row.is_default]) != 1:
			frappe.throw(_("Supported Languages needs exactly one default language."))

	def validate_taxes(self):
		templates = [row.item_tax_template for row in self.taxes if row.item_tax_template]
		if len(templates) != len(set(templates)):
			frappe.throw(_("Taxes: each Item Tax Template only once."))
		if len(self.taxes) - len(templates) > 1:
			frappe.throw(_("Taxes: only one row without an Item Tax Template."))

	def validate_modes_of_payment(self):
		company = erpnext.get_default_company()
		for row in self.payment_methods:
			if not row.mode_of_payment:
				continue
			# a payment that reaches the bank is booked from the bank statement
			if not row.paid_in_shop:
				frappe.throw(
					_(
						"Payment Methods, row {0}: a Mode of Payment is only for a method Paid in Shop."
					).format(row.idx)
				)
			if not payment.clearing_account(row.mode_of_payment, company):
				frappe.throw(
					_(
						"Payment Methods, row {0}: Mode of Payment {1} has no default account for company {2}."
					).format(row.idx, row.mode_of_payment, company)
				)

	def on_update(self):
		frappe.cache.delete_value(client.TOKEN_CACHE_KEY)

	@frappe.whitelist()
	def check_connection(self) -> str:
		self.check_permission("write")
		try:
			version = client.request("GET", "_info/version")["version"]
			channels = client.post(
				"search/sales-channel",
				{"ids": [self.sales_channel_id], "includes": {"sales_channel": ["name"]}},
			)["data"]
		except (client.ShopwareError, requests.RequestException) as e:
			frappe.throw(_("The connection check failed: {0}").format(str(e)))

		if not channels:
			frappe.throw(_("The shop has no sales channel with ID {0}.").format(self.sales_channel_id))
		return _("Connected to Shopware {0}, sales channel {1}.").format(version, channels[0]["name"])

	@frappe.whitelist(methods=["POST"])
	def link_products(self):
		self.check_permission("write")
		client.get_settings()
		if is_job_enqueued(LINK_JOB_ID):
			frappe.throw(_("Linking the shop products is still running."))
		frappe.enqueue(
			"erpnext_shopware.shopware.link.run", queue="long", job_id=LINK_JOB_ID, enqueue_after_commit=True
		)

	@frappe.whitelist(methods=["POST"])
	def compare_products(self):
		self.check_permission("write")
		client.get_settings()
		if is_job_enqueued(COMPARE_JOB_ID):
			frappe.throw(_("The comparison with the shop is still running."))
		frappe.enqueue(
			"erpnext_shopware.shopware.product.run_compare",
			queue="long",
			job_id=COMPARE_JOB_ID,
			enqueue_after_commit=True,
		)

	@frappe.whitelist(methods=["POST"])
	def transfer_stock(self):
		"""Send every stock number now, changed or not, even with the automatic transfer off."""
		self.check_permission("write")
		stock.required_settings()
		if is_job_enqueued(stock.PUSH_JOB_ID):
			frappe.throw(_("The stock transfer is still running."))
		frappe.enqueue(
			"erpnext_shopware.shopware.stock.run_full_push",
			queue="long",
			job_id=stock.PUSH_JOB_ID,
			enqueue_after_commit=True,
		)
