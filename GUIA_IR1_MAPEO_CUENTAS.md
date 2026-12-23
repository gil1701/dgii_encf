# Mapeo de cuentas para IR-1

## Alcance

El mapeo IR-1 permite asociar cuentas de detalle de ERPNext con un código y una descripción del anexo IRA o IRB para una empresa y versión/ejercicio indicados. Es una configuración contable interna: no consulta saldos, no calcula la declaración, no genera un formulario/PDF/TXT para la DGII y no presenta datos en OFV.

La aplicación no distribuye un catálogo estructurado de partidas IR-1. Por eso el usuario debe confirmar la versión y transcribir el código y descripción desde el formulario/anexo vigente aplicable; no se reutilizan casillas del IR-2 ni se presentan opciones manuales como catálogo oficial.

## Clasificación de la identificación fiscal

El mapeo identifica `Company.tax_id`, elimina espacios, guiones y puntos, y utiliza su longitud numérica:

- 11 dígitos: cédula; permite crear mapeo IR-1.
- 9 dígitos: RNC; el mapeo disponible corresponde a IR-2.
- Cualquier otra longitud o carácter no numérico aparte de los separadores admitidos se rechaza.

Este criterio implementa la selección solicitada por longitud del identificador; no consulta el RNC ni determina por sí solo el régimen o la naturaleza jurídica del contribuyente. DGII también contempla personas extranjeras sin cédula con RNC de nueve dígitos, entre otros casos particulares. Confirma la obligación y el formulario aplicable con DGII antes de usarlo en un caso especial.

## Preparación

1. Revisa `Company.tax_id`; conserva los ceros iniciales y usa una cédula de 11 dígitos para el mapeo IR-1.
2. En **Reportes Fiscales → Mapeo IR-1 por cédula → Mapeo de cuentas IR-1**, crea un registro para la empresa y consigna la versión o ejercicio que hayas confirmado.
3. En las filas, selecciona cuentas de detalle de esa empresa, indica IRA o IRB y completa el código y descripción de la partida según el formulario/anexo confirmado.
4. Guarda el mapeo y revisa que cada cuenta corresponda a un solo anexo y partida.

El servidor vuelve a validar la longitud de `Company.tax_id`, la pertenencia de las cuentas a la empresa, que sean cuentas de detalle y que el tipo contable sea compatible: IRA acepta `Asset`, `Liability` o `Equity`; IRB acepta `Income` o `Expense`. Las cuentas de costo de venta son `Expense` y pueden mapearse a IRB, sujeto a la clasificación fiscal confirmada por el usuario. No se permite asignar una cuenta a más de una partida dentro del mismo mapeo.

## Fuentes oficiales y límite de uso

- [Instructivo IR-1 y anexos — DGII](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/isr/ISR%20Persona%20Fsica/Instructivo-ISR-de-Personas-Fisicas-(IR-1)-y-Anexos-(envio).pdf), material informativo publicado en marzo de 2022.
- [Formulario de declaraciones ISR — DGII](https://dgii.gov.do/herramientas/formularios/formularioDeclaraciones/Paginas/ISR.aspx); verifica allí la versión vigente para el ejercicio que estás preparando.
- [Registro Nacional de Contribuyentes — DGII](https://dgii.gov.do/publicacionesOficiales/bibliotecaVirtual/contribuyentes/rnc/Documents/Revista%20del%20Registro%20Nacional%20de%20Contribuyentes.pdf), información sobre la identificación fiscal y estructura del RNC.

El instructivo disponible describe IR-1 para personas físicas y sucesiones indivisas, e incluye anexos IRA/IRB; su antigüedad y carácter informativo no validan por sí mismos los códigos introducidos. El mapeo sirve como organización interna de cuentas y no constituye una declaración, una opinión de deducibilidad ni una certificación de conformidad DGII.