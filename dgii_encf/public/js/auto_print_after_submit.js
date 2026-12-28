(() => {
	frappe.ui.form.on("*", {
		on_submit(frm) {
			if (!frm?.doc || Number(frm.doc.docstatus) !== 1 || typeof frm.print_doc !== "function") {
				return;
			}

			frm.print_doc();
		},
	});
})();