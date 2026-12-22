const MAX_SEQUENCE_BULK_PRINT = 500;
const SEQUENCE_PRINT_FORMAT = "DGII e-CF Secuencia autorizada";

frappe.listview_settings["ECF Sequence"] = {
	onload(listview) {
		const can_print = ["Accounts Manager", "System Manager"].some((role) =>
			frappe.user.has_role(role)
		);
		if (!can_print) return;

		listview.page.add_inner_button(__("Print all sequences"), () =>
			print_all_ecf_sequences(listview)
		);
	},
};

function print_all_ecf_sequences(listview) {
	const filters = listview.get_filters_for_args();

	frappe
		.call({
			method: "frappe.client.get_count",
			args: { doctype: listview.doctype, filters },
		})
		.then((response) => {
			const count = Number(response.message || 0);
			if (!count) {
				frappe.msgprint(__("No e-CF sequences match the current filters."));
				return;
			}
			if (count > MAX_SEQUENCE_BULK_PRINT) {
				frappe.msgprint(
					__("At most {0} sequences can be included in one PDF. Add filters and try again.", [
						MAX_SEQUENCE_BULK_PRINT,
					])
				);
				return;
			}

			frappe.confirm(
				__("Create a single PDF with {0} e-CF sequences using the authorized sequence print format?", [
					count,
				]),
				() => load_sequences_and_print(listview, filters, count)
			);
		});
}

function load_sequences_and_print(listview, filters, expected_count) {
	frappe
		.call({
			method: "frappe.client.get_list",
			args: {
				doctype: listview.doctype,
				fields: ["name", "docstatus"],
				filters,
				order_by: "company asc, ecf_type asc, name asc",
				limit_page_length: MAX_SEQUENCE_BULK_PRINT,
			},
			freeze: true,
			freeze_message: __("Loading e-CF sequences for printing..."),
		})
		.then((response) => {
			const docs = response.message || [];
			if (docs.length !== expected_count) {
				frappe.msgprint(__("The sequence list changed while preparing the PDF. Refresh and try again."));
				return;
			}

			frappe
				.call({
					method: "frappe.utils.print_format.download_multi_pdf_async",
					args: {
						doctype: listview.doctype,
						name: JSON.stringify(docs.map((doc) => doc.name)),
						format: SEQUENCE_PRINT_FORMAT,
						no_letterhead: 1,
						options: JSON.stringify({ "page-size": "A4" }),
					},
				})
				.then((print_response) => {
					const task_id = print_response.message.task_id;
					const event_name = `task_complete:${task_id}`;
					frappe.realtime.task_subscribe(task_id);
					frappe.realtime.on(event_name, (data) => {
						frappe.realtime.task_unsubscribe(task_id);
						frappe.realtime.off(event_name);
						if (data.error) {
							frappe.msgprint({
								title: __("Bulk PDF Export"),
								message: data.error,
								indicator: "red",
							});
							return;
						}
						frappe.msgprint({
							title: __("Bulk PDF Export"),
							message: __("Your PDF is ready for download"),
							primary_action: {
								label: __("Download PDF"),
								client_action: "window.open",
								args: data.file_url,
							},
						});
					});
				});
		});
}