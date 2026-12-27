# Mapeo de cuentas para IR-1

## Alcance

El mapeo IR-1 permite asociar cuentas de detalle de ERPNext con un código y una descripción del anexo IRA o IRB para una empresa y versión/ejercicio indicados. La app ahora ofrece aparte un papel de trabajo que agrupa saldos contables en las casillas del catálogo seleccionado; no calcula la declaración completa ni la liquidación fiscal y no presenta datos en OFV.

La aplicación incluye un catálogo local basado en los formularios descargables de IR-1-2018 y IR-1-2017 publicados por DGII. El selector solo ofrece esas versiones porque son las descargables consultadas que incluyen las partidas contables IRA/IRB; no se debe inferir que sean aplicables al ejercicio actual. Las partidas se cargan desde el catálogo oficial empaquetado con la app y no se editan manualmente en mapeos nuevos. Las listas manuales de mapeos históricos se conservan para no modificar datos ya guardados.

## Clasificación de la identificación fiscal

El mapeo identifica `Company.tax_id`, elimina espacios, guiones y puntos, y utiliza su longitud numérica:

- 11 dígitos: cédula; permite crear mapeo IR-1.
- 9 dígitos: RNC; el mapeo disponible corresponde a IR-2.
- Cualquier otra longitud o carácter no numérico aparte de los separadores admitidos se rechaza.

Este criterio implementa la selección solicitada por longitud del identificador; no consulta el RNC ni determina por sí solo el régimen o la naturaleza jurídica del contribuyente. DGII también contempla personas extranjeras sin cédula con RNC de nueve dígitos, entre otros casos particulares. Confirma la obligación y el formulario aplicable con DGII antes de usarlo en un caso especial.

## Preparación

1. Revisa `Company.tax_id`; conserva los ceros iniciales y usa una cédula de 11 dígitos para el mapeo IR-1.
2. En **Reportes Fiscales → Mapeo de cuentas → Mapeo de cuentas IR-1 (cédula)**, crea un registro para la empresa y selecciona manualmente **Versión del formulario IR-1** (`IR-1-2018` o `IR-1-2017`). La selección carga automáticamente las partidas de IRA e IRB de esa versión en el catálogo disponible.
3. En la tabla **Cuentas y partidas IR-1**, selecciona una cuenta, el anexo y **Partida oficial DGII**. La lista se filtra por versión y anexo; el código y la descripción se rellenan desde el catálogo. También puedes mapear cuentas desde el formulario `Account`: selecciona el mapeo y el anexo, luego busca la **Partida oficial IR-1** por código o descripción. El código y la descripción se completan automáticamente y se validan al guardar. Para cédulas se oculta IR-2; para empresas con RNC se muestra IR-2. Los campos fiscales aparecen después de los campos estándar y no alteran la estructura nativa de ERPNext.
4. Guarda el mapeo para persistir sus cuentas clasificadas. Si haces la clasificación desde `Account`, al guardar la cuenta la aplicación crea o actualiza su fila en el registro IR-1 versionado; quitar el mapeo desde `Account` elimina solo la fila de esa versión. Revisa que cada cuenta corresponda a una sola partida.

El servidor vuelve a validar la longitud de `Company.tax_id`, la pertenencia de las cuentas a la empresa, que sean cuentas de detalle y el tipo contable esperado. En IRA, las casillas de bienes/activos y retenciones admiten cuentas `Asset`; las casillas de deudas admiten `Liability`. En IRB, las casillas de ingreso admiten `Income` y las de gastos `Expense`. Las casillas totalizadoras del catálogo son calculadas y no admiten cuentas mapeadas. El código y la descripción deben coincidir con una partida oficial de la versión elegida y el anexo; la sincronización de instalación consolida duplicados y la verificación rechaza partidas faltantes o repetidas por versión/anexo. Una cuenta solo puede tener una clasificación por mapeo, aunque varias cuentas pueden compartir una partida. Las cuentas de costo de venta son `Expense` y pueden mapearse a la partida IRB que contablemente corresponda, sujeto a la clasificación fiscal confirmada por el usuario.

En las versiones IRA 2017 y 2018 disponibles no hay una casilla específica llamada **Cuentas por cobrar**. La casilla 10, **Créditos hipotecarios**, se refiere a préstamos con garantía hipotecaria otorgados por el contribuyente a sus clientes; no es una clasificación general para saldos comerciales pendientes. La casilla 16, **Otros**, es para bienes no incluidos en las casillas anteriores, pero la documentación consultada no confirma expresamente que corresponda a toda cuenta por cobrar. No agregues una casilla al catálogo ni asignes automáticamente esas cuentas a la 10 o a la 16: confirma el tratamiento aplicable con el profesional contable o la DGII antes de mapearlas.

## Fuentes oficiales y límite de uso

- [Instructivo IR-1 y anexos — DGII](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/isr/ISR%20Persona%20Fsica/Instructivo-ISR-de-Personas-Fisicas-(IR-1)-y-Anexos-(envio).pdf), material informativo publicado en marzo de 2022.
- [Formulario de declaraciones ISR — DGII](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/Paginas/ISR.aspx); verifica allí la versión aplicable al ejercicio que estás preparando.
- [Formulario IR-1-2018 — DGII](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/ISR/Personas%20F%C3%ADsicas/IR-1-2018.zip): catálogo integrado IRA 28 partidas e IRB 67 partidas.
- [Formulario IR-1-2017 — DGII](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/ISR/Personas%20F%C3%ADsicas/IR-1-2017.zip): catálogo integrado IRA 28 partidas e IRB 69 partidas.
- [Registro Nacional de Contribuyentes — DGII](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/rnc/Documents/Revista%20del%20Registro%20Nacional%20de%20Contribuyentes.pdf), información sobre la identificación fiscal y estructura del RNC.

El instructivo disponible describe IR-1 para personas físicas y sucesiones indivisas, e incluye anexos IRA/IRB; su antigüedad y carácter informativo no validan por sí mismos los códigos introducidos. El mapeo sirve como organización interna de cuentas y no constituye una declaración, una opinión de deducibilidad ni una certificación de conformidad DGII.

Para generar e imprimir el papel anual, consulta [`GUIA_IR1_PAPEL_TRABAJO.md`](GUIA_IR1_PAPEL_TRABAJO.md). El papel usa el mapeo guardado y los asientos de `GL Entry`; los valores y las fórmulas necesitan revisión contable.