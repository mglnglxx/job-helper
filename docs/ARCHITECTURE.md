# Arquitectura

Estas rutas son la referencia para ubicar ficheros.

## Capas y rutas

| Capa | Ruta | Qué va |
| --- | --- | --- |
| Presentación | `notebooks/*.ipynb`, `src/job_helper/presentation/notebook.py`, `src/job_helper/presentation/cv_html.py` | Las celdas comprueban los requisitos y abren una vista. Las vistas crean los widgets, llaman a las operaciones que reciben y muestran el resultado dentro del notebook. `cv_html.py` genera el HTML y la vista previa del CV. |
| Aplicación | `src/job_helper/application/` | Un caso de uso por fichero, con su comando y sus DTO de salida. Los puertos, en `ports.py`; los DTO que los cruzan, ahí o en un fichero propio como `run_log.py`. |
| Dominio | `src/job_helper/domain/` | Reglas de negocio, value objects y el catálogo de errores de negocio (`errors.py`). |
| Infraestructura | `src/job_helper/infrastructure/` | `browser/` abre Chrome por CDP, lee LinkedIn con Playwright e imprime el CV en PDF con un proceso aparte. `storage/` contiene los ficheros de la persona, el bloqueo y los logs. Guarda el estado de las ofertas, el seguimiento y las hojas de preparación en el mismo fichero SQLite, en espacios de nombres distintos, y publica los CV en el sistema de archivos. `ai/` contiene la memoria semántica con Mem0, Qdrant embebido y Ollama, el clasificador de etapas, el generador de hojas y el adaptador de CV con Ollama. Cada adaptador implementa un puerto de `application/`, salvo las excepciones de abajo. |
| Shared | `src/job_helper/shared/` | Piezas sin negocio, como el tipo de error. |
| Platform | — | Sin uso. Si hace falta, `src/job_helper/platform/`. |
| Raíz de composición | `src/job_helper/composition.py` | Crea las implementaciones, las inyecta en los casos de uso y conecta esos casos con las vistas. Las rutas de datos son relativas al directorio de trabajo. Las operaciones de los notebooks se ejecutan en un único hilo de trabajo por proceso. El cliente de memoria semántica se comparte en ese proceso porque Qdrant embebido bloquea su carpeta. |
| Pruebas | `tests/` | Misma estructura que `src/job_helper/` (R-TST-05); las de configuración y paquete, en la raíz de `tests/`. |
| Plantillas | Raíz del repositorio | `profile.example.md`, `criteria.example.yaml` y `cv.example.md`, con datos inventados. |

## Qué puede importar cada capa

- Las dependencias van de composición a presentación, infraestructura, aplicación, dominio y shared, siempre hacia dentro. La vista recibe las operaciones desde composición.
- Dominio: solo la biblioteca estándar, `job_helper.domain` y `job_helper.shared` (R-DOM-01).
- Los notebooks solo importan `job_helper.composition` del paquete. Los módulos de `job_helper.presentation` usan la biblioteca estándar, `ipywidgets` y su propia capa.
- Los submódulos de `presentation/` pueden importar `ipywidgets`. Playwright se importa en los de `infrastructure/browser/`, PyYAML en los de `infrastructure/storage/`, LangGraph en los de `infrastructure/` y Mem0 y Ollama en los de `infrastructure/ai/`. Los `__init__.py` de esas carpetas quedan fuera de esas importaciones.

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
- En el CV, la aplicación usa códigos de `DomainError` para el identificador, la presencia de la oferta en memoria y la selección inválida. Los adaptadores usan `CvFileError` para el maestro, `CvAdapterError` para Ollama y `CvPublicationError` para la publicación. El publicador traduce el `ChromePdfError` interno a `publication_failed`. El notebook muestra el código de negocio o el motivo técnico y su mensaje fijo.
- Quien muestra un error enseña `reason` y el mensaje, no la causa (R-ERR-12). Ni mensajes ni logs llevan secretos ni datos personales (R-ERR-16).

## Verificación de fronteras

- Herramienta: import-linter, en el grupo `dev`, configurado en `[tool.importlinter]` de `pyproject.toml` con `include_external_packages` para ver los paquetes de terceros.
- Comando: `uv run lint-imports`, en local, junto con los tests.
- `Capas` ordena `composition`, `presentation`, `infrastructure`, `application`, `domain` y `shared`. Las dependencias van solo hacia dentro y sin ciclos.
- `Presentación sin dependencias de capas internas` impide que `presentation` importe infraestructura, aplicación, dominio o shared. `Sin ipywidgets fuera de presentation` reserva las importaciones directas de `ipywidgets` a los submódulos de presentación.
- `Sin PyYAML fuera de storage`, `Sin Playwright fuera de browser`, `Sin LangGraph fuera de infrastructure` y `Sin Mem0 ni Ollama fuera de ai`: prohíben importar `yaml`, `playwright`, `langgraph`, `mem0` u `ollama` fuera de los submódulos de su carpeta. Cada librería queda en el adaptador que la usa, y el dominio y la aplicación no dependen de ella. Solo miran importaciones directas: `allow_indirect_imports` deja que `composition.py` importe los adaptadores.
- `tests/domain/test_domain_imports.py`, que corre con `uv run pytest`, cubre lo que los contratos no ven: falla si el dominio importa algo que no sea de la biblioteca estándar, `job_helper.domain` o `job_helper.shared`.
- `tests/test_notebook.py` comprueba las tres celdas de cada notebook, los imports del paquete y la ausencia de salidas, contadores de ejecución y metadatos de widgets guardados.

## Excepciones y decisiones

| Regla | Decisión | Motivo |
| --- | --- | --- |
| R-INF-01 | `load_criteria` no implementa un puerto. | Lo definirá el primer caso de uso que lea los criterios. |
| R-INF-01 | `ChromeSession` y `run_first_login` no implementan un puerto. | La sesión se abre fuera de los casos de uso y la aplicación usa la página solo a través de `JobSearchPage`. |
| R-INF-01 | `wait` y `read_emergency_signal` no tienen puerto propio. | Los usa `LinkedInJobSearch`, que implementa `JobSearchPage`. |
| R-PAR-01 | `domain/human_pacing.py` usa el `random` global, también desde `search_offers` y `build_daily_shortlist`. `typing_plan` sí recibe el azar. | Los tests fijan la semilla con `random.seed`. |
| R-APL-04 | `build_daily_shortlist` recibe `start_run` y `search_offers` inyectados y los llama. | Reutiliza la búsqueda con su presupuesto y sus frenos en vez de repetirla. |
| R-APL-02 | `start_run` devuelve una `ActiveRun` con estado, usada con `with`, en vez de un DTO. | La ejecución se registra paso a paso mientras ocurre. |
| R-EST-06 | `uv run lint-imports` corre en local y los tests comprueban los imports de los tres notebooks. | No hay integración continua e import-linter no lee `.ipynb`. |
| R-PRE-03 | `mark_offer_applied` llama primero a `mark_offer` y después a `prepare_application_brief` si el marcado sale bien. | El marcado y el alta quedan guardados aunque falle la preparación. La vista muestra el resultado de ambos pasos. |
| R-PRE-05 | `composition.py` comprueba los requisitos, conecta las operaciones de lista, seguimiento y preparación con las vistas, y formatea sus resultados y errores, incluido el HTML del tablero y de la hoja. Para el CV, conecta la acción y usa el renderizador y la vista previa de `presentation/cv_html.py`. `presentation/notebook.py` gestiona los controles, el texto pegado y el estado de cada vista. | Los notebooks solo importan la composición. Las funciones y las vistas tienen tests fuera de los notebooks. |
| R-ERR-03 | `OllamaStageClassifier` lanza `StageClassifierError("invalid_response")` sin causa ni contexto. | La respuesta del modelo puede repetir el texto pegado, que no debe llegar a la traza. Los demás motivos conservan la causa. |
| R-ERR-03 | `OllamaBriefGenerator` lanza `BriefGeneratorError` con su motivo y omite la excepción del cliente en la traza. | Tanto el cuerpo de una respuesta inválida como los errores del cliente pueden repetir texto del perfil o de la oferta. |
| R-ERR-03 | Ante un error de decodificación, `ProfileFile` lanza `ProfileFileError` con el motivo `unreadable` y omite la causa. | El error de decodificación contiene los bytes del perfil. |
| R-ERR-03 | `CvFile`, `OllamaCvAdapter`, `ChromePdfPrinter` y `ApplicationCvFiles` exponen motivos fijos y omiten las causas de los fallos que traducen. | Las excepciones de lectura, del cliente de Ollama, de Chrome o del sistema de archivos pueden contener texto del CV o rutas locales. |

### Adaptación del CV

`composition.py` construye `prepare_application_cv` con la memoria semántica y los puertos `CvSource`, `CvAdapter` y `CvPublisher`, implementados por `CvFile`, `OllamaCvAdapter` y `ApplicationCvFiles`. La composición inyecta el renderizador de presentación y el impresor de Chrome en el publicador. El caso de uso valida el identificador numérico ASCII, vuelve a buscar la oferta en memoria y lee el maestro antes de llamar a `qwen3:4b-instruct` en Ollama local.

La primera llamada estructurada elige español o inglés según el título y la descripción de la oferta. Selecciona por referencia los puntos del resumen y de habilidades, y entre dos y cuatro logros distintos por puesto. Puede proponer reformulaciones del titular y de los puntos. El dominio comprueba las referencias, la cantidad y la unicidad de los puntos y las cifras escritas con dígitos, incluidos sus signos y símbolos de unidad, frente al fragmento fuente. Del maestro toma el nombre, el contacto, el orden, la cabecera y el contexto de cada puesto, los nombres de las categorías de habilidades, la formación y los idiomas.

La segunda llamada estructurada recibe el idioma elegido y, para cada fragmento, su identificador, su texto y su fuente. Recibe el titular, el resumen, los logros por puesto y las habilidades en el mismo orden que el HTML. Las habilidades conservan la secuencia elegida aunque se alternen categorías. También se verifican los fragmentos copiados del maestro. El adaptador exige una confirmación por identificador de que el fragmento respeta el idioma y de que su fuente respalda todas las afirmaciones, incluidas las cantidades escritas con palabras y el sentido de las cifras. Rechaza respuestas inválidas, negativas o con identificadores ausentes, repetidos o desconocidos. La comprobación de idioma y respaldo depende del juicio probabilístico del modelo. La cobertura de identificadores y las validaciones del dominio son deterministas.

Tras superar ambas comprobaciones, `render_cv_html` escapa el contenido dinámico y genera un documento de una columna con encabezados de sección fijos en inglés y sin recursos externos. Muestra la categoría de origen junto a cada habilidad en el orden verificado. El notebook muestra ese HTML en un `iframe` con `sandbox`. `ChromePdfPrinter` imprime el HTML local con Chrome en modo headless y un perfil aislado del de LinkedIn, dentro del temporal privado de la oferta. Desactiva la red de fondo y la sincronización de Chrome, y descarta la salida del proceso.

`ApplicationCvFiles` toma un bloqueo exclusivo entre procesos sobre el directorio estable `data/applications/`. Con ese bloqueo prepara y limpia los archivos de la oferta solicitada. Rechaza enlaces simbólicos en las rutas gestionadas y entradas ajenas en los directorios del par y su temporal. Crea los directorios propios con permisos `0700`. Antes de publicar comprueba que ambos archivos son regulares y que el PDF contiene datos, y fija los permisos de ambos en `0600`.

El par se prepara en un subdirectorio del temporal privado `data/applications/.cv-<linkedin_id>/`, en el mismo volumen que el destino. Cada publicación cambia el directorio de la oferta en una sola operación. Si el destino está ausente, renombra el directorio del par a `data/applications/<linkedin_id>/`. Si el destino ya existe, macOS intercambia los directorios mediante `RENAME_SWAP` y el anterior queda dentro del temporal. El intercambio requiere un volumen que lo admita y permite regenerar un par al que le falte uno o ambos archivos.

Un fallo previo a esa operación devuelve `publication_failed` y conserva el destino tal como estaba, incluso si aún no existía. Si falla la limpieza del temporal, el notebook añade `cleanup_pending`. Cuando ese fallo ocurre después de publicar, el caso de uso devuelve el par nuevo y el notebook muestra el aviso junto a la vista previa. En el siguiente intento para la misma oferta, el publicador vuelve a intentar retirar el temporal antes de preparar otro par. Los temporales reconocibles de una publicación antigua dentro del destino se retiran con el directorio anterior tras el intercambio.
