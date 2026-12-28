# Guía de implementación para Frappe Flow

## Objetivo y fuente de verdad

Este documento sirve como traspaso para que Frappe Flow revise, replique o mantenga en `dgii_encf` las funciones que ya están implementadas en este checkout. No es una instrucción para duplicar código a ciegas: primero compara la rama y el árbol de trabajo de destino con la fuente actual, identifica diferencias y conserva cualquier trabajo local legítimo.

La referencia técnica principal es el código de este repositorio y su `README.md`; los archivos de DocType, fixtures, hooks, pruebas y esquemas son la fuente de verdad ejecutable. La revisión de referencia de esta guía corresponde al commit `23b1f89` (`feat: verify TesteCF issuer delegation`) y puede haber commits posteriores cuando se use el documento. Para una instalación, replica el código versionado; configura por separado los datos propios de cada sitio.

### Reglas que Flow debe respetar

- Trabajar únicamente en el repositorio de `dgii_encf` para los cambios de esta app. `pos_next` es una app/repositorio separado y opcional; no editarlo ni compilarlo como parte de una tarea exclusiva de `dgii_encf`.
- En este entorno, el destino autorizado es el sitio `ecf.gutitravel.com.do` dentro del stack `frappe-test` (backend `frappe-test-backend-1`). No intervenir el stack separado `frappe-*`, otros proyectos o contenedores.
- No reiniciar `flow-server`: lo administra Supervisor. No cambiar su configuración ni intentar reiniciarlo manualmente. Una migración puede invocar un hook que intente reiniciarlo; si eso hace que `bench migrate` termine con error, verificar y reportar el resultado del esquema sin reiniciar el servicio.
- No copiar de un sitio a otro certificados, claves, tokens, huellas, URLs privadas de proveedores, datos fiscales, rangos/secuencias ni configuración empresarial. No incluirlos en fixtures, documentación, pruebas ni commits.
- No enviar comprobantes reales ni consumir secuencias de producción como prueba. No reenviar automáticamente un envío incierto: primero debe consultarse DGII o confirmarse con el destinatario.
- No afirmar que una autenticación o consulta técnica valida la identidad legal del representante o revela sus roles. Esa comprobación sigue siendo manual en OFV y en el Portal de Certificación DGII.
- No cambiar reglas fiscales ni URLs de servicios DGII por suposición. Contrastar contratos/XSD con documentación DGII vigente y añadir pruebas de regresión para cualquier cambio.

## Inventario funcional que se debe preservar

### 1. Instalación, DocTypes y configuración de empresa

La app requiere ERPNext (`setup.py`, `hooks.py`). `hooks.py` registra los scripts de interfaz, eventos de documentos, tareas programadas, fixtures y callbacks de instalación/migración. `installation.py` verifica DocTypes, campos y formatos de impresión; los hooks sincronizan y verifican también las 408 filas únicas del catálogo IR-2-2026 incluido en `dgii_fiscal_reports/data/ir2_2026_catalog.json`. Los fixtures versionados viven en `dgii_encf/fixtures/`; los espacios de trabajo y DocTypes de los módulos están en el repositorio.

Al instalar o migrar se sincroniza el modelo de la app; no se deben crear manualmente en Desk campos, formatos o partidas de catálogo que ya están definidos como código/fixtures. Después de sincronizar el catálogo, la app confirma que cada código/etiqueta de la versión publicada exista exactamente una vez. La configuración privada y los mapeos contables de cada empresa se completan después de instalar; no se copian desde otros sitios.

Preservar `ECF Settings` por empresa, incluyendo carga de endpoints oficiales por ambiente, dirección fiscal del emisor, certificado PKCS#12 y contraseña cifrada, autorización de confianza para remitentes, pausado de facturación y confirmación de producción ligada a empresa/RNC/huella del certificado. En producción, el SN `serialNumber` X.509 debe coincidir con `Company.tax_id` o con el identificador de titular guardado como `Password` cifrado en `dgii_certificate_holder_identifier`; la app valida la coincidencia, pero no puede validar la delegación legal/TSL por sí sola. La dirección del emisor (`issuer_address`) se obtiene de la dirección vinculada a `Company` o su dirección predeterminada al abrir/validar/guardar, sin sobrescribir un valor manual. Puntos de entrada: `dgii_encf/dgii_encf/doctype/ecf_settings/ecf_settings.json`, `ecf_settings.py`, `certificate_authorization.py` y `dgii_encf/public/js/ecf_settings.js`; cobertura en `tests/test_ecf_company_address.py` y `tests/test_certificate_authorization.py`.

### 2. Emisión, secuencias, XML y firma

Conservar el flujo de `ECF Document` y `ECF Sequence`: validar formato/vencimiento/rango, reservar números de forma transaccional, evitar duplicados concurrentes y no reutilizar e-NCF comprometidos. Las facturas de venta admiten los tipos `31`, `32`, `33`, `34`, `44`, `45` y `46`; las compras pueden generar `41` y `47`; `ECF Minor Expense` genera `43` y su asiento contable.

El generador produce XML e-CF v1.0, firma XMLDSig con certificado PKCS#12 y valida con los XSD locales. Preservar la validación de montos/impuestos frente a ERPNext, notas de débito/crédito y sus referencias, moneda base DOP con las monedas declaradas por los esquemas, impuestos adicionales DGII y RFCE separado para tipo 32 estrictamente por debajo de RD$250,000. No reducir estos controles para permitir que un XML inválido pase.

Referencias principales: `doctype/ecf_sequence/`, `doctype/ecf_document/xml_generation.py`, `signing.py`, `schema_validation.py`, `validation.py` y `validation_workflow.py`; pruebas `test_ecf_generation.py`, `test_ecf_xml_validation.py`, `test_encf_validation.py`, `test_ecf_workflow.py`, `test_sales_invoice_note.py`, `test_credit_note_totals.py` y `test_sales_invoice_tax.py`.

### 3. Cliente DGII, estados, reintentos y seguridad de envío

Preservar autenticación de semilla/token y endpoints por ambiente en `doctype/ecf_document/dgii_client.py` y `doctype/ecf_settings/dgii_endpoints.py`. Los e-CF completos se consultan por `TrackId`; RFCE no dispone de ese identificador y se consulta por RNC emisor, e-NCF y código de seguridad. Las compras recibidas consultan `ConsultaEstado` con sus identificadores y guardan la respuesta.

La consulta automática de estados pendientes usa backoff persistente de 1 a 60 minutos, aumenta el intervalo cuando DGII repite el mismo estado, consulta como máximo 24 veces y escala al operador sin sondeo indefinido. Se procesan hasta 10 documentos por ciclo. La cola de recuperación es solo para una falla confirmada antes de transmitir: verifica la disponibilidad DGII, reusa el mismo XML/e-NCF y no reenvía resultados inciertos ni rechazos. El reintento automático se bloquea después de 10 intentos o tras vencer 72 horas desde la restauración del servicio. Los bloqueos persisten en `ECF Document` y `Error Log`. El cliente HTTP reutiliza conexiones por hilo, limita a una solicitud DGII por segundo por sitio/host y desactiva reintentos HTTP implícitos. La clave local de idempotencia no debe transformarse en un encabezado HTTP inventado mientras DGII no publique el contrato correspondiente.

Pruebas: `test_dgii_client_tokens.py`, `test_dgii_endpoints.py`, `test_ecf_submission_policy.py`, `test_dgii_service_status.py` y las pruebas de flujo/recuperación en `test_ecf_workflow.py`.

### 4. Directorio de compradores y entrega saliente

Después de aceptación DGII, el flujo consulta el directorio oficial por RNC. `DGII Electronic Issuer` conserva los datos y URLs devueltos por ambiente. Si el directorio confirma que el comprador es electrónico, se encola la entrega del XML firmado al endpoint publicado por DGII y se valida/almacena en privado el ARECF. Si DGII confirma que no está registrado o no existe RNC consultable, se permite la vía de RI. Error o consulta pendiente no equivale a “no registrado”. Un resultado de envío incierto no se reintenta automáticamente.

La RI también puede entregarse a un comprador electrónico como representación complementaria, nunca como sustituto del XML. La ruta de entrega y la política de impresión se implementan en `doctype/ecf_document/recipient_directory.py`, `recipient_delivery.py` y `printing.py`; pruebas `test_recipient_directory.py`, `test_recipient_delivery.py` y `test_ecf_printing.py`. No inventar endpoints del directorio para ambientes donde DGII no publica el servicio.

### 5. Recepción entrante y aprobación comercial

Los servicios entrantes de semilla, autenticación, recepción e-CF y aprobación comercial están en `inbound_api.py` y `inbound_services.py`. Validan autenticación Bearer cuando está habilitada, certificado/huella/RNC, firma XMLDSig, XSD y duplicados. XML y acuses se guardan en privado. `Estado=0` del ARECF significa recepción técnica, no aceptación DGII ni aprobación comercial.

`ECF Received Document` permite asociar el XML a un proveedor y preparar una `Purchase Invoice` en borrador, pero no contabiliza ni importa automáticamente sus líneas. La comparación del total con el XML reincorpora las retenciones nativas DGII clasificadas como ITBIS/ISR al total neto de ERPNext; el ITBIS se valida por separado. Las retenciones no modifican el asiento, y una diferencia restante se muestra como advertencia informativa que no impide contabilizar. La consulta DGII habilita una acción de impresión solo con estado `Aceptado` o `Aceptado condicional`. ACECF se genera después de consultar y revisar el e-CF; su respuesta/ARECF se valida y los reintentos deben seguir la política de estado explícito o incierto.

Referencias: `doctype/ecf_received_document/`, `inbound_api.py`, `inbound_services.py`, `approval.py`, `approval_endpoint.py`; pruebas `test_inbound_services.py`, `test_supplier_approval_endpoint.py`, `test_commercial_approval_retry.py` y `test_inbound_provider_mock.py`.

### 6. Representación impresa, contingencias y envío diferido

- **RI normal:** usa datos del XML firmado, incluye código de seguridad, QR, impuestos y referencias; también representa la descripción del código de modificación, las unidades, la información adicional y los ajustes globales aplicables. Sigue los rangos de `Paginacion` del XML, repite el pie de verificación y no añade una segunda página a un documento de una página. Se vuelve a verificar XSD/firma al imprimir. El límite de RI es 1,000 líneas, salvo la excepción de impresión del e-CF 32 pequeño consumidor (10,000). La generación aplica el límite menor entre la RI y el XSD local; el XSD 32 incluido aún limita a 1,000, por lo que la excepción no puede generarse hasta que se actualice el esquema autorizado. La versión QR puede crecer para no truncar enlaces largos; DGII documenta versión 8, así que cualquier versión mayor requiere validación oficial antes de producción. No truncar URL.
- **Caída de conectividad:** cola controlada después de un fallo técnico confirmado antes de transmisión, con verificación de disponibilidad y backoff. Limita a 10 los intentos automáticos y al plazo de 72 horas desde la restauración DGII; al agotarse, detiene el reenvío, guarda motivo/fecha y registra una alerta en `Error Log`. Los estados no terminales se consultan con backoff creciente, máximo 24 intentos y 10 candidatos por ciclo; los estados repetidos prolongan la pausa hasta 24 horas. Los envíos inciertos no se repiten ni se escalan a una transmisión automática. La RI de contingencia lleva la leyenda correspondiente. No confundirla con imposibilidad técnica de generar e-CF.
- **Imposibilidad técnica:** `ECF Technical Contingency` y sus recibos guardan referencias/plazos OFV y comprobantes físicos. La app no declara contingencias en OFV ni emite/notifica comprobantes físicos. Antes de generar XML/reservar, un reemplazo debe pertenecer a la misma empresa, tener notificación DGII del NCF físico y estar dentro de 30 días calendario desde la salida OFV; los reemplazos tardíos se bloquean. El e-CF sustituto incluye referencia del NCF físico/código de modificación 4, se envía solo a DGII, no al comprador, y no ofrece RI.
- **Envío diferido autorizado:** requiere autorización real de DGII; configura indicador y plazo, conserva la fecha límite y evita el envío inmediato. `ECF Deferred Submission` representa el documento temporal sin validez fiscal cuando no puede generarse/validarse el e-CF; un enlace público solo entrega XML luego de condiciones verificadas. No activar esta modalidad solo porque exista el campo.
- **ANECF:** solo para e-NCF no transmitido y de forma explícita; no reutilizar la secuencia ni anular con ANECF un comprobante enviado. En resultados inciertos, parciales o rechazados se bloquea la emisión/impresión.

Fuentes principales: `doctype/ecf_document/anecf.py`, `technical_contingency_policy.py`, `deferred_submission.py`, `doctype/ecf_technical_contingency/`, `doctype/ecf_contingency_receipt/` y `printing.py`. Pruebas: `test_anecf.py`, `test_technical_contingency_policy.py`, `test_ecf_technical_contingency.py` y `test_ecf_deferred_submission.py`.

### 7. Reportes fiscales y reglas contables

Los papeles de trabajo IR-1/IR-2 también exportan un borrador privado de las plantillas oficiales `.xlsx` agregadas. Verifica las referencias de celda de cada plantilla, captura manual por hoja/celda en los formularios y conserva las fórmulas; no se usan macros ni se presenta el `.xlsx` como declaración completa o certificada. Consulta `GUIA_IR1_PAPEL_TRABAJO.md` y `GUIA_IR2_PAPEL_TRABAJO.md`.

Preservar el submódulo `dgii_fiscal_reports`: formatos 606/607 separados, archivos TXT privados con estructura DGII, conciliación de pagos y reglas de inclusión por período/estado; el 607 mantiene claramente separada la auditoría de e-CF 32/resumen B02 del TXT oficial. El papel de trabajo IR-17 genera PDF privado y obtiene información de pagos/retenciones contabilizados. El papel anual IR-2 clasifica cuentas ERPNext existentes por empresa y versión, genera saldos desde `GL Entry` y señala cuentas sin mapear; no reemplaza el plan contable. Anexo D calcula D-39 desde entradas confirmadas y traslada el resultado a B1-5; las cuentas `Cost of Goods Sold` son solo una referencia de conciliación. La app incluye validación y snapshots para retenciones, asignaciones POS, cuentas contables y overrides fiscales; no cambiar el GL ni inferir forma de pago desde nombre de cuenta o estado `Paid`.

Referencias: `dgii_fiscal_reports/doctype/`, `reporting.py`, `ir17_reporting.py`, `ir17_printing.py`, `ir2_catalog.py`, `ir2_reporting.py`, `account_mapping.py`, `payment_entries.py`, `payment_withholding.py`, `purchase_invoice.py`; pruebas `test_fiscal_reports.py`, `test_fiscal_report_separation.py`, `test_fiscal_report_migration.py`, `test_payment_entry_reporting.py`, `test_payment_withholding.py`, `test_ir17_workpaper.py`, `test_ir2_catalog.py`, `test_ir2_reporting.py` y `test_ir2_doctype_layout.py`.

### 8. Diagnóstico de acceso TesteCF

`ECF Settings → Diagnosticar acceso TesteCF` comprueba autenticación técnica y, con un e-NCF ya remitido, consulta `ConsultaTrackId` del RNC emisor. Opcionalmente consulta el estado de un documento existente por RNC/e-NCF/RNC comprador/código de seguridad. El código de seguridad no se persiste ni se expone en errores. Un `TrackId` confirma acceso técnico a esa consulta; no revela si el usuario es representante, administrador o delegado ni prueba la relación legal. La identidad y roles se verifican en OFV/Portal de Certificación.

Puntos de entrada: `ecf_settings.py`, `dgii_client.py`, `dgii_endpoints.py`, `public/js/ecf_settings.js`; prueba `tests/test_testcf_access_diagnostic.py`.

## Secuencia de trabajo para Flow

1. **Reconocer el destino.** Confirmar que está trabajando sobre `dgii_encf`, registrar rama/commit y comparar los DocTypes, hooks, fixtures, recursos y pruebas con este checkout. No asumir que todas las funciones están ausentes.
2. **Hacer inventario de diferencias.** Usar este documento y `README.md` como checklist. Por cada función, indicar `presente`, `parcial`, `ausente` o `bloqueada por dependencia externa`; referir los archivos/test que demuestran el estado.
3. **Implementar por fases pequeñas.** Mantener límites por módulo: instalación/configuración, emisión XML, cliente/estados, receptor/directorio, servicios entrantes, contingencias/impresión, reportes. No mezclar operaciones entre repositorios.
4. **Añadir/ajustar pruebas de regresión.** Para errores, demostrar primero el fallo; cubrir caminos válidos, rechazo, resultado incierto, permisos y datos faltantes según aplique. Nunca eliminar o debilitar pruebas para obtener verde.
5. **Ejecutar pruebas primero en el entorno Python/Frappe adecuado.** Desde el checkout independiente, usar `python -m unittest discover -s tests -v`; en el bench, usar su Python del entorno virtual (`env/bin/python`) y la misma suite en `apps/dgii_encf/tests`. Ejecutar tests específicos de la fase antes de la suite completa. Para assets modificados, ejecutar `node --check` si Node compatible está disponible.
6. **Revisar el diff.** Confirmar que solo se cambiaron archivos relacionados, ejecutar `git diff --check`, validar JSON/XSD aplicables y comprobar que no haya secretos, archivos de sitio, archivos temporales ni artefactos de Python en el cambio.
7. **Desplegar solo con autorización y en el destino confirmado.** Antes de migrar, crear backup con archivos. Migrar el sitio objetivo solo si se cambió esquema/fixtures; compilar `dgii_encf` si cambiaron assets/traducciones. No reiniciar `flow-server`; no desplegar ni compilar POSNext salvo que la tarea solicite integración coordinada y se confirme su repo/branch compatible.
8. **Verificar sin operación fiscal real.** Confirmar instalación con `dgii_encf.installation.verify_app_installation` y `dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines`; comprobar campos/DocTypes/fixtures, 408 partidas IR-2 únicas y disponibilidad HTTP/ping solo si el despliegue lo requiere. No crear facturas fiscales reales ni llamar a DGII como smoke test.
9. **Entregar un reporte preciso.** Enumerar archivos/capacidades, tests y comandos realmente ejecutados, backup/migración/build si aplica, contenedores tocados y pendientes externos. No afirmar certificación DGII.

Comandos de referencia para un bench ya verificado (no ejecutar sin confirmar que el shell está en el bench correcto y que el sitio es el autorizado):

```bash
bench --site ecf.gutitravel.com.do backup --with-files
bench --site ecf.gutitravel.com.do migrate
bench build --app dgii_encf
bench --site ecf.gutitravel.com.do execute dgii_encf.installation.verify_app_installation
bench --site ecf.gutitravel.com.do execute dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines
```

La migración y el build son condicionales a los cambios. La secuencia de arriba no autoriza a reiniciar contenedores o servicios. `flow-server` no debe reiniciarse manualmente; si un hook de migración intenta hacerlo, detenerse en la verificación y reportar el error sin cambiar Supervisor.

## Matriz mínima de aceptación

Antes de declarar que la réplica está completa, Flow debe demostrar como mínimo:

- Instalación limpia/migración sincronizan DocTypes y fixtures, incluido el catálogo versionado con 408 casillas únicas; ambos verificadores pasan y no se crean datos fiscales ficticios ni mapeos de empresa.
- La dirección de emisor se propone desde `Company` y no reemplaza un valor manual; configuración de certificado y endpoints no expone secretos.
- XML de cada tipo soportado pasa su XSD y firma; límites de RFCE, impuestos, moneda, notas y secuencias tienen pruebas positivas y negativas.
- El backoff y la cola solo reintentan fallos pre-transmisión confirmados; una respuesta incierta no produce un segundo POST automático. Se verifican máximos de 10 reintentos, ventana de 72 horas, 24 consultas de estado y 10 documentos por ciclo, con registro de escalamiento.
- Directorio fallido no se interpreta como ausencia; comprador electrónico recibe XML; RI es complementaria y no sustituye el XML.
- ARECF es recepción técnica, no aprobación. ACECF requiere estado DGII adecuado y los endpoints entrantes validan Bearer, firma, RNC, certificado y duplicados.
- Pruebas separan contingencia de conectividad, contingencia técnica y envío diferido; no realizan automáticamente acciones OFV ni reusan e-NCF comprometidos.
- RI valida XML/firma, aplica límites por tipo y muestra los datos de verificación en todas las páginas; la excepción de 10,000 líneas para e-CF 32 queda limitada por el XSD 32 local, que actualmente admite solo 1,000.
- Reportes 606/607/IR-17/IR-2 concilian con sus fuentes; Anexo D exige entradas y soportes revisados, y los archivos TXT/PDF permanecen privados y no se presentan automáticamente en OFV.
- Diagnóstico TesteCF distingue autenticación, acceso a consulta y verificación legal pendiente; no guarda códigos de seguridad.

## Dependencias externas que no debe simular Flow

- Credenciales TesteCF, certificado autorizado, rangos e-NCF y set de pruebas asignado al contribuyente.
- Confirmación DGII/OFV de identidad legal, entidad certificadora, roles delegados y autorizaciones (incluido envío diferido).
- Aprobación DGII de los PDF/RI y de QR con versión mayor que 8 cuando el enlace completo no cabe en versión 8.
- Declaraciones/notificaciones que deban hacerse manualmente en OFV, así como la aceptación formal de la certificación.

Si estos datos no están disponibles, Flow debe dejar la función implementada con validaciones seguras y documentar el paso pendiente; no debe inferir, inventar endpoint/permiso ni usar una respuesta simulada como evidencia de aceptación oficial.