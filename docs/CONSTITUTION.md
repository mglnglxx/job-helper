# Constitución

## Objetivo

job-helper existe para dar cada día, cuando la persona lo pide, las 5 ofertas de LinkedIn que mejor encajan con su perfil, cada una con su enlace, por qué encaja y sus señales de alerta.

La usa una persona que busca trabajo, en su propio ordenador.

## Alcance

Entran:

- las ofertas de empleo de LinkedIn de las últimas 24 horas, que la búsqueda pide con el filtro de fecha de LinkedIn;
- los filtros fijos de la búsqueda;
- la puntuación de cada oferta, de 0 a 100, que job-helper calcula de forma determinista con los pesos de `scoring.rubric`, sin modelo;
- la visita a los perfiles asociados a una oferta que encaja;
- el seguimiento de las solicitudes que la persona marca como solicitadas en job-helper, con su etapa, su siguiente paso, los recordatorios y el tablero;
- una hoja de preparación para la primera llamada de cada solicitud. La persona también puede generar la hoja para una oferta guardada en la memoria semántica antes de solicitarla;
- un CV adaptado bajo demanda a una oferta guardada en la memoria semántica, a partir del CV maestro de la persona;
- un borrador local de carta de presentación bajo demanda para una oferta guardada en la memoria semántica. La persona lo revisa, lo edita y decide si lo envía por su cuenta.

Quedan fuera:

- los posts y los mensajes de LinkedIn;
- la redacción de correos y mensajes a reclutadores;
- el envío de candidaturas y comunicaciones;
- otras webs de empleo;
- la ejecución programada: por ahora job-helper se lanza a mano.

## Principios

Todo el código de job-helper cumple estas reglas, también el que todavía no existe: cada issue que añade una funcionalidad las aplica desde el principio.

- **Coste cero.** Sin APIs ni servicios de pago. El modelo corre en local con Ollama.
- **Comportamiento humano en LinkedIn.** job-helper usa el Chrome real de la persona, con su sesión: el Google Chrome instalado, visible, ni headless ni Chromium, con el perfil dedicado `.job-helper/chrome-profile` y nunca el perfil personal. Da los pasos de uno en uno, nunca en paralelo. Hace pausas al azar y dedica a cada oferta un tiempo de lectura según su longitud. Escribe letra a letra y comete algún error que luego corrige. No trabaja de madrugada ni a la misma hora cada día. Para buscar, abre por su dirección solo `https://www.linkedin.com/jobs/`; escribe solo en la caja de búsqueda y en la caja del filtro de ubicación; y hace clic en esas cajas, en los filtros de ubicación y de fecha, en «Mostrar resultados» y en las tarjetas para abrir las ofertas. Nunca construye URLs con `keywords`, `geoId` ni `f_TPR`, no inicia sesión y no escribe en ningún otro campo.
- **Límite diario.** Siempre hay un límite diario de ofertas y otro de perfiles. Los números salen de `criteria.yaml` y cada persona los ajusta, pero el límite no se puede quitar.
- **Freno de emergencia.** Ante un captcha, una actividad inusual o la sesión cerrada, el proceso para, deja Chrome abierto en la página donde apareció la señal, avisa y deja un bloqueo que solo la persona quita. job-helper no resuelve ni salta ninguna verificación.
- **Los datos de la persona no salen de su ordenador.** `profile.md`, `criteria.yaml`, `cv.md`, `.env`, `.job-helper/` y `data/` quedan fuera de git, y el repositorio solo lleva plantillas con datos inventados.
- **Dependencias con versión exacta.** Cada dependencia de `pyproject.toml` fija una versión exacta.

## Datos personales

- **Rol en el tratamiento:** responsable. El estado de las ofertas, el perfil, la memoria semántica, el seguimiento de las solicitudes, el texto que la persona pega para actualizarlas, las hojas de preparación, la adaptación del CV y los borradores de carta de presentación quedan en la excepción doméstica bajo las condiciones de cada apartado (RGPD 2.2.c). El nombre de contratación se trata con la base del interés legítimo (RGPD 6.1.f).
- **Interesados:** la persona que usa la herramienta, los reclutadores cuyos perfiles visita, las personas que LinkedIn muestra en el equipo de contratación de las ofertas que abre, y los reclutadores que escriben a la persona, cuyo nombre o correo puede venir en el texto que pega para actualizar una solicitud. Sin menores de 14 años.
- **Categorías especiales:** no.
- **Estado de la DPIA:** no necesaria, por uso personal y volumen bajo: pocos perfiles al día.

### Equipo de contratación de las ofertas

Al abrir una oferta, job-helper lee el nombre visible de la primera persona del equipo de contratación que LinkedIn muestra en ella. Ni su cargo, ni su perfil, ni su foto, ni las demás personas del equipo. El nombre sirve para saber quién contrata y decidir si la oferta interesa. Solo vive en memoria durante la ejecución y se pierde al terminar el proceso: no va al log, a los mensajes de error, a ningún fichero, a la memoria semántica ni a su historial, ni a un modelo de IA. La base es el interés legítimo de la persona usuaria (RGPD 6.1.f): quien contrata publica su nombre en la propia oferta, en su papel profesional. Esta nota sustituye a informar una a una a esas personas (RGPD 14.5.b); si algún día job-helper usa el nombre para escribirles, hay que informarlas en la primera comunicación (RGPD 14.3.b).

### Estado de las ofertas, perfil y memoria semántica

job-helper guarda en `data/offer-state.sqlite` el estado de cada oferta que devuelve la búsqueda: su ID de LinkedIn, su estado (vista, rechazada o solicitada) y la fecha en que se marcó. Del estado no guarda nada más. Sirve para no volver a abrir una oferta ya vista, rechazada o solicitada. El fichero vive en `data/`, que git ignora, no sale del ordenador y se conserva hasta que la persona lo borra: job-helper no lo borra ni lo recorta.

El texto de `profile.md` se lee del fichero local en cada ejecución para sacar los términos del stack, puntuar las ofertas y guardarlo en la memoria semántica.

La memoria semántica guarda el texto del perfil y cada oferta puntuada para que las funcionalidades de IA siguientes busquen en ella. De cada oferta guarda solo el ID de LinkedIn, el título, la empresa, la URL, la descripción, el total de la puntuación y la fecha de guardado. Los nombres de terceros que traiga una descripción son datos incidentales. Vive en `data/mem0-qdrant`, `data/mem0_history.db` y `data/mem0`, dentro de `data/`, y usa Ollama en el propio ordenador y Qdrant embebido en un fichero, con la telemetría de Mem0 apagada: nada sale del ordenador ni se comparte con nadie.

Cada ejecución sustituye la copia del perfil, que se conserva hasta la siguiente o hasta que la persona borra la memoria. Una oferta se conserva hasta que han pasado 30 días desde que se guardó y la persona lanza a mano el olvido con `forget_old_offers()`, que borra las guardadas antes de la fecha de corte. Olvidar una oferta o sustituir el perfil borra el vector y sus filas del historial de Mem0, sin bloqueo previo: el texto anterior no queda en ningún fichero de la memoria (LOPDGDD 32). La persona puede borrar la memoria entera a mano, como explica el README.

Ese estado, ese perfil y esa memoria los trata la propia persona usuaria, en su ordenador y para su búsqueda de empleo, sin que nada salga de él: quedan en la excepción doméstica (RGPD 2.2.c) y no necesitan una base del RGPD 6. Para la memoria, la excepción vale mientras se cumplan estas condiciones: todo se guarda y se procesa en el ordenador de la persona, nadie más accede a ella, solo sirve a la búsqueda de empleo de quien usa la herramienta y el nombre de contratación no entra en ella. Si se rompe una, la memoria necesita la base del interés legítimo (RGPD 6.1.f). Las medidas de minimización, conservación, supresión y tratamiento local se mantienen aunque la excepción aplique. La excepción no cubre el nombre de contratación: sigue con la base del apartado anterior y no va al estado de las ofertas, a la memoria, al log ni a ningún fichero.

### Seguimiento de las solicitudes

Al marcar una oferta como solicitada, job-helper la da de alta en el seguimiento, en `data/offer-state.sqlite` y en un espacio propio, aparte del estado de las ofertas. De cada solicitud guarda solo el ID de LinkedIn, el título, la empresa y la URL que la memoria semántica tiene de esa oferta en ese momento, y sus cambios: etapa, siguiente paso y fecha. Sirven para mostrar el tablero y calcular los recordatorios. No guarda nombres ni correos de reclutadores, el texto pegado ni la respuesta del modelo. Las solicitudes se conservan hasta que la persona borra el fichero: job-helper no las borra ni las recorta.

Para actualizar una solicitud, la persona pega un correo o una nota en un campo multilínea del notebook local. El texto se ve mientras lo escribe y el campo se vacía al enviarlo. Ese texto puede traer el nombre o el correo de quien lo escribió. Solo vive en memoria mientras se edita y durante la llamada al modelo del Ollama local, que devuelve una etapa y un siguiente paso de dos listas cerradas. El texto queda fuera del almacén, los logs, la memoria semántica, los mensajes de error, las salidas y el estado guardado del notebook y cualquier otro fichero.

El seguimiento y el texto pegado los trata la propia persona usuaria, en su ordenador y para su búsqueda de empleo: quedan en la excepción doméstica (RGPD 2.2.c, considerando 18). El texto pegado es correspondencia personal, y la excepción vale para él mientras se cumplan cuatro condiciones: solo llega al Ollama local, no se guarda en ningún sitio, solo sirve a la búsqueda de empleo de quien usa la herramienta y nadie más accede a él. Si se rompe una, el texto necesita la base del interés legítimo (RGPD 6.1.f) y una nota que sustituya a informar a quien lo escribió (RGPD 14.5.b), como el nombre de contratación.

### Hoja de preparación

La hoja sirve para preparar la primera llamada de una solicitud. El Ollama local la genera con el título, la empresa y la descripción de la oferta en la memoria semántica y el texto del perfil. El nombre de contratación no entra en la petición. Las instrucciones excluyen los nombres de personas de la hoja y la validación rechaza correos y URLs.

El almacén guarda en `data/offer-state.sqlite` el ID de LinkedIn como clave, la fecha de generación en UTC y los cuatro apartados. La petición y la respuesta en bruto quedan fuera del almacén y de las trazas. La hoja se conserva hasta que la persona borra el fichero.

La propia persona genera y guarda la hoja en su ordenador para su búsqueda de empleo. Se aplican las mismas condiciones de la excepción doméstica (RGPD 2.2.c) que en la memoria semántica. Los datos se procesan y se guardan en local, nadie más accede y el nombre de contratación queda fuera.

### CV adaptado

La persona guarda el CV maestro en `cv.md`, que Git ignora. Para adaptar el CV, job-helper envía al Ollama local el título, la empresa y la descripción de la oferta guardada, junto con el titular, los puntos del resumen y los logros, las categorías y los puntos de habilidades del maestro. Para comprobar la adaptación, Ollama recibe el idioma de destino y solo los fragmentos reformulados o traducidos, cada uno con su fuente exacta y una referencia interna. Si todos los fragmentos coinciden con sus fuentes al quitar los espacios de los extremos, job-helper omite esa llamada. El nombre, el contacto, los datos identificativos y el contexto de cada puesto, la formación y los idiomas se incorporan desde el maestro al documento final.

El HTML y el PDF se generan en el ordenador de la persona, sin subir el CV. El par se guarda bajo el ID de la oferta, en `data/applications/<linkedin_id>/`, que Git ignora. Se conserva hasta que la persona lo borra o lo sustituye al regenerar el CV. La persona puede corregir el maestro y regenerar el par desde el notebook.

Job-helper retira al terminar los temporales de la oferta, incluido el perfil de impresión y el par anterior cuando lo sustituye. Si falla la limpieza, avisa y vuelve a intentar retirar los restos al generar el CV para esa misma oferta. La persona también puede borrar el par y los temporales pendientes en su ordenador con job-helper detenido. El contenido, las respuestas en bruto y las rutas privadas quedan fuera de las trazas y los motivos de error de job-helper.

La excepción doméstica se aplica a la preparación del CV mientras la propia persona lo procese y guarde en su ordenador, para su búsqueda de empleo y con acceso exclusivo (RGPD 2.2.c, considerando 18).

### Carta de presentación

A petición de la persona, job-helper envía al Ollama local el título, la empresa y la descripción de la oferta guardada, el perfil y el texto del CV adaptado de esa oferta. Si falta el HTML del CV adaptado, usa el contenido del CV maestro. Excluye el nombre de contratación y el contacto del CV. Job-helper toma el nombre de la firma del maestro y lo añade al borrador validado.

El borrador queda en `data/applications/<linkedin_id>/cover_letter.md`, en el ordenador de la persona y con permisos restrictivos. Se conserva hasta que la persona lo sustituye, lo borra o retira sus datos locales. Puede consultar, copiar, editar y borrar el archivo desde su ordenador. Si un fallo o una interrupción al regenerar el CV deja la carta en el directorio temporal privado de la oferta, job-helper la conserva allí hasta que pueda devolverla a su ruta habitual.

Las entradas y la respuesta en bruto quedan en el proceso y en Ollama local. Job-helper excluye el contenido de los logs, errores, trazas y memoria semántica. La vista muestra el borrador durante la sesión. Para quitar la salida y el estado de los widgets del notebook guardado, sigue [Guardar los notebooks limpios](../README.md#guardar-los-notebooks-limpios).

La excepción doméstica se aplica mientras la persona genere y guarde la carta en su ordenador para su propia búsqueda de empleo y con acceso exclusivo (RGPD 2.2.c, considerando 18).
