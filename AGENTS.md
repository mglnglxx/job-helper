# job-helper

job-helper es una ayuda personal para buscar trabajo que corre en el ordenador de quien la usa, con su Chrome y un modelo local de Ollama.
Su objetivo es dar cada día, a demanda, las 5 ofertas de LinkedIn que mejor encajan con su perfil; el alcance y las reglas están en [docs/CONSTITUTION.md](docs/CONSTITUTION.md).

## Documentos

- [docs/CONSTITUTION.md](docs/CONSTITUTION.md): objetivo, alcance y principios.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): capas, rutas y fronteras.
- [README.md](README.md): requisitos e instalación.
- [CONTRIBUTING.md](CONTRIBUTING.md): cómo llevar un cambio de la issue a la pull request.

## Comandos

Se lanzan desde la raíz del repositorio.

- `uv sync`: instala el entorno y las dependencias fijadas en `uv.lock`, también las de desarrollo.
- `uv run pytest`: ejecuta los tests.
- `uv run ruff check`: pasa el linter.
- `uv run ruff format --check`: comprueba el formato sin cambiar ficheros.
- `uv run lint-imports`: comprueba las fronteras con los contratos de `pyproject.toml`.
- `uv lock --check`: comprueba que `uv.lock` está al día con `pyproject.toml`.

## Cómo se trabaja

- Las tareas pasan por delivery-workflow en simple mode, fijado en `.delivery-workflow.yml`.
- Una issue cada vez, en la rama `staging`.
- La pull request de `staging` a `main` se fusiona con merge commit.

## Lo que no se commitea ni se edita a mano

- `.env`, `profile.md` y `criteria.yaml` guardan los datos de la persona. Git los ignora y no se commitean.
- `.job-helper/`, con el perfil de Chrome y la sesión de LinkedIn, y `data/` guardan datos locales de la persona. Git los ignora y no se commitean.
- APM genera `apm_modules/`, `.claude/`, `.mcp.json` y `apm.lock.yaml`, y ninguno se edita a mano. Git ignora los tres primeros; `apm.lock.yaml` está en el repositorio y lo actualiza APM.

## Idioma

- Issues, specs y documentación, en español.
- Títulos de issue y mensajes de commit, en inglés.
