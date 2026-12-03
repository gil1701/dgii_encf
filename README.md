# DGII e-CF para ERPNext

App Frappe/ERPNext para asignar e-NCF autorizados, generar y firmar e-CF desde documentos de ventas, compras y gastos, y conectar con los servicios DGII configurados por empresa. Incluye flujos automáticos de emisión desde `Sales Invoice`, soporte XML para impuestos adicionales y simuladores locales para pruebas de integración.

## Funcionalidad incluida

- DocType `ECF Document`, vinculado con un `Sales Invoice`, `Purchase Invoice` o `ECF Minor Expense` enviado, según el tipo de comprobante.
- Registro del tipo y e-NCF recibido del proveedor en `Purchase Invoice`, con validación de formato, coincidencia de tipo y duplicados por proveedor; muestra como solo lectura el monto total y el ITBIS extraídos del XML recibido y verifica que coincidan con la factura antes de contabilizarla. No consume secuencias propias ni transmite la factura de compra a DGII.
- Campo en `Supplier` para identificar proveedores no registrados en DGII; permite no capturar un e-NCF recibido cuando el proveedor informal no lo emite.
- Generación y firma automática del e-CF al enviar una `Sales Invoice` con tipo DGII seleccionado y una secuencia autorizada configurada; su transmisión y consulta se procesan en segundo plano cuando la configuración lo permite, incluso si la factura se creó desde POSNext u otra integración que envíe el DocType estándar.
- Control local del rango e-NCF, vencimiento, agotamiento, rangos solapados y reserva transaccional para no asignar números duplicados ante envíos concurrentes.
- Generación de estructura XML e-CF v1.0 para los tipos 31, 32, 33, 34, 41, 43, 44, 45, 46 y 47, con mapeos base para notas, compras/retenciones, gastos menores, exportaciones y pagos al exterior.
- Firma XMLDSig RSA-SHA256 desde certificado PKCS#12, validación criptográfica y XSD, almacenamiento privado y rechazo de líneas/impuestos cuyos totales no coincidan con ERPNext. Los impuestos adicionales DGII se representan para los tipos 31, 32, 33, 34 y 45, con códigos `001`–`039`, distribución por artículo y clasificación de otros impuestos/ISC específico/ISC ad valorem.
- Para e-CF 32 en DOP con total estrictamente menor a RD$250,000, conserva el e-CF firmado y genera/envía el RFCE firmado; desde RD$250,000 envía el e-CF completo. La respuesta RFCE es sincrónica y no trae `TrackId`; se puede consultar por RNC emisor, e-NCF y código de seguridad. La entrega del XML completo al cliente no es automática.
- Cliente de semilla/token y envío multipart: el e-CF completo recibe `TrackId` y se consulta por ese identificador; los e-CF recibidos consultan `ConsultaEstado` por RNC, e-NCF y código de seguridad, guardando el estado y la respuesta DGII. La recepción RFCE entrega estado y `secuenciaUtilizada` de forma síncrona.
- Aprobación comercial opcional de e-CF recibidos: genera y firma ACECF únicamente después de consultar en línea un estado aceptado, lo envía por separado a DGII y al proveedor, conserva respuestas/ARECF y permite reintentar manualmente el mismo archivo ante fallos definidos; los envíos inciertos requieren confirmación explícita después de verificar con el destinatario.
- Simulador explícito de e-CF 31 para TesteCF: crea datos y e-NCF aleatorios, firma con el certificado de la empresa emisora, consulta DGII y solo después de aceptación entrega el XML al endpoint entrante local.
- DocType `ECF Settings` con URLs de servicios y certificado por empresa; `compose.isolated.yaml` añade simuladores de DGII saliente (`8082`) y proveedor entrante local (`8083`).
- Interruptor por empresa para pausar/reactivar la lógica de facturación electrónica desde `ECF Settings`, manteniendo el flujo normal de ERPNext y protegiendo los comprobantes, facturas vinculadas, configuración y secuencias existentes.
- Servicios entrantes Emisor/Receptor para semilla, autenticación, recepción de e-CF y aprobación comercial; guardan XML privados y responden con ARECF firmado. El e-CF entrante se asocia por RNC al proveedor, y se puede preparar una factura de compra en borrador para revisión.
- Registro de tipo de e-CF, e-NCF, comprador, fecha, moneda, monto, estado DGII, `TrackId` y respuesta.
- Los tipos 31/32/33/34/44/45/46 parten de `Sales Invoice`; el 41/47 de `Purchase Invoice` (sin sustituir los campos del e-CF recibido del proveedor), y el 43 de un DocType propio `ECF Minor Expense` que no requiere instalar HRMS.
- Al confirmar un `ECF Minor Expense`, se crea y enlaza un `Journal Entry`: cada renglón debita una cuenta de gasto y centro de costo, y el total acredita la cuenta de contrapartida (caja, banco o pasivo) seleccionada. Al cancelar el gasto se cancela el asiento; esto no anula ni cancela ante DGII el e-CF tipo 43.
- Validación estructural de e-NCF y privacidad del archivo XML adjunto.
- Formatos instalables **DGII e-CF RI** y **DGII e-CF recibido RI** con los datos del XML firmado, detalle, bases e impuestos, referencias, código de seguridad y QR DGII de 22 × 22 mm; se habilitan cuando el estado consultado es aceptado o aceptado condicional.
- Eliminación local de e-CF recibidos solo antes de registrar una decisión comercial o iniciar envíos; se desvinculan facturas de compra en borrador, pero no se cancela el comprobante ante DGII.
- Interfaz y navegación de la app traducidas al español, manteniendo los nombres técnicos de DocTypes y rutas de Frappe.
- Control de permisos por roles de cuentas y seguimiento de cambios del documento.

## Instalación en un bench

La app se instala una vez por sitio Frappe; el código queda compartido por los sitios del mismo bench, pero DocTypes, campos y datos se instalan en cada base de datos de sitio. Si aún no tienes el código dentro del bench, desde la raíz de `frappe-bench` obtén la app desde el repositorio o copia la carpeta `dgii_encf` a `apps/dgii_encf`; luego instala en el sitio destino:

```powershell
bench get-app <URL_DEL_REPOSITORIO>
bench --site <sitio> install-app dgii_encf
bench --site <sitio> migrate
bench build --app dgii_encf
```

`bench get-app` es necesario solo si el código aún no está en ese bench. `install-app` sincroniza los DocTypes y carga los `Custom Field` incluidos en los fixtures; `migrate` vuelve a sincronizar sus definiciones y fixtures tras actualizaciones. Entre ellos están los códigos de impuesto en las filas de impuestos y los campos de referencia en las líneas de `Sales Invoice`/`Purchase Invoice`. Así, al instalar `dgii_encf` en un sitio con ERPNext, los campos quedan disponibles en sus formularios estándar; no se necesita crearlos manualmente. `bench build --app dgii_encf` compila los recursos del escritorio y los scripts de interfaz. El mosaico **DGII** abre la lista de `ECF Settings` mediante la ruta `desk/dgii_encf/ecf-settings/view/list`. La app requiere ERPNext instalado en el bench y sus dependencias Python se declaran en `setup.py`.

Al instalarla, quedan disponibles las funciones incluidas en esta app —generación y validación de e-CF, secuencias, notas, compras, servicios entrantes, consulta y aprobación comercial— y los scripts de interfaz. No se copian datos de otro sitio ni se crean rangos fiscales ficticios. Para habilitar una empresa, configura por separado:

#### Qué se replica al instalar `dgii_encf` en otro sitio

El código de esta app incluye y versiona los DocTypes `ECF Document`, `ECF Received Document`, `ECF Sequence`, `ECF Settings` y `ECF Minor Expense` (incluido su detalle), el espacio de trabajo en español, permisos por rol definidos en los DocTypes, campos personalizados, formatos RI, traducciones, esquemas XSD, hooks de ventas/compras/gastos y la consulta programada de estados pendientes. `after_install` y `after_migrate` crean el usuario técnico entrante sin roles y aseguran ambos formatos de impresión. Por ello, instala la app desde su repositorio/paquete y ejecuta la migración en cada base de datos de sitio; no copies manualmente los DocTypes ni crees esos campos y formatos en Desk.

La instalación del código **no clona el estado ni los datos del sitio de prueba**. Para cada sitio/empresa configura `ECF Settings`, los rangos autorizados y los datos contables/fiscales propios. Certificados privados, contraseñas, tokens, huellas autorizadas, URLs privadas de proveedores, `Company.tax_id`, proveedores, artículos, plantillas de impuestos y cualquier secuencia real deben cargarse o validarse en el destino; no se distribuyen en fixtures ni se inventan durante la instalación. Conserva respaldos y verifica credenciales, ambiente y autorización de cada secuencia antes de emitir.

El flujo base de emisión de `Sales Invoice` vive en `dgii_encf` y se ejecuta también cuando POSNext u otra integración somete el DocType estándar. La experiencia propia de POSNext —captura de tipo e-CF/RNC en su checkout Vue, consulta del padrón DGII local, devoluciones e-CF 34, pausa global por empresa y datos/QR del recibo POS— está versionada en la app complementaria `pos_next`. Para recibir la implementación completa deben desplegarse ambas apps compatibles; `dgii_encf` mantiene POSNext como dependencia opcional para que los sitios ERPNext sin POS puedan instalarla.

El código POSNext debe proceder del repositorio/branch personalizado que contiene esas funciones; no basta con instalar una versión estándar que no las incluya. Mantén ambos checkouts en las revisiones aprobadas y en `apps/dgii_encf` y `apps/pos_next`; el script coordinado comprueba que la API e-CF de POSNext está disponible, migra y compila las dos apps y ejecuta las pruebas Python/JavaScript relacionadas. Para reproducir un despliegue, registra las revisiones de ambos repositorios en el proceso de publicación. No copia los datos del sitio de prueba: certificados, claves, URLs privadas, configuración de empresa y secuencias autorizadas se preparan en cada destino.

Desde la raíz del bench, con ERPNext ya instalado y las dos apps presentes, ejecuta el modo `install` para un sitio nuevo o `update` para un sitio existente (este último crea respaldo de base y archivos antes de migrar):

```bash
bash apps/dgii_encf/scripts/deploy_pos_next_integration.sh <sitio> install
bash apps/dgii_encf/scripts/deploy_pos_next_integration.sh <sitio> update
```

Para validar sin migrar, compilar ni reiniciar servicios, usa el modo `verify`. El script no reinicia workers ni servicios, ya que el procedimiento depende de la infraestructura; hazlo después del despliegue. Instala/actualiza el código POSNext desde la revisión compatible por separado antes de ejecutar el script. Los modos `install` y `update` necesitan el runtime Node requerido por Frappe 16 (Node 24 o superior) y las dependencias de pruebas de `apps/pos_next/POS` disponibles.

1. Crea `ECF Settings` para la empresa; configura el tipo de ingresos, la forma de pago predeterminada y, cuando haga falta, la dirección fiscal.
2. Carga en `ECF Sequence` únicamente un rango **realmente autorizado por DGII**, su vencimiento y el tipo que vayas a probar.
3. En cada `Item`, elige el indicador fiscal 1 (18%), 2 (16%), 3 (0%) o 4 (exento) que coincida con sus impuestos en ERPNext. En e-CF 41, la app genera el indicador de retención `1` e incluye `MontoITBISRetenido` en cada línea y `TotalITBISRetenido` en la cabecera, ambos como `0.00` cuando la retención no aplique. Si la operación sí está sujeta a retención, registra el monto fiscal correcto; no asumas que una compra de bienes está exenta de retención por ser mercancía. Para e-CF 47, completa el indicador por línea y el ISR retenido, incluso si es `0.00`.
4. En `ECF Settings`, selecciona `TesteCF`, `CerteCF` o `eCF`: las rutas oficiales para semilla, validación, recepción e-CF/RFCE, consulta y aprobación comercial se completan automáticamente al cambiar el ambiente y también al guardar. Para `eCF` se exige confirmar producción y usar HTTPS.
5. Si vas a firmar, adjunta el certificado `.p12`/`.pfx` exportado con su clave privada y escribe la contraseña exacta de exportación en `ECF Settings`; el archivo se guarda privado y la contraseña usa el campo cifrado `Password` de Frappe. Un `.cer`/`.crt` sin clave privada no sirve para firmar.

En `ECF Settings`, el botón **Pausar facturación electrónica** detiene para esa empresa la creación/reserva de nuevos e-CF, su firma y transmisión, así como las acciones de recepción y aprobación comercial. Las facturas siguen el flujo normal de ERPNext sin generar un comprobante; pausar no desinstala la app ni elimina sus campos. No se permite borrar facturas de venta/compra, `ECF Document`, `ECF Sequence` ni `ECF Settings`; la impresión y consulta histórica de comprobantes aceptados se conserva. Al pulsar **Activar facturación electrónica**, se reanuda el flujo usando `next_number` de cada secuencia existente, sin reiniciar rangos ni reutilizar números. No se permite pausar mientras un envío DGII está en curso; espera el resultado antes de cambiar el estado.

#### Impuestos adicionales DGII en ERPNext

Los campos de captura se instalan con la app mediante fixtures: **Código de impuesto adicional DGII** en las filas de impuestos de venta/compra, y los datos de referencia en las líneas de artículos de ambas facturas. Para una factura de venta, agrega una fila en **Impuestos**, asigna su código `001`–`039` y tasa, y verifica que ERPNext genere el desglose por artículo (`item_wise_tax_detail`); las asignaciones deben sumar el monto de esa fila, con una tolerancia máxima de RD$0.02. La app no deduce la asignación por artículo ni considera que `total_taxes_and_charges` sea sinónimo de ITBIS.

El selector muestra el código junto con la descripción de la Tabla I oficial DGII. Por ejemplo, **Propina legal (10%)** usa `001`; `004` es el ISC de **servicios de telecomunicaciones (10%)**, no un código genérico para cualquier impuesto del 10%. Para ISC de productos, elige el código que corresponda al bien y al método de cálculo: `006`–`022` es ISC específico y `023`–`039` ISC ad valorem. La tasa por sí sola no determina el código. Los montos específicos para alcohol y cigarrillos pueden variar por período y deben verificarse con DGII.

Los códigos `001`–`005` se serializan como otros impuestos, `006`–`022` como ISC específico y `023`–`039` como ISC ad valorem. Para ISC específico, informa en cada línea la cantidad de referencia y el código de unidad DGII (`1`–`62`); en los códigos `006`–`018` también informa los grados de alcohol. Cantidad/unidad de referencia, subcantidad/unidad de subcantidad, grados de alcohol y precio unitario de referencia se guardan en los campos DGII de la línea y se incluyen en el XML cuando aplican. Los códigos de impuestos se agregan en `TablaImpuestoAdicional` y sus importes/desgloses en `Encabezado/Totales/ImpuestosAdicionales`; el ITBIS conserva su validación separada.

La generación admite cargos adicionales para e-CF `31`, `32`, `33`, `34` y `45`. Para tipos sin soporte de esos cargos —incluidos `41`, `43`, `44`, `46` y `47`— un importe adicional no representable detiene la generación; no se elimina ni se omite silenciosamente. El RFCE tipo 32 conserva montos y códigos, pero omite la tasa adicional que su XSD no admite. La captura de estos campos en `Purchase Invoice` no significa que el XML de tipo 41/47 admita impuestos adicionales.

En un sitio que ya tiene instalada la app y al que se agrega otra empresa, **no vuelvas a instalarla**: crea y configura un `ECF Settings` y sus secuencias autorizadas para esa nueva `Company`. Certificados, contraseñas, huellas de remitentes, endpoints privados y rangos autorizados siempre deben cargarse en el sitio destino; no se incluyen en el código ni en los fixtures.

Al enviar una `Sales Invoice` con tipo 31/32/33/34/44/45/46, una `Purchase Invoice` con **Tipo de e-CF a generar** 41/47 o un `ECF Minor Expense` tipo 43, se reserva el siguiente número de la secuencia autorizada y se crea un `ECF Document`. En `Sales Invoice`, incluidos los documentos creados por POSNext u otra integración que someta el DocType estándar, el hook genera y firma el XML durante la confirmación y encola el envío a DGII después del commit si están configurados los datos requeridos. Para respuestas con `TrackId`, la app consulta y guarda el estado; un proceso programado vuelve a consultar documentos aún pendientes. Al quedar **Aceptado** o **Aceptado condicional**, el estado y la representación impresa se muestran desde la misma factura de venta. Para e-CF 32 en DOP por debajo de RD$250,000 se usa el envío RFCE síncrono y la consulta no depende de `TrackId`.

Las facturas de compra y los gastos menores reservan su secuencia y crean el `ECF Document`, pero no se incluyen en este envío automático de ventas. En `ECF Document` siguen disponibles las acciones **Generar XML**, **Firmar XML**, **Enviar a DGII** y **Consultar estado DGII**, además de procesos masivos en su lista. El reintento desde una factura de venta solo se permite ante un fallo de red confirmado antes de transmitir; aceptaciones, rechazos, respuestas DGII y resultados inciertos no se reenvían automáticamente. La generación solo admite DOP y falla de forma segura si los datos fiscales no concuerdan.

En la lista `ECF Document` hay tres procesos masivos en segundo plano: **Firmar y enviar e-CF pendientes** (XML generado aún sin firma), **Enviar e-CF firmados pendientes** y **Firmar e-CF sin enviar**. Procesan todos los documentos elegibles del sitio, requieren confirmación y permiso de escritura. Un envío solo se puede iniciar si nunca se ha intentado o si se comprobó que la conexión falló antes de transmitir el e-CF (`Fallo de red`). Envíos en curso, enviados, aceptados, rechazados, errores devueltos por DGII y resultados inciertos no se vuelven a transmitir; una interrupción durante el POST requiere consultar/verificar primero con DGII.

### Representación impresa (RI)

Los formatos **DGII e-CF RI** y **DGII e-CF recibido RI** se instalan como fixtures. Para emitidos, la impresión está disponible desde **ECF Document** y, una vez aceptado, desde la propia `Sales Invoice`; usa los datos del XML firmado y vuelve a comprobar firma, esquema, tipo, e-NCF, comprador y emisor. Incluye detalle, bases e impuestos (incluidos los adicionales), referencias de notas y formas de pago. El QR usa el ambiente guardado en el e-CF al transmitirlo: para e-CF 32 en DOP por debajo de RD$250,000 utiliza la consulta de timbre RFCE, y en los demás casos la consulta normal DGII. Se muestra el código de seguridad y la fecha de firma junto al QR. La matriz empieza en versión 8; si el enlace oficial completo excede su capacidad, el generador aumenta la versión sin recortar ni cambiar los parámetros. El área impresa es de 22 × 22 mm con margen blanco de 3 mm, a 20 mm del borde inferior izquierdo; QR, código y fecha se repiten al paginar.

La aceptación en `TesteCF` o `CerteCF` no tiene validez fiscal; la impresión muestra una advertencia visible para esos ambientes. Un sitio en `Local/Personalizado` no puede generar un QR DGII oficial. En comprobantes históricos sin el ambiente guardado, consulta de nuevo su estado con el ambiente original para registrar el dato antes de imprimir. La RI se basa en los campos del e-CF de la app; contrasta siempre el documento con la operación real y las reglas de la Norma General 06-2018/Decreto 254-06 antes de entregarlo. Referencias: `DGII/Informe y Descripción Técnica/Informe Técnico e-CF v1.0.pdf`, apartados 17.2.1–17.2.3; y `DGII/Formatos XML/Formato Comprobante Fiscal Electrónico (e-CF) V1.0.pdf`, Tabla IV de unidades de medida. La guía técnica indica versión 8; el crecimiento del QR para enlaces largos evita truncarlos, pero conviene confirmar con DGII la aceptación de versiones mayores antes de usar RI en producción.

Al cancelar y enmendar un documento fuente antes de firmar o transmitir su e-CF, la app conserva el e-NCF reservado y mueve el registro `ECF Document` a la factura rectificada, descartando el XML sin firma para regenerarlo con los datos corregidos. Si el e-CF anterior ya fue firmado, enviado o tiene estado incierto, la app bloquea la rectificación automática para evitar reutilizar un número fiscal comprometido; resuelve ese comprobante con el procedimiento correspondiente de DGII.

Para tipos 33/34, crea la nota desde la factura original cuando sea posible, selecciona el tipo de e-CF correspondiente y revisa el campo **e-CF modificado** que se completa desde `return_against` si la factura original ya tiene un `ECF Document`. En **Código de modificación** elige la opción descriptiva: para la Nota de Crédito 34, `1` anula el NCF (anulación total), `2` corrige el texto sin cambiar montos o `3` corrige montos (por ejemplo, devolución, descuento o bonificación); para la Nota de Débito 33 solo se admite `3`, para aumentar el monto por costos o gastos posteriores. Completa además **Detalle de la razón de modificación** con una explicación concreta de hasta 90 caracteres; ese texto se envía como `RazonModificacion`. Si el comprobante original no está en la app, ingresa manualmente su e-NCF/NCF y fecha; para una nota de crédito 34 también hace falta su total original. El XML incluye el NCF/e-CF y la fecha afectados en `InformacionReferencia`; en e-CF 34 se comprueba que el importe de esa nota no supere el total original y que `IndicadorNotaCredito` coincida con la antigüedad: `0` hasta 30 días calendario inclusive y `1` después de 30 días. Para notas con indicador `1`, DGII especifica que no procede rebajar el ITBIS; el XML conserva el importe de ITBIS declarado en la nota y el indicador comunica ese tratamiento. Esta validación fiscal no calcula ni ejecuta un reembolso financiero al cliente. La app no acumula las notas anteriores para limitar el saldo/crédito total emitido sobre un mismo comprobante. En e-CF 41, el indicador obligatorio se completa como `1` y los montos de ITBIS retenido se incluyen en cada línea y en el total, con `0.00` cuando no apliquen. Para 47, completa el indicador por línea y el ISR retenido. Para 46, completa país de destino y los datos de embarque disponibles. Para tipo 43, crea un `ECF Minor Expense`, agrega conceptos y montos exentos y envíalo. Estos mapeos ayudan a preparar pruebas, pero las reglas tributarias de cada operación y los datos del emisor deben confirmarse con DGII antes de usarlos.

En la ficha `Supplier`, marca **Proveedor no registrado en DGII** para un proveedor informal que no emite e-CF. Para ese proveedor se puede enviar `Purchase Invoice` sin llenar **e-NCF del proveedor**; para los demás, si capturas **Tipo de e-CF del proveedor**, debes indicar también su e-NCF. La opción **Tipo de e-CF a generar (DGII) = 41** solo se admite para un proveedor marcado como no registrado: el 41 es el comprobante que emite tu empresa y consume su propia secuencia; no es el e-NCF que debe entregar el proveedor. Aun así, el XML 41 requiere que el proveedor tenga nombre y una cédula/RNC de 11/9 dígitos conforme al XSD. El endpoint entrante valida firma, certificado autorizado, XSD, RNC comprador y duplicados, guarda el XML/ARECF privados e identifica al proveedor por su RNC si existe una coincidencia única. En `ECF Received Document`, usa **Preparar factura de compra** para abrir una `Purchase Invoice` en borrador; agrega/revisa manualmente artículos, impuestos y montos antes de contabilizar. El formulario muestra junto al vínculo al e-CF el total y el ITBIS del XML, como campos de solo lectura. Antes de contabilizar, el total de la factura (`grand_total`) y el ITBIS calculado deben coincidir con el comprobante a dos decimales; el sistema no importa automáticamente sus líneas ni contabiliza la operación. El acuse ARECF confirma recepción técnica, no aceptación fiscal/comercial ni crea una factura automáticamente.

Después de consultar DGII y obtener **Aceptado** o **Aceptado condicional**, se habilita **Imprimir → Representación impresa** en `ECF Received Document`; el formato `DGII e-CF recibido RI` incluye las líneas extraídas del XML firmado y el QR correspondiente al ambiente guardado. Para `ECF Document` se usa el formato `DGII e-CF RI`.

Una factura de compra ya vinculada puede editarse conservando el e-CF recibido; al rectificar una factura cancelada, el vínculo se puede asociar a la factura rectificativa verificada. La misma factura no se considera un duplicado de sí misma, pero se mantiene bloqueada la asociación del e-NCF a una compra independiente.

Si el recibido aún no tiene decisión comercial ni intento de envío, puede eliminarse del registro local. Si está asociado a una factura de compra, esta debe seguir en borrador para que el borrado la desvincule; no se elimina ni cancela el XML ante DGII. No es posible eliminar el documento después de registrar una decisión o comenzar su transmisión.

### Crear una nota de débito electrónica (e-CF 33)

Desde una `Sales Invoice` enviada con e-NCF asociado, abre **Crear → Nota de débito electrónica (e-CF 33)**. Se abrirá un borrador de nota con los artículos y servicios originales para editar cantidades o tarifas, quitar líneas o agregar otras; el borrador no copia pagos ni actualiza inventario. Al enviar la nota, se reserva una secuencia tipo 33 y `return_against` conserva el enlace a la factura original para que la app relacione su `ECF Document` y complete la referencia DGII; luego revisa el código de modificación 3 y el motivo antes de generar, firmar y enviar el XML.

## Prueba aislada con Docker

`compose.isolated.yaml` prepara un stack separado del Compose existente: construye `dgii-encf-isolated:16` desde la imagen local `custom:16`, publica el frontend en `8081`, el simulador DGII saliente en `8082` y el simulador local de proveedor entrante en `8083`; crea volúmenes y red propios. Backend y frontend sirven los assets compilados dentro de la misma imagen; no montan un volumen persistente de assets que pueda conservar hashes de una compilación anterior. Se conservan los volúmenes propios de sitios, base de datos y simuladores, sin reutilizar los del stack compartido. El sitio de prueba se crea vacío; no se copian datos de producción.

Desde la raíz del proyecto, crea `.env.isolated` a partir de la plantilla y cambia la contraseña de MariaDB por una única y fuerte. El archivo está excluido de Git:

```powershell
Copy-Item .env.isolated.example .env.isolated
```

Inicia el stack y crea el sitio de prueba `dgii.local` con ERPNext y la app:

```powershell
docker compose --env-file .env.isolated -f compose.isolated.yaml up --detach --build
$testEnv = Get-Content .env.isolated | ConvertFrom-StringData
$adminPassword = [guid]::NewGuid().ToString('N')
docker compose --env-file .env.isolated -f compose.isolated.yaml exec backend bench new-site dgii.local --db-host db --db-port 3306 --admin-password $adminPassword --mariadb-root-password $testEnv.DGII_TEST_DB_ROOT_PASSWORD --install-app erpnext
docker compose --env-file .env.isolated -f compose.isolated.yaml exec backend bench --site dgii.local install-app dgii_encf
Write-Output "Sitio: http://dgii.local:8081 | Usuario: Administrator | Contraseña: $adminPassword"
```

Al aplicar cambios posteriores a una instalación, reconstruye solo el Compose aislado y migra el sitio de prueba:

```powershell
docker compose --env-file .env.isolated -f compose.isolated.yaml up --detach --build
docker compose --env-file .env.isolated -f compose.isolated.yaml exec backend bench --site dgii.local migrate
```

`Dockerfile` conserva `custom:16` como imagen base y obtiene las versiones actuales de las aplicaciones desde sus ramas de Frappe 16 (Telephony usa `develop` y Price Lookup `master`). Para refrescar esas fuentes, respalda primero el sitio y reconstruye solo la imagen aislada sin caché; el tag `custom:16` no se modifica:

```powershell
docker compose --env-file .env.isolated -f compose.isolated.yaml exec backend bench --site dgii.local backup --with-files
docker compose --env-file .env.isolated -f compose.isolated.yaml build --no-cache backend
docker compose --env-file .env.isolated -f compose.isolated.yaml up --detach --no-build
docker compose --env-file .env.isolated -f compose.isolated.yaml exec backend bench --site dgii.local migrate
```

Los puertos del frontend y simuladores se pueden cambiar en `.env.isolated`. Comprueba los simuladores en `http://127.0.0.1:8082/health` y `http://127.0.0.1:8083/health`.

### Probar recepción como si fueras un proveedor

El simulador de proveedor local resuelve la prueba de recepción sin servicios DGII: crea una identidad autofirmada exclusiva de pruebas, solicita una semilla nueva a `dgii.local`, la firma, obtiene un Bearer real del endpoint local y entrega un e-CF 31 sintético firmado. El simulador no muestra ni guarda el Bearer; el receptor lo almacena temporalmente en Redis según su TTL. Las comprobaciones de firma, certificado autorizado, XSD, RNC comprador y firma del ARECF permanecen activas.

1. En `ECF Settings` de la empresa receptora, confirma que **Certificado** y **Contraseña** estén configurados para firmar el ARECF; **Exigir Bearer Token en servicios entrantes** debe estar activado.
2. Consulta la identidad de prueba:

```powershell
$provider = Invoke-RestMethod 'http://127.0.0.1:8083/identity'
$provider
```

3. En **Certificados de remitentes autorizados** de esos mismos `ECF Settings`, añade una línea con `huella_sha256|rnc_emisor`, usando los valores que devuelve `/identity` (por defecto, el RNC de prueba es `00112226261`). Guarda los ajustes. Esto autoriza solo el certificado sintético persistido en el volumen aislado del simulador.
4. Envía el e-CF de prueba usando el RNC/cédula fiscal de la empresa receptora:

```powershell
$companyRnc = '00112226261' # Reemplázalo por Company.tax_id de la empresa receptora
$body = @{ rnc_comprador = $companyRnc } | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8083/send' -Method Post -ContentType 'application/json' -Body $body
```

Un `estado_arecf` igual a `0` confirma que el endpoint local recibió técnicamente el documento; abre `ECF Received Document` para revisar el registro. Si el proveedor simulado se reinicia con una identidad nueva, consulta `/identity` otra vez y actualiza la huella autorizada. El certificado, el e-NCF y la factura generados son ficticios: este flujo no simula aceptación DGII ni tiene validez fiscal. El puerto del simulador se publica únicamente en `127.0.0.1`; no lo expongas mediante Cloudflare Tunnel ni lo uses en producción.

### Probar contra el ambiente oficial TesteCF

`TesteCF` es el ambiente oficial DGII de pre-certificación; no es el simulador local. Desde `ECF Settings`, selecciona `TesteCF` y guarda: las rutas oficiales de semilla, validación, recepción e-CF/RFCE, consulta y aprobación comercial se completan automáticamente. La *Descripción Técnica Servicios DGII* distingue los servicios: para e-CF completo, la raíz de recepción es `https://ecf.dgii.gov.do/testecf/recepcion` (pág. 13); para RFCE, la raíz es `https://fc.dgii.gov.do/testecf/recepcionfc/` y la URL de solicitud completa es `https://fc.dgii.gov.do/testecf/recepcionfc/api/recepcion/ecf` (págs. 16–17). Por tanto, `https://fc.dgii.gov.do/testecf/recepcion` no es la URL completa RFCE. La app configura automáticamente la URL RFCE completa al guardar o al pulsar **Volver a cargar endpoints oficiales**.

Adjunta el certificado y su contraseña autorizados para las pruebas, guarda `ECF Settings` y pulsa **Probar autenticación**. El token Bearer se guarda cifrado mediante el campo `Password` de Frappe; la expiración y los demás datos de autenticación se muestran en el formulario sin revelar el token. La app reutiliza el token mientras no esté próximo a expirar y obtiene uno nuevo cuando hace falta. Al someter (`Submit`) una `Sales Invoice`, la firma y el envío se ejecutan automáticamente si la empresa y el e-CF están configurados; `ECF Document` permite revisar el resultado y conserva las acciones individuales para los documentos que requieren gestión manual. Para tipo 32 en DOP con total menor a RD$250,000 se valida y firma el e-CF completo, se genera y firma el resumen RFCE y se envía solo ese resumen; desde RD$250,000 se envía el e-CF completo. La respuesta RFCE es síncrona y no trae `TrackId`; la app guarda el resultado y se puede consultar por RNC emisor, e-NCF y código de seguridad. La respuesta JSON queda en `ECF Document` para revisar los mensajes DGII. Usa únicamente datos, rangos/secuencias y condiciones habilitados por DGII para tu contribuyente; el backend del Bench debe tener salida HTTPS hacia `ecf.dgii.gov.do`. No uses datos o secuencias de producción en `TesteCF` ni envíes documentos reales.

#### Flujo de proveedor simulado: e-CF 31, TesteCF y aprobación comercial

Este flujo usa las credenciales guardadas en ERPNext para mantener la clave privada fuera del contenedor simulador. En `ECF Settings` de la empresa de prueba, selecciona `TesteCF`, verifica que `Company.tax_id` sea `00112226261`, carga el certificado digital autorizado y completa la dirección fiscal. Pulsa **Simular e-CF 31 de proveedor**, selecciona como receptora la empresa ERPNext cuyo RNC/cédula es `00112226261` y confirma. La app genera datos de factura y un e-NCF aleatorios con consecutivo entre `1` y `20,000`, incluye vencimiento de secuencia `31/12/2028` y firma con el certificado configurado. Envía primero a la recepción oficial de `TesteCF` y consulta el `TrackId`; **solo** si DGII devuelve `Aceptado` o `Aceptado condicional` el servidor entrega el XML firmado al endpoint local `/fe/recepcion/api/ecf`. Si DGII no lo acepta o no se puede confirmar el resultado, no se envía al sitio receptor. El flujo no consume `ECF Sequence` y está bloqueado para `CerteCF`, producción y endpoints DGII no oficiales.

Para esta simulación se permite que emisor y comprador tengan el mismo RNC `00112226261`; el código no afirma que la autofactura sea una operación fiscal válida. DGII TesteCF conserva sus validaciones y puede rechazarla. En los `ECF Settings` receptores, habilita Bearer y autoriza el certificado que firma el e-CF, con la línea `huella_SHA256|00112226261`. La ejecución guarda el `TrackId`, la respuesta/estado de DGII y la hora en el `ECF Received Document`; si la recepción local no termina, busca el documento por e-NCF antes de intentar nuevamente. Esto no es una simulación íntegramente local: al pulsar el botón sí se realiza una solicitud al TesteCF oficial con el certificado y secuencia aleatoria configurados.

Para que la ficha tenga un proveedor al cual remitir el ACECF, identifica o registra un `Supplier` con el RNC `00112226261` y configura su **URL de aprobación comercial del proveedor** como `http://ecf-provider-mock:8091/fe/aprobacioncomercial/api/ecf`. El servicio `ecf-provider-mock` solo se publica en `127.0.0.1:8083`. Consulta `http://127.0.0.1:8083/identity` y agrega también su huella como `huella_SHA256|00112226261` en **Certificados de remitentes autorizados** de `ECF Settings`; se necesita para validar el ARECF firmado que el simulador devuelve al recibir el ACECF. HTTP se admite únicamente para este simulador local en el puerto `8091`; las URLs de servicios reales de proveedores deben usar HTTPS. Si el proveedor no está creado, usa **Crear proveedor y preparar compra** desde `ECF Received Document` para crearlo y asociarlo, luego configura su URL.

Revisa el e-CF y confirma su estado DGII (la simulación ya guarda la consulta de aceptación). Luego, de manera manual, pulsa **Registrar aprobación comercial** y elige aceptar o rechazar; esto genera y firma ACECF con el certificado de la empresa receptora. Los botones **Enviar ACECF a DGII** y **Enviar ACECF al proveedor** son independientes y envían el mismo archivo firmado a los endpoints TesteCF y proveedor simulado, respectivamente. El endpoint del simulador valida XSD/firma, registra la decisión durante la vida del contenedor y responde con ARECF firmado; consulta `http://127.0.0.1:8083/approvals` para comprobar la recepción. El registro del simulador se borra al recrear su contenedor; la respuesta y estado de cada envío a proveedor/DGII permanecen en `ECF Received Document`. No hay validez fiscal ni se afecta producción.

Las rutas de los servicios DGII usados por el preset incluyen `GET /api/Autenticacion/Semilla`, `POST /api/Autenticacion/ValidarSemilla`, `POST /api/FacturasElectronicas`, `POST /api/recepcion/ecf` (RFCE), `GET /api/Consultas/Estado?TrackId=...`, `GET /api/consultas/estado?rncemisor=...&ncfelectronico=...&rnccomprador=...&codigoseguridad=...` y `POST /api/aprobacioncomercial`, bajo la raíz correspondiente a cada servicio/ambiente. Para TesteCF, la raíz RFCE es `https://fc.dgii.gov.do/testecf/recepcionfc/`; por tanto, la dirección completa es `https://fc.dgii.gov.do/testecf/recepcionfc/api/recepcion/ecf`, distinta de la recepción de e-CF completos. La consulta por RNC/e-NCF/código de seguridad también aplica a los resúmenes RFCE.

Para probar la integración desde el backend del stack aislado, crea `ECF Settings` con ambiente `Local/Personalizado` y estas URLs del **simulador local** (no son URLs DGII):

```text
Semilla:            http://dgii-mock:8090/api/autenticacion/semilla
Validar semilla:    http://dgii-mock:8090/api/autenticacion/validarsemilla
Recepción e-CF:     http://dgii-mock:8090/api/recepcion/ecf
Recepción RFCE:     http://dgii-mock:8090/api/recepcion/rfce
Consulta de estado: http://dgii-mock:8090/api/consultas/estado
Aprobación comercial: http://dgii-mock:8090/api/aprobacioncomercial
```

El simulador acepta únicamente XML con firma criptográfica válida y XSD compatible; devuelve `TrackId` para e-CF completo, estado síncrono más `secuenciaUtilizada` para RFCE y `codigo=1` para una aprobación comercial ACECF firmada. Sus tokens y estados son ficticios, no consultan ni certifican datos DGII. Para detener solo este entorno ejecuta `docker compose --env-file .env.isolated -f compose.isolated.yaml down`; no uses `--volumes` si quieres conservar el sitio de prueba.

### Aprobación comercial de e-CF recibidos

La aprobación comercial es opcional; se emite únicamente después de consultar en línea a DGII y recibir **Aceptado** o **Aceptado condicional**. En `ECF Received Document`, pulsa **Consultar estado e-CF**; la app consulta por el RNC emisor, e-NCF, RNC comprador y código de seguridad, y guarda estado, respuesta completa y hora de consulta. La ficha no permite editar manualmente el estado. Revisa la operación y pulsa **Registrar aprobación comercial** para generar y firmar el ACECF con el certificado de la empresa receptora. La decisión queda inmutable; para rechazo el motivo es obligatorio.

El ACECF firmado se puede entregar de forma separada a DGII y al proveedor mediante los botones de la ficha. `ECF Settings` completa la ruta oficial DGII de aprobación para `TesteCF`, `CerteCF` o `eCF`. En `Supplier`, configura **URL de aprobación comercial del proveedor** usando el `urlAceptacion` del directorio DGII (host base o endpoint completo) con HTTPS; HTTP queda reservado al simulador local. Si su servicio exige Bearer, se puede guardar en el campo cifrado opcional del Supplier. La respuesta del proveedor debe ser un ARECF válido y firmado por un certificado autorizado para el RNC del proveedor. Ante estados de fallo confirmados (error DGII/proveedor, rechazo explícito o no recibido) se puede reintentar manualmente el mismo ACECF firmado; no se crea otra decisión ni otro archivo. Un envío incierto no se reintenta automáticamente: verifica primero con el destinatario y confirma expresamente el reintento en la interfaz, pues podría duplicarse. El código DGII `2` se conserva como rechazo del procesamiento y no se reenvía; no significa que la decisión comercial de la empresa sea un rechazo. No uses la aprobación como sustituto de la revisión contable.

Para probar solo el flujo local, configura `ECF Settings` en `Local/Personalizado` con `http://dgii-mock:8090/api/consultas/estado` en **Consulta de estado de e-CF recibido (GET)**. El simulador devuelve el estado ficticio configurado para cualquier RNC/e-NCF de consulta; pulsa **Consultar estado e-CF** en la ficha. Esto solo prueba el transporte y la persistencia, no verifica aceptación previa real ni tiene validez fiscal. Para probar además el envío de ACECF, completa los demás endpoints locales y la configuración del Supplier descrita arriba.

DGII responde `codigo=1` cuando valida la aprobación y `codigo=2` cuando no encuentra la factura o no puede procesar la solicitud. El segundo resultado describe el procesamiento de DGII, no cambia la decisión comercial registrada por la empresa; revisa el mensaje devuelto y no reenvíes automáticamente. DGII también puede informar que la aprobación no aplica al tipo o al comprobante referenciado; sigue las reglas vigentes para cada e-CF.

## Alcance y cumplimiento

### Servicios entrantes para emisores/receptores

La app publica estas rutas oficiales en el mismo sitio Frappe donde está instalada:

```text
GET  /fe/autenticacion/api/semilla
POST /fe/autenticacion/api/validacioncertificado
POST /fe/recepcion/api/ecf
POST /fe/aprobacioncomercial/api/ecf
```

Los POST esperan `multipart/form-data` con el archivo XML en el campo `xml`. La semilla se puede obtener sin credenciales; la validación devuelve JSON con `token`, `expira` y `expedido` (o XML si se solicita con `Accept: application/xml`). El token es JWT HS256 con las claims de identidad `DGII.FE`/`USUARIOS.DGII.FE`, dura una hora y se almacena temporalmente en Redis, no en la base de datos. Por defecto, `ECF Settings` exige `Authorization: Bearer <token>` en recepción y aprobación comercial.

Después de completar el intercambio de semilla y obtener el Bearer, el proveedor/remitente envía el e-CF firmado al endpoint del receptor; por ejemplo, con `curl.exe -X POST "https://ecf.ejemplo.do/fe/recepcion/api/ecf" -H "Authorization: Bearer <token>" -H "Accept: application/xml" -F "xml=@factura-proveedor.xml;type=application/xml"`. La respuesta es el ARECF firmado. Sustituye el dominio y token por los de tu instalación y no guardes el token en scripts compartidos.

Para autorizar remitentes, en `ECF Settings` añade una línea por certificado en **Certificados de remitentes autorizados**, con la huella SHA-256 del certificado X.509, `|` y el RNC asociado (`huella|RNC`). La app valida la firma XMLDSig y vigencia del certificado, fija la huella exacta y exige que el RNC coincida con el XML y, cuando se usa Bearer, con el token. Esta lista de confianza local debe mantenerse al renovar certificados; no sustituye la autorización o certificación DGII.

La recepción de e-CF valida el XSD correspondiente, firma y RNC del comprador, aplica deduplicación, guarda el XML original y el ARECF en privado y devuelve el ARECF firmado. `Estado=0` significa recibido técnicamente; no es aceptación comercial ni fiscal. `Estado=1` informa no recepción con los códigos ARECF 1 (especificación), 2 (firma/certificado), 3 (duplicado) o 4 (RNC comprador). Los documentos quedan visibles en `ECF Received Document`; el sistema busca el `Supplier` por RNC/cédula, normalizando guiones, espacios y otros separadores. Si no encuentra uno, **Crear proveedor y preparar compra** crea el Supplier con el RNC/cédula y la razón social tomados del XML firmado y abre un borrador. El borrador muestra una advertencia para verificar esos datos; si el RNC/cédula está duplicado o el proveedor está deshabilitado, no crea otro registro y pide corregirlo. El sistema no importa automáticamente líneas ni contabiliza la operación: revisa artículos, impuestos y montos antes de enviar. La factura conserva el vínculo al XML entrante y el e-NCF duplicado se bloquea para otras compras.

Para un e-CF recibido, `ECF Received Document` permite registrar una decisión comercial después de usar **Consultar estado e-CF** y revisar la compra. La app solo genera ACECF si la consulta más reciente devolvió `Aceptado` o `Aceptado condicional`; la aprobación es opcional, la decisión queda registrada una sola vez y el rechazo requiere motivo. El XML ACECF se firma con el certificado de la empresa receptora y se conserva privado. Los botones separados permiten enviar una copia a DGII y otra al endpoint `urlAceptacion` configurado en `Supplier`; el acuse ARECF del proveedor se valida con el XSD, firma y certificado autorizado y queda privado. Los fallos explícitos permiten reintentar manualmente el mismo ACECF. Un resultado incierto queda bloqueado hasta que el usuario confirme el reintento tras verificarlo con el destinatario; nunca se reenvía automáticamente.

La ruta de aprobación comercial valida el ACECF firmado y lo compara con un e-CF de la empresa previamente aceptado por DGII. Guarda la respuesta, actualiza el estado comercial de `ECF Document` y responde HTTP 200 al procesarla; ante una solicitud no válida devuelve un error HTTP. El endpoint de la empresa (`/fe/aprobacioncomercial/api/ecf`) es distinto del endpoint saliente de DGII (`/api/aprobacioncomercial`), que devuelve `RespuestaAprobacionComercial`. El envío de la aprobación a DGII corresponde al receptor que la emite; esta ruta recibe la copia destinada al emisor.

La app crea durante instalación/migración el usuario técnico `dgii-encf-service@example.com`, sin roles, para que Frappe permita pasar el Bearer personalizado por su autenticación global antes de enrutar la petición. El hook solo lo usa en las cuatro rutas entrantes cuando el token está en caché; el servicio vuelve a validar el token, la huella y el RNC.

#### Publicar `ecf.gutitravel.com.do` con Cloudflare Tunnel

Un dominio/subdominio público se puede usar si Cloudflare DNS y Tunnel lo enrutan al servicio web de Frappe. En el túnel crea el hostname público `ecf.gutitravel.com.do` apuntando al mismo frontend/origen que ya sirve `gutmer.gutitravel.com.do`; no expongas MariaDB, Redis ni el puerto del simulador. Frappe debe resolver ese `Host` al mismo sitio de ERPNext: añade el subdominio como dominio del sitio o configura en el origen un `Host` interno que apunte al sitio existente. No crees un sitio Frappe nuevo para este alias ni pongas Cloudflare Access, CAPTCHA o un challenge interactivo delante de estas rutas servidor-a-servidor.

Las URLs públicas resultantes son `https://ecf.gutitravel.com.do/fe/autenticacion/api/semilla`, `https://ecf.gutitravel.com.do/fe/autenticacion/api/validacioncertificado`, `https://ecf.gutitravel.com.do/fe/recepcion/api/ecf` y `https://ecf.gutitravel.com.do/fe/aprobacioncomercial/api/ecf`. Registrar el dominio no crea por sí solo el DNS, la ruta de Tunnel ni el alias del sitio. Esta implementación no cambió la configuración Cloudflare, el sitio de producción ni el stack Docker; para publicar el servicio hay que desplegar la app y migrar ese sitio en una ventana controlada. Verifica primero en el stack aislado y limita las solicitudes públicas con HTTPS, reglas de Cloudflare y límites de tamaño/frecuencia.

Para las Notas de Crédito e-CF 34, el campo **Total del e-CF modificado** se completa desde el comprobante enlazado. Cuando se ha identificado el comprobante modificado y su total, antes de guardar o generar el XML la app suma esta nota y las Notas de Crédito 34 previas no canceladas de la misma empresa asociadas al mismo e-NCF; la suma no puede superar el total original. Los comprobantes introducidos manualmente se agrupan por el e-NCF modificado. En notas 33/34 también se muestra **Saldo estimado tras notas (uso interno)**: total original menos créditos más débitos, incluyendo la nota actual y excluyendo notas rechazadas o con error de transmisión. Es una referencia informativa; no incluye cobros/pagos y no sustituye el saldo contable de ERPNext. En facturas marcadas como devolución, el selector solo permite e-CF 34; las notas de débito solo permiten e-CF 33, con la misma validación aplicada por el servidor.

El generador produce mapeos base en DOP para los diez tipos anteriores y los valida contra los XSD incluidos; no cubre todas las particularidades fiscales, monedas ni escenarios de cada tipo. Para e-CF 32 menores a RD$250,000 se genera y transmite el RFCE y se conserva el e-CF firmado; la entrega automática del XML completo al cliente no se realiza. La representación impresa sí está disponible para e-CF emitidos y recibidos aceptados, con detalle e impuestos y QR DGII según el ambiente registrado. El RFCE continúa siendo específico del tipo 32. Esto no sustituye la revisión fiscal de cada documento, la validación de la cadena de confianza del certificado ante una CA ni la certificación DGII. La firma se verifica contra el certificado configurado, pero esto no acredita que el certificado/emisor esté autorizado por DGII. El simulador solo verifica el contrato local y nunca constituye aceptación fiscal. Un e-NCF asignado, XML firmado o respuesta simulada no equivale a autorización o aceptación de DGII.

Desde una factura de venta o compra enviada que tenga un e-CF generado por esta app, **Abrir e-CF** lleva al registro `ECF Document` asociado. En la factura de venta, la representación impresa aparece también directamente cuando DGII registra aceptación o aceptación condicional. En `ECF Document` se consulta el estado de e-CF completos por `TrackId`; en RFCE tipo 32 menor a RD$250,000 se consulta por e-NCF y código de seguridad, sin `TrackId`. En compras, el acceso corresponde al e-CF generado por la empresa (por ejemplo, tipo 41), no al e-NCF recibido del proveedor. En el listado de `ECF Document`, el selector **Tipo de e-CF** permite mostrar todos los comprobantes o filtrar por un tipo, por ejemplo `34` para notas de crédito.

Los XSD incluidos se copiaron de `DGII/Documentación Técnica (XSD)` y corresponden a la versión 1.0 entregada. Antes de producción confirma las URLs y requisitos con el manual DGII vigente, prueba con credenciales autorizadas, revisa las reglas particulares de cada operación y completa la certificación aplicable. Un e-CF transmitido con resultado incierto no se reenvía automáticamente: consulta el estado por `TrackId` o revisa el e-NCF en DGII. La excepción de reintento manual de ACECF descrita arriba solo se aplica a los estados permitidos y requiere confirmación cuando el envío fue incierto.

El esquema e-CF 31 entregado tenía un espacio inicial en el nombre del tipo `IndicadorServicioTodoIncluidoType`, lo que impedía compilarlo como XSD. La copia empaquetada corrige ese espacio para permitir la validación; el original de `DGII` permanece sin cambios.

El XSD ACECF entregado usa una expresión regular con un grupo no capturador no permitido por XML Schema; la copia empaquetada cambia esa expresión a `20\d{2}` para que libxml2 pueda compilarla y validar fechas 2000–2099. El original bajo `DGII` se conserva intacto.

## Fuentes oficiales consultadas

- [Documentación sobre e-CF — DGII](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Paginas/documentacionSobreE-CF.aspx)
- [Informe Técnico e-CF v1.0 — DGII (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Documentacin%20sobre%20eCF/Informe%20y%20Descripci%C3%B3n%20T%C3%A9cnica/Informe%20T%C3%A9cnico%20e-CF%20v1.0.pdf)
- [Formato Comprobante Fiscal Electrónico e-CF v1.0 — DGII (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Documentacin%20sobre%20eCF/Formatos%20XML/Formato%20Comprobante%20Fiscal%20Electr%C3%B3nico%20(e-CF)%20v1.0.pdf)
- [Formato Aprobación Comercial ACECF v1.0 — DGII (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Documentacin%20sobre%20eCF/Formatos%20XML/Formato%20Aprobaci%C3%B3n%20Comercial%20v1.0.pdf)
- [Descripción Técnica de Servicios para Emisores Electrónicos — DGII (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Documentacin%20sobre%20eCF/Informe%20y%20Descripci%C3%B3n%20T%C3%A9cnica/Descripcion%20Tecnica%20Emisores%20Electronicos.pdf)
- [Descripción técnica de Servicios DGII — e-CF (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Documentacin%20sobre%20eCF/Informe%20y%20Descripci%C3%B3n%20T%C3%A9cnica/Descripcion%20Tecnica%20Servicios%20DGII.pdf)
- [OpenAPI autenticación TesteCF — DGII](https://ecf.dgii.gov.do/TesteCF/Autenticacion/api-docs/v1/definition.json)
- [OpenAPI recepción TesteCF — DGII](https://ecf.dgii.gov.do/TesteCF/Recepcion/api-docs/v1/definition.json)
- [OpenAPI consulta de resultado TesteCF — DGII](https://ecf.dgii.gov.do/TesteCF/ConsultaResultado/api-docs/v1/definition.json)
- [Swagger consulta de estado para emisores/receptores TesteCF — DGII](https://ecf.dgii.gov.do/TesteCF/ConsultaEstado)
- [Formato RFCE v1.0 — DGII (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Documentacin%20sobre%20eCF/Formatos%20XML/Formato%20Resumen%20Factura%20Consumo%20Electr%C3%B3nica%20v1.0.pdf)
- [Preguntas técnicas e-CF — DGII (PDF)](https://dgii.gov.do/cicloContribuyente/facturacion/comprobantesFiscalesElectronicosE-CF/Preguntas%20frecuentes/T%C3%A9cnicas/Preguntas%20T%C3%A9cnicas%20e-CF.pdf)

La documentación de formato citada identifica e-NCF como una secuencia de 13 caracteres (`E` + código de tipo de dos dígitos + secuencia de diez) y describe la recepción de XML firmado, los servicios web y el seguimiento por `TrackId`. Verifica en el portal DGII si existen revisiones posteriores antes de iniciar una integración de producción.

## Pruebas

Las pruebas unitarias y de firma/XSD pueden ejecutarse en el entorno de la app después de instalar sus dependencias:

```powershell
python -m unittest discover -s tests -v
```