# job-helper

Ayuda personal para buscar trabajo. Su primera funcionalidad será una lista diaria con las 5 ofertas de LinkedIn que mejor encajan con tu perfil, construida con Playwright conectado a tu Chrome por CDP, un modelo local de Ollama a través de LangChain y LangGraph, y un notebook de Jupyter como interfaz. No usa APIs de pago.

El repositorio contiene la base del proyecto: el paquete `job_helper` con sus capas, las plantillas del perfil y los criterios, los tests y las herramientas de calidad. La capa de dominio tiene la oferta, los criterios, las reglas que descartan ofertas antes de pasarlas al modelo (el filtro de exclusión y la deduplicación por ID de LinkedIn) y el presupuesto diario de búsquedas, ofertas abiertas y perfiles visitados. También calcula las pausas humanas: el retardo inicial de una ejecución, la pausa entre pasos y el tiempo de lectura de un texto. `infrastructure/browser/` tiene el adaptador que espera esas duraciones, la sesión de Chrome por CDP y el modo «primer login», e `infrastructure/storage/`, el cargador de `criteria.yaml`. `shared/` tiene el tipo de error, que usan el dominio y el cargador. La capa de aplicación e `infrastructure/ai/` siguen vacías. Las capas y dónde va cada pieza están en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

## Comprobaciones

- Tests: `uv run pytest`
- Linter: `uv run ruff check`
- Formato: `uv run ruff format --check` lo comprueba y `uv run ruff format` lo aplica.
- Fronteras: `uv run lint-imports`, con los tres contratos de `[tool.importlinter]` de `pyproject.toml`, el de las capas, el que deja PyYAML solo en los submódulos de `infrastructure/storage/` y el que deja Playwright solo en los submódulos de `infrastructure/browser/`, y una prueba de los imports del dominio que corre con `uv run pytest`. Los tres contratos y la prueba se explican en [Verificación de fronteras](docs/ARCHITECTURE.md#verificación-de-fronteras).
- Lock al día con `pyproject.toml`: `uv lock --check`

## Licencia

GNU GPL v3. El texto está en [LICENSE](LICENSE).
