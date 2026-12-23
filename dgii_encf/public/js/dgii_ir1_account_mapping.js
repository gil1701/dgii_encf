frappe.ui.form.on("DGII IR1 Account Mapping", {
	setup(frm) {
		frm.set_query("account", "accounts", () => ({
			filters: {
				company: frm.doc.company || "__select_company__",
				is_group: 0,
			},
		}));
	},
});