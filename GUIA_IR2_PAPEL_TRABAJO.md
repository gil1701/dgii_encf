# Papel de trabajo anual IR-2

## Alcance de esta primera entrega

La herramienta organiza saldos del libro mayor ERPNext por cuentas y partidas configuradas para los anexos A y B del IR-2. No cambia el plan contable ni los documentos comerciales; las transacciones continúan registrándose en las cuentas nativas de ERPNext.

El resultado es un papel de trabajo interno para revisión. No es el formulario oficial, no presenta datos a la DGII, no calcula ajustes fiscales, deducciones, créditos ni el impuesto sobre la renta, y no sustituye los demás anexos que pueda requerir el perfil del contribuyente. La actividad y los anexos aplicables deben confirmarse en la documentación vigente y en la Oficina Virtual de la DGII.

## Preparación del mapeo

1. Revisa el plan de cuentas con el contador y confirma la actividad, los anexos requeridos y la versión del formulario IR-2 aplicable al ejercicio.
2. En **Reportes Fiscales → IR-2 anual → Mapeo de cuentas IR-2**, crea un mapeo para la empresa. Registra la versión oficial y el perfil/actividad que se verificó.
3. Añade cuentas de detalle y transcribe el anexo, el código de partida/casilla y su descripción desde el formulario oficial de esa versión. No se asignan códigos fiscales automáticamente ni se presume que un código antiguo siga vigente.
4. Se pueden asociar varias cuentas a la misma partida. Una cuenta solo puede asignarse a una partida; si mezcla conceptos que la DGII separa, debe dividirse en subcuentas o analizarse manualmente antes de mapearla. Las cuentas agrupadoras no se aceptan para evitar doble conteo.
5. Los anexos A (`A1`–`A3`) aceptan cuentas de balance (`Asset`, `Liability`, `Equity`); los anexos B (`B1`–`B4`) aceptan cuentas de resultados (`Income`, `Expense`). Esta comprobación estructural no decide qué anexos aplican al contribuyente.

## Generación y revisión

1. Crea un **Papel de trabajo IR-2 anual**, selecciona empresa, año fiscal, mapeo y, opcionalmente, un libro financiero. Guarda el documento.
2. Pulsa **Actualizar saldos desde el libro mayor**. La acción reemplaza las tablas calculadas con los asientos actuales y registra la fecha/hora de consulta y la revisión del mapeo.
3. Revisa **Totales por partida**, **Detalle de cuentas incluidas** y **Cuentas con saldo sin clasificar**. El contador de cuentas sin clasificar se refiere a cuentas con saldo no cero; resuélvelas o documenta su tratamiento antes de usar el papel para revisión fiscal.
4. Vuelve a cargar los saldos después de contabilizar, cancelar o corregir movimientos, o después de modificar el mapeo. El documento conserva los valores calculados hasta que se actualice explícitamente; la app no los modifica de forma silenciosa.

## Base contable utilizada

- Los importes se expresan en la moneda base de la empresa y provienen de `GL Entry` contabilizados, no cancelados, del libro financiero seleccionado (o del libro predeterminado si no se selecciona uno).
- Las cuentas de anexos A muestran saldo acumulado hasta el cierre del año fiscal. Las cuentas de anexos B muestran movimientos del período del año fiscal y excluyen asientos `Period Closing Voucher` para evitar que el cierre contable reduzca a cero los resultados.
- Se utiliza el saldo normal del tipo de cuenta: débito menos crédito para activos y gastos; crédito menos débito para pasivos, patrimonio e ingresos. Saldos contrarios conservan signo negativo para facilitar su revisión.
- El reporte no reparte una cuenta entre partidas, no genera ajustes fiscales y no determina si una partida contable es deducible o gravable. La conciliación fiscal debe documentarse fuera de esta primera entrega.

## Referencias oficiales

Usa siempre la versión y los anexos publicados por la DGII para el ejercicio que se revisa. Como referencia de instrucciones, consulta el [Instructivo IR-2 y sus anexos](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/isr/ISR%20Persona%20Jurdica/9-Instructivo-IR-2-y-ANEXOS.pdf) y confirma los formularios vigentes en la [sección oficial de ISR para personas jurídicas](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/Paginas/ISR.aspx).