# Auditoría de integración con ERPNext

## Alcance y entorno comprobado

La revisión se hizo sobre el código de `dgii_encf` y el sitio de pruebas `ecf.gutitravel.com.do` dentro de `frappe-test`. El sitio reportó ERPNext `16.62.0` y Frappe `16.64.0`. No se inspeccionó ni modificó ningún sitio de producción.

El criterio es mantener ERPNext como fuente de verdad para documentos comerciales, cálculos y asientos; `dgii_encf` conserva solo los datos regulatorios, transformaciones e integraciones que ERPNext no implementa para la DGII.

## Matriz de funciones

| Área | Flujo ERPNext existente | Función de `dgii_encf` | Evaluación |
| --- | --- | --- | --- |
| Clientes, proveedores, empresa, direcciones y RNC | `Customer`, `Supplier`, `Company`, `Address` | Lee esos datos para crear el emisor/receptor del e-CF y valida identificadores | Integrado: no se mantiene un maestro comercial duplicado. El directorio oficial de emisores electrónicos y sus endpoints sí son un registro DGII propio. |
| Facturas de venta y compra | `Sales Invoice`, `Purchase Invoice`, notas de crédito/débito, inventario y asientos | Extiende esos documentos con tipo e-CF, secuencia y validaciones fiscales | Integrado: el documento y sus efectos contables siguen siendo ERPNext. Los e-CF 31–47 y sus relaciones legales no tienen un flujo estándar equivalente. |
| ITBIS y otros impuestos | `Item Tax Template`, `Sales Taxes and Charges`, `Purchase Taxes and Charges`, `Item Tax Template` de línea | Mapea indicador ITBIS y códigos DGII de impuestos adicionales al XML; valida desglose por artículo y XSD | Integrado/parcial: ERPNext calcula y contabiliza tasas; la clasificación, códigos, límites y serialización DGII son propios. No se replica el cálculo contable de ITBIS en la app. |
| Retenciones en facturas | `Tax Withholding Category`, sus tasas/cuentas y campos nativos en artículos, partes e invoices | `dgii_withholding_type` identifica ITBIS/ISR; lee cuentas y montos ERPNext y los serializa al e-CF | Integrado: categoría y cuenta pertenecen a ERPNext. El mapeo de categoría a la clasificación DGII es una extensión fiscal necesaria. |
| Cuentas de retención en pagos | Cuentas por empresa en `Tax Withholding Category.accounts`; `Payment Entry` contabiliza los débitos/créditos | La retención se lee de las entradas/cargos nativos y se clasifica para reportes DGII | Integrado/parcial: se eliminaron cuentas en `ECF Settings`; la cuenta se obtiene de las categorías nativas usadas por el documento y se rechazan mapeos ambiguos. `Tax Withholding Entry` es la fuente de base, tasa e importe ISR; la clasificación/casilla IR-6 y los datos propios de la retención de construcción son extensiones fiscales necesarias. |
| Formas de pago y cuentas | `Payment Entry`, `Mode of Payment` y `Mode of Payment Account` (cuenta por empresa) | Exige clasificación DGII del pago y conserva snapshots para 606/607; verifica la cuenta contra el mapeo nativo de `Mode of Payment` cuando existe | Integrado/parcial: las cuentas son ERPNext; el código/categoría DGII es información fiscal no disponible en ERPNext estándar. |
| Registro contable | `Payment Entry`, `Journal Entry`, dimensiones y cuentas ERPNext | Reutiliza el `Payment Entry` para retenciones y el asiento nativo para operaciones | Integrado en contabilidad. `ECF Minor Expense` es un envoltorio fiscal para e-CF 43; el asiento contable sigue el modelo ERPNext. |
| Formatos 606, 607 e IR-17 | ERPNext ofrece facturas, pagos y reportes generales, pero no estos TXT/PDF oficiales DGII | Clasifica operaciones, valida límites y genera archivos/papeles de trabajo privados | DGII exclusivo. Los datos se leen de documentos ERPNext; la app no reemplaza la declaración ni el envío por OFV. |
| Secuencias, XML, firma, XSD y servicios DGII | `Naming Series` no representa autorización de e-NCF, firma tributaria ni estados DGII | Controla secuencias autorizadas, genera/valida XML, firma, transmite y consulta TrackId/RFCE | DGII exclusivo; no debe sustituirse con lógica genérica de numeración ERPNext. |
| Recepción, ARECF y aprobación ACECF | ERPNext procesa facturas de compra, pero no estos contratos XML/firmas/estados DGII | Recibe, verifica y conserva documentos firmados y enlaza una compra bajo validaciones | DGII exclusivo; la contabilización posterior usa la `Purchase Invoice` estándar. |
| Entrega a comprador y directorio DGII | ERPNext puede enviar comunicaciones genéricas, no consulta el directorio ni aplica el contrato e-CF del receptor | Consulta el directorio y entrega el XML firmado al receptor según su endpoint; conserva resultado/acuse | DGII exclusivo, con tareas de red en cola Frappe. El correo genérico no sustituye el endpoint e-CF oficial. |
| Representación impresa | Frappe/ERPNext proporciona motor de `Print Format`, PDF e impresión de facturas | Implementa los campos, QR, leyendas y diseño legal de RI basados en XML firmado | Parcial: el motor de impresión es nativo; la representación e-CF y su validación son DGII. |
| Contingencia, ANECF y envío diferido | Frappe proporciona colas, trabajos y scheduler genéricos | Maneja estados, ventanas, idempotencia local y reglas de contingencia DGII | Parcial/exclusivo DGII: la infraestructura de ejecución es nativa; las reglas y contratos son DGII. La declaración/trámite OFV sigue siendo externo. |
| Inventario, productos, precios y moneda | `Item`, `Item Group`, listas de precios, stock y conversión ERPNext | Lee artículos, cantidades, precios y conversiones para validaciones e-CF | Integrado: no se implementa una segunda contabilidad de inventario o precios. Los códigos/unidades/indicadores DGII siguen siendo mapeos regulatorios. |

## Cambios realizados para eliminar cuentas duplicadas

- Se retiraron de `ECF Settings` los cuatro enlaces de cuentas de pago y los tres enlaces de cuentas de retención.
- Se eliminó la creación automática de tres cuentas de pasivo al guardar `ECF Settings` y el verificador ya no exige esas cuentas.
- `Payment Entry` valida contra `Mode of Payment Account.default_account` por empresa y obtiene su clasificación fiscal desde el campo propio `Mode of Payment.dgii_encf_payment_method`; un campo de mapeo legado se consulta solo como alternativa de compatibilidad.
- La selección de cuenta para las deducciones de retención usa `Tax Withholding Category.accounts` y su empresa. Si las categorías aplicables apuntan a más de una cuenta para la misma clasificación DGII, el flujo se detiene en vez de escoger una arbitrariamente.
- No se borran registros `Account` del plan contable. Los que se hayan creado previamente por versiones anteriores se dejan intactos porque podrían tener movimientos o referencias; solo se elimina su configuración dentro de `ECF Settings` y se deja de crear más.

## Límites y siguientes integraciones

- La clasificación 606/607 para cobros usa `Mode of Payment.dgii_encf_payment_method`; el snapshot de solo lectura `Sales Invoice Payment.dgii_encf_payment_method` conserva el método efectivo de las filas POS. No se duplica como campo editable en `Payment Entry`. `dgii_tax_indicator`, `dgii_withholding_type`, códigos adicionales y clasificaciones 606/607/IR-17 siguen siendo extensiones regulatorias, no reemplazos de las operaciones contables ERPNext.
- En pagos de facturas, `Tax Withholding Entry` aporta la base, tasa e importe ISR y ERPNext mantiene la contabilización; para ITBIS se lee la fila nativa de deducción clasificada. `dgii_encf` conserva solo controles y clasificación fiscal (incluida la casilla IR-6), conciliación de pagos parciales y los datos DGII específicos de construcción que ERPNext no modela. Los campos legados redundantes se eliminan en migración solo si están vacíos; cualquier dato histórico se conserva oculto y de solo lectura.
- ERPNext no sustituye la secuencia autorizada, XMLDSig/XSD, comunicación DGII, estado fiscal, recepción comercial, directorio de receptores ni presentación OFV. Esas partes permanecen necesariamente en `dgii_encf`.

## Verificación

La auditoría de las cuentas nativas se contrastó con metadatos de `Mode of Payment Account` (`company`, `default_account`) y `Tax Withholding Category` (`dgii_withholding_type`, tabla `accounts`) del sitio de pruebas. Los cambios de código se cubren con pruebas de clasificación, validación de cuenta de pago, resolución de cuenta de retención, rechazo de cuentas ambiguas y verificación de instalación.