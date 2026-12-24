---
sessionId: session-261222-212835-tn46
---

# Requisitos

### Objetivo
Implementar una integración entre el flujo nativo de `Dunning`, una `Sales Invoice` de nota de débito e-CF 33 vinculada al Dunning y el `Payment Entry`, distribuyendo pagos parciales entre la factura original y la nota sin duplicar la mora.

### Alcance
- Configurar un `Dunning Type` con cargo/interés, cuenta de ingreso y centro de costo apropiados.
- Analizar en solo lectura el `Dunning Type` del sitio `erp.oproser.com`; no crear ni modificar documentos o configuración en ese sitio.
- Implementar la creación idempotente de una nota de débito nativa `Sales Invoice`, enlazada al Dunning y a su única factura original; rechazar Dunning con varias facturas para no inventar una asignación de mora ni una referencia e-CF ambigua.
- Someter automáticamente la nota tipo 33 al someter el Dunning; el hook existente reservará e-NCF y encolará transmisión si la empresa tiene e-CF configurado. No realizar esta operación durante la tarea en sitios existentes.
- Obtener artículo y tratamiento fiscal de configuración explícita de ERPNext; no inventar artículos, impuestos ni cuentas para la mora.
- Exigir que el total contabilizado de la nota concilie con el importe de mora calculado por Dunning; una plantilla que cambie el total debe fallar sin crear cargos divergentes.
- Integrar el pago con `Payment Entry` nativo para aplicar abonos parciales y liquidar las facturas referenciadas según sus saldos, sin contabilizar la mora dos veces.
- Validar en pruebas aisladas; si hace falta un sitio, usar uno temporal nuevo y limpio, nunca `erp.oproser.com` ni producción. No usar datos fiscales reales, secuencias reales ni transmitir e-CF reales.
- Mantener fuera de alcance la creación manual de notas de débito para la ejecución actual: se implementa y valida el comportamiento, pero no se crean documentos transaccionales en sitios existentes.

### Criterios de aceptación
- La nota de débito se enlaza al Dunning y referencia explícitamente la única factura original; los reintentos no crean cargos/documentos duplicados.
- El `Payment Entry` nativo permite aplicar pagos totales o parciales a la factura original y a la nota; los saldos pendientes, asignaciones y estado del Dunning concilian tras cada abono. La acción nativa se mantiene y su mapeador se extiende, quitando la deducción de mora cuando hay factura.
- La mora se reconoce una sola vez: la integración no combina la cuenta por cobrar de la nota con la deducción de mora nativa que contabilizaría el mismo importe.
- Las pruebas no emiten e-CF ni consumen secuencias reales y no modifican sitios existentes.

# Diseño técnico

### Implementación recomendada
Reutilizar los documentos y mecanismos contables de ERPNext: mantener `Dunning` como origen, generar una `Sales Invoice` tipo nota de débito con enlaces de origen, y usar `Payment Entry` con referencias a todos los documentos por cobrar. Se verificó el flujo de ERPNext 16: el pago nativo agrega la mora como deducción y el estado depende de deducciones/saldos; la integración sustituye solo esa deducción por la factura y conserva los mapeadores nativos. Someter la `Sales Invoice` puede activar el hook e-CF; en una empresa habilitada esto reserva e-NCF y programa transmisión, por lo que las pruebas usan emisión desactivada y datos sintéticos.

### Evidencia en el repositorio
- `dgii_encf/hooks.py` conecta la emisión e-CF con `Sales Invoice.on_submit` y añade eventos opcionales de `Dunning` y `Payment Entry`.
- `dgii_encf/dgii_encf/dunning_integration.py` conserva el cálculo nativo, somete una nota tipo 33 solo cuando el `Dunning Type` lo habilita y extiende el pago/estado para incluir su saldo sin una deducción duplicada.
- `dgii_encf/public/js/sales_invoice.js` ofrece la acción de crear nota de débito tipo 33 desde la factura original.
- `dgii_encf/dgii_encf/doctype/ecf_document/debit_note.py` y `debit_note_utils.py` preparan esa nota como otra `Sales Invoice`, enlazada a un e-CF previo; enviarla activa el ciclo normal de emisión.
- El flujo de nota de crédito tipo 34 está documentado en `README.md` para devoluciones o reducciones de una factura, no para cargos moratorios.

### Flujo
```mermaid
graph LR
 I[Factura original vencida] --> D[Dunning]
 D --> N[Nota de débito vinculada]
 N --> R[Referencias a facturas originales]
 I --> P[Payment Entry nativo]
 N --> P
 P -->|pago parcial| O[Saldos pendientes actualizados]
 P -->|saldo total pagado| S[Dunning resuelto]
```

### Controles y límites
- Confirmar qué importes calcula y contabiliza el Dunning nativo y evitar que el `Payment Entry` registre los mismos intereses como deducción cuando ya estén en la nota de débito.
- Confirmar tratamiento contable/fiscal, impuestos, cuenta de ingreso, centro de costo y requisitos de referencia e-CF con contabilidad; no inferir requisitos legales del flujo técnico.
- Crear enlaces deterministas e idempotentes Dunning ↔ nota ↔ facturas originales; impedir notas duplicadas ante reintentos, actualización o pago parcial.
- No enviar documentos a DGII, consumir secuencias reales ni modificar el sitio existente durante el desarrollo o pruebas.

### Referencias
- Documentación de ERPNext: [Sales Interest / Dunning](https://docs.frappe.io/erpnext/dunning), especialmente configuración de `Dunning Type`, creación de Dunning y registro del pago.
- Documentación interna: `README.md`, sección “Crear una nota de débito electrónica (e-CF 33)” y sección “Crear una nota de crédito electrónica (e-CF 34)”; `hooks.py`; `sales_invoice.js`; `debit_note.py`.

# Pasos de uso

### 1. Configurar el tipo de Dunning
- En ERPNext, abre `Dunning Type` y crea/ajusta el nivel que corresponda a la política de cobranza.
- Define la tarifa fija y/o la tasa anual de interés; configura la cuenta de ingreso y el centro de costo de la empresa.
- Revisa el texto de la carta y valida los importes/reglas con contabilidad antes de usarlo con clientes.

### 2. Implementar y probar la integración
- Inspeccionar en solo lectura el flujo y esquema nativos instalados, junto con hooks y flujo de nota de débito de `dgii_encf`.
- Implementar nota enlazada al Dunning y a las facturas fuente, y delegar la asignación del cobro a `Payment Entry` con soporte de pagos parciales.
- Cubrir reintentos, saldo parcial/total, referencias múltiples, permisos, reversos/estados no elegibles y ausencia de doble cargo con pruebas.
- Usar pruebas unitarias/integración aisladas; solo crear un sitio temporal limpio si hace falta validación de sitio, sin alterar los sitios existentes.

### 3. Documentar y entregar
- Actualizar `README.md` y la Skill de implementaciones con comportamiento, límites, configuración y resultados.
- Informar pruebas/comandos, si se usó un sitio temporal y evidencia de que no se modificaron sitios existentes ni se transmitieron e-CF.

# Delivery Steps

### ✓ Step 1: Configurar el tipo de Dunning para cargos moratorios
Se verificó y el usuario aprobó el tipo existente para `OPTIMUM PROFESSIONAL SERVICES OPROSER`; no se modificó su configuración.
- Tasa anual: 60%; tarifa fija: 0.
- Cuenta de ingreso: `4210 - Ingresos por intereses - OPSO`; centro de costo: `Principal - OPSO`.
- La carta comunica 5% mensual tras 30 días; el tipo ya estaba marcado como predeterminado.

### ✓ Step 2: Analizar el flujo nativo y definir el diseño seguro
- `erp.oproser.com` se inspeccionó en solo lectura; el Dunning Type conserva 60% anual, tarifa 0, cuenta 4210 y centro `Principal - OPSO`. No se crearon documentos ni se modificó el sitio.
- El entorno de pruebas instala ERPNext 16.64.0/Frappe 16.68.0. ERPNext contabiliza la mora en deducciones de `Payment Entry`, y el estado de Dunning depende de sus deducciones y saldos de cuotas.
- `hooks.py` emite e-CF al enviar `Sales Invoice`; el tipo 33 requiere una única referencia de comprobante. Se decidió restringir la automatización a un Dunning con una factura fuente, sin distribuir cargos entre varias.
- El usuario autorizó someter la nota automáticamente y eligió artículo/tributación configurables en `Dunning Type`; la nota debe totalizar el cargo de Dunning y reutilizar el mapeador nativo de `Payment Entry` sin deducción duplicada.

### ✓ Step 3: Implementar la integración idempotente
- Añadidos campos opt-in de artículo e impuestos al `Dunning Type`, enlaces Dunning/nota/factura y generación automática de nota tipo 33 al someter el Dunning.
- El `Payment Entry` nativo conserva sus referencias y reemplaza la deducción por mora con una referencia a la nota; hooks nativos recalculan el estado al enviar/cancelar pagos.
- Añadidas regresiones para referencia única, enlace, idempotencia, saldos parciales/totales, reverso y despacho RPC real; pasaron 8 pruebas unitarias, 1 integral de sitio, 39 estructurales y 22 de instalación.
- La prueba sintética confirmó que no se genera otro `ECF Document` ni se consume secuencia; la transacción terminó sin registros de prueba persistentes.

### ✓ Step 4: Validar aislado y documentar
- La prueba integral corrió en `dunning-mora-integration-20261224.local`; las consultas posteriores no encontraron artículos, clientes, tipos Dunning ni plantillas sintéticas persistentes.
- `erp.oproser.com` y producción no se migraron ni alteraron; no se transmitieron e-CF ni se usaron secuencias reales.
- Actualizados `README.md` y la Skill con configuración, envío automático, límites, pasos y resultados; pasaron 8 unitarias, 1 integral, 39 estructurales, 22 de instalación, 6 de nota débito, 18 de nota/factura y 45 de reportes de pago, además de `py_compile` y `git diff --check`.