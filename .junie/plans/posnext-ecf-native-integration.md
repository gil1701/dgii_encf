---
sessionId: session-261213-095850-yqtc
---

# Requisitos

### Objetivo y alcance
POSNext debe preparar las ventas y notas fiscales como documentos estándar de ERPNext; al enviarlos, `dgii_encf` es responsable de reservar el e-NCF, crear el `ECF Document`, generar/firmar el XML y gestionar su transmisión y estado. ERPNext conserva la contabilidad, impuestos, inventario y pagos; no se crea una API ni un registro fiscal paralelo en POSNext.

- Con facturación electrónica desactivada, POSNext conserva el flujo POS normal y no exige datos fiscales ni inicia emisión.
- Mantener en el checkout los tipos actuales 31/32/44/45. Aunque `dgii_encf` admite también e-CF 46 en `Sales Invoice`, no se habilita en POS sin requisito funcional y autorización/configuración explícitos. Los tipos 41/47 pertenecen a compras y 43 a gastos, no al checkout POS.
- Completar las devoluciones e-CF 34 y añadir el flujo POS para notas de débito e-CF 33, siempre ligadas a factura y e-CF originales.
- Permitir devoluciones contables ERPNext de facturas sin comprobante fiscal sin emitir e-CF; emitir e-CF 34 únicamente cuando el origen tenga un e-CF asociado y cumpla las validaciones fiscales vigentes.
- No alterar ni borrar e-CF históricos ni sus números reservados durante migraciones o reintentos.
- Al desinstalar `dgii_encf`, exportar el historial fiscal a un archivo privado de auditoría antes de retirar sus DocTypes, con integridad verificable y sin incluir secretos.
- Al pausar la facturación electrónica en el sitio, ocultar los campos operativos de `dgii_encf` y POSNext; conservar visibles los controles necesarios para reactivarla.

### Criterios de aceptación
- La activación requiere tanto el indicador del `POS Profile` como la habilitación global de la empresa en `ECF Settings`; la validación del servidor vuelve a comprobar ambos y la disponibilidad/vigencia de la secuencia.
- Una venta fiscal se envía como `Sales Invoice` nativa con cliente/RNC-cédula, `dgii_ecf_type`, artículos, impuestos y pagos ERPNext; las reglas de identificación del comprador y RFCE del e-CF 32 se mantienen, sin recalcular importes en POSNext.
- Una devolución sin comprobante fiscal original permanece como retorno contable nativo y no reserva secuencia ni crea `ECF Document`; cuando el original tiene e-CF asociado, la nota 34 conserva sus campos/referencias válidos y `dgii_encf` emite un único `ECF Document`.
- El POS muestra el estado disponible desde el `ECF Document`; no genera, firma, transmite ni reintenta comprobantes por una ruta propia.
- La desinstalación crea y verifica un archivo privado de auditoría antes de retirar los datos de `ECF Document`; si falla la exportación o validación, la desinstalación se cancela.
- Al pausar la emisión, los campos operativos de ambas apps se ocultan según la activación aplicable; los ajustes de activación siguen visibles y el flujo ERPNext estándar no se altera.

# Diseño técnico

### Implementación verificada
- `pos_next/pos_next/api/dgii.py::is_pos_ecf_enabled` comprueba la activación de perfil y empresa; `apply_pos_ecf_fields` actualmente restringe el POS a 31/32/44/45, valida secuencias vigentes y consulta el padrón DGII para datos del comprador. El tipo 32 menor a RD$250,000 tiene tratamiento RFCE en `dgii_encf`.
- `dgii_encf/hooks.py` aplica defaults y snapshots antes de validar `Sales Invoice`, valida notas y dispara `dgii_encf/dgii_encf/doctype/ecf_sequence/generation.py::generate_ecf_for_sales_invoice` en `on_submit`. `generation.py` permite 31/32/33/34/44/45/46, genera y firma el documento fiscal, y encola la transmisión cuando la política lo habilita; el scheduler procesa estados y reintentos.
- `pos_next/pos_next/api/credit_notes.py` ya construye/valida devoluciones 34: exige original enviado, `ECF Document` compatible, mismo cliente/empresa, estado DGII aceptado o aceptado condicional y secuencia 34. Su `generate_credit_note_xml` es un callback posterior redundante respecto al hook de `dgii_encf`; está protegido por comprobación de XML existente, pero la emisión ya es propiedad de `dgii_encf`.
- `dgii_encf/dgii_encf/doctype/ecf_document/credit_note_utils.py` prepara devoluciones nativas; `dgii_encf/dgii_encf/doctype/ecf_document/debit_note_utils.py` prepara nota 33 con `is_debit_note`, `return_against`, código 3 y sin efectos de devolución de inventario. La validación común de `generation.py` exige referencia al e-CF original y mismo cliente/empresa. La comprobación de aceptación DGII de la nota 34 pertenece hoy a POSNext; no asumir que `dgii_encf` aplica esa misma política a la nota 33.
- Existe una discrepancia real en pagos: `pos_next/pos_next/api/dgii_payments.py` todavía lee/escribe `Mode of Payment.posnext_dgii_payment_method` y `Sales Invoice Payment.dgii_payment_method`; el contrato de reportes y snapshots de `dgii_encf` es `Mode of Payment.dgii_encf_payment_method` y `Sales Invoice Payment.dgii_encf_payment_method`. `dgii_encf/installation.py` copia los valores legacy a esos campos canónicos y oculta los legacy; también sincroniza el campo legacy de `Mode of Payment` por compatibilidad. El campo `Payment Entry.dgii_payment_method` es un snapshot de compatibilidad para cobros posteriores, no un segundo campo de configuración.
- `pos_next/pos_next/hooks.py` conecta la preparación/validación de devoluciones y el callback de XML; `pos_next/pos_next/overrides/sales_invoice.py` mantiene el controlador ERPNext. `pos_next/pos_next/install.py` crea los campos legacy de POSNext y debe dejar de originar nuevas dependencias sobre ellos cuando el cambio de consumo esté migrado.

### Decisiones y contrato
POSNext seguirá creando/actualizando y enviando documentos ERPNext nativos. No se añade endpoint fiscal paralelo. El `on_submit` de `dgii_encf` es el único propietario de secuencia, `ECF Document`, XML, firma y transmisión; POSNext conserva la UI, preparación del borrador y validaciones POS previas al envío.

```mermaid
graph LR
 POS[POSNext] -->|Sales Invoice nativa| ERP[ERPNext]
 ERP -->|on_submit| GEN[dgii_encf]
 GEN -->|e-NCF XML firma| ECF[ECF Document]
 ECF -->|envio y estado| DGII[DGII]
```

- **Facturas:** utilizar `company`, `customer`, `tax_id`, `items`, `taxes`, `payments`, `is_pos`, `pos_profile` y `dgii_ecf_type`. Mantener cálculos de impuestos y asientos nativos; no crear `Payment Entry` para los pagos ya contenidos en una factura POS.
- **Tipos POS:** mantener 31/32/44/45 y validar la secuencia activa de la empresa en POSNext y de nuevo al emitir en `dgii_encf`. No extender automáticamente a 46 solo porque la generación general lo permite; conservar identificación del comprador, padrón, reglas de 44 y tratamiento RFCE de 32.
- **Clasificación de pagos:** migrar POSNext a `Mode of Payment.dgii_encf_payment_method` y `Sales Invoice Payment.dgii_encf_payment_method`; la clasificación de fila la completa/valida el hook de `dgii_encf`. Usar la migración existente para copiar datos legacy sin sobrescribir conflictos; no crear nuevas clasificaciones duplicadas en `pos_next/install.py`. Conservar `Payment Entry.dgii_payment_method` únicamente como snapshot técnico requerido por el flujo existente de cobros posteriores, tomando siempre la clasificación del mapeo canónico.
- **Nota 34:** usar devolución nativa (`is_return=1`, `return_against`) y campos `dgii_ecf_type=34`, `dgii_modified_ecf_document`, `dgii_modification_code` y `dgii_modification_reason`; preservar cantidades negativas e inventario ERPNext. Mantener la regla POS actual de original aceptado/aceptado condicional y secuencia e-CF 34.
- **Nota 33:** crear una `Sales Invoice` nativa con `is_debit_note=1`, `return_against` al origen y `dgii_ecf_type=33`; utilizar `debit_note_utils.prepare_debit_note_document` para limpiar vínculos de devolución y enlazar el e-CF original. Enviar código 3 y motivo de modificación de hasta 90 caracteres; no aplicar inventario de devolución. Revalidar en servidor original enviado, e-CF asociado, misma empresa/cliente y secuencia 33.
- Retirar `generate_credit_note_xml` de la ruta emisora POSNext tras comprobar la integración con el hook nativo; mantener funciones de consulta/impresión de estado si siguen siendo necesarias. No duplicar la creación o emisión aunque el callback actual tenga guardas de idempotencia.

### Riesgos y límites
- Los campos legacy pueden tener datos distintos del canónico; preservar conflictos y evitar escrituras nuevas sobre el campo obsoleto, sin borrado destructivo.
- No presentar el estado «aceptado» como precondición de toda nota: la regla actual está implementada en POSNext para la nota 34; la implementación de `dgii_encf` para nota 33 valida referencia, identidad y secuencia, sin replicar explícitamente esa comprobación de estado.
- La existencia de una secuencia debe validarse de nuevo al enviar; una opción que caducó o se agotó en el checkout no puede reservarse.
- No usar secuencias reales ni transmitir e-CF reales como prueba; aislar emisión y transporte DGII en tests.

# Pruebas

### Validación
- Pruebas POSNext de activación/desactivación por perfil y empresa, disponibilidad/caducidad de secuencia, selección limitada a 31/32/44/45, RNC/cédula y padrón; cubrir RFCE para e-CF 32 y conservar el POS sin e-CF.
- Pruebas de pagos que confirmen lectura del campo canónico, snapshot en `Sales Invoice Payment`, pago mixto y cobro posterior nativo; verificar que no se creen pagos/asientos duplicados y que valores legacy históricos no sean la fuente de nuevas clasificaciones.
- Pruebas de nota 34 para origen no enviado, sin e-CF, e-CF no aceptado, comprador/empresa distintos y secuencia ausente; pruebas de nota 33 para flags/tipo, referencia original, código/motivo, identidad, secuencia y ausencia de efectos de devolución.
- Integración de envío nativo que compruebe un solo `ECF Document`, XML firmado según el hook `dgii_encf`, transmisión simulada y estado consultable; verificar que el callback POSNext de XML no genere un segundo procesamiento.
- Ejecutar pruebas enfocadas de POSNext y `dgii_encf` con secuencias aisladas y DGII simulado; no modificar configuración ni datos del sitio como parte de esta implementación.

# Delivery Steps

### ✓ Step 1: Alinear controles fiscales y tipos disponibles en el checkout
El checkout refleja la activación y disponibilidad reales, conservando el conjunto actual de tipos POS.
- En `pos_next/pos_next/api/dgii.py` y la carga de configuración del checkout, mantener la comprobación conjunta del `POS Profile` y `ECF Settings` de la empresa.
- Mantener 31/32/44/45 como opciones POS; no habilitar 46, 41, 43 o 47 por la sola presencia en `dgii_encf`.
- Revalidar secuencia activa/no vencida en servidor y conservar validaciones actuales del padrón, identificación y reglas RFCE de e-CF 32.
- Añadir pruebas para cambios de configuración entre selección y envío y para el flujo POS con e-CF apagado.

### ✓ Step 2: Migrar el contrato de pagos a la clasificación canónica
POSNext usa el mapeo español de `dgii_encf` para pagos POS y cobros posteriores sin perder datos históricos.
- Actualizar `pos_next/pos_next/api/dgii_payments.py` para leer `Mode of Payment.dgii_encf_payment_method` y escribir el snapshot de fila `Sales Invoice Payment.dgii_encf_payment_method`.
- Ajustar `pos_next/pos_next/install.py` para que nuevas instalaciones no creen los mapeos/snapshots legacy duplicados; respetar la migración de valores existente en `dgii_encf/installation.py` y no borrar campos con conflictos/datos históricos.
- Conservar `Payment Entry.dgii_payment_method` solamente como snapshot de compatibilidad para cobros posteriores, derivado del mapeo canónico; no crear `Payment Entry` artificiales para cobros de checkout POS.
- Añadir pruebas para pagos mixtos, clasificación ausente, datos legacy y cobros posteriores.

### ✓ Step 3: Completar las notas fiscales nativas 34 y 33
El POS prepara notas nativas enlazadas al origen y deja toda emisión e-CF al hook de `dgii_encf`.
- Conservar y probar el flujo 34 de `pos_next/pos_next/api/credit_notes.py`, incluyendo su regla de e-CF original aceptado y las validaciones de identidad/secuencia.
- Añadir preparación POS para tipo 33 con `is_debit_note`, `return_against` y `dgii_encf/dgii_encf/doctype/ecf_document/debit_note_utils.py::prepare_debit_note_document`; enviar código de modificación 3 y razón dentro del límite definido por `dgii_encf`.
- Revisar `pos_next/pos_next/hooks.py`: retirar la llamada emisora `generate_credit_note_xml` una vez verificado el hook `Sales Invoice.on_submit` de `dgii_encf`; conservar consultas y presentación del estado fiscal.
- Probar originales incompatibles, campos de modificación, cantidades/stock y creación única del `ECF Document` para ambos tipos.

### ✓ Step 4: Validar el contrato integrado con emisión simulada
La integración pasa las pruebas de contrato y preserva los flujos contables y fiscales nativos.
- Ejecutar pruebas enfocadas de POSNext y de generación/notas en `dgii_encf`, incluidas validación XML y estados/reintentos pertinentes.
- Simular transporte DGII y usar secuencias aisladas para comprobar creación, firma y actualización del `ECF Document` sin envío fiscal real.
- Verificar regresión del POS no fiscal, pagos posteriores nativos y que tipos de compra/gasto no aparezcan en checkout.

### ✓ Step 5: Archivar el historial fiscal antes de desinstalar
La desinstalación debe dejar un archivo privado, íntegro y recuperable para auditoría; ante error no debe continuar ni borrar información.
- Revisar los hooks y la limpieza actuales de desinstalación para identificar todos los registros y archivos fiscales que deben exportarse.
- Crear un archivo versionado que incluya los documentos fiscales y sus adjuntos relevantes, con manifiesto/checksums, excluyendo secretos y credenciales.
- Verificar escritura, integridad y persistencia del archivo antes de permitir que Frappe retire los DocTypes; dejar registrada su ubicación.
- Añadir pruebas para archivo vacío, registros/adjuntos, nombres de archivo seguros y fallo de exportación que cancele la desinstalación.

### ✓ Step 6: Ocultar campos operativos al pausar la facturación
Los campos operativos de `dgii_encf` y POSNext se ocultan cuando la facturación está pausada, sin ocultar los controles necesarios para reactivarla ni alterar el flujo nativo.
- Identificar campos propios de ambas apps y la configuración efectiva por empresa/perfil; no ocultar campos nativos ERPNext.
- Aplicar visibilidad dinámica y consistente en formularios/checkout al pausar o reactivar, considerando documentos con empresa y configuraciones compartidas.
- Mantener visibles `ECF Settings` y los controles de activación del `POS Profile`; no cambiar datos ni automatizar emisión al alternar el control.
- Añadir pruebas para pausa, reactivación, operación multiempresa y regresión POS sin e-CF.

### ✓ Step 7: Distinguir devoluciones contables de notas e-CF 34
El retorno nativo de una factura sin comprobante fiscal puede guardarse y contabilizarse sin activar una emisión; si el origen tiene e-CF asociado, la nota 34 mantiene su validación y emisión nativa.
- Revisar el default del tipo 34, las validaciones `before_validate`/`validate`, el hook `on_submit` y la selección del `ECF Document` original.
- Corregir el sombreado local de `_` por el código de modificación para que los errores fiscales se traduzcan correctamente.
- Determinar por datos persistidos del documento fuente si corresponde retorno contable no fiscal o nota 34; no confiar en valores del navegador ni aceptar un vínculo a e-CF inválido.
- No exigir ni generar `dgii_ecf_type`, secuencia o `ECF Document` para un retorno cuyo original carece de e-CF y de una referencia fiscal alternativa soportada; preservar intacto el flujo contable/inventario de ERPNext.
- Si el original sí tiene un `ECF Document` válido, completar/enlazar los campos de modificación en servidor, mantener las reglas vigentes de aceptación/identidad/empresa/secuencia y dejar la emisión al hook existente.
- Añadir pruebas negativas y positivas que verifiquen guardado del retorno no fiscal sin secuencia/ECF, nota 34 para origen con e-CF, origen sin vínculo pero solicitado como fiscal y traducción del error; usar únicamente mocks/fixtures.
- Cubrir NCF tradicional serie A/B en las longitudes DGII 11/13/19, con número, fecha e importe originales, incluida la derivación del tipo B02 para conservar las reglas de identificación del e-CF 32; no inferir ni aceptar referencias no válidas.
- Ejecutar pruebas enfocadas dentro de un sitio temporal creado en `frappe-test-backend-1`, sin tocar `ecf.gutitravel.com.do`, `pos_next`, otros contenedores ni transmitir a DGII.

### ✓ Step 8: Permitir devoluciones contables POS sin turno de caja
Una devolución nativa sin cobro/reembolso POS puede contabilizarse fuera de un turno; las devoluciones que afecten caja conservan la exigencia de turno abierto.
- Revisar la validación de turno de `Sales Invoice` y la construcción de devoluciones del botón nativo de ERPNext.
- Diferenciar de forma confiable un retorno contable sin pagos POS de una devolución que registra o devuelve dinero; no confiar en un indicador enviado por el navegador.
- Mantener perfil/turno requeridos para ventas POS y devoluciones con flujo de efectivo; preservar reglas de cliente, compañía, inventario y e-CF.
- Añadir regresiones para retorno no fiscal sin turno, retorno con reembolso que requiere turno, venta POS sin turno y retorno con turno.
- Ejecutar pruebas focalizadas en `frappe-test-backend-1` sin modificar `ecf.gutitravel.com.do` ni transmitir e-CF.