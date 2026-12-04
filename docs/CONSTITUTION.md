# Constitución

## Objetivo

job-helper existe para dar cada día, cuando la persona lo pide, las 5 ofertas de LinkedIn que mejor encajan con su perfil, cada una con su enlace, por qué encaja y sus señales de alerta.

La usa una persona que busca trabajo, en su propio ordenador.

## Alcance

Entran:

- las ofertas de empleo de LinkedIn de las últimas 24 horas;
- los filtros fijos de la búsqueda;
- la puntuación de cada oferta, de 0 a 100, que job-helper calcula de forma determinista con los pesos de `scoring.rubric`, sin modelo;
- la visita a los perfiles asociados a una oferta que encaja.

Quedan fuera:

- los posts y los mensajes de LinkedIn;
- el envío de candidaturas;
- otras webs de empleo;
- la ejecución programada: por ahora job-helper se lanza a mano.

## Principios

Todo el código de job-helper cumple estas reglas, también el que todavía no existe: cada issue que añade una funcionalidad las aplica desde el principio.

- **Coste cero.** Sin APIs ni servicios de pago. El modelo corre en local con Ollama.
- **Comportamiento humano en LinkedIn.** job-helper usa el Chrome real de la persona, con su sesión: el Google Chrome instalado, visible, ni headless ni Chromium, con el perfil dedicado `.job-helper/chrome-profile` y nunca el perfil personal. Da los pasos de uno en uno, nunca en paralelo. Hace pausas al azar y dedica a cada oferta un tiempo de lectura según su longitud. Escribe letra a letra y comete algún error que luego corrige. No trabaja de madrugada ni a la misma hora cada día.
- **Límite diario.** Siempre hay un límite diario de ofertas y otro de perfiles. Los números salen de `criteria.yaml` y cada persona los ajusta, pero el límite no se puede quitar.
- **Freno de emergencia.** Ante un captcha, una actividad inusual o la sesión cerrada, el proceso para, avisa y deja un bloqueo que solo la persona quita.
- **Los datos de la persona no salen de su ordenador.** `profile.md`, `criteria.yaml`, `.env`, `.job-helper/` y `data/` quedan fuera de git, y el repositorio solo lleva plantillas con datos inventados.
- **Dependencias con versión exacta.** Cada dependencia de `pyproject.toml` fija una versión exacta.

## Datos personales

- **Rol en el tratamiento:** responsable.
- **Interesados:** la persona que usa la herramienta, los reclutadores cuyos perfiles visita y las personas que LinkedIn muestra en el equipo de contratación de las ofertas que abre. Sin menores de 14 años.
- **Categorías especiales:** no.
- **Estado de la DPIA:** no necesaria, por uso personal y volumen bajo: pocos perfiles al día.

### Equipo de contratación de las ofertas

Al abrir una oferta, job-helper lee el nombre visible de la primera persona del equipo de contratación que LinkedIn muestra en ella. Ni su cargo, ni su perfil, ni su foto, ni las demás personas del equipo. El nombre sirve para saber quién contrata y decidir si la oferta interesa. Solo vive en memoria durante la ejecución y se pierde al terminar el proceso: no va al log, a ningún fichero ni a un modelo de IA. La base es el interés legítimo de la persona usuaria (RGPD 6.1.f): quien contrata publica su nombre en la propia oferta, en su papel profesional. Esta nota sustituye a informar una a una a esas personas (RGPD 14.5.b); si algún día job-helper usa el nombre para escribirles, hay que informarlas en la primera comunicación (RGPD 14.3.b).

### Estado de las ofertas y perfil

job-helper guarda en `data/offer-state.sqlite` el estado de cada oferta que devuelve la búsqueda: su ID de LinkedIn, su estado (vista, rechazada o solicitada) y la fecha en que se marcó. Nada más. Sirve para no volver a abrir una oferta ya vista, rechazada o solicitada. El fichero vive en `data/`, que git ignora, no sale del ordenador y se conserva hasta que la persona lo borra: job-helper no lo borra ni lo recorta.

El texto de `profile.md` se lee del fichero local en cada ejecución, solo en memoria, para sacar los términos del stack y puntuar las ofertas. No se guarda en ningún sitio.

Ese estado y ese perfil los trata la propia persona usuaria, en su ordenador y para su búsqueda de empleo, sin que nada salga de él: quedan en la excepción doméstica (RGPD 2.2.c) y no necesitan una base del RGPD 6. La excepción no cubre el nombre de contratación: sigue con la base del apartado anterior y no va al estado de las ofertas, al log ni a ningún fichero.
