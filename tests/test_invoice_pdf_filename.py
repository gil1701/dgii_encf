import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from dgii_encf.dgii_encf.pdf_download import download_pdf, get_invoice_pdf_filename


class InvoicePdfFilenameTests(unittest.TestCase):
	def test_sales_invoice_prefers_its_ecf_number(self):
		filename = get_invoice_pdf_filename(
			"Sales Invoice",
			"ACC-SINV-2026-00008",
			{"dgii_encf": "E310000000061"},
		)

		self.assertEqual(filename, "E310000000061.pdf")

	def test_purchase_invoice_prefers_issued_ecf_number(self):
		filename = get_invoice_pdf_filename(
			"Purchase Invoice",
			"ACC-PINV-2026-00001",
			{"dgii_generated_encf": "E410000000051", "dgii_encf": "E310000000061"},
		)

		self.assertEqual(filename, "E410000000051.pdf")

	def test_purchase_invoice_uses_received_ecf_when_no_issued_number_exists(self):
		filename = get_invoice_pdf_filename(
			"Purchase Invoice",
			"ACC-PINV-2026-00001",
			{"dgii_encf": "E310000000061"},
		)

		self.assertEqual(filename, "E310000000061.pdf")

	def test_invoice_without_ecf_falls_back_to_erpnext_name(self):
		filename = get_invoice_pdf_filename(
			"Sales Invoice", "ACC-SINV-2026-00008", {"dgii_encf": None}
		)

		self.assertEqual(filename, "ACC-SINV-2026-00008.pdf")

	def test_filename_component_cannot_escape_as_a_path(self):
		filename = get_invoice_pdf_filename(
			"Sales Invoice", "ACC-SINV-1", {"dgii_encf": "../E310000000061"}
		)

		self.assertEqual(filename, "E310000000061.pdf")

	def test_non_invoice_uses_native_filename(self):
		self.assertIsNone(
			get_invoice_pdf_filename("Payment Entry", "ACC-PAY-1", {"dgii_encf": "E3101"})
		)

	def test_download_pdf_changes_only_invoice_response_filename(self):
		response = SimpleNamespace()
		with (
			patch.object(frappe.local, "response", response, create=True),
			patch("frappe.utils.print_format.download_pdf", return_value="native-result") as native,
		):
			result = download_pdf(
				"Sales Invoice",
				"ACC-SINV-2026-00008",
				format="Standard",
				doc={"dgii_encf": "E310000000061"},
			)

		self.assertEqual(result, "native-result")
		self.assertEqual(response.filename, "E310000000061.pdf")
		native.assert_called_once()


if __name__ == "__main__":
	unittest.main()