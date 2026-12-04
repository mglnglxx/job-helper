# job-helper

Ayuda personal para buscar trabajo. Su primera funcionalidad será una lista diaria con las 5 ofertas de LinkedIn que mejor encajan con tu perfil, construida con Playwright conectado a tu Chrome por CDP, un modelo local de Ollama a través de LangChain y LangGraph, y un notebook de Jupyter como interfaz. No usa APIs de pago.

El repositorio contiene la base del proyecto: el paquete `job_helper` con sus capas, las plantillas del perfil y los criterios, los tests y las herramientas de calidad. La capa de dominio tiene la oferta, los criterios, las reglas que descartan ofertas antes de pasarlas al modelo (el filtro de exclusión y la deduplicación por ID de LinkedIn) y el presupuesto diario de búsquedas, ofertas abiertas y perfiles visitados. También calcula las pausas humanas: el retardo inicial de una ejecución, la pausa entre pasos y el tiempo de lectura de un texto. El dominio también tiene las reglas del freno de emergencia, el plan de las búsquedas a partir de los criterios y el plan de escritura humana de un texto. La capa de aplicación tiene `start_run`, que abre cada ejecución y escribe su log, y `search_offers`, que busca ofertas en LinkedIn. `infrastructure/browser/` tiene el adaptador que espera esas duraciones, la sesión de Chrome por CDP, el modo «primer login», la lectura de las señales de freno en una página, el adaptador que busca en LinkedIn y el lector de las tarjetas de resultados, e `infrastructure/storage/`, el cargador de `criteria.yaml` y los ficheros del bloqueo y de los logs. `shared/` tiene el tipo de error, que usan el dominio y el cargador. `infrastructure/ai/` sigue vacía. Las capas y dónde va cada pieza están en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requisitos

- [uv](https://docs.astral.sh/uv/), que gestiona el entorno y las dependencias.
- Python 3.13, fijado en `.python-version`.
- [Ollama](https://ollama.com) instalado en el Mac, fuera de Docker, en `http://localhost:11434` y con el modelo `qwen3:4b-instruct`.
- Google Chrome, instalado en `/Applications/Google Chrome.app`. job-helper lo abre con un perfil propio, `.job-helper/chrome-profile`, nunca con tu perfil personal, y Playwright se conecta a él por CDP, así que no hace falta `playwright install`.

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

Por defecto, el cargador de criterios lee el `criteria.yaml` del directorio de trabajo de quien lo llama. Todas las claves de la plantilla son obligatorias, ninguna tiene valor por defecto y una clave que la plantilla no tiene es un error. `modality`, en `searches` y en `preferences`, admite un valor suelto o una lista. `exclusions.required_languages` no descarta ofertas: el filtro de idioma usa `accepted_languages`. Si el fichero falta o no es válido, el error dice el fichero, el motivo y, si la hay, la clave, sin copiar tus valores. Si los criterios incumplen una regla, como unos pesos de `scoring.rubric` que no suman 100 o un idioma que job-helper no reconoce en `accepted_languages`, el error de esa regla lleva además la ruta del fichero.

El presupuesto diario acota cada límite a un tope fijo: 3 búsquedas para `max_searches`, 30 ofertas abiertas para `max_offers_opened` y 3 perfiles visitados para `max_profiles_visited`. Un valor por encima del tope queda en el tope, y uno negativo queda en 0, que deja ese límite alcanzado desde el principio.

## Sesión de LinkedIn

job-helper entra en LinkedIn con la sesión guardada en el perfil `.job-helper/chrome-profile`. La primera vez, inicia sesión a mano con el modo «primer login»:

```sh
uv run python -c "from job_helper.composition import first_login; first_login()"
```

Chrome se abre con ese perfil en la página de inicio de sesión de LinkedIn. Inicia sesión y cierra Chrome: el comando termina cuando Chrome se cierra.

`chrome_session()`, de `job_helper.composition`, devuelve la sesión, que se usa con `async with`. Al abrirse, lanza Chrome visible con el perfil, elige un puerto libre en `127.0.0.1`, lo guarda en `data/chrome-port` y se conecta por CDP. Después comprueba que existe la cookie `li_at` de LinkedIn, sin leer su valor; si falta, para con un error que pide `first_login`. Si el perfil ya está abierto en otro Chrome, por ejemplo en un primer login sin cerrar, la sesión para con el motivo `chrome_exited`: cierra ese Chrome antes de abrirla.

Al salir del bloque, o si la sesión falla al abrirse, cierra Chrome y borra `data/chrome-port`. Git ignora `.job-helper/` y `data/`, así que el perfil con tu sesión no se sube al repositorio.

## Freno de emergencia y log

Cada ejecución empieza con `start_run`, de `job_helper.composition`, que devuelve la ejecución en curso; se usa con `with`. Quien recorra LinkedIn lee la página abierta tras cada página con `read_emergency_signal`, sin navegar, hacer clic ni escribir, y pasa lo que encuentra a `check_signal`. La ejecución para ante una de estas señales:

- `captcha`: LinkedIn pide una verificación de seguridad.
- `unusual_activity`: LinkedIn avisa de actividad inusual o de cuenta restringida, o abre otro punto de control.
- `session_closed`: LinkedIn pide iniciar sesión.

Al parar, escribe `data/emergency-stop.lock`, un JSON con la señal, la hora en que se detectó y el id de la ejecución, y sale con el error `run.emergency_stop.<señal>`. Mientras ese fichero exista, ninguna ejecución empieza: sale el error `run.emergency_stop.locked`. job-helper no borra el fichero ni reintenta. Revisa LinkedIn en Chrome y, cuando esté en orden, borra el fichero a mano; la siguiente ejecución empieza con normalidad. `first_login` funciona con el bloqueo puesto, por si hay que volver a iniciar sesión.

Cada ejecución deja un JSON en `data/runs/<id de la ejecución>.json`, también la que no empieza por el bloqueo, la que para por una señal y la que falla. Lleva estas claves:

- `run_id`, `started_at`, `finished_at` y `duration_seconds`: el id y las horas de la ejecución, en UTC.
- `limits` y `counts`: los límites diarios aplicados y las búsquedas, ofertas abiertas y perfiles visitados.
- `pages`: cada página visitada, con su tipo (`search`, `offer`, `profile` u `other`), su hora y, solo en las ofertas, el ID de LinkedIn. La búsqueda deja la página de empleos como `other` y la de resultados como `search`.
- `paused_seconds`: la suma de las pausas.
- `signal`, `result` y `error`: la señal que la paró, cómo terminó (`completed`, `stopped`, `locked` o `failed`) y el error: su código, su motivo o el nombre de la excepción, nunca su mensaje.

El log no guarda cookies, valores de `.env`, el perfil de Chrome, URL ni texto de páginas, ni el texto buscado, ni el nombre o la URL de los perfiles visitados. Los logs no se borran solos: quedan en `data/runs/` hasta que los borres.

## Búsqueda de ofertas

`search_offers(session.page, run)`, de `job_helper.composition`, devuelve la búsqueda de ofertas conectada a la página de la sesión de Chrome y a la ejecución en curso de `start_run`. Recibe un `SearchOffers` (de `job_helper.application.search_offers`), con las búsquedas de los criterios (`criteria.searches`) y el presupuesto diario, y devuelve, con `await`, un `FoundOffers` con las ofertas recogidas y el presupuesto con las búsquedas hechas.

Hace una búsqueda por cada par puesto × ubicación, en orden: primero todas las ubicaciones del primer puesto y luego las del siguiente. Sin ubicaciones, hace una búsqueda por puesto. `searches.modality` no interviene en la búsqueda.

Cada búsqueda abre `https://www.linkedin.com/jobs/`, la única URL que job-helper abre, y escribe como una persona: hace clic en la caja del puesto y lo escribe tecla a tecla, con pausas variables y algún error corregido con Backspace; si hay ubicación, vacía su caja y la escribe igual. Después pulsa Enter, espera los resultados, hace scroll de la lista con la rueda del ratón y lee las tarjetas. job-helper nunca construye una URL de búsqueda con parámetros. Tras abrir la página de empleos y tras cargar los resultados lee las señales de freno, antes de escribir, hacer scroll o leer tarjetas. Todas las pausas, también las de escritura, suman en `paused_seconds`.

Una búsqueda cuenta en el presupuesto al pulsar Enter, así que hay como mucho las búsquedas que le quedan a `max_searches`. Se recogen como mucho las tarjetas que le quedan a `max_offers_opened` en total, y al llegar a esa cifra no se lanzan más búsquedas. Si alguno de los dos límites está agotado, no abre ninguna página. No abre ofertas ni visita perfiles.

Cada tarjeta da una oferta con el ID de LinkedIn, el título, la empresa, la ubicación, la modalidad y la URL `https://www.linkedin.com/jobs/view/<id>`, sin descripción. La modalidad sale del sufijo que LinkedIn añade a la ubicación, como «(Remote)» o «(Híbrido)»; sin sufijo, es `unknown`. Las tarjetas sin ID se descartan, y una oferta repetida en la misma página o en otra búsqueda sale una sola vez, en el orden de la página. Las ofertas quedan en memoria: la búsqueda no guarda ni los términos buscados ni las tarjetas.

Si la caja del puesto o la de la ubicación no aparece, o los resultados no cargan en el plazo, la búsqueda para con `LinkedInSearchError` y su motivo: `title_box_not_found`, `location_box_not_found` o `results_not_loaded`. No reintenta ni abre otra URL. No es una señal de freno: no deja el fichero de bloqueo, la ejecución termina como `failed` y el log guarda el motivo.

## Comprobaciones

- Tests: `uv run pytest`
- Linter: `uv run ruff check`
- Formato: `uv run ruff format --check` lo comprueba y `uv run ruff format` lo aplica.
- Fronteras: `uv run lint-imports`, con los tres contratos de `[tool.importlinter]` de `pyproject.toml`, el de las capas, el que deja PyYAML solo en los submódulos de `infrastructure/storage/` y el que deja Playwright solo en los submódulos de `infrastructure/browser/`, y una prueba de los imports del dominio que corre con `uv run pytest`. Los tres contratos y la prueba se explican en [Verificación de fronteras](docs/ARCHITECTURE.md#verificación-de-fronteras).
- Lock al día con `pyproject.toml`: `uv lock --check`

## Licencia

GNU GPL v3. El texto está en [LICENSE](LICENSE).
