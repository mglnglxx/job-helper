# Cómo contribuir a job-helper

Esta guía lleva un cambio desde la issue hasta la pull request. Quien revisa solo lee la issue y la pull request, así que lo que necesite saber tiene que quedar escrito ahí.

## Antes de empezar

Lee, en este orden:

1. [README.md](README.md): qué hace job-helper, cómo se instala y cómo se usa.
2. [docs/CONSTITUTION.md](docs/CONSTITUTION.md): objetivo, alcance, principios y datos personales. Un cambio que la contradice no entra.
3. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): las capas, dónde va cada pieza y las fronteras.
4. La issue del cambio.

Necesitas lo que pide [Requisitos](README.md#requisitos), además de `git`, [GitHub CLI](https://cli.github.com), [APM](https://github.com/microsoft/apm) y tu token de GitHub en `GITHUB_TOKEN`, dentro de `.env`.

## Preparar el repositorio

```sh
uv sync
cp .env.example .env
apm install --target claude
```

`apm install` despliega delivery-workflow, el paquete de agentes y skills que lleva cada tarea de la issue a la pull request. En `--target` va tu herramienta: `claude`, `opencode`, `cursor` o `codex`.

## Flujo de trabajo

job-helper trabaja en simple mode, fijado en `.delivery-workflow.yml`: una issue cada vez, directamente en `staging`.

1. Crea la issue con la etiqueta de su tipo y asígnatela.
2. En `staging`, haz el commit vacío `chore: open #N` y súbelo.
3. Desarrolla y prueba. Guarda cada trozo en un commit y súbelo.
4. Abre la pull request de `staging` a `main`, con `Closes #N` en el cuerpo.
5. Tras la revisión, fusiónala con merge commit.

El orquestador `delivery-workflow` hace estos pasos si se lo pides.

## Reglas

- No commitees `.env`, `profile.md`, `criteria.yaml`, `cv.md`, `.job-helper/` ni `data/`: guardan datos de la persona y git los ignora. Las plantillas `*.example` llevan datos inventados.
- Guarda los notebooks sin salidas ni estado de widgets, como explica [Guardar los notebooks limpios](README.md#guardar-los-notebooks-limpios).
- Cada dependencia de `pyproject.toml` fija una versión exacta. La issue dice por qué entra una dependencia nueva.
- No edites a mano lo que genera APM: `apm_modules/`, `.claude/`, `.mcp.json` y `apm.lock.yaml`.
- No uses `git push --force` ni `--no-verify`.
- Una prueba contra LinkedIn usa tu sesión y respeta el ritmo humano, los límites diarios y el freno de emergencia. No acortes las pausas ni subas los límites para que termine antes. Los tests del navegador usan HTML local.

## Formatos

| Qué | Formato | Idioma |
| --- | --- | --- |
| Título de issue y de pull request | Empieza por un verbo en imperativo, sin tipo delante ni número de issue. Ejemplo: `Keep positions the model leaves out of the adapted CV`. | Inglés |
| Cuerpo de issue y de pull request, y documentación | Frases directas y concretas. La pull request lleva `Closes #N`. | Español |
| Commit | `tipo: qué hace el cambio`, según [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/), en imperativo y en minúscula. | Inglés |

El tipo es `feat`, `fix`, `docs`, `refactor`, `test` o `chore`, el mismo en la etiqueta de la issue y en los commits del cambio.

## Comprobaciones antes de pedir revisión

```sh
uv run pytest
uv run ruff check
uv run ruff format --check
uv run lint-imports
uv lock --check
```

Los tests usan dobles del modelo. Si el cambio toca una llamada a Ollama, pruébalo además con `qwen3:4b-instruct` antes de pedir revisión. En la pull request, escribe qué comprobaciones ejecutaste, con su resultado, y cuáles no pudiste ejecutar.

## Licencia

job-helper usa la licencia [GNU GPL v3](LICENSE). Al contribuir, la aportación se publica con esa misma licencia. Si reutilizas el proyecto, conserva el aviso de [NOTICE](NOTICE).
