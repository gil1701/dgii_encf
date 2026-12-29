frappe.ui.form.on("Sales Invoice", {
	onload(frm) {
	install_sales_invoice_due_date_hide_trace(frm);
		ensure_sales_invoice_due_date_visible(frm);
		set_default_credit_note_ecf_type(frm);
		set_ecf_note_reference_query(frm);
		ensure_native_return_outstanding_control_visible(frm);
	},
	setup(frm) {
		set_ecf_note_reference_query(frm);
	},
	is_return(frm) {
		set_default_credit_note_ecf_type(frm);
		ensure_draft_note_tables_editable(frm);
		ensure_native_return_outstanding_control_visible(frm);
		if (frm._dgii_electronic_invoicing_enabled !== false) set_dgii_ecf_type_options(frm);
	},
	is_debit_note(frm) {
		ensure_draft_note_tables_editable(frm);
		if (frm._dgii_electronic_invoicing_enabled !== false) set_dgii_ecf_type_options(frm);
	},
	dgii_ecf_type(frm) {
		if (frm._dgii_electronic_invoicing_enabled === false) return;
		set_modification_code_options(frm);
		populate_modified_ecf_from_return_against(frm);
	},
	company(frm) {
		refresh_sales_invoice_ecf_controls(frm);
	},
	return_against(frm) {
		ensure_native_return_outstanding_control_visible(frm);
		set_default_credit_note_ecf_type(frm);
		if (frm._dgii_electronic_invoicing_enabled !== false) {
			populate_modified_ecf_from_return_against(frm);
		}
	},
	refresh(frm) {
		ensure_sales_invoice_due_date_visible(frm);
		set_default_credit_note_ecf_type(frm);
		ensure_draft_note_tables_editable(frm);
		ensure_native_return_outstanding_control_visible(frm);
		set_ecf_note_reference_query(frm);
		refresh_sales_invoice_ecf_controls(frm);
		set_ecf_credit_note_action_label(frm);
		setTimeout(() => set_ecf_credit_note_action_label(frm), 0);
	},
	onload_post_render(frm) {
		install_sales_invoice_due_date_hide_trace(frm);
		ensure_sales_invoice_due_date_visible(frm);
		ensure_draft_note_tables_editable(frm);
		ensure_native_return_outstanding_control_visible(frm);
	},
});

function ensure_sales_invoice_due_date_visible(frm) {
	if (!frm.fields_dict?.due_date) return;

	frm.set_df_property("due_date", "hidden", 0);
	frm.refresh_field("due_date");
}

function install_sales_invoice_due_date_hide_trace(frm) {
	const field = frm.fields_dict?.due_date;
	if (!field || frm._dgii_due_date_hide_trace_installed) return;

	frm._dgii_due_date_hide_trace_installed = true;
	const original_set_df_property = frm.set_df_property;
	if (typeof original_set_df_property === "function") {
		frm.set_df_property = function (fieldname, property, value, ...args) {
			if (fieldname === "due_date" && property === "hidden") {
				if (cint(value)) {
					record_sales_invoice_due_date_hide(frm, field, "frm.set_df_property");
				} else {
					field._dgii_due_date_hide_trace_recorded = false;
				}
			}
			return original_set_df_property.call(this, fieldname, property, value, ...args);
		};
	}

	const original_toggle = field.toggle;
	if (typeof original_toggle === "function") {
		field.toggle = function (...args) {
			const result = original_toggle.apply(this, args);
			const hidden = Boolean(
				this.df?.hidden ||
				this.$wrapper?.hasClass?.("hide-control") ||
				this.wrapper?.classList?.contains("hide-control")
			);
			if (hidden) {
				record_sales_invoice_due_date_hide(frm, field, "due_date field.toggle");
			} else {
				field._dgii_due_date_hide_trace_recorded = false;
			}
			return result;
		};
	}
}

function record_sales_invoice_due_date_hide(frm, field, source) {
	if (field._dgii_due_date_hide_trace_recorded) return;

	field._dgii_due_date_hide_trace_recorded = true;
	const stack = new Error(`due_date hide captured at ${source}`).stack || "Call stack unavailable";
	field.$wrapper?.attr?.("data-dgii-due-date-hide-stack", stack);
	if (field.wrapper?.setAttribute) {
		field.wrapper.setAttribute("data-dgii-due-date-hide-stack", stack);
	}
	if (typeof console !== "undefined" && typeof console.warn === "function") {
		console.warn("[dgii_encf] Sales Invoice due_date hide call stack:\n" + stack);
	}
}

function set_ecf_credit_note_action_label(frm) {
	if (!frm.page?.wrapper) return;

	const base_label = __("Return / Credit Note");
	const e34_label = `${base_label} (E34)`;
	const has_electronic_source = Boolean(
		(frm.doc.dgii_encf || frm.doc.dgii_607_ncf) && !cint(frm.doc.is_return) && !cint(frm.doc.is_debit_note)
	);
	const label = has_electronic_source ? e34_label : base_label;

	frm.page.wrapper.find(".dropdown-menu a").each(function () {
		const current_label = $(this).text().trim();
		if (current_label === base_label || current_label === e34_label) {
			$(this).text(label);
		}
	});
}

function refresh_sales_invoice_ecf_controls(frm) {
	const company = frm.doc.company;
	const has_ecf_record = Boolean(frm.doc.dgii_encf || cint(frm.doc.dgii_deferred_submission));
	set_sales_invoice_ecf_fields(frm, has_ecf_record);
	if (!company) {
		frm._dgii_electronic_invoicing_enabled = false;
		set_sales_invoice_ecf_fields(frm, has_ecf_record, false);
		return;
	}
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_settings.ecf_settings.get_electronic_invoicing_status",
		args: { company },
	}).then((response) => {
		if (frm.doc.company !== company) return;
		const enabled = response.message?.enabled === true;
		frm._dgii_electronic_invoicing_enabled = enabled;
		set_sales_invoice_ecf_fields(frm, enabled || has_ecf_record, enabled);
		if (enabled) {
			set_dgii_ecf_type_options(frm);
			set_modification_code_options(frm);
			populate_modified_ecf_from_return_against(frm);
		}
		if ([1, 2].includes(frm.doc.docstatus) && frm.doc.dgii_encf) {
			frm.add_custom_button(__("Abrir e-CF"), () => open_related_ecf_document(frm, "sales_invoice"));
			if (frm.doc.docstatus === 1) {
				if (frm.doc.dgii_ecf_type) add_ecf_print_and_retry_actions(frm, enabled);
				if (enabled && !cint(frm.doc.is_return) && !cint(frm.doc.is_debit_note)) {
					frm.add_custom_button(
						__("Nota de débito electrónica (e-CF 33)"),
						() => {
							frappe.model.open_mapped_doc({
								method: "dgii_encf.dgii_encf.doctype.ecf_document.debit_note.make_debit_note_from_sales_invoice",
								frm,
							});
						},
						__("Create")
					);
				}
			}
		}
		if (frm.doc.docstatus === 1 && cint(frm.doc.dgii_deferred_submission)) {
			add_deferred_temporary_document_action(frm, enabled);
		}
	});
}

function add_deferred_temporary_document_action(frm, allow_create) {
	const invoiceName = frm.doc.name;
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission.get_sales_invoice_deferred_submission",
		args: { name: invoiceName },
	}).then((response) => {
		if (frm.doc.name !== invoiceName) return;
		const record = response.message;
		if (record?.name) {
			frm.add_custom_button(
				__("Abrir documento temporal de envío diferido"),
				() => frappe.set_route("Form", "ECF Deferred Submission", record.name),
				__("e-CF")
			);
			return;
		}
		if (!allow_create) return;
		frm.add_custom_button(
			__("Crear documento temporal de envío diferido"),
			() => create_deferred_temporary_document(frm),
			__("e-CF")
		);
	});
}

function create_deferred_temporary_document(frm) {
	frappe.prompt(
		[
			{
				fieldname: "reason",
				fieldtype: "Select",
				label: __("Motivo"),
				options: "e-CF no generado o no validado integralmente\nRepresentación impresa no disponible",
				reqd: 1,
			},
		],
		(values) => {
			frappe.call({
				method: "dgii_encf.dgii_encf.doctype.ecf_document.deferred_submission.create_sales_invoice_deferred_temporary_document",
				args: { name: frm.doc.name, reason: values.reason },
				freeze: true,
			}).then((response) => {
				const recordName = response.message?.name;
				if (recordName) frappe.set_route("Form", "ECF Deferred Submission", recordName);
			});
		},
		__("Documento temporal sin validez fiscal"),
		__("Crear documento")
	);
}

function set_sales_invoice_ecf_fields(frm, visible, enabled = visible) {
	const fields = [
		"dgii_ecf_type",
		"dgii_encf",
		"dgii_contingency_replacement",
		"dgii_contingency_record",
		"dgii_contingency_receipt_number",
		"dgii_deferred_submission",
		"dgii_modified_ecf_document",
		"dgii_modification_code",
		"dgii_modification_reason",
	];
	frm.toggle_display(fields, visible);
	fields.forEach((fieldname) => {
		frm.set_df_property(fieldname, "read_only", !enabled || frm.doc.docstatus !== 0);
	});
	toggle_child_ecf_fields(
		frm,
		"items",
		[
			"dgii_reference_quantity",
			"dgii_reference_unit",
			"dgii_subquantity",
			"dgii_subquantity_unit",
			"dgii_alcohol_degrees",
			"dgii_reference_unit_price",
		],
		visible,
		enabled
	);
	toggle_child_ecf_fields(frm, "taxes", ["dgii_additional_tax_code", "dgii_withholding_type"], visible, enabled);
}

function toggle_child_ecf_fields(frm, table_fieldname, fieldnames, visible, enabled = visible) {
	const grid = frm.fields_dict[table_fieldname]?.grid;
	if (!grid || typeof grid.update_docfield_property !== "function") return;
	fieldnames.forEach((fieldname) => {
		grid.update_docfield_property(fieldname, "hidden", !visible);
		grid.update_docfield_property(fieldname, "read_only", !enabled || frm.doc.docstatus !== 0);
	});
	frm.refresh_field(table_fieldname);
}

function set_dgii_ecf_type_options(frm) {
	let options = ["", "31", "32", "44", "45", "46"];
	const is_credit_note = cint(frm.doc.is_return) && !cint(frm.doc.is_debit_note);
	if (is_credit_note) {
		options = ["", "34"];
	} else if (cint(frm.doc.is_debit_note) && !cint(frm.doc.is_return)) {
		options = ["", "33"];
	}

	frm.set_df_property("dgii_ecf_type", "options", options.join("\n"));
	window.dgii_encf?.set_ecf_type_labels?.(frm);
	if (
		frm.doc.docstatus === 0 &&
		frm.doc.dgii_ecf_type &&
		!options.includes(String(frm.doc.dgii_ecf_type))
	) {
		frm.set_value("dgii_ecf_type", "");
	}
}

function set_default_credit_note_ecf_type(frm) {
	if (
		frm.doc.docstatus !== 0 ||
		!cint(frm.doc.is_return) ||
		cint(frm.doc.is_debit_note)
	) return;

	const sourceName = frm.doc.return_against;
	const requestId = (frm._dgii_credit_note_source_request || 0) + 1;
	frm._dgii_credit_note_source_request = requestId;
	if (!sourceName) {
		if (frm.doc.dgii_ecf_type) frm.set_value("dgii_ecf_type", "");
		if (frm.doc.dgii_modified_ecf_document) frm.set_value("dgii_modified_ecf_document", "");
		if (frm.doc.dgii_607_modified_ncf) frm.set_value("dgii_607_modified_ncf", "");
		return;
	}

	Promise.all([
		frappe.db.get_value("ECF Document", { sales_invoice: sourceName }, "name"),
		frappe.db.get_value("Sales Invoice", sourceName, "dgii_607_ncf"),
	]).then(([ecfResponse, sourceResponse]) => {
		if (
			frm._dgii_credit_note_source_request !== requestId ||
			frm.doc.return_against !== sourceName
		) return;

		const ecfName = ecfResponse.message?.name;
		const sourceNcf = String(sourceResponse.message?.dgii_607_ncf || "").trim();
		const ecfType = ecfName || sourceNcf ? "34" : "";
		if (ecfName) {
			if (frm.doc.dgii_modified_ecf_document !== ecfName) {
				frm.set_value("dgii_modified_ecf_document", ecfName);
			}
			if (frm.doc.dgii_607_modified_ncf) frm.set_value("dgii_607_modified_ncf", "");
		} else {
			if (frm.doc.dgii_modified_ecf_document) frm.set_value("dgii_modified_ecf_document", "");
			if (sourceNcf && frm.doc.dgii_607_modified_ncf !== sourceNcf) {
				frm.set_value("dgii_607_modified_ncf", sourceNcf);
			} else if (!sourceNcf && frm.doc.dgii_607_modified_ncf) {
				frm.set_value("dgii_607_modified_ncf", "");
			}
		}
		if (String(frm.doc.dgii_ecf_type || "") !== ecfType) {
			frm.set_value("dgii_ecf_type", ecfType);
		}
	}).catch(() => {});
}

function ensure_draft_note_tables_editable(frm) {
	if (
		Number(frm.doc.docstatus || 0) !== 0 ||
		(!cint(frm.doc.is_return) && !cint(frm.doc.is_debit_note))
	) {
		return;
	}

	ensure_item_removal_discount_hook_safe(frm);

	["items", "taxes"].forEach((fieldname) => {
		frm.set_df_property(fieldname, "read_only", 0);
		frm.set_df_property(fieldname, "cannot_delete_rows", 0);
		const field = frm.fields_dict[fieldname];
		if (field?.df) {
			field.df.read_only = 0;
			field.df.cannot_delete_rows = 0;
		}
		const grid = field?.grid;
		if (grid?.df) {
			grid.df.read_only = 0;
			grid.df.cannot_delete_rows = 0;
			grid.refresh();
		}
	});
}

function ensure_item_removal_discount_hook_safe(frm) {
	const controller = frm.cscript;
	if (!controller || controller._dgii_safe_item_removal) return;

	const original_before_items_remove = controller.before_items_remove;
	if (typeof original_before_items_remove !== "function") return;

	controller.before_items_remove = function (doc, cdt, cdn) {
		let item;
		try {
			item = frappe.get_doc(cdt, cdn);
		} catch (error) {
			item = null;
		}
		if (!item) {
			const items = doc?.items || this.frm?.doc?.items;
			item = Array.isArray(items) ? items.find((row) => row.name === cdn) : null;
		}
		if (!item) return;

		if (typeof this.drop_mapped_discount === "function") {
			return this.drop_mapped_discount(item);
		}
		return original_before_items_remove.call(this, doc, cdt, cdn);
	};
	controller._dgii_safe_item_removal = true;
}

function ensure_native_return_outstanding_control_visible(frm) {
	if (!frm.fields_dict.update_outstanding_for_self) return;

	const show = Boolean(cint(frm.doc.is_return) && frm.doc.return_against);
	frm.set_df_property("update_outstanding_for_self", "hidden", !show);
	if (show) frm.refresh_field("update_outstanding_for_self");
}

function set_modification_code_options(frm) {
	const note_type = String(frm.doc.dgii_ecf_type || "");
	if (!["33", "34"].includes(note_type)) {
		return;
	}

	const choices = {
		"1": "1 - Anula el NCF modificado (anulación total)",
		"2": "2 - Corrige el texto del comprobante fiscal modificado",
		"3": "3 - Corrige los montos del NCF modificado",
	};
	const options = note_type === "33" ? [choices["3"]] : ["", ...Object.values(choices)];
	frm.set_df_property("dgii_modification_code", "options", options.join("\n"));
	const current_value = String(frm.doc.dgii_modification_code || "");
	const selected_code = current_value.split(" - ")[0].trim();
	const canonical_value = note_type === "33" ? choices["3"] : choices[selected_code] || "";
	if ((canonical_value && current_value !== canonical_value) || (current_value && !canonical_value)) {
		frm.set_value("dgii_modification_code", canonical_value);
	}
}

function set_ecf_note_reference_query(frm) {
	frm.set_query("dgii_modified_ecf_document", () => {
		const filters = { company: frm.doc.company };
		if (frm.doc.return_against) {
			filters.sales_invoice = frm.doc.return_against;
		}
		return { filters };
	});
}

function populate_modified_ecf_from_return_against(frm) {
	const note_type = String(frm.doc.dgii_ecf_type || "");
	const source_name = frm.doc.return_against;
	if (!["33", "34"].includes(note_type) || !source_name) {
		return;
	}

	frappe.db.get_value("ECF Document", { sales_invoice: source_name }, "name").then((response) => {
		if (frm.doc.return_against !== source_name) {
			return;
		}
		const ecf_name = response.message && response.message.name;
		if (ecf_name && frm.doc.dgii_modified_ecf_document !== ecf_name) {
			frm.set_value("dgii_modified_ecf_document", ecf_name);
		}
	});
}

function open_related_ecf_document(frm, source_field) {
	frappe.db
		.get_value("ECF Document", { [source_field]: frm.doc.name }, "name")
		.then((response) => {
			const name = response.message && response.message.name;
			if (!name) {
				frappe.msgprint(__("No se encontró un e-CF generado asociado a esta factura."));
				return;
			}
			frappe.set_route("Form", "ECF Document", name);
		});
}

function add_ecf_print_and_retry_actions(frm, allow_retry = true) {
	const invoice_name = frm.doc.name;
	const pollGeneration = (frm._dgii_ecf_poll_generation || 0) + 1;
	frm._dgii_ecf_poll_generation = pollGeneration;
	clearTimeout(frm._dgii_ecf_poll_timer);
	if (frm._dgii_ecf_status_button_label) {
		frm.remove_custom_button(frm._dgii_ecf_status_button_label, __("e-CF"));
	}
	const startedAt = Date.now();

	const pollStatus = () => {
		if (
			frm._dgii_ecf_poll_generation !== pollGeneration ||
			!frm.doc ||
			frm.doc.name !== invoice_name
		) {
			return;
		}

		frappe.call({
			method: "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice.get_sales_invoice_ecf_state",
			args: { name: invoice_name },
			callback(response) {
				if (frm._dgii_ecf_poll_generation !== pollGeneration) {
					return;
				}
				const document = response.message;
				if (!document) {
					return;
				}
				const statusButtonLabel = __("Estado DGII: {0}", [document.dgii_status || __("Pendiente")]);
				if (frm._dgii_ecf_status_button_label) {
					frm.remove_custom_button(frm._dgii_ecf_status_button_label, __("e-CF"));
				}
				frm._dgii_ecf_status_button_label = statusButtonLabel;
				frm.add_custom_button(
					statusButtonLabel,
					() => frappe.set_route("Form", "ECF Document", document.name),
					__("e-CF")
				);

				if (document.printable) {
					frm.add_custom_button(
						__("Representación impresa e-CF"),
						() => open_ecf_print(invoice_name),
						__("Imprimir")
					);
					return;
				}
				if (["Error de consulta", "Fallo de conexión"].includes(document.buyer_delivery_status)) {
					frm.add_custom_button(
						__("Reintentar entrega al comprador"),
						() => retry_ecf_recipient_delivery(frm),
						__("e-CF")
					);
					return;
				}
				const deliveryPending = ["Pendiente", "En curso"].includes(document.buyer_delivery_status);
				if (deliveryPending && Date.now() - startedAt < 1800000) {
					frm._dgii_ecf_poll_timer = setTimeout(pollStatus, 10000);
				}
				if (!allow_retry) return;

				if (document.dgii_status === "Fallo de red") {
					frm.add_custom_button(__("Reintentar envío a DGII"), () => retry_ecf_submission(frm));
					return;
				}

				const pendingStatuses = ["No enviado", "Envío en curso", "Enviado", "En proceso", "No encontrado"];
				if (pendingStatuses.includes(document.dgii_status) && Date.now() - startedAt < 1800000) {
					frm._dgii_ecf_poll_timer = setTimeout(pollStatus, 10000);
				}
			},
			error() {
				if (
					allow_retry &&
					frm._dgii_ecf_poll_generation === pollGeneration &&
					Date.now() - startedAt < 1800000
				) {
					frm._dgii_ecf_poll_timer = setTimeout(pollStatus, 15000);
				}
			},
		});
	};

	pollStatus();
}

function open_ecf_print(invoice_name) {
	const print_window = window.open("", "_blank");
	if (!print_window) {
		frappe.msgprint(__("Permite las ventanas emergentes para imprimir el e-CF."));
		return;
	}
	print_window.opener = null;
	print_window.document.write("<!doctype html><html><head><title>Representación impresa e-CF</title></head><body></body></html>");
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice.get_sales_invoice_ecf_print_html",
		args: { name: invoice_name },
		callback(response) {
			if (!response.message || print_window.closed) {
				print_window.close();
				return;
			}
			print_window.document.open();
			print_window.document.write(
				`<!doctype html><html><head><meta charset="utf-8"><title>Representación impresa e-CF</title></head><body>${response.message}</body></html>`
			);
			print_window.onload = () => print_window.print();
			print_window.document.close();
			print_window.focus();
		},
		error() {
			if (!print_window.closed) {
				print_window.close();
			}
		},
	});
}

function retry_ecf_submission(frm) {
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice.retry_sales_invoice_ecf",
		args: { name: frm.doc.name },
		freeze: true,
		callback(response) {
			frappe.msgprint(response.message?.message || __("Se encoló el reintento de envío a DGII."));
			frm.reload_doc();
		},
	});
}

function retry_ecf_recipient_delivery(frm) {
	frappe.call({
		method: "dgii_encf.dgii_encf.doctype.ecf_document.sales_invoice.retry_sales_invoice_recipient_delivery",
		args: { name: frm.doc.name },
		freeze: true,
		callback(response) {
			frappe.msgprint(response.message?.message || __("Se encoló la consulta y entrega al comprador."));
			frm.reload_doc();
		},
	});
}