frappe.ui.form.on("ECF Minor Expense", {
	setup(frm) {
		frm.set_query("payment_account", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				disabled: 0,
				root_type: ["in", ["Asset", "Liability"]],
				account_currency: "DOP",
			},
		}));

		frm.set_query("expense_account", "items", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				disabled: 0,
				root_type: "Expense",
				account_currency: "DOP",
			},
		}));

		frm.set_query("cost_center", "items", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				disabled: 0,
			},
		}));
	},
});