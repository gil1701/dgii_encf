const DGII_TAXPAYER_DIRECTORY_URL = "https://dgii.gov.do/app/WebApps/ConsultasWeb2/ConsultasWeb/consultas/rnc.aspx";
const MAX_DIRECTORY_UPLOAD_SIZE = 200 * 1024 * 1024;

function read_directory_chunk_as_base64(chunk) {
	return new Promise((resolve, reject) => {
		const reader = new FileReader();
		reader.onload = () => resolve(reader.result.split(",")[1]);
		reader.onerror = () => reject(reader.error);
		reader.readAsDataURL(chunk);
	});
}

async function upload_large_directory_file(frm, file) {
	let uploadId;
	let completed = false;
	try {
		const started = await frappe.call({
			method: "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.start_large_directory_upload",
			args: { file_name: file.name, file_size: file.size },
		});
		uploadId = started.message.upload_id;
		const chunkSize = started.message.chunk_size;
		const chunkCount = started.message.chunk_count;

		for (let index = 0; index < chunkCount; index += 1) {
			const chunk = file.slice(index * chunkSize, Math.min(file.size, (index + 1) * chunkSize));
			const chunkData = await read_directory_chunk_as_base64(chunk);
			await frappe.call({
				method: "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.upload_large_directory_chunk",
				args: { upload_id: uploadId, chunk_index: index, chunk_data: chunkData },
			});
			frappe.show_progress(__("Subiendo padrón"), ((index + 1) / chunkCount) * 100, `${index + 1}/${chunkCount}`);
		}

		const finished = await frappe.call({
			method: "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.finish_large_directory_upload",
			args: { upload_id: uploadId },
		});
		completed = true;
		await frm.reload_doc();
		frappe.show_alert({
			message: __(`Archivo ${finished.message.file_name} cargado en privado. Pulsa Importar archivo adjunto para procesarlo.`),
			indicator: "green",
		});
	} catch (error) {
		if (uploadId && !completed) {
			await frappe.call({
				method: "dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.cancel_large_directory_upload",
				args: { upload_id: uploadId },
			}).catch(() => {});
		}
		frappe.msgprint({
			title: __("No se pudo cargar el archivo"),
			message: error.message || __("La carga del padrón DGII no se completó."),
			indicator: "red",
		});
	} finally {
		frappe.hide_progress();
	}
}

frappe.ui.form.on("DGII Taxpayer Directory", {
	refresh(frm) {
		frm.add_custom_button(__("Abrir consulta y descarga DGII"), () => {
			window.open(DGII_TAXPAYER_DIRECTORY_URL, "_blank", "noopener,noreferrer");
		});

		const enqueue_update = (method, freeze_message) => {
			frappe.call({ method, freeze: true, freeze_message }).then(() => {
				frappe.show_alert({ message: __("Actualización encolada. Recarga el formulario más tarde para verificar el estado."), indicator: "blue" });
				frm.reload_doc();
			});
		};

		frm.add_custom_button(__("Descargar y actualizar padrón"), () => {
			frappe.confirm(
				__("Se intentará descargar el ZIP público del padrón desde DGII y reconstruir el índice local. Este enlace no es una API de consulta ni tiene lineamientos públicos de automatización confirmados; es una actualización puntual iniciada por ti. Si falla la descarga o validación, el padrón actual se conservará. ¿Continuar?"),
				() => enqueue_update(
					"dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.enqueue_directory_download",
					__("Encolando descarga y actualización del padrón DGII..."),
				),
			);
		});

		frm.add_custom_button(__("Subir padrón grande (hasta 200 MiB)"), () => {
			const input = document.createElement("input");
			input.type = "file";
			input.accept = ".txt,.csv,.zip";
			input.onchange = () => {
				const file = input.files && input.files[0];
				if (!file) return;
				if (file.size > MAX_DIRECTORY_UPLOAD_SIZE) {
					frappe.msgprint(__("El archivo excede el máximo de 200 MiB para el padrón DGII."));
					return;
				}
				upload_large_directory_file(frm, file);
			};
			input.click();
		});

		frm.add_custom_button(__("Importar archivo adjunto"), () => {
			if (!frm.doc.source_file) {
				frappe.msgprint(__("Adjunta como archivo privado el TXT, CSV o ZIP descargado desde la consulta oficial de RNC de DGII."));
				return;
			}

			frappe.confirm(
				__("Se reconstruirá el índice con el archivo adjunto. Si no pasa la validación, el padrón actual se conservará. ¿Continuar?"),
				() => {
					const save = frm.is_dirty() ? frm.save() : Promise.resolve();
					save.then(() => enqueue_update(
						"dgii_encf.dgii_encf.doctype.dgii_taxpayer_directory.dgii_taxpayer_directory.enqueue_directory_import",
						__("Encolando importación del archivo adjunto..."),
					));
				},
			);
		});
	},
});