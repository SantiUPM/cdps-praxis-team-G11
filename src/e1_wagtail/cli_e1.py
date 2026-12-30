#!/usr/bin/env python3
"""CLI del Bloque 1: define, start, status, stop y undefine."""

import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

# --- Dónde está cada fichero ---
AQUI = Path(__file__).resolve().parent
FICHA = AQUI.parent.parent / "team_G11_params.yaml"
ACTIVO = AQUI / ".active.env"
ESPERA_MAX = 90  # segundos

# --- Variables que no pueden faltar ---
OBLIGATORIAS = [
    "PROJECT_NAME", "TEAM_ID", "TEAM_HASH", "SITE_TITLE", "APP_PORT",
    "DJANGO_SECRET_KEY", "DJANGO_DEBUG", "ALLOWED_HOSTS",
    "DB_NAME", "DB_USER", "DB_PASSWORD",
]


def fallo(mensaje):
    """Explica el error y termina con exit 1."""
    print(f"ERROR: {mensaje}", file=sys.stderr)
    sys.exit(1)


def leer_env(ruta):
    """Lee un fichero CLAVE=valor y lo devuelve como diccionario."""
    datos = {}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            datos[clave.strip()] = valor.strip().strip("'\"")
    return datos


def validar(env):
    """Revisa todo y devuelve la lista de errores (vacía si está bien)."""
    ficha = yaml.safe_load(FICHA.read_text(encoding="utf-8"))
    e1 = ficha["e1_containers"]
    errores = []

    # 1. Que no falte ninguna
    for nombre in OBLIGATORIAS:
        if not env.get(nombre):
            errores.append(f"falta la variable {nombre}")
    if errores:
        return errores

    # 2. El puerto: un número dentro de nuestro rango
    puerto, pmin, pmax = env["APP_PORT"], e1["app_port_min"], e1["app_port_max"]
    if not puerto.isdecimal() or not pmin <= int(puerto) <= pmax:
        errores.append(f"APP_PORT debe ser un número entre {pmin} y {pmax}")

    # 3. Las contraseñas
    if len(env["DJANGO_SECRET_KEY"]) < 32:
        errores.append("DJANGO_SECRET_KEY necesita al menos 32 caracteres")
    if len(env["DB_PASSWORD"]) < 12:
        errores.append("DB_PASSWORD necesita al menos 12 caracteres")
    if env["DB_USER"] in ("root", "postgres"):
        errores.append("DB_USER no puede ser un usuario administrador")
    for clave, valor in env.items():
        if valor.startswith("CAMBIAR"):
            errores.append(f"{clave} sigue con el valor de la plantilla")
        if "'" in valor:
            errores.append(f"{clave} no puede llevar comillas simples")

    # 4. Regla adicional de nuestra ficha: el prefijo del proyecto
    prefijo = e1["resource_prefix"]
    if not re.fullmatch(prefijo + "[a-z0-9-]+", env["PROJECT_NAME"]):
        errores.append(f"PROJECT_NAME debe empezar por {prefijo} y usar solo a-z, 0-9 y -")

    # 5. La marca de agua del equipo
    if env["TEAM_ID"] != ficha["team_id"]:
        errores.append(f"TEAM_ID debe ser {ficha['team_id']}")
    if env["TEAM_HASH"] != ficha["team_hash"]:
        errores.append(f"TEAM_HASH debe ser {ficha['team_hash']}")
    titulo = ficha["watermark"]["wagtail_site_title"]
    if env["SITE_TITLE"] != titulo:
        errores.append(f"SITE_TITLE debe ser {titulo}")
    if env["DJANGO_DEBUG"] not in ("true", "false"):
        errores.append("DJANGO_DEBUG debe ser true o false")

    return errores


def define(fichero):
    """Valida el fichero y, si está bien, lo guarda en .active.env."""
    ruta = Path(fichero)
    if not ruta.is_file():
        fallo(f"no existe el fichero {fichero}")
    env = leer_env(ruta)
    errores = validar(env)
    if errores:
        fallo(f"{fichero} no es válido:\n  - " + "\n  - ".join(errores))

    ACTIVO.touch(mode=0o600)  # solo lo puede leer su dueño
    ACTIVO.write_text("".join(f"{v}='{env[v]}'\n" for v in OBLIGATORIAS), encoding="utf-8")
    print("Configuración válida, guardada en .active.env")


def compose(*args):
    """Ejecuta docker compose con nuestra configuración activa."""
    if not ACTIVO.exists():
        fallo("no hay configuración activa. Ejecuta antes: define <fichero.env>")
    base = ["docker", "compose", "--env-file", str(ACTIVO), "-f", str(AQUI / "compose.yaml")]
    return subprocess.run(base + list(args)).returncode


def preguntar_web():
    """Consulta /cdps-status. Devuelve (código HTTP, texto); 0 si nadie responde."""
    puerto = leer_env(ACTIVO)["APP_PORT"]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/cdps-status", timeout=5) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as error:  # contesta, pero con error (503)
        return error.code, error.read().decode()
    except OSError:  # no contesta nadie
        return 0, ""


def start():
    """Arranca todo y espera, como mucho 90 segundos, a que la web responda bien."""
    if compose("up", "-d") != 0:
        compose("logs", "--tail", "30")
        fallo("docker compose no ha podido arrancar")
    inicio = time.monotonic()
    while time.monotonic() - inicio < ESPERA_MAX:
        codigo, texto = preguntar_web()
        if codigo == 200 and '"db_status": "ok"' in texto:
            print(f"Listo en {time.monotonic() - inicio:.1f} segundos")
            return
        time.sleep(1)
    compose("logs", "--tail", "30")
    fallo(f"la web no ha respondido bien en {ESPERA_MAX} segundos")


def status():
    """Enseña los contenedores y lo que responde la web."""
    compose("ps", "--all")
    codigo, texto = preguntar_web()
    print(f"\n/cdps-status -> {codigo or 'sin respuesta'}\n{texto}")
    if codigo != 200:
        sys.exit(1)


def stop():
    """Para los contenedores. Los datos no se tocan."""
    if compose("stop") != 0:
        fallo("no se han podido parar los contenedores")
    print("Contenedores parados. Los datos siguen guardados.")


def undefine(borrar_datos):
    """Quita contenedores y red. Los datos, solo si se pide."""
    args = ["down", "--volumes"] if borrar_datos else ["down"]
    if ACTIVO.exists():
        if compose(*args) != 0:
            fallo("no se ha podido desmontar")
        ACTIVO.unlink()
    elif borrar_datos:  # ya no hay contenedores, pero el disco puede seguir ahí
        ficha = yaml.safe_load(FICHA.read_text(encoding="utf-8"))
        subprocess.run(["docker", "volume", "rm", "--force", ficha["e1_containers"]["volume_name"]], check=True)
    print("Todo desmontado y datos borrados." if borrar_datos else "Todo desmontado. Los datos se conservan.")


# --- Qué orden han pedido ---
orden = sys.argv[1:]
if len(orden) == 2 and orden[0] == "define":
    define(orden[1])
elif orden == ["start"]:
    start()
elif orden == ["status"]:
    status()
elif orden == ["stop"]:
    stop()
elif orden == ["undefine"]:
    undefine(False)
elif orden == ["undefine", "--purge-volumes"]:
    undefine(True)
else:
    fallo("uso: ./cli_e1.sh define <fichero.env> | start | status | stop | undefine [--purge-volumes]")