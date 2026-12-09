# Arquitectura

Estas rutas son la referencia para ubicar ficheros.

## Capas y rutas

| Capa | Ruta | Qué va |
| --- | --- | --- |
| Presentación | `notebooks/*.ipynb` | Celdas delgadas: validan la forma, piden el caso de uso a `composition.py` y muestran el resultado. |
| Aplicación | `src/job_helper/application/` | Un caso de uso por fichero, con su comando y sus DTO de salida. Los puertos, en `ports.py`; los DTO que los cruzan, ahí o en un fichero propio como `run_log.py`. |
| Dominio | `src/job_helper/domain/` | Reglas de negocio, value objects y el catálogo de errores de negocio (`errors.py`). |
| Infraestructura | `src/job_helper/infrastructure/` | `browser/` abre Chrome por CDP y lee LinkedIn con Playwright. `storage/` contiene los ficheros de la persona, el bloqueo y los logs. Guarda el estado de las ofertas, el seguimiento y las hojas de preparación en el mismo fichero SQLite, en espacios de nombres distintos. `ai/` contiene la memoria semántica con Mem0, Qdrant embebido y Ollama, el clasificador de etapas y el generador de hojas con Ollama. Cada adaptador implementa un puerto de `application/`, salvo las excepciones de abajo. |
| Shared | `src/job_helper/shared/` | Piezas sin negocio, como el tipo de error. |
| Platform | — | Sin uso. Si hace falta, `src/job_helper/platform/`. |
| Raíz de composición | `src/job_helper/composition.py` | Crea las implementaciones y las inyecta en los casos de uso. Las rutas de datos son relativas al directorio de trabajo. Hay un único cliente de memoria semántica por proceso, porque Qdrant embebido bloquea su carpeta. |
| Pruebas | `tests/` | Misma estructura que `src/job_helper/` (R-TST-05); las de configuración y paquete, en la raíz de `tests/`. |
| Plantillas | Raíz del repositorio | `profile.example.md` y `criteria.example.yaml`, con datos inventados. |

## Qué puede importar cada capa

- De fuera hacia dentro: composición, infraestructura, aplicación, dominio y shared. Cada una importa solo las de debajo.
- Dominio: solo la biblioteca estándar, `job_helper.domain` y `job_helper.shared` (R-DOM-01).
- Presentación: del paquete, solo `job_helper.composition`.
- Terceros: Playwright, solo en los submódulos de `infrastructure/browser/`; PyYAML, en los de `infrastructure/storage/`; LangGraph, en los de `infrastructure/`; Mem0 y Ollama, en los de `infrastructure/ai/`. Ninguno desde el `__init__.py` de su carpeta.

## Organización y convenciones

- Un solo módulo, el paquete `job_helper`, organizado por capa. API pública: los casos de uso que construye `composition.py` y los tipos de `application/` que reciben y devuelven.
- Intensidad completa. Variante invertida (R-GEN-03): aplicación y dominio definen los puertos y la infraestructura los implementa.
- Módulos en `snake_case` y clases en `PascalCase`. Un caso de uso por fichero, con su nombre (R-EST-03).
- Casos de uso como funciones fábrica: reciben los puertos como argumentos y devuelven la función que recibe un comando inmutable y devuelve un DTO (R-PAR-05, R-PAR-08, R-PAR-09, R-APL-02).

## Errores

- Se entregan como excepciones (R-ERR-05).
- `DomainError` y `ErrorKind`, en `shared/errors.py`; el catálogo de etiquetas y códigos y su fábrica, en `domain/errors.py` (R-SHR-02). `kind`: VALIDATION, NOT_FOUND y CONFLICT.
- Los fallos de infraestructura son errores técnicos, fuera del catálogo (R-INF-03). Un adaptador que traduce un fallo lanza su propio error con un `reason` estable y, si la hay, la excepción original como causa (R-ERR-03).
- `OllamaBriefGenerator` traduce sus fallos a `BriefGeneratorError` con un motivo fijo. Se aplica la excepción a R-ERR-03 descrita abajo.
- Quien muestra un error enseña `reason` y el mensaje, no la causa (R-ERR-12). Ni mensajes ni logs llevan secretos ni datos personales (R-ERR-16).

## Verificación de fronteras

- Herramienta: import-linter, en el grupo `dev`, configurado en `[tool.importlinter]` de `pyproject.toml` con `include_external_packages` para ver los paquetes de terceros.
- Comando: `uv run lint-imports`, en local, junto con los tests.
- `Capas`: ordena `composition`, `infrastructure`, `application`, `domain` y `shared`; las dependencias van solo hacia dentro y sin ciclos.
- `Sin PyYAML fuera de storage`, `Sin Playwright fuera de browser`, `Sin LangGraph fuera de infrastructure` y `Sin Mem0 ni Ollama fuera de ai`: prohíben importar `yaml`, `playwright`, `langgraph`, `mem0` u `ollama` fuera de los submódulos de su carpeta. Cada librería queda en el adaptador que la usa, y el dominio y la aplicación no dependen de ella. Solo miran importaciones directas: `allow_indirect_imports` deja que `composition.py` importe los adaptadores.
- `tests/domain/test_domain_imports.py`, que corre con `uv run pytest`, cubre lo que los contratos no ven: falla si el dominio importa algo que no sea de la biblioteca estándar, `job_helper.domain` o `job_helper.shared`.
- `tests/test_notebook.py` falla si el notebook importa del paquete algo más que `job_helper.composition`.

## Excepciones y decisiones

| Regla | Decisión | Motivo |
| --- | --- | --- |
| R-INF-01 | `load_criteria` no implementa un puerto. | Lo definirá el primer caso de uso que lea los criterios. |
| R-INF-01 | `ChromeSession` y `run_first_login` no implementan un puerto. | La sesión se abre fuera de los casos de uso y la aplicación usa la página solo a través de `JobSearchPage`. |
| R-INF-01 | `wait` y `read_emergency_signal` no tienen puerto propio. | Los usa `LinkedInJobSearch`, que implementa `JobSearchPage`. |
| R-PAR-01 | `domain/human_pacing.py` usa el `random` global, también desde `search_offers` y `build_daily_shortlist`. `typing_plan` sí recibe el azar. | Los tests fijan la semilla con `random.seed`. |
| R-APL-04 | `build_daily_shortlist` recibe `start_run` y `search_offers` inyectados y los llama. | Reutiliza la búsqueda con su presupuesto y sus frenos en vez de repetirla. |
| R-APL-02 | `start_run` devuelve una `ActiveRun` con estado, usada con `with`, en vez de un DTO. | La ejecución se registra paso a paso mientras ocurre. |
| R-EST-06 | `uv run lint-imports` corre en local y un test comprueba los imports del notebook. | No hay integración continua e import-linter no lee `.ipynb`. |
| R-PRE-03 | `mark_offer_applied` llama primero a `mark_offer` y después a `prepare_application_brief` si el marcado sale bien. | El marcado y el alta quedan guardados aunque falle la preparación. La celda muestra el resultado de ambos pasos. |
| R-PRE-05 | Las funciones del notebook en `composition.py` comprueban los requisitos, lanzan la lista, piden con entrada oculta el mensaje que actualiza una solicitud, convierten en texto la lista y los errores, y generan el HTML del tablero y de la hoja. | El notebook solo importa la composición. Las funciones tienen tests fuera del notebook. |
| R-ERR-03 | `OllamaStageClassifier` lanza `StageClassifierError("invalid_response")` sin causa ni contexto. | La respuesta del modelo puede repetir el texto pegado, que no debe llegar a la traza. Los demás motivos conservan la causa. |
| R-ERR-03 | `OllamaBriefGenerator` lanza `BriefGeneratorError` con su motivo y omite la excepción del cliente en la traza. | Tanto el cuerpo de una respuesta inválida como los errores del cliente pueden repetir texto del perfil o de la oferta. |
| R-ERR-03 | Ante un error de decodificación, `ProfileFile` lanza `ProfileFileError` con el motivo `unreadable` y omite la causa. | El error de decodificación contiene los bytes del perfil. |
