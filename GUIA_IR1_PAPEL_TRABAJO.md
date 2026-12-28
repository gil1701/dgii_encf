# Papel de trabajo anual IR-1

## Alcance y límites

`DGII IR1 Workpaper` prepara una vista anual de revisión con las casillas, códigos y descripciones del catálogo IR-1 seleccionado para IRA e IRB. Agrupa saldos de `GL Entry` según el mapeo de cuentas guardado y calcula los subtotales expresamente definidos en los formularios integrados IR-1-2017 e IR-1-2018.

No calcula ajustes, deducciones, créditos, impuesto liquidado ni importes que dependen de información externa al libro mayor. Puede crear una copia de trabajo del libro oficial IR-1 instalado, pero no crea ni envía declaraciones a la DGII/OFV y no es una declaración completa o certificada. La presentación usa las partidas descargables DGII integradas en la app; la versión aplicable al ejercicio debe confirmarse por separado.

## Requisitos

- `Company.tax_id` debe ser una cédula de 11 dígitos, admitiendo espacios, puntos y guiones como separadores.
- Debe existir un `DGII IR1 Account Mapping` de la misma empresa con el catálogo IR-1-2017 o IR-1-2018 seleccionado.
- El `Fiscal Year` debe corresponder a esa empresa y cubrir del 1 de enero al 31 de diciembre.
- Las cuentas se asignan a una única casilla. Las cuentas sin saldo no se muestran como pendientes; las cuentas con saldo que no están mapeadas aparecen en un listado de revisión.
- Las casillas totalizadoras se calculan desde el catálogo cuando la fórmula es inequívoca y no se pueden seleccionar como cuentas. El servidor valida el tipo contable esperado de cada cuenta fuente.

## Crear, actualizar e imprimir

1. En **Reportes Fiscales → Mapeo IR-1 por cédula → Mapeo de cuentas IR-1**, selecciona o crea el mapeo y confirma la versión. Mapea cada cuenta de detalle a la partida aprobada por el responsable contable; no asignes cuentas por similitud de nombre.
2. Abre **Reportes Fiscales → Papel de trabajo IR-1 anual** y crea un documento.
3. Selecciona la empresa, su `Fiscal Year` calendario y el mapeo de cuentas de esa empresa. Opcionalmente selecciona un `Finance Book`; si queda vacío, se consultan los asientos del libro predeterminado de ERPNext.
4. Guarda el documento y pulsa **Actualizar saldos desde el libro mayor**. La app consulta asientos contabilizados hasta la fecha final del año y guarda una instantánea: saldos de cierre para IRA, movimientos del ejercicio para IRB, totales por casilla, detalle por cuenta y cuentas con saldo sin clasificar.
5. Revisa las alertas de casillas sin cuentas y cuentas no mapeadas. Cambiar el mapeo o contabilizar asientos después de cargar el papel no actualiza la instantánea: vuelve a pulsar la acción para recalcular y reemplazar las tablas.
6. Usa **Imprimir → DGII IR-1 Papel de Trabajo** para abrir la vista imprimible. Se presenta primero el Anexo B (IRB) y luego el Anexo A (IRA), seguido del detalle contable y las alertas.
7. Para exportar la plantilla oficial, pulsa **Generar borrador oficial Excel**. La app traslada las casillas mapeadas a los anexos, conserva las fórmulas y adjunta el archivo `.xlsx` en privado. Agrega los demás datos en **Datos manuales por hoja y celda** usando los nombres de hoja exactos y referencias de Excel; el servidor solo permite celdas vacías, desbloqueadas y sin fórmula, y bloquea duplicados o celdas ya generadas automáticamente.
8. Marca **Confirmo que revisé los campos manuales y pendientes del formulario** antes de generar. Si hay cuentas con saldo sin clasificar, resuélvelas y vuelve a cargar el papel; al recalcular saldos o cambiar los datos manuales se invalida la confirmación. Abre el `.xlsx` en Excel para verificar el recálculo y completar lo que falte. El archivo es un borrador de revisión, no una declaración presentada ni certificada por DGII.

**Límite de IR-1 2017:** la celda de entrada de la casilla IRB 66 está bloqueada en el libro suministrado. Si el papel muestra cero, esa casilla no se escribe; si muestra un importe distinto de cero, la exportación se detiene para evitar omitirlo. No desbloquees ni cambies la plantilla para forzar la salida: confirma el tratamiento/celda aplicable con el formulario oficial y contabilidad.

## Criterios de saldos y subtotales

- Para cuentas `Asset`, el saldo normal es débitos menos créditos; para `Liability`, créditos menos débitos. Esos saldos se acumulan hasta el cierre anual.
- Para `Income`, el saldo normal del ejercicio es créditos menos débitos; para `Expense`, débitos menos créditos. Se excluyen asientos del `Period Closing Voucher`.
- Las casillas totalizadoras de IRA y los totales/subtotales de IRB se calculan con las fórmulas publicadas en el catálogo/formularios integrados 2017/2018. IRA 28 es la suma de las casillas 22–27. En devoluciones/descuentos y existencia final, el papel normaliza el saldo contra-ingreso/crédito a importe positivo para aplicar la resta; el detalle por cuenta conserva el saldo firmado.
- Una casilla sin cuenta mapeada queda en blanco en la vista; no significa que DGII acepte declarar cero ni que la partida no aplique.
- El papel conserva moneda base de la empresa y usa los importes base contabilizados en el libro. Revisa diferencias de moneda, cierres, reclasificaciones y ajustes fiscales con contabilidad.

## Versiones y fuentes

- El catálogo `IR-1-2018` contiene 28 partidas IRA y 67 IRB; el catálogo `IR-1-2017` contiene 28 IRA y 69 IRB. Ambos provienen de los formularios descargables enlazados en [`GUIA_IR1_MAPEO_CUENTAS.md`](GUIA_IR1_MAPEO_CUENTAS.md).
- La página oficial de [formularios ISR DGII](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/Paginas/ISR.aspx) debe revisarse para identificar publicaciones actuales.
- El [Instructivo IR-1 y anexos](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/isr/ISR%20Persona%20Fsica/Instructivo-ISR-de-Personas-Fisicas-(IR-1)-y-Anexos-(envio).pdf) es material informativo, no confirma por sí solo qué versión se debe usar en un ejercicio o caso concreto.

El formato impreso es una herramienta interna de revisión, no una confirmación de cumplimiento ni una declaración fiscal completa. Contrasta cada casilla y el tratamiento de la persona con la orientación vigente de DGII y contabilidad.