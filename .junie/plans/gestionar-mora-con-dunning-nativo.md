---
sessionId: session-261222-212835-tn46
---

# Requisitos

### Objetivo
Integrar las ventanas de mantenimiento programado de la DGII (`ObtenerVentanasMantenimiento`) con `ECF Technical Contingency` para: (1) sugerir de forma asistida la activación de contingencia y emitir comprobantes físicos Serie B usando secuencias propias autorizadas mientras concluye el mantenimiento, y (2) reemplazar en lote los comprobantes Serie B emitidos por e-CF Serie E una vez declarada la salida en OFV y notificados los comprobantes físicos a la DGII.

### Alcance
- **Incluido:**
  - Botón/acción en `ECF Technical Contingency` para consultar `ObtenerVentanasMantenimiento` (reutilizando `query_maintenance_windows()` de `dgii_service_status.py`) y prellenar un borrador de contingencia asistido; el usuario confirma la activación y registra manualmente la declaración de entrada/salida en OFV.
  - Nuevo mecanismo de secuencias Serie B autorizadas (`ECF Physical Sequence` o extensión equivalente por empresa, tipo `B01`–`B17`, rango inicial/final, `next_number`, vencimiento y estado activo) que asigne el siguiente NCF `Bxx` de forma transaccional y segura ante concurrencia al someter una `Sales Invoice` durante una contingencia activa.
  - Registro automático del NCF `Bxx` emitido en la tabla `receipts` (`ECF Contingency Receipt`) de la contingencia activa, vinculado a la `Sales Invoice` de origen para trazabilidad.
  - Acción masiva en `ECF Technical Contingency` (**Reemplazar comprobantes Serie B por e-CF**) que procese en lote todas las filas `receipts` elegibles (contingencia en `Pendiente de regularización`, salida OFV declarada, dentro del plazo de 30 días, con `dgii_notification_date` y `dgii_notification_reference` completos y sin `replacement_ecf_document`), generando/sometiendo sus e-CF de reemplazo con código de modificación `4`, `buyer_delivery_status = "No requerida: reemplazo de contingencia"` y reporte de resultados por fila (éxito, omitido, error).
  - Pruebas unitarias y de regresión sin consumir secuencias reales ni transmitir a DGII.
- **Excluido:**
  - Automatización de acciones dentro de la Oficina Virtual (OFV) de la DGII.
  - Activación automática de contingencia sin confirmación explícita del usuario.
  - Emisión de comprobantes físicos reales o transmisión a DGII durante pruebas.
  - Modificación de `pos_next` o adición de dependencias distintas de `erpnext`.

### Criterios de aceptación
- El usuario puede consultar las ventanas de mantenimiento DGII desde `ECF Technical Contingency` y prellenar el borrador, sin que el sistema active la contingencia ni declare entrada/salida en OFV automáticamente.
- Durante una contingencia en estado `En contingencia`, someter una `Sales Invoice` compatible asigna un NCF Serie B consecutivo desde la secuencia autorizada de forma atómica, sin consumir e-NCF ni transmitir a DGII, y lo registra en `ECF Contingency Receipt`.
- Si no hay secuencia Serie B activa/vigente/disponible para el tipo solicitado durante la contingencia, la operación falla de forma segura sin inventar números ni retroceder estados.
- Al ejecutar el reemplazo masivo en estado `Pendiente de regularización`, se procesan únicamente las filas elegibles (notificadas a DGII y dentro de los 30 días calendario desde `ofv_exit_date`); los errores de una fila no revierten las filas exitosas ni duplican e-CF en reintentos.
- Cada e-CF de reemplazo conserva `contingency_replacement = 1`, `contingency_record`, `contingency_receipt_number`, código de modificación `4` y `buyer_delivery_status = "No requerida: reemplazo de contingencia"`.

# Diseño técnico

### Implementación actual relevante
- `dgii_encf/dgii_encf/doctype/ecf_document/dgii_service_status.py` ya implementa `query_maintenance_windows(api_key, environment=...)` y `parse_maintenance_windows()` contra `https://statusecf.dgii.gov.do/api/EstatusServicios/ObtenerVentanasMantenimiento`.
- `dgii_encf/dgii_encf/doctype/ecf_settings/ecf_settings.py` expone `get_dgii_maintenance_windows(settings_name, environment=None)` con permiso `read` y lectura segura de `dgii_status_api_key`.
- `dgii_encf/dgii_encf/doctype/ecf_technical_contingency/ecf_technical_contingency.py` modela los estados `Borrador`, `En contingencia`, `Pendiente de regularización` y `Regularizada`, las fechas/referencias de entrada y salida en OFV, los límites de 15 y 30 días, y valida cada fila de `receipts` (`ECF Contingency Receipt`).
- `dgii_encf/dgii_encf/doctype/ecf_document/technical_contingency_policy.py` ya define `PHYSICAL_RECEIPT_TYPES`, `PHYSICAL_RECEIPT_ECF_TYPES` (`B01`→`31` ... `B17`→`47`), `validate_physical_receipt_number()`, `contingency_replacement_reference()` (código `4`) y `validate_replacement_context()`.
- `dgii_encf/dgii_encf/doctype/ecf_sequence/generation.py` gestiona la emisión e-CF en `Sales Invoice.on_submit`.

### Decisiones clave
- **Activación asistida:** no usar el scheduler para abrir contingencias automáticamente; el usuario consulta las ventanas de mantenimiento desde `ECF Technical Contingency`, verifica si aplica a su empresa/ambiente y registra la entrada OFV manualmente.
- **Secuencia Serie B separada de `ECF Sequence`:** crear un DocType dedicado (`ECF Physical Sequence` o equivalente) para no mezclar rangos `Bxx` con secuencias electrónicas `Exx` ni afectar `ANECF` o validaciones de `ECF Sequence`.
- **Reemplazo masivo tolerante a fallos por fila e idempotente:** procesar cada fila de `receipts` en su propio punto de guardado/transacción, omitiendo las ya vinculadas a un `replacement_ecf_document` y devolviendo un resumen estructurado por fila (`replaced`, `skipped`, `failed`). Reutilizar `validate_replacement_context()` y el flujo estándar de generación e-CF.
- **Sin entrega al comprador en reemplazos:** respetar la constante existente `NO_BUYER_DELIVERY_STATUS = "No requerida: reemplazo de contingencia"`.

### Cambios propuestos
- **Integración con mantenimiento programado:**
  - Añadir acción de solo lectura y prellenado en `ecf_technical_contingency.py` / su script cliente que llame a `get_dgii_maintenance_windows()` y sugiera fecha/hora de inicio del borrador sin cambiar el estado a `En contingencia`.
- **Secuencias Serie B y emisión durante contingencia:**
  - Crear DocType `ECF Physical Sequence` (empresa, `receipt_type` `B01`–`B17`, prefijo, `first_number`, `last_number`, `next_number`, `expiration_date`, `disabled`) con asignación atómica (`FOR UPDATE`).
  - Extender `ECF Contingency Receipt` para almacenar opcionalmente la factura origen (`source_sales_invoice`) si aún no existe, de modo que el reemplazo masivo pueda construir/vincular el reemplazo sin ambigüedad.
  - En `generation.py`, detectar si existe una `ECF Technical Contingency` activa (`En contingencia`) para la empresa al someter una `Sales Invoice`: en lugar de emitir e-CF, reservar el siguiente NCF `Bxx` compatible con `PHYSICAL_RECEIPT_ECF_TYPES`, guardarlo en la factura y añadir la fila a `receipts`.
- **Reemplazo masivo Serie B → Serie E:**
  - Añadir un método whitelisted `replace_contingency_receipts_bulk(contingency_name)` en `ecf_technical_contingency.py` (con verificación de permisos de escritura sobre `ECF Technical Contingency` y `Sales Invoice`) y su botón en el formulario cliente.
  - Para cada fila elegible: validar con `validate_replacement_context()`, preparar/someter la factura e-CF de reemplazo referenciando el `Bxx` con código `4`, vincular `replacement_sales_invoice` y `replacement_ecf_document`, y marcar `buyer_delivery_status = NO_BUYER_DELIVERY_STATUS`.
  - Si todas las filas quedan notificadas, vinculadas y aceptadas por DGII, permitir pasar la contingencia a `Regularizada`.

### Flujo
```mermaid
graph LR
 M[ObtenerVentanasMantenimiento] --> C[Borrador ECF Technical Contingency]
 C -->|Usuario confirma entrada OFV| A[En contingencia]
 A --> SI[Sales Invoice sometida]
 SI --> B[Secuencia Serie B propia]
 B --> R[Fila en ECF Contingency Receipt]
 R -->|Fin mantenimiento + salida OFV| P[Pendiente de regularización]
 P -->|Notificación DGII por fila| L[Reemplazo masivo B a E]
 L --> E[e-CF código 4 sin entrega comprador]
 E -->|Aceptación DGII| G[Regularizada]
```

### Riesgos y mitigaciones
- **Activación fuera de ventana real o por mantenimiento de otro ambiente:** la activación es siempre asistida y el filtro por ambiente (`eCF`/`TesteCF`/`CerteCF`) debe coincidir con `ECF Settings.environment`.
- **Colisión o agotamiento de secuencias Serie B:** usar bloqueo de fila (`SELECT ... FOR UPDATE`) y validar rango/vencimiento antes de asignar; fallar sin emitir números inventados.
- **Reemplazos duplicados ante reintento del lote:** comprobar `replacement_sales_invoice` / `replacement_ecf_document` antes de generar; las filas ya procesadas se omiten.
- **Plazo de 30 días o falta de notificación previa:** delegar en `validate_replacement_context()` para bloquear cualquier fila sin `dgii_notification_date`/`dgii_notification_reference` o fuera de plazo.

# Delivery Steps

### ✓ Step 1: Integrar consulta asistida de ventanas de mantenimiento en ECF Technical Contingency
El formulario `ECF Technical Contingency` permite consultar las ventanas programadas de la DGII y prellenar el borrador de contingencia sin activarla automáticamente.

- Reutilizar `get_dgii_maintenance_windows()` de `ecf_settings.py` para obtener las ventanas del ambiente configurado.
- Añadir acción en `ecf_technical_contingency.py` y su script cliente para mostrar las ventanas disponibles y prellenar `incident_started_at` / notas en estado `Borrador`.
- Agregar pruebas unitarias de prellenado asistido, ambiente incompatible y manejo de API Key ausente.

### ✓ Step 2: Crear secuencias Serie B autorizadas y asignación en contingencia activa
Durante una contingencia en estado `En contingencia`, someter una `Sales Invoice` asigna un NCF Serie B consecutivo de forma atómica y lo registra en `ECF Contingency Receipt`.

- Crear DocType `ECF Physical Sequence` con validación de tipo (`B01`–`B17`), rango, vigencia y asignación concurrente segura (`FOR UPDATE`).
- Extender `ECF Contingency Receipt` para conservar la referencia a la factura origen (`source_sales_invoice`) cuando se emite desde ERPNext.
- Integrar la bifurcación en `generation.py` para emitir `Bxx` durante `En contingencia` en lugar de reservar `e-NCF` ni transmitir a DGII.
- Añadir pruebas unitarias para asignación consecutiva, agotamiento/vencimiento, concurrencia y registro automático en `receipts`.

### ✓ Step 3: Implementar reemplazo masivo de Serie B a Serie E en lote
Una acción en `ECF Technical Contingency` reemplaza en lote todos los comprobantes Serie B elegibles por e-CF Serie E con código de modificación `4` y reporte por fila.

- Añadir `replace_contingency_receipts_bulk(contingency_name)` en `ecf_technical_contingency.py` con verificación de permisos y procesamiento tolerante a fallos por fila.
- Validar cada fila mediante `validate_replacement_context()` (salida OFV declarada, plazo de 30 días, notificación DGII registrada y equivalencia `B→E`).
- Generar/someter el e-CF de reemplazo conservando `contingency_replacement = 1`, `contingency_record`, `contingency_receipt_number`, código `4` y `buyer_delivery_status = "No requerida: reemplazo de contingencia"`, omitiendo filas ya procesadas.
- Añadir el botón correspondiente en el formulario cliente con diálogo de resumen (`reemplazados`, `omitidos`, `fallidos`).
- Añadir pruebas unitarias para lote exitoso, idempotencia en reintentos, fallo parcial aislado, rechazo sin notificación DGII y rechazo fuera de plazo de 30 días.

### ✓ Step 4: Actualizar documentación, Skill y verificación integral
La documentación del repositorio y las pruebas focalizadas reflejan el ciclo completo de contingencia por mantenimiento y reemplazo masivo.

- Actualizar `README.md` y `.junie/skills/dgii-ecf-lifecycle/SKILL.md` con la configuración de secuencias Serie B, el flujo asistido de mantenimiento y las guardas del reemplazo masivo.
- Ejecutar la suite focalizada de contingencia, secuencias y generación e-CF en `frappe-test` sin emitir comprobantes reales ni consumir secuencias reales.