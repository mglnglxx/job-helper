# job-helper

Ayuda personal para buscar trabajo. Da una lista diaria con las 5 ofertas de LinkedIn que mejor encajan con tu perfil: las busca con Playwright conectado a tu Chrome por CDP y las puntúa con una función determinista, con los pesos de tu `criteria.yaml`. La lista diaria, el seguimiento y la preparación de candidaturas se usan desde [tres notebooks de Jupyter](#notebooks). No usa APIs de pago.

El repositorio contiene el paquete `job_helper` con sus capas, las plantillas del perfil, los criterios y el CV maestro, los tests y las herramientas de calidad.

- Dominio: la oferta y sus estados (vista, rechazada o solicitada), los criterios, el filtro de exclusión y la deduplicación por ID de LinkedIn, que descartan ofertas antes de puntuarlas, y la puntuación de cada oferta. También el presupuesto diario de búsquedas, ofertas abiertas y perfiles visitados, las reglas del freno de emergencia, el plan de las búsquedas a partir de los criterios y los términos del stack que salen del perfil. Calcula además las pausas humanas (el retardo inicial de una ejecución, la pausa entre pasos y el tiempo de lectura de un texto) y el plan de escritura humana de un texto. Fija el plazo de 30 días de las ofertas en la memoria semántica. Define las etapas, los siguientes pasos y los recordatorios de las solicitudes, su resumen de los últimos 7 días y las reglas de la hoja de preparación.
- Aplicación: `start_run` abre cada ejecución y escribe su log, `search_offers` busca ofertas en LinkedIn y las abre, `build_daily_shortlist` arma la lista diaria, `mark_offer` marca una oferta como vista, rechazada o solicitada y da de alta la solicitada en el seguimiento, `forget_old_offers` olvida las ofertas antiguas de la memoria semántica, `update_application_stage` actualiza una solicitud a partir de un correo o una nota, `prepare_application_brief` prepara su hoja, `build_application_board` arma el tablero del seguimiento, `prepare_application_cv` adapta el CV a la oferta elegida y `prepare_cover_letter` prepara su borrador de carta.
- `infrastructure/browser/`: la sesión de Chrome por CDP, el modo «primer login», el adaptador que espera las pausas, la lectura de las señales de freno en una página, el adaptador que busca en LinkedIn y abre ofertas, el lector de las tarjetas de resultados, el lector del detalle de una oferta y `ChromePdfPrinter`, que imprime el CV en PDF.
- `infrastructure/storage/`: el cargador de `criteria.yaml`, el lector de `profile.md`, los almacenes del estado de las ofertas, del seguimiento y de las hojas de preparación, y los ficheros del bloqueo y de los logs. `CvFile` lee el maestro, `ApplicationCvFiles` publica el HTML y el PDF, y `CoverLetterFiles` lee el CV publicado y guarda la carta.
- `infrastructure/ai/`: la memoria semántica con Mem0, Qdrant embebido y Ollama, el clasificador de etapas, el generador de hojas de preparación y los adaptadores de Ollama para el CV y la carta.
- `presentation/cv_html.py` genera el HTML y la vista previa del CV.
- `shared/`: el tipo de error, que usan el dominio y el cargador.

Las capas y dónde va cada pieza están en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requisitos

- [uv](https://docs.astral.sh/uv/), que gestiona el entorno y las dependencias.
- Python 3.13, fijado en `.python-version`.
- Ollama instalado en el Mac, fuera de Docker, en `http://127.0.0.1:11434` y con los modelos `qwen3:4b-instruct` y `nomic-embed-text`. La memoria semántica usa los dos. El seguimiento, la hoja de preparación y el CV adaptado usan el modelo de chat. Instálalos con `ollama pull qwen3:4b-instruct` y `ollama pull nomic-embed-text`. [Ollama](https://ollama.com)
- Google Chrome, instalado en `/Applications/Google Chrome.app`. Para buscar en LinkedIn, job-helper abre Chrome con el perfil `.job-helper/chrome-profile` y Playwright se conecta por CDP, así que no hace falta `playwright install`. Para imprimir el CV usa Chrome sin ventana y con un perfil temporal propio.
- Regenerar un CV requiere macOS y un volumen para `data/applications/` que admita el intercambio de directorios (`RENAME_SWAP`).

## Instalación

```sh
uv sync
cp .env.example .env
```

`uv sync` crea `.venv/` con Python 3.13 e instala las dependencias fijadas en `uv.lock`, también las de desarrollo. `.env` guarda la configuración local y git lo ignora.

## Perfil y criterios

`profile.md` describe tu perfil en texto libre y `criteria.yaml` fija las búsquedas, los límites diarios, la puntuación, las preferencias, las exclusiones, los idiomas aceptados y las reglas. El repositorio trae una plantilla de cada uno con datos inventados. Cópialas:

```sh
cp profile.example.md profile.md
cp criteria.example.yaml criteria.yaml
```

Después cambia los datos de las copias por los tuyos, en tu ordenador: los encabezados de `profile.md` y el comentario de cada clave de `criteria.yaml` dicen qué va en cada parte. Git ignora `profile.md` y `criteria.yaml`, así que tus datos no se suben al repositorio.

Por defecto, el cargador de criterios lee el `criteria.yaml` del directorio de trabajo de quien lo llama. Todas las claves de la plantilla son obligatorias, ninguna tiene valor por defecto y una clave que la plantilla no tiene es un error. `modality`, en `searches` y en `preferences`, admite un valor suelto o una lista. La [búsqueda de ofertas](#búsqueda-de-ofertas) comprueba cada ubicación de las búsquedas contra su mapa de ubicaciones: una que no está hace fallar la ejecución con `unknown_location`. `exclusions.required_languages` no descarta ofertas: el filtro de idioma usa `accepted_languages`. Si el fichero falta o no es válido, el error dice el fichero, el motivo y, si la hay, la clave, sin copiar tus valores. Si los criterios incumplen una regla, como unos pesos de `scoring.rubric` que no suman 100 o un idioma que job-helper no reconoce en `accepted_languages`, el error de esa regla lleva además la ruta del fichero.

`preferences.desired_seniority` es obligatorio y admite `junior`, `mid` o `senior`; la plantilla trae `mid`. Si tu `criteria.yaml` no lo tiene, añádelo bajo `preferences`: sin él, el cargador falla con el motivo `missing` y la clave `preferences.desired_seniority`.

De `profile.md`, la puntuación usa los términos de las secciones «### Lo que domino» y «### Lo que estoy aprendiendo»: el texto bajo cada encabezado, hasta el siguiente, separado por comas y por « y », sin el punto final. Deja esos dos encabezados tal cual: si falta una sección, no aporta términos.

El presupuesto diario acota cada límite a un tope fijo: 3 búsquedas para `max_searches`, 30 ofertas abiertas para `max_offers_opened` y 3 perfiles visitados para `max_profiles_visited`. Un valor por encima del tope queda en el tope, y uno negativo queda en 0, que deja ese límite alcanzado desde el principio.

### CV maestro

Para generar un CV adaptado o una carta de presentación, copia [cv.example.md](cv.example.md) a `cv.md` en la raíz y sustituye los datos de ejemplo por los tuyos. Guarda el fichero en UTF-8. Git ignora `cv.md`.

```sh
cp cv.example.md cv.md
```

Escribe el nombre con `#` y, debajo, el titular y el contacto en dos líneas de texto. Conserva los cuatro encabezados `##` del ejemplo en este orden.

- `Professional Summary` contiene una lista de puntos.
- `Professional Experience` tiene al menos un puesto, con el encabezado `### Puesto | Empresa (Lugar) | Años`. Bajo cada puesto, escribe el contexto en texto y añade al menos dos logros distintos como puntos de lista.
- `Skills` tiene al menos una categoría, con su encabezado `###` y sus puntos de lista.
- `Education & Languages` contiene la formación y los idiomas en líneas de texto o puntos de lista.

## Sesión de LinkedIn

job-helper entra en LinkedIn con la sesión guardada en el perfil `.job-helper/chrome-profile`. La primera vez, inicia sesión a mano con el modo «primer login»:

```sh
uv run python -c "from job_helper.composition import first_login; first_login()"
```

Chrome se abre con ese perfil en la página de inicio de sesión de LinkedIn. Inicia sesión y cierra Chrome: el comando termina cuando Chrome se cierra.

`chrome_session()`, de `job_helper.composition`, devuelve la sesión, que se usa con `async with`. Al abrirse, lanza Chrome visible con el perfil, elige un puerto libre en `127.0.0.1`, lo guarda en `data/chrome-port` y se conecta por CDP. Después comprueba que existe la cookie `li_at` de LinkedIn, sin leer su valor; si falta, para con un error que pide `first_login`. Si el perfil ya está abierto en otro Chrome, por ejemplo en un primer login sin cerrar, la sesión para con el motivo `chrome_exited`: cierra ese Chrome antes de abrirla.

Al salir del bloque, o si la sesión falla al abrirse, cierra Chrome y borra `data/chrome-port`. Si la búsqueda de la lista diaria para por una señal de freno, llama a `keep_open()`, que suelta la conexión y borra `data/chrome-port` sin cerrar Chrome. Git ignora `.job-helper/` y `data/`, así que el perfil con tu sesión no se sube al repositorio.

## Freno de emergencia y log

Cada ejecución empieza con `start_run`, de `job_helper.composition`, que devuelve la ejecución en curso; se usa con `with`. La [búsqueda de ofertas](#búsqueda-de-ofertas) lee la página abierta con `read_emergency_signal` tras abrir cada página, tras elegir la ubicación, tras aplicar la fecha, tras desplazar los resultados, tras una oferta que no se pudo abrir, tras un paso de búsqueda que falla y tras la pausa de lectura del detalle de cada oferta, y pasa lo que encuentra a `check_signal`. La lectura mira la URL, el título y los frames visibles de la página, sin navegar, hacer clic ni escribir, y nunca lee el texto de la página. La ejecución para ante una de estas señales:

- `captcha`: LinkedIn pide una verificación de seguridad. Sale de una ruta de LinkedIn que empieza por `/checkpoint`, salvo `/checkpoint/lg/login`; de `uc=scraping` en la URL de la página; del título de la página; o de un frame visible cuya URL lleva `/checkpoint`, `captcha`, `arkoselabs` o `uc=scraping`.
- `unusual_activity`: LinkedIn avisa de actividad inusual o de cuenta restringida. Sale solo del título de la página.
- `session_closed`: LinkedIn pide iniciar sesión. Sale de una ruta de LinkedIn de inicio de sesión, como `/login`, `/authwall` o `/checkpoint/lg/login`.

Si coinciden varias, gana `captcha`, luego `session_closed` y luego `unusual_activity`. Los frames de telemetría no cuentan nunca, estén visibles o no: los de `li.protechts.net`, `cs.ns1p.net` y `merchantpool1.linkedin.com`, y el reCAPTCHA enterprise invisible de `www.google.com/recaptcha/enterprise/anchor`.

Al parar, escribe `data/emergency-stop.lock`, un JSON con la señal, la hora en que se detectó y el id de la ejecución, y sale con el error `run.emergency_stop.<señal>`. Mientras ese fichero exista, ninguna ejecución empieza: sale el error `run.emergency_stop.locked`. job-helper no borra el fichero, no reintenta y no resuelve ni salta ninguna verificación. La búsqueda deja Chrome abierto en la página donde apareció la señal. El mensaje debajo de «Buscar ofertas» indica cómo seguir. Usa esa ventana de Chrome, ya que la verificación puede ser invisible. Después cierra Chrome, borra `data/emergency-stop.lock` y vuelve a pulsar «Buscar ofertas». Con `run.emergency_stop.locked` o cualquier otro error, la búsqueda cierra Chrome. `first_login` funciona con el bloqueo puesto, por si hay que volver a iniciar sesión.

Cada ejecución deja un JSON en `data/runs/<id de la ejecución>.json`, también la que no empieza por el bloqueo, la que para por una señal y la que falla. Lleva estas claves:

- `run_id`, `started_at`, `finished_at` y `duration_seconds`: el id y las horas de la ejecución, en UTC.
- `limits` y `counts`: los límites diarios aplicados y las búsquedas, ofertas abiertas y perfiles visitados. `offers_opened` cuenta las páginas `offer` de `pages`, así que no incluye las ofertas que no se pudieron abrir, aunque estas sí cuentan en el presupuesto.
- `pages`: cada página visitada, con su tipo (`search`, `offer`, `profile` u `other`), su hora y, solo en las ofertas, el ID de LinkedIn. La búsqueda deja la página de empleos como `other`, la de resultados como `search` y cada oferta abierta como `offer`. Una oferta que no se pudo abrir no deja página.
- `paused_seconds`: la suma de las pausas.
- `signal`, `signal_mark` y `signal_origin`: la señal que la paró, la marca fija que coincidió (como `/checkpoint`, `uc=scraping` o una de las frases del título) y dónde la encontró (`url`, `title` o `iframe`). Sin señal, las tres son `null`.
- `notices`: los avisos de la ejecución, con valores fijos. `zero_cards` indica una búsqueda que no devolvió tarjetas, una vez por búsqueda. `offer_card_not_found` y `offer_not_loaded` indican una oferta que se saltó porque no se pudo abrir, una vez por oferta y en el orden en que ocurren; no llevan el ID de la oferta, su URL ni texto de la página. `search_box_not_found`, `results_not_loaded`, `location_filter_not_found`, `location_mismatch` y `date_filter_not_found` indican una búsqueda que falló en un paso cuando ya había ofertas encontradas; tras ese aviso no se busca más y la ejecución termina `completed`. Llevan solo el motivo: ni la ubicación, ni el texto buscado, ni URL, ni texto de la página. Todos los avisos van en el orden en que ocurren. Sin avisos, es una lista vacía.
- `result` y `error`: cómo terminó (`completed`, `stopped`, `locked` o `failed`) y el error: su código, su motivo o el nombre de la excepción, nunca su mensaje.

El log no guarda cookies, valores de `.env`, el perfil de Chrome, URL ni texto de páginas o frames, ni el texto buscado, ni el nombre o la URL de los perfiles visitados, ni el nombre de contratación de las ofertas. Los logs no se borran solos: quedan en `data/runs/` hasta que los borres.

## Búsqueda de ofertas

`search_offers(session.page, run)`, de `job_helper.composition`, devuelve la búsqueda de ofertas conectada a la página de la sesión de Chrome y a la ejecución en curso de `start_run`. Recibe un `SearchOffers` (de `job_helper.application.search_offers`), con los criterios (`criteria`), el presupuesto diario (`budget`) y los IDs de LinkedIn ya vistos (`seen_ids`), y devuelve, con `await`, un `FoundOffers` con las ofertas abiertas que pasan los filtros, en el orden en que se abrieron, y el presupuesto con las búsquedas hechas y las ofertas abiertas.

Hace una búsqueda por cada par puesto × ubicación, en orden: primero todas las ubicaciones del primer puesto y luego las del siguiente. Sin ubicaciones, hace una búsqueda por puesto. El texto de cada búsqueda es el puesto seguido de las modalidades de `searches.modality`, en su orden, sin repetir y unidas con « or »: `remote` se escribe «remote», `hybrid`, «hybrid» y `on_site`, «on-site». Con `remote` y `hybrid`, el puesto `Backend Developer` se busca como `Backend Developer remote or hybrid`. Sin modalidades, el texto es el puesto.

Antes de abrir ninguna página, comprueba que cada ubicación de las búsquedas está en el mapa de ubicaciones verificadas: `Unión Europea`, `España`, `Polonia`, `Madrid` y `Madrid y alrededores`. Si una no está, la ejecución falla con `unknown_location` sin abrir ninguna página.

Cada búsqueda abre `https://www.linkedin.com/jobs/`, la única URL que job-helper abre por su dirección, y escribe como una persona: hace clic en la caja de búsqueda y escribe el texto tecla a tecla, con pausas variables y algún error corregido con Backspace. Después pulsa Enter y espera los resultados. Si hay ubicación, la elige en el filtro de ubicación de la página de resultados. Antes lee el `aria-label` del botón del filtro, «Location <nombre>» o «Ubicación <nombre>»: si el nombre, sin el prefijo y con los espacios normalizados, es exactamente uno de los nombres que el mapa guarda para esa ubicación, la ubicación ya está aplicada y no abre el filtro, no escribe ni hace clic. Un nombre que solo contiene el del mapa, como «Port of Spain, Trinidad and Tobago» para «Spain», no cuenta. Si no está aplicada, hace clic en el filtro y en su caja, la vacía y escribe el nombre igual que la búsqueda. Luego mira solo las sugerencias de la lista del filtro, los enlaces `a[data-view-name="job-search-location-tyah-result"]` dentro de `[componentkey="semanticSearchBoxLocationList"]`, y hace clic en la primera cuyo texto visible es exactamente uno de los nombres que el mapa guarda para esa ubicación, en español o en inglés, o cuyo enlace lleva el `geoId` del mapa. Tras el clic, la ubicación queda confirmada en cuanto la URL que pone LinkedIn lleva ese `geoId` o el `aria-label` del botón del filtro nombra exactamente la ubicación, lo que llegue antes; lo comprueba hasta quince veces, con una pausa entre lecturas. Después aplica la fecha: pulsa el botón «Todos los filtros» visible; en el panel lateral (`aside`) busca la opción «Últimas 24 horas», un `input` de radio o un elemento con `role="radio"` con ese nombre exacto, y la pulsa, o pulsa su `label` si la opción está oculta; comprueba hasta cinco veces, con una pausa entre lecturas, que la opción queda marcada, y solo entonces pulsa «Mostrar resultados». Tras pulsar Enter, tras elegir la ubicación y tras aplicar la fecha, espera a que desaparezca el aviso «Actualizando tu búsqueda…» y a que el contador de resultados dé el mismo texto en dos lecturas seguidas. Por último hace scroll de la lista con la rueda del ratón y lee las tarjetas. Reconoce los textos de la página en español y en inglés. job-helper nunca construye una URL con `keywords`, `geoId` ni `f_TPR` ni abre la URL de una oferta: LinkedIn añade a su URL los filtros que se eligen con clics. Lee las señales de freno tras abrir la página de empleos, antes de escribir; tras cargar los resultados; tras elegir la ubicación; tras aplicar la fecha; y tras el scroll, antes de leer las tarjetas. Todas las pausas, también las de escritura de la búsqueda y de la ubicación, suman en `paused_seconds`.

Una búsqueda cuenta en el presupuesto al pulsar Enter, así que hay como mucho las búsquedas que le quedan a `max_searches`. El límite de ofertas mide aperturas: se abren como mucho las ofertas que le quedan a `max_offers_opened`, con su tope de 30 al día, y al llegar a esa cifra no se abre ninguna oferta más ni se lanza ninguna búsqueda más. Si alguno de los dos límites está agotado al empezar, no abre ninguna página. No visita perfiles.

Las tarjetas se leen del HTML de la página, sin depender de clases CSS: cada tarjeta es un `div` cuyo `componentkey` empieza por `job-card-component-ref-`, lleve o no `role="button"`, y el ID de LinkedIn son los dígitos que siguen a ese prefijo. Una tarjeta cuyo `componentkey` no acaba en dígitos tras el prefijo se descarta. El enlace `/jobs/view/<id>` de la tarjeta es opcional: si lo tiene y su ID no es el del `componentkey`, la tarjeta se descarta. Cada tarjeta da una oferta con el ID, el título, la empresa, la ubicación, la modalidad y la URL `https://www.linkedin.com/jobs/view/<id>`, sin descripción. Si el segundo texto visible termina en una modalidad reconocida, el primero da la empresa, el segundo aporta la ubicación y la modalidad, y el título queda vacío. El título pierde el sufijo « (Verified job)» que LinkedIn añade a algunas ofertas. La modalidad sale del sufijo que LinkedIn añade a la ubicación, como «(Remote)» o «(Híbrido)»; sin sufijo, es `unknown`. Si una búsqueda no devuelve ninguna tarjeta, el log anota el aviso `zero_cards` y la ejecución sigue con la búsqueda siguiente. En una ejecución, cada ID se evalúa y se abre como mucho una vez, aunque se repita en la misma página o en otra búsqueda.

Tras leer las tarjetas de una búsqueda, job-helper descarta sin abrirlas las que tienen un ID en `seen_ids` y las que excluye el filtro previo. Las tarjetas descartadas quedan fuera del presupuesto. El filtro previo comprueba la empresa de la tarjeta y, en las ofertas presenciales o híbridas, también la ubicación si figura en la tarjeta. Antes de lanzar la siguiente búsqueda, job-helper abre las ofertas restantes en el orden de la página. Cada oferta se abre con un clic en su tarjeta, la del `componentkey` `job-card-component-ref-<id>` de ese ID exacto, con la lista de resultados abierta, y LinkedIn la muestra en el panel de detalle. El clic lo hace el localizador de Playwright sobre la tarjeta si lleva `role="button"` y, si no, sobre el primer elemento con `role="button"` que tiene dentro: espera a que ese elemento esté visible y quieto y comprueba que el clic le llega a él, sin coordenadas. Después espera a que la URL nombre esa oferta y a que se vea una caja de descripción `[data-testid="expandable-text-box"]`, cualquiera de ellas, no la primera de la página. Con la oferta abierta, la apertura cuenta en el presupuesto, el log anota una página `offer` con su ID, se leen las señales de freno y se lee el detalle. Después hay una pausa de lectura según la longitud de la descripción, que suma en `paused_seconds`, y se leen otra vez las señales de freno antes de usar la oferta: si la ejecución para ahí, el detalle se descarta. Con la oferta completada, job-helper vuelve a aplicar el filtro de exclusión y comprueba por primera vez las reglas que usan el título. Si queda excluida, su apertura cuenta igual en el presupuesto y en el log.

El detalle se lee del HTML de la página por su texto visible, sin depender de clases CSS, con los textos en inglés o en español. De la cabecera de la oferta, job-helper lee el título y el texto del enlace de la empresa. Si falta uno de esos datos en el detalle, job-helper usa el valor de la tarjeta para ese campo. El detalle también da la descripción, el texto visible del primer bloque `[data-testid="expandable-text-box"]`, y el contacto de contratación (`hiring_contact`): el nombre visible de la primera persona de «Meet the hiring team» o «Conoce al equipo de contratación», sin su cargo, su perfil, su foto ni las demás personas. Sin esa sección, el contacto es `None`. También da los datos de la empresa, que lee del texto visible del bloque cuyo `componentkey` empieza por `JobDetails_AboutTheCompany_`: el rango de empleados («51-200 employees» o «51-200 empleados» da `(51, 200)`, «10,001+ employees» da `(10001, 10001)` y un número suelto N da `(N, N)`), el año de fundación («Founded 2015» o «Fundada en 2015»), si la página está verificada («Verified» o «verificada») y si es una agencia de selección o una consultora («Staffing and Recruiting», «agencia de selección» o «consultora»). La marca de republicada («Reposted» o «republicada») sale del texto visible fuera de la descripción y de la sección de contratación. Sin esos textos, el tamaño y la fundación son `None` y las tres marcas, falsas. El contacto solo vive en memoria durante la ejecución: no va al log, a los mensajes de error, a ningún fichero ni a un modelo de IA, y no sale en la representación (`repr`) de la oferta. La búsqueda no guarda los términos buscados, las tarjetas ni las ofertas.

Si un paso falla, la búsqueda para con `LinkedInSearchError` y su motivo: `unknown_location` si una ubicación no está en el mapa; `search_box_not_found` si la caja de búsqueda no aparece en el plazo; `results_not_loaded` si los resultados no cargan o no se estabilizan en el plazo; `location_filter_not_found` si el filtro de ubicación o su caja no aparecen; `location_mismatch` si no aparece ninguna sugerencia en la lista del filtro en el plazo, si ninguna sugerencia coincide con el mapa por nombre ni por `geoId`, y entonces no hace clic, o si tras el clic ni la URL lleva el `geoId` ni el botón del filtro nombra la ubicación en el plazo; y `date_filter_not_found` si no aparecen un botón «Todos los filtros» visible, la opción «Últimas 24 horas» o «Mostrar resultados», si la opción está oculta y no tiene una `label` visible, o si no queda marcada tras el clic. El mensaje de cada motivo es fijo y no lleva el texto buscado, la ubicación, el ID de la oferta, URL, texto de la página ni el nombre de contratación. No reintenta ni abre otra URL. El motivo no es una señal de freno y no deja el fichero de bloqueo, pero tras el fallo de cualquier motivo salvo `unknown_location` se leen las señales de freno: con señal, la ejecución para con ella y el log no lleva aviso. Sin señal, depende de lo encontrado en las búsquedas anteriores. Si ya hay ofertas encontradas, abiertas y que pasan el filtro de exclusión, el log anota el aviso con el motivo, no se lanza ninguna búsqueda más y la búsqueda devuelve esas ofertas con el presupuesto gastado hasta el fallo, que incluye la búsqueda fallida si llegó a pulsar Enter; la ejecución termina `completed`. Si no hay ninguna, la ejecución termina como `failed` y el log guarda el motivo. Cualquier otro error, también `unknown_location` o un fallo al leer el detalle de una oferta abierta o las señales tras el paso fallido, termina la ejecución como `failed`, aunque haya ofertas encontradas.

Una oferta que no se abre no termina la ejecución. El motivo es `offer_card_not_found` si su tarjeta no aparece en la lista de resultados en el plazo, si ni la tarjeta ni ningún elemento de dentro lleva `role="button"`, o si el clic no llega en el plazo, y `offer_not_loaded` si, tras el clic, la URL no nombra esa oferta o no se ve ninguna caja de descripción en el plazo. La apertura cuenta igual en el presupuesto y se leen las señales de freno: con señal, la ejecución para como ante cualquier otra. Sin señal, salta la oferta: el log anota el aviso con el motivo, sin página `offer`, no se lee el detalle ni hay pausa de lectura, y sigue con la tarjeta siguiente o, si no quedan, con la búsqueda siguiente. La oferta saltada no se reintenta ni se abre por su URL, no vuelve a abrirse en esa ejecución y no va al resultado, así que la lista diaria no la marca como vista.

## Lista diaria

`build_daily_shortlist(session.page)`, de `job_helper.composition`, devuelve la lista diaria conectada a la página de la sesión de Chrome; la sesión la abres y la cierras tú, con `async with chrome_session()`. Recibe un `BuildDailyShortlist` (de `job_helper.application.build_daily_shortlist`) con los criterios (`criteria`) y devuelve, con `await`, un `DailyShortlist`. Su `offers` tiene como mucho 5 `ShortlistedOffer`, de mayor a menor total, cada uno con la oferta (`offer`) y su puntuación (`score`): las seis subpuntuaciones y el total.

La lista diaria abre su propia ejecución con `start_run` y un presupuesto con los `daily_limits` de los criterios, así que respeta el bloqueo del freno y deja su log. Dentro de ella, en este orden, lee `profile.md` y lo guarda en la [memoria semántica](#memoria-semántica), lee los IDs de `data/offer-state.sqlite`, espera una vez el retardo inicial, que suma en `paused_seconds`, y busca con esos IDs como `seen_ids`: una oferta ya vista, rechazada o solicitada no se vuelve a abrir. Puntúa cada oferta que devuelve la búsqueda, la guarda en la memoria con su total y la fecha de hoy, en el orden en que se abrieron, y solo después las marca como vistas, entren o no en la lista. Después descarta las de total menor que `scoring.fit_threshold` y se queda con las 5 de mayor total; entre totales iguales, en el orden en que se abrieron. Si un paso de búsqueda falla cuando ya hay ofertas encontradas y sin señal de freno, la lista sale de esas ofertas, que se puntúan, se guardan y se marcan como vistas igual. Si la ejecución está bloqueada, una señal de freno la para o falla un paso sin ofertas encontradas, el caso de uso propaga el error. Esa ejecución termina sin generar una lista nueva y el desplegable conserva las opciones de la última lista válida. Si la búsqueda no termina o la memoria falla, no se marca ninguna oferta y la ejecución termina como `failed`.

La puntuación es determinista: no usa modelos ni azar, y las mismas entradas dan siempre el mismo resultado. Cada criterio de `scoring.rubric` da una subpuntuación entera de 0 a 100:

- `stack_fit`: los términos del perfil que aparecen como palabra completa en el título o la descripción, sin distinguir mayúsculas. Los de «Lo que domino» pesan 1 y los de «Lo que estoy aprendiendo», 0,7. Vale 100 × peso encontrado / peso total, y 0 sin términos.
- `seniority`: 100 si la oferta nombra el nivel de `preferences.desired_seniority`, 50 si no nombra ninguno y 0 si nombra otro. El nivel sale del nivel que trae la oferta y, si ese texto no nombra ninguno, del título: «junior», «jr» o «júnior»; «mid»; «senior», «sr» o «sénior».
- `modality_and_location`: la media de la modalidad (100 si está en `preferences.modality`, 50 si es `unknown` y 0 si no) y la ubicación (100 si la de la oferta contiene una de `preferences.locations` como palabra completa, y 0 si no o si falta).
- `salary`: sin salario publicado, 100 con `rules.missing_salary_does_not_penalize` y 0 sin ella. Con salario mira el máximo: 0 por debajo de `salary_min_eur_year`, 100 desde `salary_desired_eur_year` y proporcional entre los dos.
- `company_trust`: 100 × señales de `rules.trust_signals` que se cumplen / señales de la lista, con lo que pide `preferences.company_trust`; 0 con la lista vacía. Sin tamaño o sin año de fundación, la señal que los usa no se cumple.
- `company_size`: 100 si el rango de empleados de la oferta cae dentro de uno de `preferences.company_size`, como «51-200» o, abierto por arriba, «10001+»; 0 si no cae en ninguno o si falta el tamaño. Un valor de `preferences.company_size` sin forma de rango se ignora, así que si ninguno la tiene la subpuntuación es 0.

El total es la suma de cada subpuntuación por su peso, dividida entre 100. Cada división redondea la mitad hacia arriba. `company_trust` y `company_size` solo pesan en el total: el único filtro que descarta ofertas es el de exclusión.

`data/offer-state.sqlite` guarda el estado de las ofertas: por cada ID de LinkedIn, solo su estado (`seen`, `rejected` o `applied`) y la fecha en que se marcó, en UTC. El mismo fichero guarda, aparte, el [seguimiento de las solicitudes](#seguimiento-de-las-solicitudes). Usa `SqliteStore` de LangGraph, del paquete `langgraph-checkpoint-sqlite` fijado a la versión 3.1.3, que instala `uv sync`; cada operación abre y cierra su conexión y crea `data/` si falta. job-helper no borra ni recorta el fichero. Para empezar de cero, bórralo a mano cuando no haya ninguna ejecución en marcha:

```sh
rm data/offer-state.sqlite
```

La siguiente ejecución crea un almacén vacío y puede volver a abrir ofertas que ya viste. Borrar el fichero borra también el seguimiento y las hojas de preparación.

## Memoria semántica

La lista diaria guarda el texto de tu perfil y cada oferta puntuada en una memoria semántica, para que las funcionalidades de IA siguientes busquen en ella. Del perfil guarda una sola copia, que cada ejecución sustituye. De cada oferta guarda el ID de LinkedIn, el título, la empresa, la URL, la descripción, el total y la fecha de guardado, nunca el nombre de contratación; si la oferta ya estaba, la sustituye. Los textos se guardan tal cual, sin que un modelo extraiga hechos de ellos.

La memoria usa Mem0, fijado a la versión 2.2.1, con los modelos de Ollama en `http://127.0.0.1:11434` y Qdrant embebido en disco, sin servidor ni Docker. La telemetría de Mem0 está apagada y nada sale del ordenador. Todo vive en `data/`, que git ignora:

- `data/mem0-qdrant`: los vectores y los textos.
- `data/mem0_history.db`: el historial de cambios de Mem0.
- `data/mem0`: la carpeta de trabajo de Mem0.

Olvidar una oferta o sustituir el perfil borra el vector y sus filas del historial, así que el texto anterior no queda en ningún fichero de la memoria.

Si la memoria falla, sale `SemanticMemoryError` con su motivo en `reason`: `invalid_config` si la configuración no es válida, `ollama_unavailable` si Ollama no responde, `model_not_found` si a Ollama le falta uno de los dos modelos y `memory_failed` ante cualquier otro fallo. Con `invalid_config` y `model_not_found`, `field` dice qué falla. El mensaje no lleva texto del perfil, de ofertas ni el nombre de contratación.

Una oferta se conserva 30 días desde que se guardó. job-helper no la olvida solo: lanza tú el olvido, que borra las guardadas hace más de 30 días, conserva el perfil y devuelve cuántas olvidó. No abre una ejecución ni toca LinkedIn:

```python
from job_helper.application.forget_old_offers import ForgetOldOffers
from job_helper.composition import forget_old_offers

forgotten = forget_old_offers()(ForgetOldOffers())
forgotten.count
```

Para borrar la memoria entera, perfil incluido, borra sus tres rutas a mano cuando ningún proceso de job-helper la esté usando:

```sh
rm -rf data/mem0-qdrant data/mem0_history.db data/mem0
```

## Seguimiento de las solicitudes

Marcar una oferta como solicitada la da de alta en el seguimiento, en la etapa «Solicitada», con el siguiente paso «esperar respuesta» y la fecha de ese momento. Copia el título, la empresa y la URL de la [memoria semántica](#memoria-semántica). Si la oferta ya no está allí, la solicitud entra con el ID y la URL `https://www.linkedin.com/jobs/view/<id>`, y el tablero la nombra por su ID. Marcar otra vez una oferta que ya está en el seguimiento no crea otra solicitud ni la cambia. Las ofertas marcadas como solicitadas antes de que existiera el seguimiento entran al marcarlas otra vez. Si la memoria falla en el alta, la oferta y el seguimiento quedan como estaban. Puedes volver a pulsar «Marcar como solicitada».

Las etapas, en orden, son «Solicitada», «Respondida», «Entrevista», «Oferta» y «Rechazada». Una solicitud avanza a cualquier etapa posterior, saltando las que haga falta, y nunca vuelve a una anterior; a «Rechazada» se llega desde cualquiera, y de ahí ya no se avanza. Los siguientes pasos son «esperar respuesta», «preparar la entrevista», «enviar documentación», «responder al reclutador», «negociar la oferta» y «nada». Cada cambio de etapa o de siguiente paso queda guardado con su fecha en UTC.

En `applications.ipynb`, elige una solicitud por título y empresa, pega el correo o la nota en «Correo o nota» y pulsa «Actualizar etapa». El campo multilínea muestra el texto mientras lo editas y se vacía al pulsar el botón, aunque la actualización falle. El modelo `qwen3:4b-instruct` del Ollama local recibe el texto íntegro, con sus saltos de línea, y devuelve una etapa y un siguiente paso de esas listas, en JSON con esquema. Debajo del botón aparece la etapa y el siguiente paso resultantes, o un aviso si la solicitud sigue igual. Tras una actualización correcta, la vista vuelve a cargar el tablero.

Si falta la selección o el mensaje está vacío, el botón pide el dato que falta sin llamar al modelo. Si la solicitud elegida ya no está en el seguimiento, el error es `application.linkedin_id.not_tracked`, también sin llamar al modelo. La solicitud queda como estaba si el modelo da una etapa anterior a la actual (`application.stage.backwards`) o si falla el clasificador. Cuando falla el clasificador, aparece su motivo de error. `invalid_config` indica que la URL de Ollama no es local o que el modelo no es válido. `ollama_unavailable` indica que Ollama no responde. `model_not_found` indica que falta el modelo e `invalid_response` que la respuesta incumple el esquema.

El texto pegado solo vive en memoria durante la edición y la actualización y solo llega al Ollama local. El texto y la respuesta en bruto del modelo quedan fuera de las salidas, los errores, los logs, la memoria semántica y los ficheros, incluido el estado de los widgets. Mantén desactivado su guardado como se indica en [Notebooks](#notebooks).

Una solicitud pide seguimiento cuando lleva 7 días completos o más en «Solicitada», o 5 o más en «Entrevista», desde su último cambio. El cálculo no usa IA.

El tablero tiene una columna por etapa, en ese orden. En cada columna, las tarjetas van de la que más días lleva en la etapa a la que menos, y cada una muestra el título, o el ID si no lo hay, la empresa, el enlace, el siguiente paso y esos días. Las tarjetas con una hoja de preparación guardada indican «Hoja lista». Encima van los seguimientos pendientes, de más a menos días, y el resumen de los últimos 7 días: cuántas solicitudes entraron en «Solicitada», «Respondida», «Entrevista» y «Oferta», y cuántos seguimientos hay pendientes. El HTML escapa todo el texto y no carga scripts ni recursos externos. Solo enlaza URLs `http://` o `https://`. Si falla la lectura del almacén, el error aparece en el lugar del tablero.

El seguimiento vive en `data/offer-state.sqlite`, en su propio espacio de nombres, `("tracked_applications",)`. De cada solicitud guarda solo el ID de LinkedIn, el título, la empresa, la URL y sus cambios: etapa, siguiente paso y fecha. Se conserva hasta que borres el fichero como explica la [lista diaria](#lista-diaria).

## Hoja de preparación

Al marcar una oferta como solicitada, job-helper prepara una hoja para la primera llamada. En `prepare_application.ipynb`, elige una oferta por título y empresa y pulsa «Ver hoja de preparación». El desplegable reúne las ofertas de la memoria semántica y las solicitudes en seguimiento, con una opción por ID. Si ambas fuentes están vacías, la vista te indica que aún no hay ofertas para preparar. El botón muestra la hoja guardada o la genera si falta. También puedes preparar una oferta recordada antes de solicitarla. Una solicitud en seguimiento conserva su hoja aunque la oferta se olvide de la memoria semántica.

El modelo de chat de Ollama recibe en tu ordenador el título, la empresa y la descripción que guarda la memoria semántica, y el texto de `profile.md`. La descripción y el perfil aportan hasta 8.000 caracteres cada uno. El nombre de contratación queda fuera de la petición. La hoja se organiza en cuatro apartados.

- **El puesto** resume el trabajo y lo que pide la empresa.
- **Cómo presentarte** señala qué experiencias destacar.
- **Entrevistas probables** recoge las fases y preguntas que puedes esperar.
- **Qué preparar** reúne las tareas antes de la llamada.

Cada apartado lleva de uno a cinco puntos de hasta 400 caracteres. Ollama devuelve JSON con un esquema cerrado. La respuesta se rechaza si tiene claves de más o de menos, puntos vacíos, correos o URLs, o incumple el formato o los límites. Las instrucciones piden que la hoja omita nombres de personas y se dirija a ti.

Si la hoja falla al marcar una oferta, quedan guardados el marcado y el alta en el seguimiento. El resultado debajo del botón indica `invalid_config` si la configuración del generador no es válida, `ollama_unavailable` si Ollama no responde, `model_not_found` si falta el modelo o `invalid_response` si su respuesta no es válida. También indica si faltan los datos de la oferta en la memoria (`application_brief.linkedin_id.offer_not_in_memory`), si falla la memoria (`memory_failed`) o si falta el perfil o no se puede leer (`not_found` o `unreadable`). Los fallos técnicos salen con un mensaje genérico.

La hoja vive en `data/offer-state.sqlite`, en `("application_briefs",)`, con el ID de LinkedIn como clave. El almacén guarda la fecha de generación en UTC y los cuatro apartados. La vista añade el título, la empresa y el enlace del seguimiento si la oferta está allí, o los de la memoria semántica si aún no está en seguimiento. Para borrar las hojas, borra el fichero como explica la [lista diaria](#lista-diaria). Se borran también el estado de las ofertas y el seguimiento.

## Notebooks

Haz el [primer login](#sesión-de-linkedin), arranca Ollama con sus dos modelos y deja `profile.md` y `criteria.yaml` en la raíz del repositorio. Desde esa raíz, inicia JupyterLab.

```sh
uv run jupyter lab
```

Abre el fichero del flujo que quieras usar en el explorador de JupyterLab.

- `notebooks/daily_shortlist.ipynb`. Pulsa «Buscar ofertas» para ejecutar la [lista diaria](#lista-diaria). El desplegable muestra el título y la empresa de las ofertas de la última búsqueda correcta. Una búsqueda correcta lo sustituye, incluso si devuelve una lista vacía. Si falla la búsqueda, aparece el error y las últimas ofertas siguen disponibles en el desplegable. Elige una y pulsa «Rechazar» o «Marcar como solicitada». El botón «Olvidar ofertas antiguas» muestra cuántas ofertas se han retirado de la [memoria semántica](#memoria-semántica).
- `notebooks/applications.ipynb`. Consulta el tablero y el resumen semanal. Pega el texto de un correo o una nota y pulsa «Actualizar etapa» para actualizar la solicitud elegida. [Seguimiento de las solicitudes](#seguimiento-de-las-solicitudes)
- `notebooks/prepare_application.ipynb`. Elige una oferta para ver su hoja de preparación o generar un CV adaptado o una carta de presentación. [Preparar candidatura](#preparar-candidatura)

Ejecuta las tres celdas de cada notebook en orden. La primera importa de `job_helper.composition`. La segunda sitúa el kernel en la raíz y comprueba el perfil, los criterios, Ollama y sus dos modelos. En el notebook de preparación comprueba además que `cv.md` se pueda leer y tenga el formato esperado. La tercera celda muestra la interfaz. Si el aviso se refiere a `cv.md`, puedes seguir usando la hoja de preparación.

Al alternar entre notebooks, elige el mismo kernel en ejecución en el selector de kernel de JupyterLab. Qdrant local bloquea su carpeta mientras el proceso la tiene abierta. Si prefieres usar otro kernel, apaga el anterior desde el menú «Kernel» antes de ejecutar el siguiente notebook.

Cada oferta de la lista muestra su posición, el título, la empresa, la ubicación si la hay, la URL, las seis subpuntuaciones con su nombre, el total y las señales disponibles (`verified_page`, `employee_count` como rango mín-máx, `company_age` con el año de fundación, `staffing_agency_or_consultancy` y `repost`). Si ninguna oferta alcanza el umbral, la salida de la búsqueda lo indica.

Los resultados y los errores de cada acción aparecen debajo de su botón. El botón se desactiva mientras la acción está en curso y vuelve a estar disponible al terminar. Si falla la hoja al marcar una oferta, la confirmación del marcado sigue visible junto al error.

### Preparar candidatura

En `prepare_application.ipynb`, elige por título y empresa una oferta guardada en la memoria semántica. Pulsa «Ver hoja de preparación» para preparar la primera llamada con la empresa. [Hoja de preparación](#hoja-de-preparación)

#### CV adaptado

Pulsa «CV adaptado». El notebook comprueba que la oferta siga en la memoria al pulsar el botón. El CV sale en inglés, sea cual sea el idioma de la oferta, y lleva todas las habilidades del maestro.

Al terminar, el notebook muestra la vista previa HTML y la ruta del PDF. Los archivos quedan en `data/applications/<linkedin_id>/cv.html` y `data/applications/<linkedin_id>/cv.pdf`. Si editas el [CV maestro](#cv-maestro), vuelve a pulsar «CV adaptado» para sustituir ambos archivos juntos.

Para retirar el resultado, detén job-helper y borra `cv.html` y `cv.pdf` del directorio de esa oferta. Si queda el directorio temporal `data/applications/.cv-<linkedin_id>/` y contiene `pair/cover_letter.md`, [recupera la carta](#carta-de-presentación) antes de borrar el temporal. Retira también los subdirectorios temporales `.cv-*` que hayan quedado dentro del directorio de la oferta tras una publicación antigua.

Si hay un fallo, el resultado muestra un motivo fijo.

- `not_found`, `unreadable` o `invalid_format` si falta `cv.md`, no se puede leer como UTF-8 o no sigue el formato del ejemplo.
- `application_cv.linkedin_id.offer_not_in_memory` si la oferta ya no está en la memoria, `application_cv.linkedin_id.invalid_offer_id` si el ID no consta solo de dígitos ASCII, o `memory_failed` si falla la consulta.
- `invalid_config`, `ollama_unavailable` o `model_not_found` si falla la configuración, la conexión con Ollama o la disponibilidad del modelo.
- `invalid_response` o `application_cv.selection.invalid_response` si la adaptación o su comprobación no se validan.
- `publication_failed` si falla la preparación o publicación del par, incluida la impresión con Chrome. El CV anterior se conserva si el intercambio queda sin hacer o se revierte. Si falla el traslado de la carta y el intercambio no puede revertirse, el HTML y el PDF nuevos quedan publicados y la carta editada permanece en el temporal.

`cleanup_pending` avisa de que queda un temporal pendiente de retirar. Si el aviso aparece con la vista previa, el par nuevo ya está guardado. También puede acompañar a `publication_failed`. La próxima vez que generes el CV de esa oferta, job-helper intentará recuperar primero la carta si está en el temporal y después retirar ese directorio.

#### Carta de presentación

Pulsa «Carta de presentación». El notebook comprueba que la oferta siga en la memoria. Ollama genera el borrador en tu ordenador a partir de la oferta, el perfil y el CV adaptado de esa oferta. Si falta `cv.html`, usa el CV maestro. La carta sale en el idioma de la oferta, español o inglés, y en inglés si job-helper no lo identifica. La firma siempre sale del maestro.

El texto y la ruta aparecen debajo del botón. Abre `data/applications/<linkedin_id>/cover_letter.md` en tu editor para revisarlo y corregirlo. Tú envías la carta.

Si ya hay una carta, pulsa «Reemplazar carta» para confirmar que quieres sustituirla. Cambiar de oferta cancela la confirmación. Si falla el reemplazo, se conserva la carta guardada. Puedes generar el CV y la carta en cualquier orden. Regenerar uno conserva los archivos del otro.

Si el traslado de la carta falla o se interrumpe al regenerar el CV, el borrador puede quedar en `data/applications/.cv-<linkedin_id>/pair/cover_letter.md`. Con la misma oferta seleccionada, pulsa «Carta de presentación» para que job-helper devuelva el archivo a su ruta habitual. Si lo recupera, el botón pasa a «Reemplazar carta». Pulsa ese botón solo si quieres sustituir el borrador recuperado.

Si el borrador sigue en el temporal, puedes recuperarlo a mano aunque la oferta haya salido de la memoria. Detén job-helper y mueve el borrador a su ruta habitual cuando esté libre. Si hay otra carta en esa ruta, revisa ambas versiones, deja la que quieras usar en la ruta habitual y guarda la otra fuera de `data/applications/`.

Para borrar la carta, recupérala primero si sigue en el temporal. Después, detén job-helper y elimina el `cover_letter.md` de la oferta.

Si falla la generación, el notebook muestra el motivo. `cover_letter.linkedin_id.offer_not_in_memory` indica que la oferta ya salió de la memoria. `adapted_cv_unreadable` indica un fallo al leer el CV adaptado, obtener el bloqueo de los archivos o recuperar la carta antes de leer el HTML. `ollama_unavailable` indica que Ollama no responde y `model_not_found` que falta el modelo. `invalid_response` indica que la respuesta incumple el esquema y `cover_letter.draft.invalid_cover_letter` que la carta incumple las reglas de validación. `publication_failed` indica un fallo al comprobar si hay una carta guardada o al guardar la nueva.

### Guardar los notebooks limpios

En JupyterLab, abre «Settings → Settings Editor → Jupyter Widgets» y deja desactivada la opción «Save Jupyter widget state in notebooks» (`saveState: false`, el valor por defecto).

Guarda y cierra los notebooks antes de limpiarlos para que el autoguardado no sobrescriba el resultado. Ejecuta este bloque desde la raíz antes de compartir los ficheros o incluirlos en un commit. Borra las salidas, los recuentos de ejecución y el estado de widgets ya guardado en los metadatos del notebook o de sus celdas.

```sh
uv run python - <<'PY'
import json
from pathlib import Path

for name in ("daily_shortlist", "applications", "prepare_application"):
    path = Path("notebooks") / f"{name}.ipynb"
    notebook = json.loads(path.read_text(encoding="utf-8"))
    notebook["metadata"].pop("widgets", None)
    for cell in notebook["cells"]:
        cell["metadata"].pop("widgets", None)
        if cell["cell_type"] == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
    path.write_text(
        json.dumps(notebook, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
PY
```

`uv run pytest tests/test_notebook.py` comprueba que los tres ficheros están limpios.

## Comprobaciones

- Tests: `uv run pytest`. Los de `tests/infrastructure/browser/test_linkedin_search_dom.py` abren Google Chrome sin ventana con HTML local, sin LinkedIn: necesitan Chrome instalado, no `playwright install`.
- Linter: `uv run ruff check`
- Formato: `uv run ruff format --check` lo comprueba y `uv run ruff format` lo aplica.
- `uv run lint-imports` ejecuta los siete contratos de `pyproject.toml`. `uv run pytest` comprueba además los imports del dominio y que los tres notebooks solo importen `job_helper.composition`. [Verificación de fronteras](docs/ARCHITECTURE.md#verificación-de-fronteras)
- Lock al día con `pyproject.toml`: `uv lock --check`

## Licencia

GNU GPL v3. El texto está en [LICENSE](LICENSE). [NOTICE](NOTICE) recoge el aviso de copyright y el proyecto original. Para contribuir, sigue [CONTRIBUTING.md](CONTRIBUTING.md).
