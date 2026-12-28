import unittest
from pathlib import Path


class AutoPrintAfterSubmitTests(unittest.TestCase):
	def setUp(self):
		self.app_path = Path(__file__).resolve().parents[1] / "dgii_encf"

	def test_global_auto_print_script_is_loaded_with_app(self):
		hooks = (self.app_path / "hooks.py").read_text(encoding="utf-8")
		self.assertIn('"/assets/dgii_encf/js/auto_print_after_submit.js"', hooks)
		self.assertTrue((self.app_path / "public/js/auto_print_after_submit.js").is_file())

	def test_successful_submit_uses_native_print_view(self):
		script = (self.app_path / "public/js/auto_print_after_submit.js").read_text(encoding="utf-8")
		self.assertIn('frappe.ui.form.on("*"', script)
		self.assertIn("on_submit(frm)", script)
		self.assertIn("frm.doc.docstatus", script)
		self.assertIn("frm.print_doc()", script)
		self.assertNotIn("window.print(", script)


if __name__ == "__main__":
	unittest.main()