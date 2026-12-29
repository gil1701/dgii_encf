import re

import frappe


INVOICE_DOCTYPES = {"Sales Invoice", "Purchase Invoice"}


def get_invoice_pdf_filename(doctype, name, document):
	if doctype not in INVOICE_DOCTYPES:
		return None

	if doctype == "Sales Invoice":
		number = _get_value(document, "dgii_encf")
	else:
		number = _get_value(document, "dgii_generated_encf") or _get_value(document, "dgii_encf")

	filename = _safe_filename_component(number) or _safe_filename_component(name)
	return f"{filename}.pdf" if filename else None


def _get_value(document, fieldname):
	if hasattr(document, "get"):
		return document.get(fieldname)
	return getattr(document, fieldname, None)


def _safe_filename_component(value):
	value = str(value or "").strip()
	value = re.sub(r"[\x00-\x1f\x7f]", "", value)
	value = re.sub(r"[^A-Za-z0-9._-]+", "-", value)
	return value.strip(" .-_")


@frappe.whitelist(allow_guest=True)
@frappe.concurrent_limit()
def download_pdf(
	doctype,
	name,
	format=None,
	doc=None,
	no_letterhead=0,
	language=None,
	letterhead=None,
	pdf_generator=None,
	style=None,
	settings=None,
):
	from frappe.utils.print_format import download_pdf as native_download_pdf

	document = doc
	if doctype in INVOICE_DOCTYPES and document is None:
		document = frappe.get_doc(doctype, name)

	result = native_download_pdf(
		doctype=doctype,
		name=name,
		format=format,
		doc=document,
		no_letterhead=no_letterhead,
		language=language,
		letterhead=letterhead,
		pdf_generator=pdf_generator,
		style=style,
		settings=settings,
	)

	filename = get_invoice_pdf_filename(doctype, name, document)
	if filename:
		frappe.local.response.filename = filename

	return result