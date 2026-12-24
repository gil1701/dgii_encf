---
name: dgii-encf-implementations
description: 
---
# Implementaciones de `dgii_encf`

Usa esta Skill al continuar, revisar, probar o desplegar las funciones de `dgii_encf` cuando la tarea abarque más de un módulo. Es una guía de traspaso técnico para sesiones futuras; el código, fixtures, XSD y pruebas del checkout son la fuente de verdad. Complementa `dgii-ecf-lifecycle`, `dgii-xml-tax-validation`, `dgii-fiscal-reports` y `dgii-app-deployment`; consulta la Skill de dominio más específica cuando corresponda.

## Alcance e instalación

- `dgii_encf` declara `required_apps = ["erpnext"]`. La instalación propia no requiere `pos_next` ni `payments`; el checkout de POSNext es opcional y separado. `payments` solo se necesita para funciones de pasarela que usen esa app.
- Las dependencias Python están en `setup.py`; los DocTypes, campos, permisos, formatos, traducciones, assets, catálogo IR-2 y XSD están versionados bajo `dgii_encf/` y se sincronizan en cada sitio con `install-app`/`migrate`.
- `ECF Settings`, certificados, claves, endpoints privados, huellas autorizadas, rangos e-NCF, datos de empresa y mapeos contables son datos propios de cada sitio. No se distribuyen en fixtures ni se copian desde un entorno de prueba.
- No atribuyas a `dgii_encf` funciones del checkout de POSNext. POSNext prepara documentos nativos de ERPNext cuando está instalado; `dgii_encf` mantiene la propiedad fiscal del e-NCF, XML, firma, transmisión, estado y RI.

## Mapa de funciones implementadas

### Emisión, documentos fuente y secuencias

- Los hooks de `dgii_encf/hooks.py` inician emisión desde `Sales Invoice` para tipos de venta `31`, `32`, `33`, `34`, `44`, `45` y `46`, desde `Purchase Invoice` saliente `41`/`47`, y desde `ECF Minor Expense` para tipo `43`.
- La factura/notas y los asientos comerciales siguen siendo documentos nativos de ERPNext. Las notas 34 conservan el retorno nativo; las 33 conservan su naturaleza de débito. Un retorno sin referencia fiscal válida puede seguir siendo contable según las reglas implementadas, pero no debe recibir una referencia fiscal inventada ni consumir secuencia.
- `ecf_sequence/generation.py` valida el tipo y origen, reserva el número transaccionalmente y crea un solo `ECF Document`. No reinicies ni reutilices e-NCF comprometidos; un rango autorizado y sus datos reales se configuran por sitio.
- Los nombres oficiales por tipo se derivan de `ecf_type_labels.py`; `ECF Sequence.description` es de solo lectura y `ECF Document.ecf_type_description` conserva una instantánea histórica. `installation.py` rellena registros anteriores durante migraciones.
- `dunning_integration.py` añade un opt-in en `Dunning Type`: al someter el Dunning genera/somete una `Sales Invoice` e-CF 33 con enlaces al Dunning y a su única factura fuente. Requiere un `Item` no inventariable, plantilla fiscal explícita y cuenta/centro de costo nativos; el total de la nota debe coincidir con el cargo Dunning. Multi-factura se bloquea, y errores revierten el envío.
- La nota sometida activa el hook e-CF de `Sales Invoice`: con emisión habilitada reserva e-NCF, firma y encola transmisión normal. En pruebas nunca activar e-CF ni usar secuencias reales. El `override_whitelisted_methods` de ERPNext `get_payment_entry` conserva las referencias originales, quita la deducción nativa solo para ese Dunning y agrega la nota como referencia; `DunningDebitNoteMixin` basa el saldo de mora en el outstanding de la nota y actualiza `Resolved` tras pago/cancelación. Con el opt-in apagado, ERPNext conserva su comportamiento nativo.

### XML, impuestos, firma y cliente DGII

- Flujo principal: `xml_generation.py` → `validation.py`/`schema_validation.py` → `signing.py` → `dgii_client.py`/`validation_workflow.py`.
- Se generan e-CF v1.0 y RFCE separado para tipo 32 en DOP con total **estrictamente menor** que RD$250,000; desde RD$250,000 aplica el flujo de e-CF completo. Los XSD instalados son el límite estructural efectivo.
- El cálculo contable y de impuestos pertenece a ERPNext. `tax_integration.py` conserva la aplicación de plantillas fiscales y el indicador por artículo; respeta asignaciones manuales existentes. ITBIS, ISC/impuestos adicionales, descuentos, retenciones, redondeo y conversiones se validan por separado y contra las filas nativas, no a partir del total agregado como sustituto.
- Los códigos adicionales DGII tienen significados específicos; no infieras un código por tasa. Los tipos/XSD que no admiten un impuesto adicional deben fallar claramente, no descartar silenciosamente el importe.
- `signing.py` valida la firma XMLDSig con certificado PKCS#12. `certificate_authorization.py` comprueba el identificador `SN` configurado frente a RNC/identificación y mantiene la autorización explícita por empresa/huella.

### Envíos, consultas, recuperación y excepciones

- El ciclo automático genera/firma localmente y programa la transmisión/consulta de forma asíncrona conforme a hooks, configuración por empresa, ambiente, pausa, envío diferido y estado del documento.
- `submission_policy.py` define los límites actuales: hasta 10 reintentos automáticos de transmisión, solo para fallo pretransmisión confirmado y dentro de 72 horas desde la restauración DGII; hasta 24 consultas automáticas no terminales, máximo 10 documentos por ciclo y backoff creciente para estados repetidos. Los bloqueos/escalamientos se registran en `ECF Document` y `Error Log`.
- Un timeout o resultado incierto no equivale a fallo confirmado: no volver a enviar automáticamente, reutilizar un e-NCF, o fabricar una aceptación. Consultar a DGII por el identificador aplicable y resolver manualmente con evidencia.
- `technical_contingency_policy.py` bloquea reemplazos técnicos fuera de 30 días desde la salida OFV. La app conserva evidencias, pero no declara entrada/salida en OFV ni emite el NCF físico. El envío diferido requiere autorización real de DGII; ANECF es una acción explícita para números no transmitidos, no un mecanismo para cancelar comprobantes aceptados.
- El cliente reutiliza sesiones HTTP y aplica límites de solicitud. La clave/hash de idempotencia es local; no agregues headers de versión/idempotencia que DGII no haya documentado.

### Recepción, directorio y aprobación comercial

- `inbound_api.py`/`inbound_services.py` ofrecen autenticación, recepción e-CF y ACECF entrantes; verifican Bearer cuando se exige, firma, XSD, certificado/huella/RNC y duplicados. XML y acuses se almacenan privados.
- `ECF Received Document` separa recepción técnica, consulta de estado y aprobación comercial. `ARECF` de recepción no significa aceptación DGII ni aceptación comercial. La creación/preparación de `Purchase Invoice` no contabiliza automáticamente ni inventa equivalencias de artículos/impuestos.
- ACECF requiere consultar y verificar un estado aceptado aplicable. Ante resultado incierto del envío no generar una segunda decisión ni retransmitir sin confirmación con el destinatario.
- `recipient_directory.py`/`recipient_delivery.py` usan el directorio por ambiente, cachean resultados positivos/negativos con TTL, verifican que el RNC devuelto coincida y entregan el XML firmado al receptor electrónico. Un error/consulta pendiente no se interpreta como “no registrado”.

### RI, límites de líneas y seguridad de impresión

- `ecf_document/printing.py` es el renderer común de RI; lee el XML firmado, vuelve a validar firma/XSD/identidad y conserva escape de contenido. Incluye referencias, descripción de modificación, unidades, información/ajustes aplicables, QR, código de seguridad, fecha de firma y paginación declarada.
- Imprimir solo bajo las condiciones del estado DGII o excepción controlada (contingencia/envío diferido); distinguir TesteCF/CerteCF de producción. La RI complementa la entrega electrónica, no sustituye el XML firmado enviado al comprador electrónico.
- `ecf_line_limits.py` aplica los límites de RI por tipo y los del XSD instalado al generar. La RI técnica admite hasta 10,000 líneas para el tipo 32 pequeño consumidor, pero el XSD 32 incluido limita actualmente el XML a 1,000; hasta actualizar un XSD autorizado, la generación debe respetar ese límite menor.

### Impuestos, pagos y reportes fiscales

- `dgii_fiscal_reports/` contiene reportes 606/607 separados, IR-17, mapeos de cuentas IR-1/IR-2, clasificación de pagos y retenciones. Los TXT/PDF son salidas privadas de revisión; no se envían automáticamente a OFV.
- En IRA 2017/2018 no existe una partida específica «Cuentas por cobrar». La partida 10, «Créditos hipotecarios», está descrita por el instructivo DGII 2018 para préstamos con garantía hipotecaria otorgados por el contribuyente; la 16, «Otros», abarca bienes no declarados en las casillas anteriores, pero la fuente no confirma expresamente el tratamiento de toda cuenta por cobrar. No añadir códigos al catálogo ni mapearlas automáticamente a 10/16; confirmar el tratamiento con contabilidad o DGII.
- Pagos usan el campo canónico `dgii_encf_payment_method` en `Mode of Payment` y las filas correspondientes de factura; los reportes concilian pagos contabilizados/allocations. No deduzcas un método fiscal desde el nombre de la cuenta ni el estado `Paid`.
- IR-17 deriva retenciones de datos nativos de ERPNext. El catálogo IR-2-2026 tiene 408 filas únicas; mapeos por empresa/versionado y saldos de `GL Entry` alimentan un papel interno, no una declaración. Anexo D calcula D-39/B1-5 con soportes confirmados; una cuenta `Cost of Goods Sold` es referencia de conciliación, no partida B genérica.
- IR-1 tiene mapeo por empresa y selector manual de versión. `dgii_fiscal_reports/data/ir1_catalog.json` contiene los formularios descargables DGII `IR-1-2018` (28 partidas IRA, 67 IRB) e `IR-1-2017` (28 IRA, 69 IRB), y `ir1_catalog.py` los sincroniza en `DGII IR1 Catalog Line`; `hooks.py` verifica las 192 filas y rechaza omisiones/duplicados. El selector en `DGII IR1 Account Mapping.catalog_version` filtra las partidas por versión/anexo, completa código y descripción, y las validaciones del servidor comparan ambos valores con el catálogo integrado. En `Account`, el campo `dgii_ir1_catalog_line` es un `Link` filtrado por la versión/anexo seleccionados; al elegirlo se completan código y descripción y el servidor vuelve a validar la selección. `account_mapping.sync_account_ir1_mapping` actualiza o quita la fila hija al guardar, y los registros manuales históricos permanecen legibles sin sobrescribirse. Las versiones disponibles en la página consultada no determinan por sí solas el ejercicio aplicable; confirmar con DGII antes de mapear. El formulario `Account` oculta IR-2 para cédulas y muestra IR-2 solo para RNC; la app clasifica 11 dígitos como cédula/IR-1 y 9 como RNC/IR-2 para filtrar mapeos, sin consultar DGII ni determinar por sí sola la naturaleza jurídica. Personas extranjeras sin cédula pueden tener RNC de nueve dígitos: confirmar los casos especiales y formulario aplicable con DGII. El mapeo no calcula saldos, ajustes, deducibilidad ni impuesto; no existe papel de trabajo IR-1.
- Revisa `GUIA_IR1_MAPEO_CUENTAS.md`, `GUIA_IR2_PAPEL_TRABAJO.md` y la normativa local antes de interpretar una casilla. No infieras anexos, códigos, deducibilidad, tasas ni versiones aplicables a una empresa.

### Instalación, actualización y desinstalación

- `hooks.py` sincroniza/verifica configuración, catálogos IR-1/IR-2, campos, descripciones, controles de reintento y formatos. La app no crea un usuario de Frappe para la autenticación entrante: para un Bearer válido usa una identidad de sesión no persistida. Al instalar o migrar, `installation.remove_legacy_inbound_service_user` elimina solo `dgii-encf-service@example.com` con nombre `DGII Incoming API`, tipo `Website User` y sin roles; conserva cuentas personalizadas y, si el borrado falla, intenta deshabilitar la cuenta. `installation.verify_app_installation` comprueba DocTypes/campos/formatos; `ir1_catalog.verify_ir1_catalog_lines` y `ir2_catalog.verify_ir2_catalog_lines` comprueban integridad y unicidad de los catálogos.
- Antes de desinstalar, `uninstall_audit.py` archiva registros fiscales, snapshots y adjuntos privados con hashes; la desinstalación se cancela si no se puede crear/verificar el archivo. Después solo limpia columnas `dgii_*` vacías/no reclamadas y, si existe, la cuenta técnica heredada dedicada según sus guardas. Las columnas con datos se conservan para no perder historial.
- `scripts/deploy_pos_next_integration.sh` es un flujo coordinado opcional que requiere las dos apps y dependencias frontend. No lo uses para una instalación independiente de `dgii_encf`.
- La Skill no se instala como app: está en `.junie/skills/` para sesiones del agente. No agregarla a `MANIFEST.in` como si fuera runtime Frappe.

## Flujo recomendado para sesiones futuras

1. Confirma la solicitud exacta, el checkout/ramas y `git status`; conserva modificaciones preexistentes y no cambies el repositorio de POSNext si no está en alcance.
2. Lee los apartados pertinentes del `README.md`, el archivo de la guía correspondiente y los documentos DGII locales en `DGII FACTURACION ELECTRONICA/`. Separa obligación normativa, guía técnica informativa y comportamiento de esta app.
3. Traza el hook/controlador y la prueba existente antes de cambiar el comportamiento. En errores, reproduce con fixture y añade regresiones positivas/negativas.
4. Ejecuta primero pruebas focalizadas con Python del bench (`env/bin/python`); añade XSD/PDF/JS validation cuando aplique. Un código de salida 0 sin conteo detallado no es evidencia del conteo de tests.
5. Para cambios de esquema/fixtures, migrar un sitio de pruebas identificado; compilar `dgii_encf` cuando cambien assets/traducciones. Antes de migrar un sitio existente, crea `bench --site <sitio> backup --with-files` y verifica el éxito.
6. Para instalación limpia, usa Frappe/ERPNext sin apps opcionales, instala `dgii_encf`, migra, compila si procede y ejecuta ambos verificadores. No copies datos fiscales, certificados, secuencias, valores de empresa ni archivos adjuntos desde otro sitio.
7. Restaura `allow_tests` a su valor previo. Destruye solo el sitio temporal creado para la tarea, si la política del entorno lo permite; no borres sitios/volúmenes/archivos que no creaste.
8. Revisa `git diff --check`, archivos modificados y prueba que los procesos/sitios ajenos siguen intactos. Reporta exactamente qué se probó y qué queda pendiente.

## Comandos habituales

Desde la raíz de un bench confirmado; sustituye `<sitio_temporal>` por el sitio aislado autorizado:

```bash
bench --site <sitio_temporal> install-app dgii_encf
bench --site <sitio_temporal> migrate
bench build --app dgii_encf
bench --site <sitio_temporal> execute dgii_encf.installation.verify_app_installation
bench --site <sitio_temporal> execute dgii_encf.dgii_fiscal_reports.ir1_catalog.verify_ir1_catalog_lines
bench --site <sitio_temporal> execute dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines
```

Python focalizado:

```bash
env/bin/python -m unittest tests.test_ecf_submission_policy tests.test_technical_contingency_policy tests.test_ecf_line_limits tests.test_ecf_workflow tests.test_ecf_generation tests.test_ecf_printing tests.test_ecf_xml_validation tests.test_ecf_signature_security tests.test_installation_verification tests.test_uninstall_audit
```

Con Frappe inicializado en un sitio de pruebas, `bench --site <sitio_temporal> run-tests --app dgii_encf` es una validación adicional. No interpretar pruebas unitarias como certificación DGII.

## Pruebas y documentación de referencia

- Emisión/estado: `tests/test_ecf_generation.py`, `test_ecf_workflow.py`, `test_ecf_submission_policy.py`, `test_dgii_client_tokens.py`, `test_dgii_service_status.py`.
- XML/firma/impuestos: `test_ecf_xml_validation.py`, `test_ecf_signature_security.py`, `test_ecf_line_limits.py`, `test_sales_invoice_tax.py`, `test_ecf_withholding_generation.py`, `test_payment_withholding.py`.
- Recepción/entrega: `test_inbound_services.py`, `test_inbound_provider_mock.py`, `test_recipient_directory.py`, `test_recipient_delivery.py`, `test_supplier_approval_endpoint.py`, `test_commercial_approval_retry.py`.
- RI/contingencia: `test_ecf_printing.py`, `test_ecf_technical_contingency.py`, `test_technical_contingency_policy.py`, `test_contingency_replacement_generation.py`, `test_ecf_deferred_submission.py`, `test_anecf.py`.
- Dunning/mora: `test_dunning_debit_note.py` y `test_dunning_debit_note_site.py` cubren enlace, único documento, RPC Payment Entry, pago parcial/total, reverso e idempotencia; la integral usa datos sintéticos y una configuración sin transmisión. Validación focalizada del 24/12/2026 en Python del Bench: 8 unitarias, 1 integral, 39 estructurales, 22 de instalación, 6 de nota débito, 18 de nota/factura y 45 de reportes de pago; `py_compile` y `git diff --check` pasaron.
- Reportes/instalación/auditoría: `test_fiscal_reports.py`, `test_payment_entry_reporting.py`, `test_ir17_workpaper.py`, `test_ir1_catalog.py`, `test_ir1_account_mapping.py`, `test_ir1_account_mapping_layout.py`, `test_ir2_catalog.py`, `test_ir2_reporting.py`, `test_installation_verification.py`, `test_uninstall_audit.py`, `test_uninstall_cleanup.py`.
- Documentación del proyecto: `README.md`, `GUIA_PRUEBAS_ECF_PASO_A_PASO.md`, `GUIA_IR1_MAPEO_CUENTAS.md`, `GUIA_IR2_PAPEL_TRABAJO.md`, `GUIA_IMPLEMENTACION_FLOW.md` y `ANALISIS_INTEGRACION_ERPNEXT.md`.

## Límites conocidos que deben confirmarse, no ocultarse

- La autorización explícita certificado/huella/RNC y validación de firma/vigencia no implementan cadena X.509, revocación ni TSL de INDOTEL. Aunque el portal publica la TSL versionada y su XML/PDF, no asumir que la lista por sí sola autoriza al contribuyente ni que DGII requiera su validación automática en todos los ambientes. Antes de codificar, obtener por escrito de DGII/INDOTEL el perfil de certificados, verificación de firma/anclaje, fuente y semántica de revocación, actualización, alcance por `TesteCF`/`CerteCF`/`eCF` y recepción, y política de fallo. La integración propuesta debe descargar/verificar fuera de emisión, actualizar el caché atómicamente y bloquear solo las operaciones que requieran una lista cuya vigencia y confianza estén confirmadas; no sustituir la asociación explícita certificado/RNC ni la autorización del emisor en DGII.
- e-CF 32 pequeño consumidor: el Formato e-CF publicado (modificado el 30/10/2025) menciona hasta 10,000 líneas para facturas de consumo en DOP menores de RD$250,000; el Informe Técnico (modificado el 16/10/2026) fija el máximo general de 1,000 y describe la excepción de 10,000 para la RI, mientras el XSD local limita `Item` a 1,000. No está confirmado si el tope de 10,000 del Formato aplica al XML firmado ni qué XSD vigente debe acompañarlo. Mantener el límite efectivo de generación en 1,000 y no editar el esquema hasta que DGII confirme por escrito el alcance y la versión autorizada. Las pruebas actuales validan el límite XSD y la separación RI/XML, pero no prueban paginación de RI a 10,000 líneas.
- QR de RI: la guía de servicio DGII indica versión 8 y el Informe Técnico indica mínimo de 22 × 22 mm, margen de 3 mm y ubicación inferior izquierda. Las fuentes consultadas no exigen A4; la respuesta oficial CA4272 remite a las características habituales del papel, vertical u horizontal. El renderer y la prueba PDF sintética usan `Letter`, sin convertirlo en una obligación fiscal general. El generador conserva la URL oficial íntegra y permite subir de versión; el `body` del HTML se reinicia a margen cero para conservar la posición prevista. `tests/test_ecf_printing.py::test_long_qr_is_decodable_at_print_size_and_position_on_each_synthetic_pdf_page` valida URL íntegra/decodificación, versión >8, dimensiones físicas Letter, tamaño QR, ubicación y repetición en dos páginas mediante `wkhtmltopdf` con `--disable-smart-shrinking`, PyMuPDF y zxing-cpp. La última ejecución focalizada en `frappe-test` aprobó `test_ecf_printing.py` (38 pruebas) y `test_frappe_module_layout.py` (39 pruebas), incluida la prueba PDF, sin fallos ni errores; la geometría quedó dentro de 1 mm para el QR de 22 mm y 2 mm para el borde izquierdo de 20 mm. Las dependencias de lectura PDF están en el extra `qr-pdf-validation`, no son obligatorias en producción. Al repetir la validación usa las opciones/márgenes del renderer, pues el ajuste inteligente predeterminado de `wkhtmltopdf` reduce el contenido y falsea las medidas. No reducir ni reordenar parámetros para forzar v8 ni declarar conformidad de versiones superiores a 8 sin confirmación DGII.
- La matriz del `README.md` relaciona, por cada tipo `31`, `32`, `33`, `34`, `41`, `43`, `44`, `45`, `46` y `47`, documento fuente, obligatoriedad/condiciones del Formato e-CF e Informe Técnico, XSD local, pruebas identificables y brechas. `F/C/R/P` separan campos obligatorios, supuestos, orientaciones no normativas y confirmaciones pendientes. Es una guía de cobertura, no una declaración exhaustiva de requisitos legales ni de conformidad DGII; agregar diferencias solo con fuente aplicable y reproducción verificable.
- No enviar encabezados de idempotencia/versión que el contrato DGII no documente. La clave de payload local no prueba que DGII haya recibido o rechazado un envío.
- Los XSD locales son los incluidos/versionados en este checkout; vuelve a contrastarlos con la documentación vigente antes de cambiar límites o declarar conformidad.
- Que un test o simulador acepte un XML no constituye aprobación, certificación ni validez fiscal de DGII. Nunca ejecutar pruebas con documentos reales, secuencias comprometidas o credenciales de producción.