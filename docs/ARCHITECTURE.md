# Arquitectura

Estas rutas son la única referencia válida para ubicar archivos.

## Mapa de capas

| Rol | Ruta o glob | Notas |
| --- | --- | --- |
| Presentación | `notebooks/*.ipynb` | El notebook de Jupyter. Obtiene los casos de uso de `composition.py` y solo usa tipos de `application/` y `shared/`. La carpeta todavía no existe: llega con el notebook. |
| Aplicación | `src/job_helper/application/` | Casos de uso, comandos, consultas, DTO de salida y puertos. Hoy tiene `start_run`, en `start_run.py`; `search_offers`, en `search_offers.py`, con su comando `SearchOffers` y su DTO de salida `FoundOffers`, que abre ofertas hasta el límite de ofertas abiertas del presupuesto; los puertos `Clock`, `EmergencyLockStore`, `RunLogWriter` y `JobSearchPage`, que abre una oferta con `open_offer` y lee su detalle con `read_offer_detail`, y el DTO `OfferDetail` que cruza ese puerto, en `ports.py`, y el DTO del log de ejecución, en `run_log.py`. |
| Dominio | `src/job_helper/domain/` | Entidades, value objects, reglas de negocio y catálogo de errores de negocio. |
| Infraestructura | `src/job_helper/infrastructure/` | `browser/`: la sesión de Chrome por CDP con Playwright (`ChromeSession`) y el modo «primer login» (`run_first_login`), en `chrome_session.py`; la búsqueda de ofertas en LinkedIn (`LinkedInJobSearch`, en `linkedin_search.py`), que implementa `JobSearchPage`: abre la página de empleos, escribe en sus cajas, pulsa Enter, hace scroll de los resultados y lee las tarjetas con `parse_job_cards`, de `job_cards.py`, que pasa el HTML a `JobOffer` con `html.parser`; abre cada oferta con un clic en el enlace de su tarjeta, sin `goto`, y lee su detalle con `parse_job_detail`, de `job_detail.py`, que pasa el HTML a `OfferDetail` con `html.parser` por el texto visible, sin depender de clases CSS; la espera de las pausas que calcula el dominio (`wait`, en `pacing.py`), y la lectura de las señales de freno de una página abierta (`read_emergency_signal`, en `emergency_signals.py`), que solo lee la URL, el título, el texto visible y los marcos. `ai/`: Ollama a través de LangChain y LangGraph, que no se importan fuera de esta carpeta. `storage/`: lectura y escritura de ficheros, como el cargador de `criteria.yaml` (`load_criteria`, en `criteria_file.py`), el fichero de bloqueo del freno de emergencia (`EmergencyLockFile`, en `emergency_lock_file.py`) y el log de cada ejecución (`RunLogFile`, en `run_log_file.py`). PyYAML solo se importa desde los submódulos de `storage/`, no desde su `__init__.py` ni desde fuera de la carpeta. |
| Shared | `src/job_helper/shared/` | Piezas sin negocio que usan varias capas, como el tipo de error. |
| Platform | — | Sin uso. Si hace falta, `src/job_helper/platform/`. |
| Raíz de composición | `src/job_helper/composition.py` | Crea las implementaciones de `infrastructure/` y las inyecta en los casos de uso. También expone `chrome_session()`, que crea la `ChromeSession` con la ruta de Chrome, el perfil `.job-helper/chrome-profile` y el fichero `data/chrome-port`, y `first_login()`, que lanza `run_first_login` con la misma ruta y el mismo perfil. Expone además `start_run`, conectada al fichero de bloqueo `data/emergency-stop.lock`, a la carpeta de logs `data/runs/` y a la hora del sistema en UTC, y `search_offers(page, run)`, que conecta el caso de uso `search_offers` a `LinkedInJobSearch` sobre la página que recibe, la `page` de la `ChromeSession`, con `wait` de `pacing.py`, a la ejecución en curso y a un `random.Random` nuevo. El perfil, el fichero del puerto, el fichero de bloqueo y la carpeta de logs son relativos al directorio de trabajo. Toda ejecución que recorra LinkedIn empieza con `start_run` y pasa a `check_signal` la señal que lee de cada página. |
| Pruebas | `tests/` | Las pruebas de cada capa reproducen la estructura de `src/job_helper/` (R-TST-05). Las de la configuración del proyecto y la que importa el paquete y sus capas van en la raíz de `tests/`. |
| Plantillas | `profile.example.md` y `criteria.example.yaml`, en la raíz | Plantillas con datos inventados de `profile.md` y `criteria.yaml`, los ficheros con los datos de la persona que git ignora. |

## Módulos

- Cómo se reconoce un módulo: el proyecto tiene un solo módulo, el paquete `job_helper`, organizado por capa.
- API pública: los casos de uso que construye `composition.py` y los tipos de `application/` que reciben y devuelven.

## Framework

| Ruta impuesta | Rol | Restricción |
| --- | --- | --- |
| `notebooks/*.ipynb` (Jupyter) | Presentación | Celdas delgadas: validan la forma de la entrada, invocan un caso de uso y muestran el resultado. Sin negocio ni acceso a datos (R-EST-08). |

Playwright solo se importa en los submódulos de `infrastructure/browser/`, no en su `__init__.py`; LangChain y LangGraph, solo en `infrastructure/ai/`, y PyYAML, solo en los submódulos de `infrastructure/storage/`, no en su `__init__.py`.

## Intensidad y organización

- Intensidad:
  - `job_helper`: completa. Tiene las cuatro capas, y la primera funcionalidad, elegir las 5 ofertas que mejor encajan con el perfil, es una regla de negocio.
- Variante: invertida (R-GEN-03). La aplicación y el dominio definen los puertos y la infraestructura los implementa.
- Organización: solo por capa, dentro de `src/job_helper/`.
- Nombres de archivo: módulos en `snake_case` y clases en `PascalCase` (PEP 8).
- Unidades por archivo: un caso de uso por archivo, con el nombre del caso de uso (R-EST-03).

## Estilo de los casos de uso

Funciones fábrica, en todos los módulos (R-PAR-08). La fábrica de un caso de uso recibe sus dependencias, los puertos que usa, como argumentos (R-PAR-05) y devuelve la función que lo ejecuta. Esa función recibe un único objeto de entrada inmutable y devuelve un DTO (R-APL-02, R-PAR-09). `composition.py` llama a cada fábrica con las implementaciones de `infrastructure/`.

## Errores de dominio

- Cómo se entregan: excepciones, la forma natural de Python (R-ERR-05).
- Dónde vive el catálogo: el tipo de error, con `kind`, `code`, `message`, `entity`, `field` y la causa, va en `src/job_helper/shared/` porque lo usan varias capas. Las etiquetas y razones de negocio del catálogo, y la fábrica que las consulta, van en `src/job_helper/domain/`, porque shared no lleva negocio (R-SHR-02).
- `kind` además de VALIDATION, NOT_FOUND y CONFLICT: ninguno.
- Errores del fichero de criterios: un fallo al leer `criteria.yaml` o al comprobar sus claves, sus tipos y sus valores sale como `CriteriaFileError`, de `infrastructure/storage/criteria_file.py`. Es un error técnico, fuera del catálogo del dominio (R-INF-03), con `path`, `field` y `reason`. `reason` toma uno de estos valores: `not_found`, `unreadable`, `invalid_yaml`, `missing`, `wrong_type`, `unknown_key` y `unknown_value`. Solo `not_found`, `unreadable` e `invalid_yaml` llevan la excepción original como causa (R-ERR-03); los demás motivos nacen en el cargador. Esa causa puede llevar un trozo del fichero o su ruta, así que quien muestre el error enseña `reason`, `field` y el mensaje, no la causa (R-ERR-12). Si una regla del dominio rechaza los criterios, el cargador deja salir el mismo `DomainError`, con su `kind` y su `code`, y le añade la ruta del fichero como nota. Ni el mensaje de `CriteriaFileError` ni esa nota copian valores del fichero, salvo con `unknown_key`: `field` y el mensaje llevan la clave sobrante tal como está escrita.
- Errores de la sesión de Chrome: un fallo al abrir la sesión o al lanzar el primer login sale como `ChromeSessionError`, de `infrastructure/browser/chrome_session.py`. Es un error técnico, fuera del catálogo del dominio (R-INF-03), con `reason` y `message`. `reason` toma uno de estos valores: `chrome_not_found`, `chrome_exited`, `cdp_unavailable`, `webdriver_exposed` y `not_logged_in`. Solo `cdp_unavailable` lleva causa, el último fallo de conexión (R-ERR-03); los demás motivos nacen en la sesión. Quien muestre el error enseña `reason` y el mensaje, no la causa (R-ERR-12). El mensaje lleva el motivo y, si aplica, el puerto o la ruta de Chrome tal como la recibe la sesión, nunca cookies ni contenido de páginas.
- Errores de la búsqueda en LinkedIn: si la caja del puesto o la de la ubicación no aparece, los resultados no cargan, el enlace de una oferta no aparece en la lista de resultados o, tras el clic, el panel no muestra esa oferta en el plazo, la búsqueda sale con `LinkedInSearchError`, de `infrastructure/browser/linkedin_search.py`. Es un error técnico, fuera del catálogo del dominio (R-INF-03), con `reason` y `message`. `reason` toma uno de estos valores: `title_box_not_found`, `location_box_not_found`, `results_not_loaded`, `offer_link_not_found` y `offer_not_loaded`. Cuando vence un plazo, el error lleva como causa el `TimeoutError` de Playwright (R-ERR-03); `offer_link_not_found` también sale, sin causa, si el enlace visible no tiene posición en la página. El mensaje es fijo por motivo y nunca lleva el texto buscado, URL, el ID de la oferta ni el nombre de contratación. No es una señal de freno: no deja bloqueo, la ejecución termina como `failed` y el log guarda el motivo.
- Freno de emergencia: la etiqueta `run.emergency_stop` tiene cuatro códigos, todos de tipo CONFLICT: `run.emergency_stop.locked`, cuando el fichero de bloqueo impide empezar, y `run.emergency_stop.captcha`, `run.emergency_stop.unusual_activity` y `run.emergency_stop.session_closed`, cuando esa señal para la ejecución.
- Qué se hace fuera del dominio: el notebook decide qué mostrar según `kind` y `code` (R-ERR-11) y no enseña detalles internos (R-ERR-12). Los logs no llevan secretos (R-ERR-16).

## Verificación de fronteras

- Herramienta: import-linter, en el grupo `dev` de `pyproject.toml` y configurada en `[tool.importlinter]`. `uv sync` la instala con el resto del grupo.
- Comando: `uv run lint-imports`
- Contrato `Capas`, de fuera hacia dentro: `job_helper.composition`, `job_helper.infrastructure`, `job_helper.application`, `job_helper.domain` y `job_helper.shared`. Cada una importa solo las que tiene debajo.
- Contrato `Sin PyYAML fuera de storage`, de tipo `forbidden`: falla si `storage/__init__.py` o un módulo de `job_helper` fuera de `job_helper.infrastructure.storage` importa `yaml` directamente; solo los submódulos de `job_helper.infrastructure.storage` pueden hacerlo. Permite las importaciones indirectas, así que un módulo que importa el cargador, y a través de él PyYAML, no lo rompe. Para que import-linter vea `yaml`, `[tool.importlinter]` activa `include_external_packages`.
- Contrato `Sin Playwright fuera de browser`, de tipo `forbidden`: falla si `browser/__init__.py` o un módulo de `job_helper` fuera de `job_helper.infrastructure.browser` importa `playwright` directamente; solo los submódulos de `job_helper.infrastructure.browser` pueden hacerlo. Permite las importaciones indirectas, así que `composition.py`, que importa la sesión, y a través de ella Playwright, no lo rompe.
- Imports de terceros en el dominio: el contrato de capas solo ordena los paquetes de `job_helper`, y los de PyYAML y Playwright solo miran `yaml` y `playwright`. La prueba `tests/domain/test_domain_imports.py`, que corre con `uv run pytest`, recorre los módulos de `src/job_helper/domain/` y falla si alguno importa algo que no sea de la biblioteca estándar, de `job_helper.domain` o de `job_helper.shared` (R-DOM-01).

**R-EST-06 (DEF)** El proyecto DEBERÍA verificar en integración continua las reglas R-GEN-04, R-DOM-01, R-PRE-04, R-SHR-01 y R-EST-02 con una herramienta automática de análisis de dependencias del ecosistema del proyecto, configurada con contratos de capas y de importaciones prohibidas sobre las rutas del mapa.

## Excepciones y decisiones

Cualquier salto de un INV o desviación de un DEBERÍA se registra aquí.

| Fecha | Regla | Decisión | Motivo |
| --- | --- | --- | --- |
| 2026-12-04 | R-INF-01 | `load_criteria` no implementa todavía ningún puerto. El primer caso de uso que lea los criterios define el puerto en `application/`, y `composition.py` le inyecta `load_criteria`. | Ninguna capa interior usa el cargador todavía. |
| 2026-12-04 | R-INF-01 | `ChromeSession` y `run_first_login`, en `infrastructure/browser/chrome_session.py`, no implementan ningún puerto. La sesión entrega su `page`, que `composition.search_offers` recibe para crear `LinkedInJobSearch`, el adaptador de `JobSearchPage`. El primer caso de uso que lance el primer login define su puerto en `application/`. | La sesión se abre y se cierra fuera de los casos de uso, con `async with`, y la aplicación solo usa la página a través de `JobSearchPage`. Ninguna capa interior usa el primer login. |
| 2026-12-04 | R-PAR-01 | Las funciones de `human_pacing.py` usan el `random` global en vez de recibir el azar por parámetro o por puerto, también cuando `search_offers`, en aplicación, llama a `step_pause`. Los tests fijan la semilla con `random.seed`. `typing_plan`, de `human_typing.py`, sí recibe el azar: el `random.Random` que `composition.py` inyecta en `search_offers`. | Con el `random` global, `random.seed` basta para que las duraciones se repitan en los tests. |
| 2026-12-04 | R-INF-01 | `wait`, en `infrastructure/browser/pacing.py`, y `read_emergency_signal`, en `infrastructure/browser/emergency_signals.py`, no implementan un puerto propio: los usa `LinkedInJobSearch`, que implementa `JobSearchPage`. `composition.py` inyecta `wait` en el adaptador, `read_signal` llama a `read_emergency_signal` y `search_offers` pasa lo que devuelve a `check_signal`. | La aplicación solo espera y lee señales a través de `JobSearchPage`. |
| 2026-12-04 | R-APL-02 | `start_run` devuelve una `ActiveRun` con estado, que se usa con `with`, en vez de un DTO. | La ejecución se registra paso a paso, mientras ocurre, dentro del caso de uso que recorre LinkedIn. La presentación no llama a `start_run`. |
| 2026-12-04 | R-DOM-01 | El dominio solo importa la biblioteca estándar, `job_helper.domain` y `job_helper.shared`. Pydantic define los modelos de las demás capas, no los del dominio. | Las reglas de negocio no dependen de librerías de terceros. La prueba de imports del dominio lo comprueba (ver «Verificación de fronteras»). |
| 2026-12-01 | R-EST-06 | Las importaciones del notebook se revisan a mano con la checklist (R-AGT-06). | import-linter analiza paquetes de Python y no lee ficheros `.ipynb`. |
| 2026-12-01 | R-EST-06 | `uv run lint-imports` se ejecuta en local, junto con los tests. | El repositorio no tiene integración continua. |
