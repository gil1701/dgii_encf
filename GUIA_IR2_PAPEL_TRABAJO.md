# Papel de trabajo anual IR-2

## Alcance de esta primera entrega

La herramienta organiza saldos del libro mayor ERPNext por cuentas y partidas configuradas para los anexos A y B del IR-2. No cambia el plan contable ni los documentos comerciales; las transacciones continúan registrándose en las cuentas nativas de ERPNext.

El resultado es un papel de trabajo interno para revisión. Puede crear una copia del libro oficial IR-2-2026 con los saldos mapeados, pero no calcula ajustes fiscales, deducciones, créditos ni el impuesto sobre la renta, no sustituye los demás anexos que pueda requerir el perfil del contribuyente y no presenta datos a la DGII. La actividad y los anexos aplicables deben confirmarse en la documentación vigente y en la Oficina Virtual de la DGII.

## Disponibilidad al instalar la app

En un sitio nuevo con ERPNext instalado, `install-app dgii_encf` sincroniza los DocTypes y campos del IR-2. Los hooks de instalación y migración cargan el catálogo versionado desde `dgii_encf/dgii_fiscal_reports/data/ir2_2026_catalog.json`; luego verifican que las 408 partidas de IR-2-2026 estén presentes una sola vez. Si el catálogo está incompleto o tiene duplicados, la instalación/migración debe reportarlo en lugar de dejar selectores parcialmente disponibles.

Desde la raíz del bench, valida la sincronización con:

```bash
bench --site <sitio> install-app dgii_encf
bench --site <sitio> migrate
bench --site <sitio> execute dgii_encf.installation.verify_app_installation
bench --site <sitio> execute dgii_encf.dgii_fiscal_reports.ir2_catalog.verify_ir2_catalog_lines
```

La instalación solo distribuye código, esquema y catálogo. No copia mapeos de cuentas, saldos, empresa, año fiscal ni soportes de otro sitio; cada empresa debe crear su propio mapeo y el papel de trabajo.

## Preparación del mapeo

1. Revisa el plan de cuentas con el contador y confirma la actividad, los anexos requeridos y la versión del formulario IR-2 aplicable al ejercicio.
2. En **Reportes Fiscales → IR-2 anual → Mapeo de cuentas IR-2**, crea un encabezado para la empresa y selecciona la versión publicada y el perfil de actividad desde las listas.
3. Al crear o editar una cuenta contable de detalle, abre **Clasificación IR-2**, selecciona el encabezado de la misma empresa y el anexo. Busca la partida por código o descripción en la lista oficial; la aplicación completa el código y la descripción y el servidor vuelve a validar que pertenecen a la versión/anexo seleccionados.
4. Se pueden asociar varias cuentas a la misma partida. Una cuenta solo puede asignarse a una partida por mapeo; si mezcla conceptos que la DGII separa, debe dividirse en subcuentas o analizarse manualmente antes de mapearla. Las cuentas agrupadoras no se aceptan para evitar doble conteo.
5. La tabla de cuentas del encabezado se conserva para mapeos creados con la versión anterior; el papel de trabajo también lee las clasificaciones ingresadas directamente en `Account`. Si ambos lugares clasifican una cuenta de forma distinta, armoniza los datos antes de generar el papel de trabajo; la app no escogerá una clasificación en silencio.
6. El catálogo disponible actualmente corresponde al formulario **IR-2-2026** publicado por DGII el 1 de septiembre de 2026. Las versiones históricas permanecen en sus registros; no se asigna un código de una versión anterior a un mapeo nuevo.
7. Los anexos A (`A1`–`A3`) aceptan cuentas de balance (`Asset`, `Liability`, `Equity`); los anexos B (`B1`–`B4`) aceptan cuentas de resultados (`Income`, `Expense`). Esta comprobación estructural no decide qué anexos aplican al contribuyente.

## Generación y revisión

1. Crea un **Papel de trabajo IR-2 anual**, selecciona empresa, año fiscal, mapeo y, opcionalmente, un libro financiero. Guarda el documento.
2. Pulsa **Actualizar saldos desde el libro mayor**. La acción reemplaza las tablas calculadas con los asientos actuales y registra la fecha/hora de consulta y la revisión del mapeo.
3. Revisa **Totales por partida**, **Detalle de cuentas incluidas** y **Cuentas con saldo sin clasificar**. El contador de cuentas sin clasificar se refiere a cuentas con saldo no cero; resuélvelas o documenta su tratamiento antes de usar el papel para revisión fiscal.
4. Vuelve a cargar los saldos después de contabilizar, cancelar o corregir movimientos, o después de modificar el mapeo. El documento conserva los valores calculados hasta que se actualice explícitamente; la app no los modifica de forma silenciosa.
5. Completa las casillas 34–38 del Anexo D y sus referencias de soporte; al exportar se escriben en las entradas correspondientes del libro y se mantiene la fórmula de D-39.
6. Agrega los demás datos manuales en **Datos manuales por hoja y celda**: nombre de la hoja, referencia de celda, descripción, tipo y valor. La validación exige celdas existentes, vacías, desbloqueadas y sin fórmula; no se permiten duplicados ni sobrescribir celdas pobladas automáticamente.
7. Revisa el libro de Excel y marca la confirmación de campos manuales pendientes. Pulsa **Generar borrador oficial Excel**; se adjunta en privado una copia `.xlsx` de la plantilla agregada, con las fórmulas preservadas y sin macros. Al recalcular el papel o cambiar datos manuales, vuelve a revisar y confirmar. Abre el archivo en Excel para recalcular y completar lo pendiente: es un borrador local, no una declaración completa, certificada o presentada ante DGII/OFV.

## Base contable utilizada

- Los importes se expresan en la moneda base de la empresa y provienen de `GL Entry` contabilizados, no cancelados, del libro financiero seleccionado (o del libro predeterminado si no se selecciona uno).
- Las cuentas de anexos A muestran saldo acumulado hasta el cierre del año fiscal. Las cuentas de anexos B muestran movimientos del período del año fiscal y excluyen asientos `Period Closing Voucher` para evitar que el cierre contable reduzca a cero los resultados.
- Se utiliza el saldo normal del tipo de cuenta: débito menos crédito para activos y gastos; crédito menos débito para pasivos, patrimonio e ingresos. Saldos contrarios conservan signo negativo para facilitar su revisión.
- El reporte no reparte una cuenta entre partidas, no genera ajustes fiscales y no determina si una partida contable es deducible o gravable. La conciliación fiscal debe documentarse fuera de esta primera entrega.

## Costo de venta: Anexo D y B1

- El Anexo D se completa con los importes de soporte del ejercicio: casilla 34 (inventario inicial), 35 (compras locales que forman parte del costo y reportadas en el 606), 36 (importaciones con sus documentos), 37 (ITBIS llevado al costo conforme a la proporcionalidad aplicable) y 38 (inventario final).
- La aplicación calcula la casilla 39 con la fórmula oficial `34 + 35 + 36 + 37 - 38` y presenta el mismo resultado como Anexo B1, casilla 5. No completa automáticamente las casillas de entrada porque los documentos necesarios y la calificación fiscal de las compras/importaciones no se pueden inferir de una cuenta contable.
- Las cuentas ERPNext con `Account Type = Cost of Goods Sold` aparecen en el detalle como referencia contable del Anexo D y se excluyen del mapeo ordinario del Anexo B y del listado genérico de cuentas sin clasificar. Su saldo no se suma al costo fiscal: se muestra para conciliación con el importe D-39. La diferencia se presenta para revisión.
- Completa las casillas 34–38, registra **Soportes y referencias del Anexo D** y marca la confirmación solo después de revisar todos los importes, incluidos los ceros. Así se evita interpretar campos vacíos como montos cero. La aplicación conserva el valor y las referencias en el papel de trabajo, pero no presenta la declaración ni certifica la deducibilidad.

## Referencias oficiales

El catálogo de casillas se extrajo de la hoja de cálculo oficial [IR-2-2026 (modificada el 01/09/2026)](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/ISR/Personas%20Jur%C3%ADdicas/IR-2-2026.zip). Usa siempre la versión y los anexos publicados por la DGII para el ejercicio que se revisa; consulta también el [Instructivo IR-2 y sus anexos](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/isr/ISR%20Persona%20Jurdica/9-Instructivo-IR-2-y-ANEXOS.pdf) y confirma los formularios vigentes en la [sección oficial de ISR para personas jurídicas](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/Paginas/ISR.aspx).