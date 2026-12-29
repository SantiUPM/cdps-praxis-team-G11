# Especificación Formal del Sistema — `TEAM-G11`

- **Escenario:** `E1_Containers` (detallado), `E2_K8s_Core` y `E3_K8s_Resilience` (previstos; se amplían al llegar a cada bloque)
- **Versión de especificación:** `v0.1`
- **Commit de diseño previo (Paso 0):** `pendiente` (se anota en el siguiente commit)
- **Estado del diseño previo:** `APROBADO`

## 1. Fronteras y parámetros del sistema

El sistema es un portal Wagtail con una base de datos PostgreSQL 16. Se maneja con una CLI que no usa `sudo` y tiene cinco órdenes: `define`, `start`, `status`, `stop` y `undefine`.

Tratamos Wagtail como un servicio **sin estado**: las páginas, los usuarios y la configuración del sitio están en PostgreSQL, que es la parte **con estado**. Hay una excepción conocida: las imágenes y los documentos que se suben se guardan dentro del contenedor de Wagtail y se pierden al recrearlo. Queda fuera del alcance de `v0.1`; la solución sería un almacenamiento compartido.

### Configuración de entrada (`E1`)

Las 11 variables son obligatorias.

| Variable | Valor válido |
| :--- | :--- |
| `PROJECT_NAME` | Empieza por `cdps-g11-` y solo usa `[a-z0-9-]` |
| `TEAM_ID` | `G11` |
| `TEAM_HASH` | `d9e5` |
| `SITE_TITLE` | `CDPS 26-27 · Equipo G11 · Grupo-G11` |
| `APP_PORT` | Entero en `[18110, 18119]` |
| `DJANGO_SECRET_KEY` | 32 caracteres como mínimo |
| `DB_PASSWORD` | 12 caracteres como mínimo |
| `DB_NAME` | No vacío |
| `DB_USER` | No vacío, ni `root` ni `postgres` |
| `DJANGO_DEBUG` | `true` o `false`; en la entrega, `false` |
| `ALLOWED_HOSTS` | No vacío; en local, `localhost,127.0.0.1` |

- La configuración se valida antes de tocar Docker.
- Se rechazan los valores de ejemplo de `.env.example` (los que empiezan por `CAMBIAR`), aunque cumplan la longitud mínima.
- Si algo falta o no es válido, se muestran todos los errores a la vez, se termina con `exit 1` y no se crea ningún contenedor.
- PostgreSQL no se publica al exterior: solo se accede a él desde la red `cdps-g11-net`.

### Marca de agua

`/cdps-status` lleva siempre la cabecera `X-CDPS-Team: G11-d9e5`, tanto con 200 como con 503, y devuelve un JSON con 8 campos: `team_id`, `team_hash`, `stage`, `hostname`, `db_status`, `db_latency_ms`, `wagtail_version` y `timestamp`.

### Límites de los siguientes bloques

- **Namespace Kubernetes:** `cdps-g11-core`
- **Réplicas de Wagtail (`E2`):** `n ∈ [2, 5]`. Fuera de rango, `exit 1`.
- **Entrada (`E2`, Eje A):** Envoy Gateway.
- **Observabilidad (`E3`):** Prometheus lee `/metrics` cada `10s` y Grafana lo muestra.
- **Caos (`E3`, Eje B):** la ficha asigna `db_network_isolation`, que el enunciado actual no contempla. Pendiente de confirmar con los profesores.

## 2. Estados discretos y transiciones

| Estado | Precondición | Transición permitida | Postcondición esperada |
| :--- | :--- | :--- | :--- |
| `UNINITIALIZED` | No hay configuración activa (`E1`) ni namespace (`E2`) | `define` | Configuración validada y guardada. Todavía no se atiende tráfico. |
| `DEFINED` | Configuración válida | `start` | `/cdps-status` responde 200 en 90 s como máximo: pasa a `RUNNING`. |
| `DEFINED` | `start` no llega a 200 en 90 s | (fallo de `start`) | Se muestran los logs y se termina con `exit 1`. Sigue en `DEFINED`, con los contenedores creados para poder diagnosticar. Se corrige y se repite `start`, o se limpia con `undefine`. |
| `RUNNING` | Wagtail y PostgreSQL en marcha | fallo de un componente | Se cumplen los invariantes del apartado 3. |
| `RUNNING` | Solicitud de parada | `stop` | Servicio parado. Los datos y la configuración se conservan. |
| `STOPPED` | Configuración activa | `start` | Vuelve a `RUNNING` con los mismos datos. |
| `DEFINED / RUNNING / STOPPED` | Desmantelamiento | `undefine` | Vuelve a `UNINITIALIZED`: se eliminan contenedores, red y la configuración activa (`.active.env`). En `E1`, los datos solo se borran con `--purge-volumes`. |

`status` no cambia de estado: muestra los contenedores y la respuesta de `/cdps-status`. Termina con 0 si responde 200 y con 1 en cualquier otro caso.

## 3. Invariantes formales (contratos verificables)

- **Invariante 1 (cae PostgreSQL, `E1`).** Mientras PostgreSQL no responde, la web lo dice y Wagtail no se reinicia. Cuando vuelve, se recupera sin que nadie intervenga, porque `/cdps-status` consulta la base de datos en cada petición. Prueba: `E1-T5`.
  ```text
  PostgreSQL caído      ⇒  /cdps-status == 503  ∧  reinicios(Wagtail) no cambia
  PostgreSQL recuperado ⇒  /cdps-status == 200 en ≤ 60 s
  ```
- **Invariante 2 (los datos sobreviven, `E1`).** Borrar y volver a crear el contenedor de PostgreSQL no pierde páginas. Prueba: `E1-T3`.
  ```text
  id_contenedor(después) ≠ id_contenedor(antes)  ∧  páginas(después) == páginas(antes)
  ```
- **Invariante 3 (cae Wagtail, `E1`).** Si se cae el proceso de Wagtail, Docker lo levanta en menos de 1 minuto y no se pierde nada de lo guardado. Mientras tanto la web no responde: con una sola copia no se puede evitar. Prueba: `E1-T4`.
  - **Cómo se provoca:** `docker exec wagtail_cdps_11 sh -c 'kill -QUIT 1'`, que termina el proceso principal desde dentro del contenedor.
  - **Diferencia con el enunciado:** el enunciado usa `docker kill`. Al probarlo, el contenedor se queda en `Exited (137)`: Docker lo trata como una parada manual y no aplica `restart: unless-stopped`. En ese caso hay que recuperarlo con `start`.
  ```text
  proceso(Wagtail) termina  ⇒  /cdps-status == 200 en < 60 s  ∧  páginas(después) == páginas(antes)
  ```
- **Invariante 4 (configuración inválida, `E1`).** Con un dato mal no arranca nada. Prueba: `E1-T1`.
  ```text
  configuración inválida  ⇒  exit == 1  ∧  contenedores creados == 0
  ```
- **Invariante 5 (marca de agua, `E1`).** El despliegue se identifica siempre como nuestro. Prueba: `E1-T2`.
  ```text
  RUNNING sin fallos  ⇒  /cdps-status == 200  ∧  X-CDPS-Team == "G11-d9e5"  ∧  JSON con los 8 campos
  ```
- **Invariante 6 (limpieza completa, `E1`).** `undefine --purge-volumes` no deja restos. Prueba: `E1-T6`.
  ```text
  undefine --purge-volumes  ⇒  contenedores == 0  ∧  redes == 0  ∧  volúmenes == 0   (los del equipo)
  ```
- **Invariante 7 (disponibilidad, `E2`).** Con al menos 2 réplicas listas, borrar una no provoca ningún error al usuario. Prueba: `E2-T3`.
  ```text
  n_listas ≥ 2  ∧  se borra 1 Pod  ⇒  errores(502, 503, conexión) == 0  ∧  n/n listas en ≤ 90 s
  ```
- **Invariante 8 (observabilidad, `E3`).** Una caída de PostgreSQL se ve en las gráficas y no reinicia Wagtail. Prueba: `E3-T3`.
  ```text
  PostgreSQL caído  ⇒  cdps_db_up == 0  ∧  /cdps-live == 200  ∧  reinicios(Wagtail) no cambia
  ```

## 4. Análisis de modos de fallo (`[FALSIFIED_BY]` / `[TENSION]`)

| Dependencia / Recurso | Escenario de fallo | Qué podría romper el invariante | Mitigación declarativa exigida | Señal de telemetría |
| :--- | :--- | :--- | :--- | :--- |
| Wagtail (`E1`) | Se cae el proceso | Que nadie lo vuelva a levantar (Inv. 3) | `restart: unless-stopped` | `curl` sin respuesta; `docker ps` muestra que acaba de arrancar |
| PostgreSQL (`E1`) | Se detiene | Responder 200 sin base de datos (Inv. 1) | `/cdps-status` hace una consulta real en cada petición | HTTP 503 con `"db_status": "error"` |
| Contenedor de PostgreSQL (`E1`) | Se borra y se crea otro | Guardar los datos dentro del contenedor (Inv. 2) | Volumen `cdps-g11-pgdata` | Cambia el ID en `docker ps` y la página creada sigue ahí |
| Configuración (`E1`) | Falta un dato o está fuera de rango | Arrancar a medias (Inv. 4) | Validar en `define`, antes de usar Docker | Lista de errores en la terminal y `exit 1` |
| Orden de arranque (`E1`) | Wagtail arranca antes de que PostgreSQL esté listo | La migración falla y `start` no llega a 200 | `healthcheck` en `db` y `depends_on: service_healthy` | Errores de conexión en `docker logs` de Wagtail |
| Contraseña de PostgreSQL (`E1`) | Se cambia `DB_PASSWORD` con el volumen ya creado | PostgreSQL conserva la antigua y Wagtail no puede conectarse | Ninguna automática: volver a la contraseña anterior, cambiarla dentro de PostgreSQL o borrar los datos con `--purge-volumes` | `password authentication failed` en `docker logs`; `start` termina con 1 |
| Ficheros subidos a Wagtail (`E1`) | Se recrea su contenedor | Las imágenes y los documentos no están en PostgreSQL | Ninguna en `v0.1`: limitación conocida | La página sigue, pero sin sus imágenes |
| Pod de Wagtail (`E2`) | Se borra con tráfico | Enviar peticiones a un Pod que se está apagando (Inv. 7) | `readinessProbe` + `preStop` | Códigos 502/503 durante el sondeo |
| PostgreSQL (`E3`) | Se detiene | Que la sonda de vida dependa de la base de datos y reinicie Wagtail en cadena (Inv. 8) | `livenessProbe` en `/cdps-live`, separada de `readinessProbe` | `cdps_db_up` y número de reinicios de los Pods |

## 5. Revisión del diseño previo (Paso 0)

- [x] Escrito y comiteado **antes** de pedir código a ningún LLM.
- [x] Validado en papel por todos los miembros del equipo.
- **Revisado por (docente):** `________________` | **Fecha:** `____-__-__`
