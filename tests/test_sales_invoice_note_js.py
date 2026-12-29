import shutil
import subprocess
import unittest
from pathlib import Path


class SalesInvoiceNoteClientTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for client behavior checks")
    def test_note_fields_and_row_removal_are_safe(self):
        script_path = Path(__file__).resolve().parents[1] / "dgii_encf" / "public" / "js" / "sales_invoice.js"
        javascript = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
(async () => {
const handlers = {};
const dueDateHideTraces = [];
const context = {
	frappe: {
		ui: { form: { on(doctype, events) { handlers[doctype] = events; } } },
		get_doc() { return undefined; },
	},
	console: { warn(message) { dueDateHideTraces.push(message); } },
	cint(value) { return Number(value) || 0; },
	__: (value) => value,
};
vm.runInNewContext(fs.readFileSync(process.argv.at(-1), "utf8"), context);
const frappe = context.frappe;

async function verify_note_row_removal(noteFlags, activateNoteHandler) {
	const item = { name: "ITEM-1", mapped_additional_discount_amount: 25 };
	const discountedItems = [];
	const controller = {
		before_items_remove(doc, cdt, cdn) {
			this.drop_mapped_discount(frappe.get_doc(cdt, cdn));
		},
		drop_mapped_discount(row) {
			if (!row.mapped_additional_discount_amount) return;
			row.mapped_additional_discount_amount = 0;
			discountedItems.push(row);
			if (!this.frm.doc.items.some((current) => current.mapped_additional_discount_amount)) {
				this.frm.doc.discount_amount = 0;
			}
		},
	};
	const grid = () => ({ df: { read_only: 1, cannot_delete_rows: 1 }, refresh() {} });
	const frm = {
		doc: { docstatus: 0, ...noteFlags, items: [item], taxes: [], discount_amount: 25 },
		fields_dict: { items: { df: {}, grid: grid() }, taxes: { df: {}, grid: grid() } },
		cscript: controller,
		_dgii_electronic_invoicing_enabled: false,
		set_df_property() {},
		set_value(fieldname, value) { this.doc[fieldname] = value; },
		script_manager: {
			trigger(event, cdt, cdn) {
				frm.selected_doc = frappe.get_doc(cdt, cdn);
				return typeof controller[event] === "function"
					? controller[event](frm.doc, cdt, cdn)
					: undefined;
			},
		},
	};
	controller.frm = frm;
	async function removeGridRow(fieldname, cdt, cdn) {
		await frm.script_manager.trigger(`before_${fieldname}_remove`, cdt, cdn);
		frm.doc[fieldname] = frm.doc[fieldname].filter((row) => row.name !== cdn);
		await frm.script_manager.trigger(`${fieldname}_remove`, cdt, cdn);
	}
	await assert.rejects(
		removeGridRow("items", "Sales Invoice Item", "ITEM-1"),
		/mapped_additional_discount_amount/
	);
	assert.equal(frm.doc.items.length, 1, "native pre-delete failure must abort the grid removal");
	activateNoteHandler(frm);

	for (const fieldname of ["items", "taxes"]) {
		assert.equal(frm.fields_dict[fieldname].df.read_only, 0);
		assert.equal(frm.fields_dict[fieldname].df.cannot_delete_rows, 0);
		assert.equal(frm.fields_dict[fieldname].grid.df.cannot_delete_rows, 0);
	}

	// Frappe's grid invokes the pre-delete hook before clearing the row from the document.
	await removeGridRow("items", "Sales Invoice Item", "ITEM-1");
	assert.equal(discountedItems.length, 1);
	assert.equal(discountedItems[0], item);
	assert.equal(frm.doc.discount_amount, 0);
	assert.equal(frm.doc.items.length, 0);
	frm.doc.taxes = [{ name: "TAX-1" }];
	assert.equal(frm.fields_dict.taxes.grid.df.cannot_delete_rows, 0);
	await removeGridRow("taxes", "Sales Taxes and Charges", "TAX-1");
	assert.equal(frm.doc.taxes.length, 0);
}

	await verify_note_row_removal(
	{ is_return: 0, is_debit_note: 1 },
	(frm) => handlers["Sales Invoice"].is_debit_note(frm)
);
	await verify_note_row_removal(
	{ is_return: 1, is_debit_note: 0 },
	(frm) => handlers["Sales Invoice"].is_return(frm)
);

for (const isPos of [0, 1]) {
	const dueDateForm = {
		doc: { docstatus: 0, is_pos: isPos, is_return: 0, is_debit_note: 0 },
		fields_dict: {
			due_date: {
				df: { hidden: 1 },
				$wrapper: {
					attributes: {},
					attr(name, value) {
						this.attributes[name] = value;
					},
				},
			},
		},
		set_df_property(fieldname, property, value) {
			this.fields_dict[fieldname].df[property] = value;
		},
		refresh_field() {},
	};
	handlers["Sales Invoice"].onload_post_render(dueDateForm);
	assert.equal(
		dueDateForm.fields_dict.due_date.df.hidden,
		0,
			`due_date should be visible for ${isPos ? "POS" : "standard"} sales invoices`
	);
	const tracesBeforeHide = dueDateHideTraces.length;
	dueDateForm.set_df_property("due_date", "hidden", 1);
	assert.equal(dueDateHideTraces.length, tracesBeforeHide + 1);
	assert.match(dueDateHideTraces.at(-1), /due_date hide captured at frm\.set_df_property/);
	assert.match(
		dueDateForm.fields_dict.due_date.$wrapper.attributes["data-dgii-due-date-hide-stack"],
		/due_date hide captured at frm\.set_df_property/
	);
}

const modificationForm = {
	doc: { dgii_ecf_type: "33", dgii_modification_code: "3" },
	_dgii_electronic_invoicing_enabled: true,
	set_df_property() {},
	set_value(fieldname, value) { this.doc[fieldname] = value; },
};
handlers["Sales Invoice"].dgii_ecf_type(modificationForm);
assert.equal(
	modificationForm.doc.dgii_modification_code,
	"3 - Corrige los montos del NCF modificado"
);
})();
"""
        result = subprocess.run(
            [shutil.which("node"), "--input-type=commonjs", "-e", javascript, str(script_path)],
            capture_output=True,
            check=False,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()