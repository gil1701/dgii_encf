# Guía paso a paso para implementar y probar e-CF

Esta guía propone un recorrido progresivo para configurar y validar los módulos de `dgii_encf` sobre ERPNext. Está pensada para un sitio de desarrollo o pruebas aislado; no sustituye la documentación técnica de DGII, la certificación del emisor ni las instrucciones operativas del [README](README.md).

La guía de [implementación para Frappe Flow](GUIA_IMPLEMENTACION_FLOW.md) es un inventario técnico para replicar/mantener la app. Este documento, en cambio, organiza una validación funcional por etapas.

## Reglas antes de empezar

- Usa un sitio temporal o de pruebas con ERPNext y un respaldo recuperable. No pruebes primero sobre producción.
- Mantén separados tres niveles: pruebas unitarias/mocks locales, pruebas contra `TesteCF` y producción. Una respuesta simulada solo prueba el código local; una aceptación en `TesteCF` no tiene validez fiscal en producción.
- No uses certificados, contraseñas, tokens, RNC, datos ni archivos privados de otro sitio. No incluyas secretos en logs, capturas, fixtures o reportes.
- Las pruebas automatizadas no deben reservar secuencias reales ni llamar a DGII. Para un envío controlado a `TesteCF`, usa únicamente los datos y e-NCF de prueba que DGII haya asignado para ese proceso; considera cada número consumido y no lo reinicies ni reutilices. Nunca uses una secuencia de producción como prueba.
- No reenvíes un envío cuyo resultado sea incierto. Consulta primero su estado en DGII y sigue el procedimiento de recuperación vigente.
- No uses cancelación, ANECF, contingencia técnica ni envío diferido como experimentos. Cada función requiere un caso real autorizado y sus referencias/plazos aplicables.
- Los archivos de XML, reportes y certificados deben permanecer en almacenamiento privado. No publiques un TXT de 606/607 ni lo envíes a OFV como parte de una prueba.

## Etapa 0: preparar un entorno seguro

1. Confirma la versión de Frappe/ERPNext y la revisión de `dgii_encf` que vas a probar. Si también pruebas POSNext, registra por separado la revisión de esa app.
2. Usa una base de datos de pruebas y configura `allow_tests` solo allí cuando el runner de Frappe lo requiera; restáuralo al valor previo al terminar.
3. Antes de instalar o migrar, confirma que ERPNext ya está instalado y que el sitio es el esperado. Si es un sitio existente, crea primero un backup según el procedimiento de tu bench.

Desde la raíz del bench, el ciclo de instalación de un sitio temporal es:

```bash
bench --site <sitio_pruebas> install-app dgii_encf
bench --site <sitio_pruebas> migrate
bench build --app dgii_encf
bench --site <sitio_pruebas> execute dgii_encf.installation.verify_app_installation
```

**Resultado esperado:** la app queda instalada, el esquema/fixtures se sincronizan, los assets compilan y `verify_app_installation` termina sin componentes faltantes. Si cambiaste solo lógica Python y no fixtures/esquema/assets, no ejecutes migración o build por rutina.

## Etapa 1: ejecutar primero las pruebas automatizadas

Ejecuta los tests con el Python que tenga las dependencias de la app; dentro de Frappe usa el entorno virtual del bench. Empieza con los módulos relacionados con el área que vas a probar:

```bash
python -m unittest discover -s tests -p 'test_installation_verification.py' -v
python -m unittest discover -s tests -p 'test_ecf_generation.py' -v
python -m unittest discover -s tests -p 'test_ecf_xml_validation.py' -v
python -m unittest discover -s tests -p 'test_ecf_workflow.py' -v
```

Después de los módulos enfocados, ejecuta la suite completa en el checkout:

```bash
python -m unittest discover -s tests -v
```

Los tests que necesitan Frappe deben ejecutarse en un bench y en un sitio de pruebas desechable:

```bash
bench --site <sitio_pruebas> run-tests --app dgii_encf
```

**Resultado esperado:** los tests terminan sin fallos y sin transmitir documentos ni modificar datos de un sitio operativo. Conserva el comando, conteo, errores y revisión probada. Un fallo por dependencias o por setup del sitio no equivale a una prueba pasada; resuélvelo o registra la limitación.

## Etapa 2: instalación, activación y configuración

1. Comprueba en Desk que existen `ECF Settings`, `ECF Sequence`, `ECF Document`, `ECF Received Document`, `ECF Minor Expense` y los reportes instalados por la app.
2. Ejecuta `verify_app_installation` y revisa que los Custom Fields y formatos RI requeridos estén disponibles.
3. Crea `ECF Settings` para la empresa de pruebas. Completa los datos de emisor y cuentas según ERPNext; selecciona el ambiente que corresponde al ejercicio. Las URLs oficiales se cargan desde la configuración de la app.
4. Verifica los datos del certificado y la autorización por ambiente sin mostrar contraseñas ni copiar el certificado a un entorno distinto. En producción, el SN `serialNumber` del certificado debe coincidir con `Company.tax_id` o con la identificación del titular configurada en el campo cifrado **Identificación del titular del certificado (SN)** de `ECF Settings`. Si el certificado pertenece a un representante, introduce su RNC/cédula/pasaporte y confirma por separado su autorización en DGII; la app valida la coincidencia del identificador, no la delegación legal.
5. Prueba la pausa: al desactivarla, los documentos ordinarios siguen el flujo normal de ERPNext y no se genera un comprobante nuevo. Al reactivarla, no reinicies ni reutilices secuencias; los registros históricos deben seguir visibles.

**Pruebas relacionadas:** `test_installation_verification.py`, `test_ecf_feature_control.py`, `test_ecf_toggle_isolation.py`, `test_certificate_authorization.py`, `test_dgii_endpoints.py` y `test_ecf_company_address.py`.

**Criterio para avanzar:** configuración completa para la empresa de pruebas, integración pausada hasta tener datos válidos y ningún secreto guardado en texto o expuesto en pantalla/logs.

## Etapa 3: impuestos, datos maestros y validaciones fiscales

1. Configura en ERPNext las cuentas e impuestos de venta/compra que correspondan; asigna a los artículos las `Item Tax Template` adecuadas (gravado, tasa reducida, 0% o exento).
2. Comprueba que ERPNext calcula los importes y que el indicador fiscal se deriva de la plantilla; `dgii_encf` no debe recalcular los totales ni inventar cuentas.
3. Si pruebas impuestos adicionales, usa solo un caso aplicable: código DGII, tasa y distribución por artículo deben conciliar con la fila de impuesto.
4. Si pruebas retenciones, configura las categorías y entradas nativas de ERPNext y verifica que las bases/importes concilien; no agregues una deducción duplicada para representar la misma retención.
5. Verifica identificación del emisor/comprador y datos requeridos por el tipo de comprobante. Corrige el documento fuente antes de generar XML.

**Pruebas relacionadas:** `test_item_tax_template_integration.py`, `test_item_tax_indicator_defaults.py`, `test_ecf_generation.py`, `test_ecf_xml_validation.py`, `test_ecf_withholding_generation.py`, `test_payment_withholding.py` y `test_encf_validation.py`.

## Etapa 4: secuencias, XML y firma sin transmisión

1. Para las pruebas automatizadas, usa fixtures/secuencias aisladas provistas por los tests; no crees una secuencia fiscal real para simular una prueba.
2. Verifica por tipo de documento que la validación rechace datos incompletos, que el e-NCF respete el formato/rango y que no se reutilice ante concurrencia, cancelación o reintento.
3. Comprueba el XML generado contra el XSD local del tipo y valida la firma con el certificado de prueba. Inspecciona los datos de cabecera, identificación, impuestos, totales y referencias, sin publicar el XML firmado. Prueba los límites de líneas: el tope de RI es 1,000 salvo la excepción de impresión de e-CF 32 pequeño consumidor (10,000), pero la generación respeta el máximo menor del XSD local; el XSD incluido para e-CF 32 limita actualmente a 1,000.
4. Prueba fallos esperados: esquema inválido, firma inválida, totales no conciliados, secuencia ausente/vencida y campos requeridos faltantes.

**Pruebas relacionadas:** `test_ecf_generation.py`, `test_ecf_xml_validation.py`, `test_ecf_line_limits.py`, `test_ecf_signature_security.py`, `test_ecf_discount_xml.py`, `test_credit_note_totals.py`, `test_sales_invoice_tax.py` y `test_ecf_submission_policy.py`.

**Criterio para avanzar:** XML y firma válidos para los casos cubiertos, negativos rechazados y ninguna llamada HTTP a DGII en esta etapa.

## Etapa 5: facturas de venta y ciclo de estados

1. Crea primero una `Sales Invoice` nativa en borrador con cliente, artículos, impuestos y pagos ERPNext; asigna el tipo e-CF solo para un caso de prueba aprobado.
2. Antes de enviarla, revisa empresa, identificación, moneda, totales, impuestos, pagos y secuencia. El envío nativo activa el hook de `dgii_encf` y puede encolar una transmisión real si el sitio tiene activa la conexión; no envíes manualmente hasta haber aislado/verificado el transporte de prueba o seleccionado `TesteCF` con datos de certificación autorizados. No llames a una ruta paralela para generar XML.
3. En modo automatizado, usa el transporte simulado y confirma que se crea un único `ECF Document`, se registra el XML/estado esperado y las consultas/reintentos respetan la máquina de estados. Revisa en la factura fuente el estado que devolvió DGII simulado y que la acción RI aparezca únicamente después de aceptación; el simulador local no debe alcanzar servicios DGII.
4. Prueba resultados distintos: aceptación/rechazo, error confirmado antes de transmitir, solicitud en curso y resultado incierto. El último caso no debe disparar un reenvío automático. La recuperación automática de un fallo confirmado termina al vencer 72 horas desde la restauración de DGII o tras 10 intentos; verifica que el documento conserve el motivo y fecha de escalamiento y que no se vuelva a transmitir solo porque el límite se agotó.
5. Valida aparte el camino RFCE de e-CF 32 cuando aplique: en DOP por debajo de RD$250,000 el flujo es síncrono y usa código de seguridad, no `TrackId`; desde RD$250,000 se sigue el flujo de e-CF completo.

**Pruebas relacionadas:** `test_ecf_workflow.py`, `test_ecf_submission_policy.py`, `test_dgii_mock.py`, `test_dgii_service_status.py`, `test_dgii_client_tokens.py`, `test_ecf_test_simulator.py` y `test_invoice_balance.py`.

**Prueba manual externa opcional:** solo después de pasar tests locales, usa `TesteCF` y los datos de prueba asignados por DGII. Anota ambiente, fecha, e-NCF de prueba, `TrackId` (si aplica) y respuesta. No presentes el resultado como aceptación de producción.

## Etapa 6: notas de crédito y débito

1. Prepara tres orígenes aislados: una factura sin e-CF ni NCF, una factura con NCF tradicional A/B válido y una factura con `ECF Document` aceptado.
2. Para la factura sin referencia fiscal, verifica que la devolución nativa (`is_return` y `return_against`) conserve cantidades/importes negativos e inventario ERPNext, y que no seleccione tipo 34, reserve secuencia ni cree `ECF Document`.
3. Para e-CF 34, verifica que la nota sea una devolución ERPNext, preserve cantidades/importes negativos contables y que el XML exprese los montos fiscales como requiere el esquema. Con e-CF asociado debe enlazar el `ECF Document` exacto y exigir estado DGII aceptado o aceptado condicional; con NCF tradicional debe incluir número, fecha e importe original sin crear un vínculo ficticio.
4. Para e-CF 33, verifica que la nota sea nativa, tenga `is_debit_note`, enlace el origen y e-CF original, use el código de modificación aplicable y motivo dentro del límite; no debe producir devolución de inventario ni copiar pagos.
5. Comprueba que empresa/cliente/original coincidan, que la secuencia del tipo exista y que por cada nota fiscal se genere un único `ECF Document`.
6. No canceles un comprobante aceptado ni pruebes ANECF con documentos reales para validar esta etapa.

**Pruebas relacionadas:** `test_sales_credit_note.py`, `test_sales_debit_note.py`, `test_credit_note_totals.py`, `test_ecf_generation.py` y `test_ecf_workflow.py`.

## Etapa 7: compras, recepción y aprobación comercial

Separa los comprobantes generados por tu empresa de los documentos electrónicos recibidos de proveedores:

1. **e-CF recibido:** en un entorno aislado, usa el proveedor simulado descrito en el README. Verifica autenticación, firma, certificado/RNC autorizado, XSD, duplicados, almacenamiento privado y ARECF. El ARECF de recepción técnica no significa aceptación DGII ni aprobación comercial.
2. Asocia el documento recibido con un proveedor y prepara una `Purchase Invoice` en borrador. Revisa manualmente artículos, impuestos y montos; la app no debe importar líneas ni contabilizar la factura automáticamente.
3. Prueba la consulta de estado y confirma que solo un estado aceptado o aceptado condicional habilita las acciones dependientes de aceptación.
4. **Aprobación comercial:** prueba ACECF solo después de revisar el documento y obtener el estado DGII requerido. Comprueba respuesta explícita, duplicados y manejo de resultado incierto; no generes una segunda aprobación ante una confirmación ambigua.
5. **e-CF 41/47 propio:** configura **Tipo de e-CF a generar** en `Purchase Invoice` y, usando solo XML/certificado/transporte simulados, confirma que al enviar la factura se genera y firma el e-CF y se encola la transmisión después del commit. Comprueba la consulta de estado, el estado mostrado en el formulario fuente y la habilitación de la RI solo cuando DGII devuelve `Aceptado` o `Aceptado condicional`; verifica también que un estado pendiente/rechazado no habilita la impresión. No lo confundas con `dgii_ecf_type`/`dgii_encf` del e-CF recibido del proveedor: una compra que solo asocia un documento recibido no debe iniciar una emisión saliente. No envíes documentos de prueba a DGII real ni retransmitas un resultado incierto.

**Pruebas relacionadas:** `test_inbound_services.py`, `test_inbound_provider_mock.py`, `test_supplier_approval_endpoint.py`, `test_commercial_approval_retry.py`, `test_purchase_invoice_totals.py`, `test_purchase_invoice_fiscal_classification.py`, `test_purchase_invoice_amendment.py`, `test_ecf_submission_policy.py` y `test_ecf_workflow.py`.

## Etapa 8: gastos menores y contabilidad nativa

1. Configura las cuentas y centro de costo requeridos por ERPNext.
2. Crea un `ECF Minor Expense` en borrador y valida que sus líneas y contrapartida estén completas.
3. En pruebas, verifica que al enviar se cree el `Journal Entry` balanceado y que al cancelar el gasto se cancele el asiento conforme al comportamiento implementado. El tipo 43 y su e-NCF se prueban con transporte simulado; no debe confundirse la cancelación contable con una anulación DGII.

**Pruebas relacionadas:** `test_minor_expense_accounting.py`, `test_ecf_generation.py` y `test_ecf_workflow.py`.

## Etapa 9: representación impresa y contingencias

1. Genera la RI desde `ECF Document` y, cuando el e-CF emitido esté aceptado, desde la `Sales Invoice` o `Purchase Invoice` fuente; valida QR, código de seguridad, fecha de firma, totales, impuestos y referencias frente al XML firmado.
2. Verifica que una aceptación de `TesteCF` se identifique como prueba y no como documento fiscal válido en producción.
3. Prueba contingencia de conectividad únicamente con escenarios automatizados de fallo confirmado antes de transmisión. Distingue ese caso de rechazo, envío en curso y timeout incierto. Comprueba los topes de diez reintentos de envío, 24 consultas de estado y 10 consultas por ciclo; al superar un límite debe quedar alerta en `Error Log` y revisión manual, sin reenvío ni sondeo automático.
4. Prueba contingencia técnica, envío diferido y ANECF solo con sus fixtures/tests y referencias autorizadas; no marques un caso manual como válido sin cumplir el trámite DGII correspondiente. Para reemplazos, verifica que una emisión posterior a 30 días calendario desde la salida OFV se bloquee antes de generar XML/reservar e-NCF.

**Pruebas relacionadas:** `test_ecf_printing.py`, `test_ecf_line_limits.py`, `test_ecf_technical_contingency.py`, `test_technical_contingency_policy.py`, `test_contingency_replacement_generation.py`, `test_ecf_deferred_submission.py`, `test_anecf.py` y `test_ecf_submission_policy.py`.

## Etapa 10: reportes 606, 607 e IR-17

1. Configura la clasificación DGII de los medios de pago y las categorías nativas de retención. Verifica que las filas de pago POS y los `Payment Entry` contabilizados concilien sin crear pagos duplicados.
2. En un sitio con datos de prueba contables, carga un período 606 y 607, revisa registros incluidos/omitidos, clasificación, forma de pago, importes e impuestos.
3. Genera TXT y PDF de revisión; comprueba el formato y que los adjuntos sean privados. El archivo es para prevalidación interna y no se envía automáticamente a DGII ni a OFV.
4. Para IR-17, valida que las retenciones provengan de `Tax Withholding Entry`, categorías y pagos contabilizados, y contrasta el PDF de trabajo con los documentos fuente.
5. Para IR-2, confirma que el catálogo versionado esté sincronizado, crea el mapeo por empresa y revisa cuentas clasificadas/no clasificadas. Verifica Anexo D con importes y soportes aislados: el costo de venta del libro mayor es solo una referencia de conciliación, no reemplaza el cálculo fiscal de D-39/B1-5.

**Pruebas relacionadas:** `test_fiscal_reports.py`, `test_fiscal_report_separation.py`, `test_fiscal_report_migration.py`, `test_payment_entry_reporting.py`, `test_payment_classification_repair.py`, `test_payment_withholding.py`, `test_ir17_workpaper.py`, `test_ir17_tax_withholding_source.py`, `test_ir2_catalog.py`, `test_ir2_reporting.py` y `test_ir2_doctype_layout.py`.

## Etapa 11: integración opcional con POSNext

Este paso aplica solo si ambas apps están instaladas en revisiones compatibles. POSNext prepara y envía documentos ERPNext nativos; `dgii_encf` conserva la reserva de e-NCF, creación de `ECF Document`, XML, firma, transmisión y consulta.

1. Comprueba que la facturación esté habilitada tanto en `POS Profile` como en `ECF Settings` de la empresa.
2. Valida que el checkout ofrezca solo los tipos POS configurados y disponibles, que las formas de pago usen la clasificación canónica y que el POS no cree pagos contables extra.
3. Prueba e-CF 34/33 desde el POS con una factura original de prueba; confirma que se usan devoluciones/notas nativas y se crea un único `ECF Document` por documento enviado.
4. Apaga la integración y comprueba que POSNext sigue operando con el flujo POS estándar, sin exigir datos fiscales ni crear e-CF.

Ejecuta también la suite de POSNext y las pruebas frontend desde su propio checkout conforme a su README. No edites ni despliegues POSNext como parte de una prueba exclusiva de `dgii_encf`.

## Cierre y evidencia de aceptación

Por cada etapa registra: sitio/ambiente, revisión de las apps, comando o acción, resultado observado, IDs de fixtures/documentos no productivos y evidencia redactada sin secretos. Declara el módulo **validado localmente**, **validado contra TesteCF**, **pendiente por dependencia** o **no probado**; no uses “certificado por DGII” salvo que exista una confirmación oficial independiente.

Antes de cerrar:

- repite `verify_app_installation` y los tests enfocados de las áreas cambiadas;
- comprueba que no haya reintentos pendientes o documentos con resultado incierto sin investigar;
- restaura `allow_tests` y cualquier ajuste temporal del sitio;
- confirma que certificados, XML firmados, respuestas DGII y reportes sigan privados;
- conserva el historial fiscal: no borres comprobantes ni reinicies secuencias para limpiar datos de prueba.

Para el detalle de instalación, configuración de datos maestros, flujos y referencias oficiales, consulta el [README](README.md). Para el inventario de implementación y la matriz técnica, consulta [GUIA_IMPLEMENTACION_FLOW.md](GUIA_IMPLEMENTACION_FLOW.md).