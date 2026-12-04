# job-helper

Ayuda personal para buscar trabajo. Su primera funcionalidad será una lista diaria con las 5 ofertas de LinkedIn que mejor encajan con tu perfil, construida con Playwright conectado a tu Chrome por CDP, un modelo local de Ollama a través de LangChain y LangGraph, y un notebook de Jupyter como interfaz. No usa APIs de pago.

El repositorio contiene la base del proyecto: el paquete `job_helper` con sus capas, todavía vacías, las plantillas del perfil y los criterios, los tests y las herramientas de calidad. Las capas y dónde va cada pieza están en [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requisitos

- [uv](https://docs.astral.sh/uv/), que gestiona el entorno y las dependencias.
- Python 3.13, fijado en `.python-version`.
- [Ollama](https://ollama.com) instalado en el Mac, fuera de Docker, en `http://localhost:11434` y con el modelo `qwen3:4b-instruct`.
- Google Chrome. Playwright se conecta a tu Chrome por CDP, así que no hace falta `playwright install`.

## Instalación

```sh
uv sync
cp .env.example .env
```

`uv sync` crea `.venv/` con Python 3.13 e instala las dependencias fijadas en `uv.lock`, también las de desarrollo. `.env` guarda la configuración local y git lo ignora.

## Perfil y criterios

`profile.md` describe tu perfil en texto libre y `criteria.yaml` fija las búsquedas, los límites diarios, la puntuación, las preferencias, las exclusiones y las reglas. El repositorio trae una plantilla de cada uno con datos inventados. Cópialas:

```sh
cp profile.example.md profile.md
cp criteria.example.yaml criteria.yaml
```

Después cambia los datos de las copias por los tuyos, en tu ordenador: los encabezados de `profile.md` y el comentario de cada clave de `criteria.yaml` dicen qué va en cada parte. Git ignora `profile.md` y `criteria.yaml`, así que tus datos no se suben al repositorio.

## Comprobaciones

- Tests: `uv run pytest`
- Linter: `uv run ruff check`
- Formato: `uv run ruff format --check` lo comprueba y `uv run ruff format` lo aplica.
- Fronteras entre capas: `uv run lint-imports`, con el contrato de `[tool.importlinter]` de `pyproject.toml`.
- Lock al día con `pyproject.toml`: `uv lock --check`

## Licencia

GNU GPL v3. El texto está en [LICENSE](LICENSE).
