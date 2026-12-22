"""The Payment Entry of a shop order a payment provider collected at checkout.

Created at the submit of the Sales Order, or by the order run when the payment arrives later.
Never cancelled or changed here.
"""

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_mode_of_payment_account
from erpnext.accounts.party import get_party_account
from frappe.utils import flt, getdate

from erpnext_shopware.shopware import sales_order


def record_payment(name: str) -> bool:
	"""Create and submit the Shopware Order's Payment Entry if it is due; says whether it did.

	Due when a payment method with a Mode of Payment is paid, the Sales Order is submitted and the
	order has no Payment Entry yet, a cancelled one included. Not when one of its accounts is in
	another currency than the order. Errors are left to the caller.
	"""
	order = frappe.get_doc("Shopware Order", name)
	# the settings allow one on a Paid in Shop method only
	method = sales_order._payment_method(order, frappe.get_single("Shopware Settings"))
	mode_of_payment = method.get("mode_of_payment")
	current = sales_order.current_sales_order(name)
	paid = order.payment_state == "paid" and flt(order.payment_amount) > 0
	if not (mode_of_payment and paid and current and current.docstatus == 1):
		return False
	if frappe.db.exists("Payment Entry", {"custom_shopware_order": name}):
		return False

	so = frappe.get_doc("Sales Order", current.name)
	if foreign_account(order, so, mode_of_payment):
		return False
	paid_on = getdate(order.paid_on or order.order_date)
	pe = frappe.new_doc("Payment Entry")
	pe.update(
		{
			"payment_type": "Receive",
			"company": so.company,
			"posting_date": paid_on,
			"mode_of_payment": mode_of_payment,
			"party_type": "Customer",
			"party": so.customer,
			# with the account details, which ERPNext would read with the user's permissions
			**_account("paid_from", get_party_account("Customer", so.customer, so.company)),
			**_account("paid_to", get_mode_of_payment_account(mode_of_payment, so.company)["account"]),
			"paid_amount": order.payment_amount,
			"received_amount": order.payment_amount,
			"reference_no": order.payment_reference or order.order_number,
			"reference_date": paid_on,
			"custom_shopware_order": name,
		}
	)
	allocated = min(flt(order.payment_amount), _open_amount(so))
	if allocated > 0:
		pe.append(
			"references",
			{"reference_doctype": "Sales Order", "reference_name": so.name, "allocated_amount": allocated},
		)
	pe.flags.ignore_permissions = True
	pe.insert()
	pe.submit()
	return True


def _account(field: str, account: str) -> dict:
	currency, account_type = frappe.get_cached_value("Account", account, ["account_currency", "account_type"])
	return {field: account, f"{field}_account_currency": currency, f"{field}_account_type": account_type}


def _open_amount(so) -> float:
	"""What the Sales Order can still take.

	Nothing once it is invoiced: an unallocated payment is what the next invoice finds, one left on a
	billed order is not.
	"""
	if so.status == "Closed" or so.per_billed:
		return 0
	return flt((so.rounded_total or so.grand_total) - so.advance_paid, so.precision("grand_total"))


def foreign_account(order, so, mode_of_payment: str) -> str | None:
	"""The account of the Payment Entry that is not in the order's currency, if any.

	The amount the shop collected would be booked into it unconverted.
	"""
	accounts = [
		get_party_account("Customer", so.customer, so.company),
		clearing_account(mode_of_payment, so.company),
	]
	return next((account for account in accounts if account and _currency(account) != order.currency), None)


def _currency(account: str) -> str:
	return frappe.get_cached_value("Account", account, "account_currency")


def clearing_account(mode_of_payment: str, company: str) -> str | None:
	return frappe.db.get_value(
		"Mode of Payment Account", {"parent": mode_of_payment, "company": company}, "default_account"
	)


def on_sales_order_submit(doc, method=None):
	if doc.custom_shopware_order and record_payment(doc.custom_shopware_order):
		# the Payment Entry updated the record, not this document, which goes back to the form
		doc.set_total_advance_paid()


def allocate_advances(doc, method=None):
	"""A new invoice of an order with a Payment Entry takes the advance by itself."""
	# ERPNext allocates no advances on a POS invoice
	if not doc.is_new() or doc.is_return or doc.is_pos or not doc.custom_shopware_order:
		return
	if frappe.db.exists(
		"Payment Entry", {"custom_shopware_order": doc.custom_shopware_order, "docstatus": 1}
	):
		doc.allocate_advances_automatically = 1
		# ERPNext fills the advances after the totals: without this the draft shows them only after the next save
		doc.calculate_taxes_and_totals()
		# `_set_advances` asks for no permission on the payments; older ERPNext has `set_advances` only
		getattr(doc, "_set_advances", doc.set_advances)()
