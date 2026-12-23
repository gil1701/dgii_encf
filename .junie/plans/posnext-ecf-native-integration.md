---
sessionId: session-261213-095850-yqtc
---

# Requisitos

### Objetivo y alcance
Corregir la representación impresa (RI) de los e-CF 33 y 34 para que muestre el comprobante original modificado, incluyendo un original tipo 32 como `E320000000051`, cuando esa referencia esté presente en el XML firmado de la nota.

El prefijo `E32` identifica una factura de consumo electrónica tipo 32; las notas de débito y crédito son tipos `E33` y `E34`. El `E32` afectado debe aparecer en la sección de referencia de la RI de la nota, no como número de la nota.

- En alcance: renderer `DGII e-CF RI` de `dgii_encf` y pruebas de extracción/renderizado de referencias.
- Fuera de alcance: cambios a POSNext, generación/emisión de XML, secuencias, datos del sitio o documentos fiscales existentes, transmisión a DGII, migración y build.
- La referencia de impresión debe seguir proviniendo exclusivamente del XML firmado; no se debe sustituir por campos editables de `Sales Invoice` ni inventar un vínculo si falta en el XML.

### Criterios de aceptación
- La RI de una nota 33 o 34 muestra el NCF/e-NCF modificado; incluye también fecha, código y razón cuando esos elementos existen en `InformacionReferencia`.
- La referencia renderizada coincide con el XML firmado de la nota y conserva el escape seguro del contenido.
- Una factura ordinaria sin `InformacionReferencia` no muestra una sección vacía ni cambia su representación existente.
- Las pruebas verifican la salida HTML, no solo que el XML de generación contenga `NCFModificado`.

# Diseño técnico

### Hallazgo actual
- El formato `DGII e-CF RI` en `dgii_encf/fixtures/print_format.json` llama a `ecf_print_html(doc.name)`.
- `dgii_encf/dgii_encf/doctype/ecf_document/printing.py::extract_ecf_print_data` lee `InformacionReferencia` del XML firmado mediante `_labelled_values`; el mapa `FIELD_LABELS` ya etiqueta `NCFModificado` como `NCF/e-NCF modificado` y reconoce fecha, código y razón.
- `render_ecf_print_html` construye `refs_html` con esas filas, pero la plantilla HTML no inserta `{refs_html}`. Por tanto, las referencias se omiten de la RI aunque estén presentes y validadas en el XML; no es una limitación propia del tipo 33 o 34.
- `xml_generation.py` serializa para notas 33/34 `NCFModificado`, `FechaNCFModificado`, `CodigoModificacion` y `RazonModificacion`. `ecf_document.py` obtiene esos valores desde el `ECF Document` modificado antes de generar el XML.
- `tests/test_ecf_generation.py` verifica referencias de notas en el XML. `tests/test_ecf_printing.py` cubre el renderer y otros campos, pero no comprueba que una referencia de nota llegue al HTML final.

La revisión fue estática del código: no inspeccioné el XML firmado del registro específico. Si ese XML no contiene el número afectado, habría que investigar además el dato de referencia guardado en el `ECF Document`; el defecto del renderer de todas formas impide mostrar cualquier referencia que sí esté presente.

### Diseño propuesto
Insertar el bloque `refs_html` ya generado en el HTML de `render_ecf_print_html`, junto a los datos del comprador y antes de los datos de pago o del detalle. Mantener el parseo, las etiquetas y el escape actuales, sin leer datos alternativos de la factura fuente ni alterar los flujos de generación, firma, aceptación o entrega electrónica.

### Riesgos y límites
- El arreglo de presentación no puede reparar una referencia ausente del XML firmado. Para el caso concreto, la futura verificación debe comprobar si la nota contiene `InformacionReferencia/NCFModificado` con el e-NCF de la factura afectada.
- La RI solo debe imprimirse bajo las condiciones de aceptación/contingencia ya aplicadas por `ecf_print_html`; esta corrección no relaja esos controles.
- No crear ni enviar notas reales, no consumir secuencias y no modificar el registro `E320000000051` durante las pruebas.

# Pruebas

### Validación propuesta
- En `tests/test_ecf_printing.py`, construir XML de nota 34 con una referencia tipo E32 y comprobar que la extracción y el HTML contienen el e-NCF, la fecha y los datos de modificación.
- Añadir cobertura equivalente para tipo 33 y comprobar que el renderer comparte el comportamiento.
- Verificar que una factura sin referencia no imprime el encabezado/bloque vacío y que los valores de referencia se escapan como el resto del contenido.
- Ejecutar las pruebas focalizadas `tests.test_ecf_printing` y `tests.test_ecf_generation`; no usar el sitio ni transmitir documentos.

### Alcance actualizado (2026-12-20)
La solicitud vigente amplía el alcance anterior: automatizar el ciclo de emisión y estado desde el envío de las facturas fuente, además de habilitar su RI desde ERPNext. Este alcance nuevo prevalece sobre la exclusión previa de cambios a generación/emisión.

- Al enviar una `Sales Invoice` con tipo de venta DGII, mantener generación/firma local y encolar envío/consulta después del commit; respetar pausas, envío diferido, contingencias, los flujos RFCE de tipo 32 y los controles de resultado incierto.
- Al enviar una `Purchase Invoice` con tipo saliente e-CF `41` o `47`, generar, firmar, encolar transmisión y consultar su estado con el mismo flujo seguro. No tratar facturas vinculadas a e-CF recibidos como comprobantes salientes.
- Exponer la RI desde la factura fuente únicamente si el `ECF Document` permite imprimirla; el renderer servidor conserva la verificación de XML, firma, ambiente y estado DGII.
- No modificar POSNext ni transmitir comprobantes reales durante pruebas.

# Ampliación de entrega

### ✓ Step 6: Automatizar la emisión de e-CF desde compras
Las facturas de compra que emiten tipos 41/47 se firman y transmiten desde el ciclo nativo de envío, sin afectar e-CF recibidos de proveedores.
- Extender el hook de `Purchase Invoice.on_submit` para completar firma y encolar la transmisión luego del commit, usando la secuencia ya asociada y sin crear números adicionales.
- Reutilizar la rutina protegida de envío y consulta del `ECF Document`; validar empresa activa, tipo esperado, documento fuente enviado y estado habilitado.
- Mantener el comportamiento de ventas, RFCE tipo 32, pausa, envíos diferidos y reintentos inciertos sin cambios regresivos.
- Añadir regresiones para autoenvío de compras y exclusión de factura de compra que solo tenga e-CF recibido.

### ✓ Step 7: Habilitar la RI y el seguimiento desde las facturas fuente
La factura fuente muestra el estado DGII y permite imprimir la RI cuando el documento fiscal cumpla las condiciones ya definidas por `dgii_encf`.
- Añadir consulta de estado y acción de RI a `Purchase Invoice`, siguiendo el patrón de permisos/validación existente en `Sales Invoice`.
- La impresión se deriva del `ECF Document` firmado; nunca confiar en estado/URL editable enviado por el navegador ni permitirla antes de aceptación o de una excepción legal ya controlada.
- Añadir pruebas para estados aceptados/no aceptados, XML ausente, permisos y accesos desde ambos tipos de documento fuente.

### ✓ Step 8: Validar el flujo automático completo y documentarlo
Las regresiones confirman el flujo asíncrono y la salida impresa sin enviar documentos fiscales de prueba.
- Ejecutar suites focalizadas de generación, workflow, políticas de envío, impresión y layout; validar sintaxis frontend.
- Actualizar README y guía paso a paso para explicar el envío asíncrono, estados terminales, RI en fuente y límites de error/resultado incierto.
- No ejecutar `migrate`, `build`, reinicios ni llamadas DGII en un sitio sin autorización explícita para ese bench y sitio.

# Delivery Steps

### ✓ Step 1: Renderizar la referencia fiscal en la RI
La representación impresa incluye la información de modificación que ya contiene el XML firmado.
- Actualizar `dgii_encf/dgii_encf/doctype/ecf_document/printing.py::render_ecf_print_html` para insertar `refs_html` en la sección informativa de la RI.
- Mantener `extract_ecf_print_data` como única fuente de esas filas y conservar el escape y las etiquetas existentes.
- Añadir una regresión para una nota 34 cuyo XML referencia una factura e-CF tipo 32, verificando el número, fecha, código y razón en el HTML renderizado.

### ✓ Step 2: Cubrir notas 33/34 y preservar las RI sin referencia
La cobertura confirma que la referencia aparece para ambos tipos de nota sin afectar facturas ordinarias ni generar datos fiscales alternativos.
- Añadir pruebas de impresión para una nota 33 y para el caso sin `InformacionReferencia`; comprobar también el escape de texto.
- Mantener las pruebas existentes de generación XML de notas en `tests/test_ecf_generation.py` como verificación del contrato de referencia.
- Ejecutar `tests.test_ecf_printing` y `tests.test_ecf_generation`; cualquier falta de referencia se diagnostica en el XML/`ECF Document` antes de considerar un fallback.

### ✓ Step 3: Contrastar la RI con requisitos técnicos DGII y el renderer actual
Determinar qué campos y reglas de impresión están exigidos para cada tipo de comprobante y cuáles ya están implementados.
- Revisar `printing.py`, su extractor y plantilla, los XSD/documentación DGII local disponible y las pruebas existentes.
- Distinguir requisitos obligatorios, condicionales y recomendaciones técnicas; no inferir requisitos legales que la fuente no confirme.
- Definir casos de regresión para descripción del código de modificación, unidad, información/ajustes adicionales y paginación declarada.

### ✓ Step 4: Completar los campos de impresión faltantes con datos del XML firmado
La RI refleja los datos aplicables del XML firmado, con escape seguro y sin cambiar facturas a las que esos datos no aplican.
- Implementar las descripciones oficiales de modificación, unidades, información adicional y ajustes globales solo cuando estén presentes y correspondan.
- Representar los rangos de líneas/páginas declarados en `Paginacion` y manejar XML multipágina sin inventar ni perder líneas.
- Añadir regresiones HTML para notas, unidades, ajustes, páginas, ausencia de datos y texto escapado.

### ✓ Step 5: Validar HTML/PDF y cerrar la cobertura de impresión
Las pruebas enfocadas confirman el contenido y estructura de la RI sin transmitir documentos ni modificar datos fiscales.
- Ejecutar `tests.test_ecf_printing` y las pruebas de generación/XML relevantes; revisar también el diff y la salida HTML.
- Si existe un entorno de renderizado disponible, generar PDFs solo desde XML sintéticos y verificar visualmente distribución, QR y páginas; no usar comprobantes reales.
- Documentar limitaciones si no se puede comprobar el PDF o si una fuente normativa requiere validación externa.

### ✓ Step 9: Corregir y validar la retención de ITBIS en la RI de e-CF 41
La retención de ITBIS del comprobante de compras se representa una sola vez en el lugar técnicamente correcto, y la RI se contrasta con las reglas de impresión DGII aplicables.
- Revisar el XML/XSD y documentación técnica DGII aplicable al e-CF 41, además del extractor y plantilla actuales; separar los impuestos atribuibles a líneas de los montos de retención informados en totales.
- Ajustar la RI para no repetir como detalle de artículo la retención que ya figura en el resumen de totales, sin ocultar ITBIS propio de la línea ni alterar bases o montos firmados.
- Añadir regresiones HTML/PDF sintéticas para retención con y sin ITBIS de línea y validar que importes y totales se mantienen coherentes; ejecutar pruebas focalizadas y documentar cualquier límite de conformidad.

### ✓ Step 10: Derivar y conservar la descripción oficial del tipo e-CF
La secuencia muestra el nombre oficial del tipo de comprobante sin edición manual, y cada `ECF Document` guarda una instantánea para consultas e impresiones históricas.
- Definir las descripciones oficiales por tipo e-CF según el catálogo/documentación DGII ya disponible; usar el tipo como fuente única y no sobrescribir la descripción histórica de documentos existentes con valores editables.
- Hacer que la descripción de `ECF Sequence` sea derivada y de solo lectura; guardar en `ECF Document` una descripción fiscal instantánea al crear el registro.
- Incluir la descripción en las impresiones de secuencia y de `ECF Document`/RI donde corresponda, con valor de respaldo derivado solo para registros históricos sin instantánea.
- Añadir regresiones para tipos con y sin secuencia activa, persistencia histórica, ediciones manipuladas y salida de impresión; ejecutar pruebas focalizadas sin emitir ni transmitir comprobantes reales.

### ✓ Step 11: Crear un Skill reutilizable con las implementaciones de `dgii_encf`
Una sesión futura puede retomar el desarrollo y despliegue con el mapa actual del código, las reglas de seguridad y evidencia de pruebas sin depender del historial de chat.
- Crear `.junie/skills/dgii-encf-implementations/SKILL.md` con alcance, mapa de emisión/recepción/RI/reportes IR-2, salvaguardas implementadas, fuentes normativas locales, matriz de pruebas y límites de despliegue.
- Documentar las prioridades ya implementadas y distinguirlas de mejoras pendientes o afirmaciones no verificadas; mantener `dgii_encf` como única app requerida además de ERPNext.
- Verificar que las rutas referenciadas existan y que el Skill sea breve, utilizable y coherente con las Skills de ciclo e-CF y despliegue.

### ✓ Step 12: Verificar la instalación completa en un sitio limpio
La aplicación se instala y sincroniza desde el checkout actual sobre Frappe/ERPNext sin depender de POSNext ni copiar datos fiscales de otros sitios.
- Confirmar el bench y contenedor de prueba; crear un sitio temporal limpio con Frappe/ERPNext y sin POSNext ni `payments`, instalar `dgii_encf` y ejecutar `migrate`/`build` cuando corresponda.
- Verificar DocTypes, fixtures, descripción/tipo e-CF, formato RI, catálogo IR-2, hooks, controles de desinstalación y suite focalizada; no crear, firmar, enviar ni consultar comprobantes reales.
- Eliminar únicamente el sitio temporal y sus recursos propios después de validar; comprobar que `ecf.gutitravel.com.do` y los demás contenedores/sitios no fueron alterados.