frappe.ui.form.on("DGII IR2 Account Mapping", {
	setup(frm) {
		frm.set_query("account", "accounts", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
			},
		}));
	},
});