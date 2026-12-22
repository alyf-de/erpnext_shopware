"""Shopware Admin API client: token, search with paging, sync, plain requests, uploads, request log."""

import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar

import frappe
import requests
from frappe import _

TOKEN_CACHE_KEY = "shopware_access_token"
# Shopware issues tokens for 600 s; the token endpoint is rate-limited, so it is reused
TOKEN_SECONDS = 540
PAGE_SIZE = 500
TIMEOUT = 60
# log type, reference doctype, reference name
_log_context = ContextVar("shopware_log_context", default=("Other", None, None))


class ShopwareError(Exception):
	def __init__(self, response: requests.Response):
		self.status = response.status_code
		self.body = response.text
		try:
			details = [_detail(error) for error in response.json()["errors"]]
		except (ValueError, KeyError, TypeError):
			details = [self.body[:500]]
		super().__init__(f"HTTP {self.status}: {'; '.join(details)}")


def _detail(error: dict) -> str:
	"""The message of one error, led by the field it is about, e.g. `/0/name: …`."""
	detail = error.get("detail") or error.get("title") or str(error)
	pointer = (error.get("source") or {}).get("pointer")
	return f"{pointer}: {detail}" if pointer else detail


def get_settings():
	"""The settings, or an error if this site must not call the shop."""
	settings = frappe.get_single("Shopware Settings")
	if not settings.enabled:
		frappe.throw(_("The Shopware connection is not enabled."))
	if settings.site_name != frappe.local.site:
		frappe.throw(
			_(
				"The Shopware connection was enabled on site {0}, not on this one. To use it here, untick Enabled, save, tick it again and save."
			).format(frappe.bold(settings.site_name))
		)
	return settings


def request(method: str, path: str, payload: dict | list | None = None, content: bytes | None = None):
	"""Call `/api/<path>` and return the decoded JSON, or None for an empty answer.

	With `content` that is the raw body, and `payload` only what the log shows. Logs every write and
	every failure, and with Log All Requests every request.
	"""
	settings = get_settings()
	url = f"{method} {path}"
	try:
		response = _call(settings, method, path, payload, content)
		if response.status_code == 401:
			frappe.cache.delete_value(TOKEN_CACHE_KEY)
			response = _call(settings, method, path, payload, content)
	except (ShopwareError, requests.RequestException) as e:
		# no answer, or no token: the token request itself gets no row
		log("Failed", url, payload, error=str(e))
		raise
	if not response.ok:
		error = ShopwareError(response)
		log("Failed", url, payload, _answer(response), str(error))
		raise error
	try:
		answer = response.json() if response.content else None
	except requests.JSONDecodeError as e:
		# HTTP 200 with the page of a proxy instead of the shop's answer
		log("Failed", url, payload, response.text, str(e))
		raise
	is_write = method != "GET" and not path.startswith("search/")
	if is_write or settings.log_all_requests:
		log("Completed", url, payload, readable(answer))
	return answer


@contextmanager
def log_as(log_type: str, reference_doctype: str | None = None, reference_docname: str | None = None):
	"""File the requests made inside under `log_type` ("Order", "Item", "Stock") and the reference; also a decorator."""
	token = _log_context.set((log_type, reference_doctype, reference_docname))
	try:
		yield
	finally:
		_log_context.reset(token)


def log(
	status: str,
	url: str | None = None,
	payload: dict | list | None = None,
	output: str | None = None,
	error: str | None = None,
	reference_doctype: str | None = None,
	reference_docname: str | None = None,
):
	"""Queue one Integration Request; the scheduler inserts it later, so a rollback keeps it.

	Without a reference, the one of `log_as` is used.
	"""
	log_type, context_doctype, context_docname = _log_context.get()
	try:
		frappe.get_doc(
			{
				"doctype": "Integration Request",
				"integration_request_service": "Shopware",
				"is_remote_request": 1,
				"request_description": log_type,
				"status": status,
				"url": url,
				"data": readable(payload),
				"output": output,
				"error": error,
				"reference_doctype": reference_doctype or context_doctype,
				"reference_docname": reference_docname or context_docname,
			}
		).deferred_insert()
	except Exception:
		frappe.logger().exception("Shopware: request not logged")


def readable(value: dict | list | None) -> str | None:
	"""JSON for the log: keys as sent and umlauts kept, so that a text search finds them."""
	return None if value is None else json.dumps(value, ensure_ascii=False, indent=1)


def _answer(response: requests.Response) -> str:
	try:
		return readable(response.json())
	except ValueError:
		# empty, or the page of a proxy
		return response.text


def post(path: str, payload: dict | list | None = None):
	return request("POST", path, payload)


def get(path: str):
	return request("GET", path)


def upload(path: str, file_name: str, content: bytes):
	"""POST the bytes of a file as the body; the log shows its name and size."""
	return request("POST", path, {"fileName": file_name, "size": len(content)}, content)


def download(url: str) -> bytes:
	"""A file from the shop's media URL, which is not under the API."""
	response = _send("GET", url)
	response.raise_for_status()
	return response.content


def search(entity: str, criteria: dict) -> list[dict]:
	"""Every row matching the criteria, page by page until a short page.

	Sorted by ID unless the criteria say otherwise: unsorted pages may skip or repeat rows.
	With `ids` the shop ignores limit and page and returns them all at once.
	"""
	if "ids" in criteria:
		return post(f"search/{entity}", criteria)["data"]

	rows = []
	page = 1
	while True:
		data = post(
			f"search/{entity}", {"sort": [{"field": "id"}], **criteria, "limit": PAGE_SIZE, "page": page}
		)["data"]
		rows += data
		if len(data) < PAGE_SIZE:
			return rows
		page += 1


def sync(operations: list[dict]):
	"""Send `{"entity", "action", "payload"}` operations in one request; the shop applies all or none.

	The caller keeps the request small: one bad row fails the whole request.
	"""
	post("_action/sync", operations)


def shopware_id(kind: str, key: str) -> str:
	"""A stable Shopware ID for an ERPNext record, so a retried create cannot duplicate it."""
	return hashlib.md5(f"{kind}:{key}".encode()).hexdigest()


def language_id(locale_code: str) -> str:
	languages = post(
		"search/language",
		{
			"filter": [{"type": "equals", "field": "locale.code", "value": locale_code}],
			"includes": {"language": ["id"]},
		},
	)["data"]
	if not languages:
		frappe.throw(_("The shop has no language with locale {0}.").format(locale_code))
	return languages[0]["id"]


def _call(settings, method, path, payload, content):
	url = f"{settings.shop_url}/api/{path}"
	headers = {"Authorization": f"Bearer {_token(settings)}", "Accept": "application/json"}
	if content is None:
		return _send(method, url, json=payload, headers=headers)
	return _send(method, url, data=content, headers={**headers, "Content-Type": "application/octet-stream"})


def _token(settings) -> str:
	token = frappe.cache.get_value(TOKEN_CACHE_KEY)
	if not token:
		response = _send(
			"POST",
			f"{settings.shop_url}/api/oauth/token",
			json={
				"grant_type": "client_credentials",
				"client_id": settings.access_key_id,
				"client_secret": settings.get_password("secret"),
			},
			headers={"Accept": "application/json"},
		)
		if not response.ok:
			raise ShopwareError(response)
		token = response.json()["access_token"]
		frappe.cache.set_value(TOKEN_CACHE_KEY, token, expires_in_sec=TOKEN_SECONDS)
	return token


def _send(method: str, url: str, **kwargs) -> requests.Response:
	"""The one place a request leaves ERPNext; tests replace it."""
	return requests.request(method, url, timeout=TIMEOUT, **kwargs)
