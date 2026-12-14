#!/usr/bin/env python3
"""
Suite automatizada de pruebas funcionales y de seguridad - Sistema Atlas
ISY1102 Seguridad y Calidad en el Desarrollo de Software
Evaluacion Final Transversal (EFT) - Iteracion sobre la version ETA

Cobertura: cada requisito de la ERS v2.0 (RF-1.1 a RF-6.1, NFR-SEG-1 a 9,
NFR-PERF, NFR-USAB, NFR-DIS, NFR-COMPAT, RB-1 a RB-5, restricciones 2.4 e
interfaces 3.1) queda trazado al menos a un caso. Los requisitos que se
verifican con otra herramienta (Lighthouse, k6/JMeter, Playwright + axe,
sesion de usabilidad) se registran en la matriz de trazabilidad del informe.
Las pruebas de penetracion se mapean a OWASP WSTG v4.2.

Herencia: el arnes (HTTP, evidencia, salida) proviene de atlas_seguridad.py
(EP3). Los casos con el mismo ID que en la EP3 verifican el mismo criterio
para permitir la comparacion entre versiones.

Uso:
  python pruebas/api/atlas_eft.py
Variables de entorno: API_URL, FRONT_URL, HTTP_FRONT_URL, CICLO, VERSION_SUT,
OUT_DIR, DB_CONTAINER, API_CONTAINER, FRONT_CONTAINER, SOLO (ver EP3).
Salida: resultados.json (evidencia completa por caso) y resumen.md.
"""
import base64
import concurrent.futures
import datetime
import hashlib
import hmac
import json
import os
import re
import ssl
import statistics
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid

API = os.environ.get("API_URL", "http://127.0.0.1:4451").rstrip("/")
FRONT = os.environ.get("FRONT_URL", "http://127.0.0.1:3351").rstrip("/")
HTTP_FRONT = os.environ.get("HTTP_FRONT_URL", "http://127.0.0.1:3351").rstrip("/")
CICLO = os.environ.get("CICLO", "ETA")
VERSION_SUT = os.environ.get("VERSION_SUT", "eta-base")
OUT_DIR = os.environ.get("OUT_DIR", "resultados")
DB_CONTAINER = os.environ.get("DB_CONTAINER", "atlas-postgres-et")
API_CONTAINER = os.environ.get("API_CONTAINER", "atlas-backend-et")
FRONT_CONTAINER = os.environ.get("FRONT_CONTAINER", "atlas-frontend-et")
INSECURE_TLS = os.environ.get("INSECURE_TLS") == "1"
SOLO = [x.strip() for x in os.environ.get("SOLO", "").split(",") if x.strip()]

ADMIN = ("admin", "admin")
EDITOR = ("editor", "editor")
# Contrasena que cumple la politica del ERS 2.4 (12+ caracteres, mayuscula,
# minuscula, numero y simbolo). Es un dato de prueba sintetico.
CLAVE_FUERTE = "Atlas#Prueba2026"
SFX = datetime.datetime.now().strftime("%m%d%H%M%S")

SSL_CTX = ssl.create_default_context()
if INSECURE_TLS:
    SSL_CTX.check_hostname = False
    SSL_CTX.verify_mode = ssl.CERT_NONE

PATRONES_INTERNOS = re.compile(
    r"duplicate key|violates|constraint|syntax error|invalid input syntax|"
    r"relation \"|column \"|pg_|ECONNREFUSED|at .*\.js:\d+|stack|SequelizeError|"
    r"null value in column",
    re.I,
)

# --------------------------------------------------------------------------
# Utilidades HTTP
# --------------------------------------------------------------------------


class SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(
    SinRedireccion(), urllib.request.HTTPSHandler(context=SSL_CTX)
)


class Resp:
    def __init__(self, status, headers, body, ms, metodo, url, req_headers, req_body):
        self.status = status
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.body = body
        self.ms = ms
        self.metodo = metodo
        self.url = url
        self.req_headers = req_headers
        self.req_body = req_body
        try:
            self.json = json.loads(body) if body else None
        except ValueError:
            self.json = None

    def texto(self, n=700):
        b = self.body or ""
        if isinstance(b, bytes):
            return f"<{len(b)} bytes binarios>"
        return b if len(b) <= n else b[:n] + f"... (+{len(b) - n} caracteres)"


def ocultar(valor):
    """Oculta tokens en la evidencia: muestra solo el inicio."""
    if not valor:
        return valor
    return re.sub(r"(eyJ[A-Za-z0-9_-]{6})[A-Za-z0-9._-]+", r"\1…", str(valor))


def http(metodo, ruta, body=None, token=None, headers=None, raw=None,
         content_type=None, base=None, timeout=90):
    url = ruta if ruta.startswith("http") else (base or API) + ruta
    h = {"Accept": "application/json"}
    data = None
    if raw is not None:
        data = raw
        if content_type:
            h["Content-Type"] = content_type
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    if token:
        h["Authorization"] = f"Bearer {token}"
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, method=metodo, headers=h)
    t0 = time.perf_counter()
    try:
        with OPENER.open(req, timeout=timeout) as r:
            cuerpo = r.read()
            status, rh = r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        cuerpo = e.read()
        status, rh = e.code, dict(e.headers or {})
    ms = (time.perf_counter() - t0) * 1000
    ctype = (rh.get("Content-Type") or rh.get("content-type") or "")
    if "json" in ctype or "text" in ctype or not ctype:
        try:
            cuerpo = cuerpo.decode("utf-8")
        except UnicodeDecodeError:
            pass
    req_body = None
    if body is not None:
        req_body = json.dumps(body, ensure_ascii=False)
    elif raw is not None:
        req_body = f"<multipart/binario {len(raw)} bytes>"
    req_h = {k: (ocultar(v) if k == "Authorization" else v) for k, v in h.items()}
    return Resp(status, rh, cuerpo, ms, metodo, url, req_h, req_body)


def multipart(campos, archivos):
    limite = "----AtlasQA" + uuid.uuid4().hex
    partes = []
    for k, v in campos.items():
        partes.append(
            f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        )
    for k, (nombre, contenido, ctype) in archivos.items():
        partes.append(
            (f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"; "
             f"filename=\"{nombre}\"\r\nContent-Type: {ctype}\r\n\r\n").encode()
            + contenido + b"\r\n"
        )
    partes.append(f"--{limite}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={limite}"


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64url_dec(s):
    s += "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s)


def jwt_payload(token):
    try:
        return json.loads(b64url_dec(token.split(".")[1]))
    except Exception:
        return None


def jwt_firmar(payload, secreto, alg="HS256"):
    cab = b64url(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    cue = b64url(json.dumps(payload).encode())
    if alg == "none":
        return f"{cab}.{cue}."
    firma = hmac.new(secreto.encode(), f"{cab}.{cue}".encode(), hashlib.sha256).digest()
    return f"{cab}.{cue}.{b64url(firma)}"


def psql(sql):
    """Consulta de verificacion directa a la base (solo lectura del arnes)."""
    out = subprocess.run(
        ["docker", "exec", DB_CONTAINER, "psql", "-U", "postgres", "-d", "atlas",
         "-t", "-A", "-F", "|", "-c", sql],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip())
    return out.stdout.strip()


def docker(*args, timeout=120):
    out = subprocess.run(["docker", *args], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=timeout)
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def login(usuario, clave):
    r = http("POST", "/autenticacion/login", {"nombre_usuario": usuario, "password": clave})
    token = r.json.get("token") if isinstance(r.json, dict) else None
    return r, token


def registrar(datos):
    """Registro público. Desde la v1.4 la ruta es POST /registro; en la v1.0 era POST /empresas."""
    r = http("POST", "/registro", datos)
    if r.status == 404:
        r = http("POST", "/empresas", datos)
    return r


PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
       b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")
EXE = b"MZ\x90\x00\x03\x00\x00\x00\x04\x00\x00\x00\xff\xff" + b"\x00" * 200

# --------------------------------------------------------------------------
# Registro de casos y evidencia
# --------------------------------------------------------------------------

CASOS = []


class Caso:
    def __init__(self, id, nombre, requisitos, tipo, herramienta, esperado, owasp=""):
        self.id = id
        self.nombre = nombre
        self.requisitos = requisitos
        self.tipo = tipo
        self.herramienta = herramienta
        self.esperado = esperado
        self.owasp = owasp
        self.pasos = []
        self.estado = None
        self.nota = ""
        self.inicio = None
        self.fin = None

    def paso(self, descripcion, ok, resp=None, obtenido="", consulta=None):
        p = {"descripcion": descripcion, "ok": bool(ok), "obtenido": obtenido}
        if resp is not None:
            p["peticion"] = {
                "metodo": resp.metodo,
                "url": resp.url,
                "cabeceras": resp.req_headers,
                "cuerpo": ocultar(resp.req_body),
            }
            p["respuesta"] = {
                "status": resp.status,
                "ms": round(resp.ms, 1),
                "cabeceras": {k: v for k, v in resp.headers.items()
                              if k in ("content-type", "x-powered-by", "access-control-allow-origin",
                                       "strict-transport-security", "content-security-policy",
                                       "x-content-type-options", "x-frame-options", "location",
                                       "x-total-count", "retry-after", "server", "referrer-policy",
                                       "ratelimit-remaining", "ratelimit-limit")},
                "cuerpo": ocultar(resp.texto()),
            }
            if not obtenido:
                p["obtenido"] = f"HTTP {resp.status}"
        if consulta is not None:
            p["consulta"] = consulta
        self.pasos.append(p)
        return ok

    def a_dict(self):
        return {
            "id": self.id, "nombre": self.nombre, "requisitos": self.requisitos,
            "tipo": self.tipo, "herramienta": self.herramienta, "owasp": self.owasp,
            "esperado": self.esperado, "estado": self.estado, "nota": self.nota,
            "inicio": self.inicio, "fin": self.fin, "pasos": self.pasos,
            "ciclo": CICLO, "version": VERSION_SUT,
        }


def caso(id, nombre, requisitos, tipo, esperado, owasp="", herramienta="atlas_seguridad.py (Python 3, urllib)"):
    def deco(fn):
        CASOS.append((Caso(id, nombre, requisitos, tipo, herramienta, esperado, owasp), fn))
        return fn
    return deco


class Contexto:
    """Datos compartidos entre casos: tokens y registros de prueba."""
    pass


CTX = Contexto()

# --------------------------------------------------------------------------
# Datos de prueba propios de la version ETA
# --------------------------------------------------------------------------
import struct
import zlib


def _png_1x1():
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\xff\xff")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


PNG = _png_1x1()
JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"\x00" * 64 + b"\xff\xd9"
DOCX = b"PK\x03\x04\x14\x00\x06\x00" + b"\x00" * 22 + b"[Content_Types].xml" + b"\x00" * 64
PPTX = b"PK\x03\x04\x14\x00\x06\x00" + b"\x00" * 22 + b"ppt/presentation.xml" + b"\x00" * 64
DOC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 120

TIPOS_DOC = [
    ("contrato.pdf", PDF, "application/pdf"),
    ("anexo.docx", DOCX, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("anexo_antiguo.doc", DOC, "application/msword"),
    ("presentacion.pptx", PPTX, "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ("firma.jpg", JPG, "image/jpeg"),
    ("sello.png", PNG, "image/png"),
]


def multipart_lista(campos, archivos):
    """archivos: lista de (campo, nombre, contenido, content_type); permite repetir el campo."""
    limite = "----AtlasQA" + uuid.uuid4().hex
    partes = []
    for k, v in campos.items():
        partes.append(f"--{limite}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for campo, nombre, contenido, ctype in archivos:
        partes.append((f"--{limite}\r\nContent-Disposition: form-data; name=\"{campo}\"; "
                       f"filename=\"{nombre}\"\r\nContent-Type: {ctype}\r\n\r\n").encode() + contenido + b"\r\n")
    partes.append(f"--{limite}--\r\n".encode())
    return b"".join(partes), f"multipart/form-data; boundary={limite}"


_N = [0]


def cliente(**cambios):
    """Cliente con todos los campos obligatorios de la validacion yup de la version ETA."""
    _N[0] += 1
    n = f"{SFX}{_N[0]:02d}"
    d = {
        "nombre": f"Cliente QA {n}", "correo": f"qa_{n}@cliente.cl", "telefono": "+56922223333",
        "direccion": "Av. Prueba 100", "es_empresa": True, "rut": "11.111.111-1",
        "nombre_fantasia": f"Fantasia {n}", "giro_actividad_economica": "Servicios informaticos",
        "nombre_representante": "Ana Prueba", "cargo_representante": "Gerente",
        "correo_representante": f"rep_{n}@cliente.cl", "telefono_representante": "+56933334444",
        "relacion_representante": "Representante legal", "direccion_calle": "Av. Prueba",
        "direccion_numero": "100", "direccion_ciudad": "Santiago", "direccion_region": "Metropolitana",
        "sitio_web": "https://cliente.example.cl", "telefono_corporativo": "+56224445555",
        "nombre_banco": "Banco de Prueba", "numero_cuenta": f"9{n}", "titular_cuenta": "Titular Prueba",
        "metodo_pago": "transferencia", "dia_pago": "5", "moneda": "CLP",
    }
    d.update(cambios)
    return d


def crear_cliente(token=None, **cambios):
    r = http("POST", "/clientes", cliente(**cambios), token=token or CTX.t_admin)
    return r, (r.json.get("id") if isinstance(r.json, dict) else None)


def crear_contrato(cliente_id, archivos=None, token="__admin__", **campos):
    datos = {"cliente_id": cliente_id, "titulo": f"Contrato QA {SFX}", "descripcion": "Contrato de prueba",
             "fecha_inicio": "2026-01-01", "fecha_fin": "2027-12-31"}
    datos.update(campos)
    lista = [("files", n, b, t) for n, b, t in (archivos if archivos is not None else [TIPOS_DOC[0]])]
    body, ct = multipart_lista(datos, lista)
    tk = CTX.t_admin if token == "__admin__" else token
    r = http("POST", "/contratos", raw=body, content_type=ct, token=tk)
    return r, (r.json.get("id") if isinstance(r.json, dict) else None)


def crear_usuario_empresa(nombre, rol_id=2, token=None, clave=CLAVE_FUERTE):
    r = http("POST", "/empresa-usuarios", {"nombre_usuario": nombre, "contrasena_hash": clave,
                                           "correo": f"{nombre}@prueba.cl", "rol_id": rol_id},
             token=token or CTX.t_admin)
    uid = psql(f"SELECT id FROM usuarios WHERE nombre_usuario = '{nombre}'")
    return r, (int(uid) if uid else None)


def archivos_de(contrato_id, token=None):
    r = http("GET", f"/contratos/{contrato_id}/files", token=token or CTX.t_admin)
    return r, (r.json if isinstance(r.json, list) else [])


def auditoria_desde(marca, patron):
    return int(psql(f"SELECT count(*) FROM auditoria WHERE id > {int(marca)} AND accion ILIKE '{patron}'") or 0)


def ultima_auditoria():
    return int(psql("SELECT coalesce(max(id),0) FROM auditoria") or 0)


def id_en_bd(tabla, columna, valor):
    """Devuelve el id de la fila cuyo campo coincide (verificacion del efecto real, no solo del codigo HTTP)."""
    v = str(valor).replace("'", "''")
    fila = psql(f"SELECT id FROM {tabla} WHERE {columna}::text = '{v}' ORDER BY id DESC LIMIT 1")
    return int(fila) if fila else None


def fecha(dias):
    return (datetime.date.today() + datetime.timedelta(days=dias)).isoformat()


def preparar():
    CTX.r_admin, CTX.t_admin = login(*ADMIN)
    CTX.r_editor, CTX.t_editor = login(*EDITOR)
    if not CTX.t_admin:
        raise RuntimeError(f"No fue posible iniciar sesion como admin: {CTX.r_admin.status} {CTX.r_admin.texto()}")
    CTX.usuario_b = f"adminb_{SFX}"
    CTX.reg_b = registrar({
        "usuario": {"nombre_usuario": CTX.usuario_b, "contrasena_hash": CLAVE_FUERTE,
                    "correo": f"adminb_{SFX}@prueba.cl"},
        "empresa": {"nombre": f"Empresa B {SFX}", "direccion": "Calle Falsa 123",
                    "telefono": "+56911112222", "correo": f"empresab_{SFX}@prueba.cl"},
        "acepta_politica": True,
    })
    _, CTX.t_b = login(CTX.usuario_b, CLAVE_FUERTE)
    _, CTX.cliente_a = crear_cliente()
    _, CTX.contrato_a = crear_contrato(CTX.cliente_a)
    _, docs = archivos_de(CTX.contrato_a)
    CTX.archivo_a = docs[0]["id"] if docs else None


# --------------------------------------------------------------------------
# RF-1 Autenticacion y sesion
# --------------------------------------------------------------------------


@caso("CP-01", "Inicio de sesión exitoso con credenciales válidas", "RF-1.1, NFR-SEG-9",
      "Funcional", "HTTP 200 con token JWT; claims usuarioId y empresaId; vigencia corta (≤ 2 h); "
      "el token permite consultar /clientes y se registra el evento LOGIN en auditoría.")
def cp01(c):
    r = CTX.r_admin
    c.paso("POST /autenticacion/login con admin responde 200 y entrega token", r.status == 200 and bool(CTX.t_admin), r)
    p = jwt_payload(CTX.t_admin) or {}
    c.paso("El token contiene los claims usuarioId y empresaId", all(k in p for k in ("usuarioId", "empresaId")),
           obtenido=f"claims: {sorted(p.keys())}")
    vig = (p.get("exp", 0) - p.get("iat", 0))
    c.paso("La vigencia del token es corta (≤ 7.200 s)", 0 < vig <= 7200, obtenido=f"exp - iat = {vig} s")
    r2 = http("GET", "/clientes", token=CTX.t_admin)
    c.paso("GET /clientes con el token responde 200", r2.status == 200, r2)
    n = psql("SELECT count(*) FROM auditoria WHERE accion LIKE 'LOGIN%' AND fecha_hora > now() - interval '15 minutes'")
    c.paso("Existe un registro LOGIN reciente en la tabla auditoria", int(n or 0) > 0,
           obtenido=f"{n} registros LOGIN en los últimos 15 minutos")


@caso("CP-02", "Rechazo de credenciales inválidas sin enumeración de usuarios", "RF-1.1, NFR-SEG-9",
      "Funcional / Seguridad", "HTTP 401 con el mismo mensaje para contraseña incorrecta y usuario inexistente; sin token; "
      "un cuerpo vacío responde 400 con el detalle de los campos.", owasp="A07:2021 · WSTG-IDNT-04")
def cp02(c):
    r1, t1 = login("admin", "incorrecta123")
    c.paso("Contraseña incorrecta responde 401 sin token", r1.status == 401 and not t1, r1)
    r2, t2 = login(f"no_existe_{SFX}", "cualquiera")
    c.paso("Usuario inexistente responde 401 sin token", r2.status == 401 and not t2, r2)
    m1 = (r1.json or {}).get("error") if isinstance(r1.json, dict) else r1.body
    m2 = (r2.json or {}).get("error") if isinstance(r2.json, dict) else r2.body
    c.paso("Ambos mensajes son idénticos (no revela si el usuario existe)", m1 == m2, obtenido=f"«{m1}» / «{m2}»")
    r3 = http("POST", "/autenticacion/login", {})
    c.paso("Login sin datos responde 400 con detalle de validación", r3.status == 400 and "detalles" in str(r3.body), r3)


@caso("CP-13", "Cierre de sesión y revocación del token", "RF-1.2, NFR-SEG-9",
      "Funcional / Seguridad", "POST /autenticacion/logout responde 200/204 y el mismo token responde 401 después.",
      owasp="A07:2021 · CWE-613 · WSTG-SESS-06")
def cp13(c):
    r, t = login(*ADMIN)
    r = http("GET", "/clientes", token=t)
    c.paso("Con el token recién emitido, GET /clientes responde 200", r.status == 200, r)
    r = http("POST", "/autenticacion/logout", token=t)
    c.paso("POST /autenticacion/logout responde 200 o 204", r.status in (200, 204), r)
    r = http("GET", "/clientes", token=t)
    c.paso("El token revocado ya no se acepta (401)", r.status == 401, r)


@caso("CP-21", "Bloqueo temporal tras 5 intentos fallidos (15 minutos)", "RF-1.3, NFR-SEG-9",
      "Funcional / Seguridad", "Tras 5 intentos fallidos consecutivos la cuenta queda bloqueada: el 6.º intento, "
      "aun con la contraseña correcta, no entrega token (423/429) e informa el bloqueo.",
      owasp="A07:2021 · CWE-307 · WSTG-ATHN-03")
def cp21(c):
    objetivo = f"bloqueo_{SFX}"
    r, _ = crear_usuario_empresa(objetivo)
    c.paso(f"Se crea el usuario objetivo «{objetivo}» (201)", r.status == 201, r)
    codigos = []
    for i in range(5):
        ri, _ = login(objetivo, f"incorrecta_{i}")
        codigos.append(ri.status)
    c.paso("5 intentos fallidos consecutivos responden 401/423/429", all(x in (401, 423, 429) for x in codigos),
           obtenido=f"Códigos: {codigos}")
    r, t = login(objetivo, CLAVE_FUERTE)
    c.paso("6.º intento con la contraseña correcta: cuenta bloqueada (sin token, 423/429)",
           not t and r.status in (423, 429), r)
    texto = str(r.body).lower()
    c.paso("La respuesta informa el bloqueo y su duración", "bloque" in texto and "15" in texto, r)


@caso("CP-22", "Renovación de sesión mediante refresh token", "ERS 3.1.2, NFR-SEG-9",
      "Funcional / Seguridad", "El login entrega un refresh token y POST /autenticacion/refresh emite un nuevo JWT de corta vigencia; "
      "un refresh token inválido responde 401.", owasp="A07:2021 · WSTG-SESS-07")
def cp22(c):
    r = CTX.r_admin
    cuerpo = r.json if isinstance(r.json, dict) else {}
    rt = cuerpo.get("refreshToken") or cuerpo.get("refresh_token")
    c.paso("La respuesta de login incluye un refresh token", bool(rt), r,
           obtenido=f"Campos de la respuesta: {sorted(cuerpo.keys())}")
    r2 = http("POST", "/autenticacion/refresh", {"refreshToken": rt or "x"})
    c.paso("POST /autenticacion/refresh existe y emite un nuevo token (200)",
           r2.status == 200 and isinstance(r2.json, dict) and bool(r2.json.get("token")), r2)
    r3 = http("POST", "/autenticacion/refresh", {"refreshToken": "token-invalido"})
    c.paso("Un refresh token inválido responde 401", r3.status == 401, r3)


# --------------------------------------------------------------------------
# RF-2 Registro y empresa · Restriccion 2.4 politica de contrasenas
# --------------------------------------------------------------------------


@caso("CP-09", "Registro de usuario y creación de empresa", "RF-2.1, RF-2.2, RF-2.3, RB-1",
      "Funcional / Reglas de negocio", "Registro válido 201; el primer usuario queda como administrador; puede iniciar sesión "
      "y consultar el dashboard; correo de empresa duplicado rechazado (400/409) sin registros parciales.")
def cp09(c):
    c.paso("Registro válido de usuario y empresa responde 201", CTX.reg_b.status == 201, CTX.reg_b)
    rol = psql(f"SELECT r.nombre FROM empresa_usuarios eu JOIN usuarios u ON u.id = eu.usuario_id "
               f"JOIN roles r ON r.id = eu.rol_id WHERE u.nombre_usuario = '{CTX.usuario_b}'")
    c.paso("El primer usuario de la empresa obtiene el rol administrador", rol == "administrador",
           obtenido=f"rol asignado: «{rol}»")
    r = http("GET", "/contratos/dashboard", token=CTX.t_b)
    c.paso("El usuario registrado inicia sesión y obtiene su dashboard (200)", r.status == 200 and bool(CTX.t_b), r)
    antes = psql("SELECT count(*) FROM usuarios")
    r = registrar({
        "usuario": {"nombre_usuario": f"dup_{SFX}", "contrasena_hash": CLAVE_FUERTE, "correo": f"dup_{SFX}@prueba.cl"},
        "empresa": {"nombre": "Empresa duplicada", "correo": f"empresab_{SFX}@prueba.cl"},
        "acepta_politica": True})
    despues = psql("SELECT count(*) FROM usuarios")
    c.paso("RB-1: correo de empresa duplicado se rechaza (400 o 409)", r.status in (400, 409), r)
    c.paso("No quedan registros parciales (operación atómica)", antes == despues,
           obtenido=f"usuarios antes: {antes} · después: {despues}")


@caso("CP-23", "Política de contraseñas (12 caracteres, mayúscula, minúscula, número y símbolo)", "ERS 2.4, RF-2.1, RF-3.1",
      "Seguridad / Validación", "El registro y la creación de usuarios rechazan (400) contraseñas que no cumplen la política; "
      "una contraseña que la cumple se acepta.", owasp="A07:2021 · CWE-521 · WSTG-ATHN-07")
def cp23(c):
    debiles = [("6 caracteres («Abc12!»)", "Abc12!"), ("12 minúsculas («abcdefghijkl»)", "abcdefghijkl"),
               ("sin símbolo («Abcdefghijk1»)", "Abcdefghijk1"), ("sin mayúscula («abcdefghij1!»)", "abcdefghij1!")]
    for i, (desc, clave) in enumerate(debiles):
        r = registrar({"usuario": {"nombre_usuario": f"debil{i}_{SFX}", "contrasena_hash": clave,
                                   "correo": f"debil{i}_{SFX}@prueba.cl"},
                       "empresa": {"nombre": f"Empresa débil {i} {SFX}", "correo": f"debil_emp{i}_{SFX}@prueba.cl"},
                       "acepta_politica": True})
        c.paso(f"Registro con contraseña de {desc} se rechaza (400)", r.status == 400, r)
    r, _ = crear_usuario_empresa(f"debil_eu_{SFX}", clave="abcdef")
    c.paso("Alta de usuario por el administrador con «abcdef» se rechaza (400)", r.status == 400, r)
    r, _ = crear_usuario_empresa(f"fuerte_eu_{SFX}")
    c.paso("Control positivo: una contraseña que cumple la política se acepta (201)", r.status == 201, r)


# --------------------------------------------------------------------------
# RF-3 Usuarios y roles · RB-4 · RB-5
# --------------------------------------------------------------------------


@caso("CP-10", "Gestión de usuarios y roles de la empresa", "RF-3.1, RF-3.3, RB-2",
      "Funcional / Reglas de negocio", "El administrador crea (201), modifica (200) y elimina (200/204) usuarios de su empresa; "
      "el usuario eliminado no inicia sesión (401); otra empresa no accede a sus datos (403/404).")
def cp10(c):
    nombre = f"editor_qa_{SFX}"
    r, uid = crear_usuario_empresa(nombre)
    c.paso("Administrador crea un usuario editor (201)", r.status == 201, r)
    r, t = login(nombre, CLAVE_FUERTE)
    c.paso("El usuario creado puede iniciar sesión", r.status == 200 and bool(t), r)
    r = http("PUT", f"/usuarios/{uid}", {"correo": f"{nombre}_mod@prueba.cl"}, token=CTX.t_admin)
    c.paso("Administrador modifica el correo del usuario (200)", r.status == 200, r)
    r = http("GET", f"/usuarios/{uid}", token=CTX.t_b)
    c.paso("Administrador de otra empresa no puede consultar el usuario (403/404)", r.status in (403, 404), r)
    r = http("DELETE", f"/usuarios/{uid}", token=CTX.t_admin)
    c.paso("Administrador elimina el usuario (200/204)", r.status in (200, 204), r)
    r, t = login(nombre, CLAVE_FUERTE)
    c.paso("El usuario eliminado no puede iniciar sesión (401)", r.status == 401, r)


@caso("CP-04", "Rol editor de solo lectura", "RF-3.2, RB-4, RB-5, NFR-SEG-4",
      "Seguridad (control de acceso)", "El editor lee (200) y toda escritura responde 403; el administrador sí puede escribir.",
      owasp="A01:2021 · CWE-862 · WSTG-ATHZ-02")
def cp04(c):
    if not CTX.t_editor:
        raise RuntimeError("No se pudo iniciar sesión como editor")
    r = http("GET", "/clientes", token=CTX.t_editor)
    c.paso("Editor: GET /clientes responde 200", r.status == 200, r)
    r, creado = crear_cliente(token=CTX.t_editor)
    c.paso("Editor: POST /clientes responde 403", r.status == 403, r)
    objetivo = creado or CTX.cliente_a
    r = http("PUT", f"/clientes/{objetivo}", cliente(nombre="Modificado por editor"), token=CTX.t_editor)
    c.paso(f"Editor: PUT /clientes/{objetivo} responde 403", r.status == 403, r)
    if creado:
        r = http("DELETE", f"/clientes/{creado}", token=CTX.t_editor)
        c.paso(f"Editor: DELETE /clientes/{creado} responde 403", r.status == 403, r)
    r, kid = crear_contrato(CTX.cliente_a, token=CTX.t_editor, titulo="Contrato del editor")
    c.paso("Editor: POST /contratos responde 403", r.status == 403, r)
    r = http("POST", f"/contratos/{CTX.contrato_a}/share", {"password": "Clave#Editor2026"}, token=CTX.t_editor)
    c.paso("Editor: compartir un contrato responde 403", r.status == 403, r)
    http("DELETE", f"/contratos/{CTX.contrato_a}/share", token=CTX.t_admin)
    r, _ = crear_usuario_empresa(f"creado_por_editor_{SFX}", token=CTX.t_editor)
    c.paso("Editor: crear usuarios en la empresa responde 403", r.status == 403, r)
    r, _ = crear_cliente()
    c.paso("Control positivo: el administrador sí crea clientes (201)", r.status == 201, r)


# --------------------------------------------------------------------------
# RF-4 Clientes
# --------------------------------------------------------------------------


@caso("CP-11", "Validación de campos de clientes en el servidor", "RF-4.1, RF-4.3, NFR-USAB-4",
      "Funcional / Validación", "Datos válidos 201; correo, sitio web, moneda, RUT inválidos, teléfono con letras o nombre vacío "
      "responden 400 indicando el campo; ningún registro inválido se guarda.", owasp="ASVS V5 · WSTG-INPV")
def cp11(c):
    antes = int(psql("SELECT count(*) FROM clientes"))
    r, _ = crear_cliente()
    c.paso("Cliente con datos válidos se crea (201)", r.status == 201, r)
    invalidos = [
        ("correo sin formato", {"correo": "contacto-sin-arroba"}, "correo"),
        ("nombre vacío", {"nombre": ""}, "nombre"),
        ("sitio web que no es URL", {"sitio_web": "no es una url"}, "sitio_web"),
        ("moneda fuera de la lista", {"moneda": "BTC"}, "moneda"),
        ("teléfono con letras", {"telefono": "12-34-abc"}, "telefono"),
        ("RUT con dígito verificador incorrecto", {"rut": "11.111.111-2"}, "rut"),
    ]
    for desc, cambio, campo in invalidos:
        r = http("POST", "/clientes", cliente(**cambio), token=CTX.t_admin)
        indica = campo in str(r.body)
        c.paso(f"Cliente con {desc} se rechaza con 400 indicando el campo «{campo}»", r.status == 400 and indica, r)
    despues = int(psql("SELECT count(*) FROM clientes"))
    c.paso("Solo se guardó el cliente válido", despues - antes == 1,
           obtenido=f"clientes antes: {antes} · después: {despues} (diferencia {despues - antes})")


@caso("CP-06", "Edición y eliminación lógica de clientes con auditoría", "RF-4.2, RF-6.1",
      "Funcional", "PUT actualiza (200); DELETE responde 200/204; el cliente deja de mostrarse (404) pero el registro se conserva "
      "marcado como eliminado (eliminación lógica); queda registro de auditoría.")
def cp06(c):
    r, cid = crear_cliente()
    c.paso("Se crea un cliente de prueba (201)", r.status == 201 and cid, r)
    r = http("PUT", f"/clientes/{cid}", cliente(nombre=f"Cliente Editado {SFX}"), token=CTX.t_admin)
    c.paso("PUT /clientes/:id actualiza el cliente (200)", r.status == 200 and f"Cliente Editado {SFX}" in str(r.body), r)
    r = http("DELETE", f"/clientes/{cid}", token=CTX.t_admin)
    c.paso("DELETE /clientes/:id responde 200 o 204", r.status in (200, 204), r)
    r = http("GET", f"/clientes/{cid}", token=CTX.t_admin)
    c.paso("El cliente eliminado ya no se muestra (404)", r.status == 404, r)
    existe = psql(f"SELECT count(*) FROM clientes WHERE id = {int(cid)}")
    c.paso("El registro se conserva en la base de datos (eliminación lógica)", existe == "1",
           obtenido=f"{existe} registro(s) con id {cid} en la tabla clientes",
           consulta=f"SELECT count(*) FROM clientes WHERE id = {cid}")
    aud = psql(f"SELECT count(*) FROM auditoria WHERE accion LIKE 'CLIENTES_ELIMINAR%' AND accion LIKE '%{int(cid)}%'")
    c.paso("La eliminación queda registrada en auditoría", int(aud or 0) > 0,
           obtenido=f"{aud} registro(s) CLIENTES_ELIMINAR para el id {cid}")
    c.nota = "La confirmación previa a la eliminación (interfaz) se verifica con Playwright."


@caso("CP-24", "Listado de clientes con paginación y filtro por nombre", "RF-4.2",
      "Funcional", "El listado admite paginación (página y tamaño) e informa el total; el filtro por nombre devuelve solo coincidencias.")
def cp24(c):
    marca = f"Filtro Unico {SFX}"
    crear_cliente(nombre=marca)
    r = http("GET", "/clientes/search?name=" + urllib.request.quote(marca), token=CTX.t_admin)
    n = len(r.json) if isinstance(r.json, list) else -1
    c.paso("El filtro por nombre devuelve exactamente la coincidencia", r.status == 200 and n == 1, r,
           obtenido=f"HTTP {r.status} · resultados: {n}")
    total = http("GET", "/clientes", token=CTX.t_admin)
    n_total = len(total.json) if isinstance(total.json, list) else -1
    mejor = None
    for q in ("?page=1&limit=1", "?pagina=1&limite=1", "?offset=0&limit=1"):
        rp = http("GET", "/clientes" + q, token=CTX.t_admin)
        items = rp.json if isinstance(rp.json, list) else ((rp.json or {}).get("data") if isinstance(rp.json, dict) else None)
        if isinstance(items, list) and len(items) == 1:
            mejor = rp
            break
        mejor = mejor or rp
    items = mejor.json if isinstance(mejor.json, list) else ((mejor.json or {}).get("data") if isinstance(mejor.json, dict) else [])
    c.paso("El listado paginado entrega 1 elemento cuando se pide tamaño 1", isinstance(items, list) and len(items) == 1, mejor,
           obtenido=f"HTTP {mejor.status} · elementos devueltos: {len(items) if isinstance(items, list) else '?'} "
                    f"de {n_total} clientes (parámetros probados: page/limit, pagina/limite, offset/limit)")
    c.paso("La respuesta informa el total de registros (X-Total-Count o campo total)",
           "x-total-count" in mejor.headers or (isinstance(mejor.json, dict) and "total" in mejor.json), mejor)


# --------------------------------------------------------------------------
# RF-5 Contratos y documentos · RB-3 · Compartir (ERS 2.2)
# --------------------------------------------------------------------------


@caso("CP-12", "Contratos con múltiples documentos (PDF, DOC, PPT, JPG, PNG)", "RF-5.1, RF-5.2, RB-3",
      "Funcional / Reglas de negocio", "Contrato con título, descripción y fechas 201; 6 documentos de los formatos exigidos quedan "
      "asociados; cada descarga conserva su tipo; .exe y ejecutable renombrado 400/415; 11 MB 413; fecha de término anterior 400; "
      "cliente de otra empresa 400/403/404; un contrato admite un solo cliente.", owasp="A04:2021 · CWE-434 · WSTG-BUSL-08/09")
def cp12(c):
    r, kid = crear_contrato(CTX.cliente_a, archivos=TIPOS_DOC, titulo=f"Contrato multiformato {SFX}")
    c.paso("Se crea un contrato con título, descripción, fechas y 6 documentos (201)", r.status == 201 and kid, r)
    r, docs = archivos_de(kid)
    nombres = sorted(d.get("nombre_archivo", "") for d in docs)
    c.paso("Los 6 documentos (PDF, DOCX, DOC, PPTX, JPG, PNG) quedan asociados al contrato", len(docs) == 6, r,
           obtenido=f"{len(docs)} documentos: {nombres}")
    esperado = {n: t for n, _, t in TIPOS_DOC}
    malos = []
    for d in docs:
        rd = http("GET", f"/contratos/{kid}/file/{d['id']}", token=CTX.t_admin)
        tipo = rd.headers.get("content-type", "")
        if tipo.split(";")[0].strip() != esperado.get(d["nombre_archivo"], "?"):
            malos.append(f"{d['nombre_archivo']} → {tipo}")
    c.paso("Cada documento se descarga con su tipo de contenido correcto", not malos,
           obtenido="Tipos incorrectos: " + ("; ".join(malos) if malos else "ninguno"))
    r, _ = crear_contrato(CTX.cliente_a, archivos=[("malware.exe", EXE, "application/x-msdownload")], titulo="Contrato con exe")
    c.paso("Documento .exe se rechaza (400 o 415)", r.status in (400, 415), r)
    r, _ = crear_contrato(CTX.cliente_a, archivos=[("factura.pdf", EXE, "application/pdf")], titulo="Contrato exe disfrazado")
    c.paso("Ejecutable renombrado a .pdf se rechaza por su contenido (400 o 415)", r.status in (400, 415), r)
    grande = PDF + b"0" * (11 * 1024 * 1024)
    r, _ = crear_contrato(CTX.cliente_a, archivos=[("grande.pdf", grande, "application/pdf")], titulo="Contrato grande")
    c.paso("Documento de 11 MB se rechaza con 413", r.status == 413, r)
    r, _ = crear_contrato(CTX.cliente_a, titulo="Fechas invertidas", fecha_inicio="2027-01-01", fecha_fin="2026-01-01")
    c.paso("Fecha de término anterior a la de inicio se rechaza (400)", r.status == 400, r)
    r, _ = crear_contrato(CTX.cliente_a, token=CTX.t_b, titulo="Contrato cruzado")
    c.paso("Empresa B no puede crear contratos para un cliente de la empresa A (400/403/404)", r.status in (400, 403, 404), r)
    body, ct = multipart_lista({"cliente_id": f"{CTX.cliente_a},{CTX.cliente_a}", "titulo": "Dos clientes",
                                "fecha_inicio": "2026-01-01", "fecha_fin": "2026-12-31"}, [])
    r = http("POST", "/contratos", raw=body, content_type=ct, token=CTX.t_admin)
    c.paso("RB-3: un contrato no admite más de un cliente (400)", r.status == 400, r)


@caso("CP-25", "Documentos en almacenamiento interno referenciado en la base", "RF-5.3, ERS 2.4",
      "Funcional / Arquitectura", "Cada documento se guarda en el almacenamiento interno (sistema de archivos o storage) y la base "
      "guarda su referencia (ruta o clave), no el contenido binario.", herramienta="psql + docker exec")
def cp25(c):
    cols = psql("SELECT string_agg(column_name || ':' || data_type, ', ') FROM information_schema.columns "
                "WHERE table_name = 'documentos_contrato'")
    c.paso("La tabla documentos_contrato guarda una referencia (ruta/clave) y no el binario (bytea)",
           "bytea" not in cols and any(k in cols for k in ("ruta", "path", "storage", "clave", "url")),
           obtenido=f"Columnas: {cols}",
           consulta="SELECT column_name, data_type FROM information_schema.columns WHERE table_name='documentos_contrato'")
    rc, out = docker("exec", API_CONTAINER, "sh", "-c", "ls -1 /app/uploads/contracts 2>/dev/null | wc -l")
    c.paso("El almacenamiento interno del backend contiene los documentos cargados", rc == 0 and out.strip() not in ("", "0"),
           obtenido=f"Archivos en uploads/contracts: {out.strip()}")


@caso("CP-26", "Estado del contrato calculado según fechas (activo, vence, expirado)", "RF-5.4",
      "Funcional", "Cada contrato informa su estado: activo (vigente), vence (término en ≤ 30 días) o expirado (término pasado), "
      "tanto en el listado como en el detalle.")
def cp26(c):
    casos = {"activo": (fecha(-30), fecha(200)), "vence": (fecha(-30), fecha(10)), "expirado": (fecha(-400), fecha(-10))}
    ids = {}
    for est, (fi, ff) in casos.items():
        r, kid = crear_contrato(CTX.cliente_a, titulo=f"Estado {est} {SFX}", fecha_inicio=fi, fecha_fin=ff)
        ids[est] = kid
    c.paso("Se crean 3 contratos con fechas de cada estado (201)", all(ids.values()), obtenido=f"ids: {ids}")
    r = http("GET", "/contratos", token=CTX.t_admin)
    lista = {x.get("id"): x for x in r.json} if isinstance(r.json, list) else {}
    obtenidos = {est: (lista.get(kid) or {}).get("estado") for est, kid in ids.items()}
    c.paso("El listado GET /contratos informa el estado correcto de cada contrato",
           all(obtenidos[e] == e for e in ids), r, obtenido=f"esperado = obtenido: {obtenidos}")
    r = http("GET", f"/contratos/{ids['vence']}", token=CTX.t_admin)
    est = (r.json or {}).get("estado") if isinstance(r.json, dict) else None
    c.paso("El detalle del contrato informa su estado", est == "vence", r, obtenido=f"estado en el detalle: {est}")
    r = http("GET", "/contratos/estados", token=CTX.t_admin)
    mapa = {x.get("id"): x.get("estado") for x in r.json} if isinstance(r.json, list) else {}
    c.paso("GET /contratos/estados clasifica el contrato por vencer y el vencido",
           mapa.get(ids["vence"]) == "por_vencer" and mapa.get(ids["expirado"]) == "vencido", r,
           obtenido=f"vence → {mapa.get(ids['vence'])} · expirado → {mapa.get(ids['expirado'])} "
                    f"(el endpoint devuelve como máximo 3 por estado: {len(mapa)} filas)")


@caso("CP-27", "Subida y descarga de documentos en 10 segundos o menos", "RF-5.2 (criterio de aceptación RF-5)",
      "Rendimiento", "Subir un documento de 9 MB y descargarlo toma ≤ 10 s cada operación; el contenido descargado es idéntico.")
def cp27(c):
    contenido = PDF + os.urandom(9 * 1024 * 1024)
    t0 = time.perf_counter()
    r, kid = crear_contrato(CTX.cliente_a, archivos=[("grande_9mb.pdf", contenido, "application/pdf")], titulo=f"Carga 9MB {SFX}")
    subida = time.perf_counter() - t0
    c.paso("La subida de 9 MB termina en ≤ 10 s (201)", r.status == 201 and subida <= 10, r,
           obtenido=f"HTTP {r.status} · {subida:.2f} s")
    _, docs = archivos_de(kid)
    t0 = time.perf_counter()
    rd = http("GET", f"/contratos/{kid}/file/{docs[0]['id']}" if docs else f"/contratos/{kid}/file", token=CTX.t_admin)
    bajada = time.perf_counter() - t0
    c.paso("La descarga termina en ≤ 10 s (200)", rd.status == 200 and bajada <= 10, rd, obtenido=f"HTTP {rd.status} · {bajada:.2f} s")
    cuerpo = rd.body if isinstance(rd.body, bytes) else str(rd.body).encode()
    igual = hashlib.sha256(cuerpo).hexdigest() == hashlib.sha256(contenido).hexdigest()
    c.paso("El archivo descargado es idéntico al subido (SHA-256)", igual,
           obtenido=f"SHA-256 subido {hashlib.sha256(contenido).hexdigest()[:16]}… · descargado {hashlib.sha256(cuerpo).hexdigest()[:16]}…")


@caso("CP-28", "Compartir documentos de un contrato mediante invitación con contraseña", "ERS 2.2, RF-5.2",
      "Funcional", "El administrador genera un enlace con contraseña; con la contraseña correcta se listan y descargan los documentos "
      "sin sesión; contraseña incorrecta 401; enlace desactivado 403; token inexistente 404.")
def cp28(c):
    clave = "Comparte#2026QA"
    r = http("POST", f"/contratos/{CTX.contrato_a}/share", {"password": clave}, token=CTX.t_admin)
    tok = (r.json or {}).get("shareToken") if isinstance(r.json, dict) else None
    c.paso("Se genera el enlace compartido (200/201) con token", r.status in (200, 201) and bool(tok), r)
    CTX.share_clave = clave
    r = http("POST", f"/public/contratos/{tok}/verify", {"password": clave})
    c.paso("Con la contraseña correcta el contrato se verifica sin sesión (200)", r.status == 200, r)
    r = http("GET", f"/public/contratos/{tok}/files?password=" + urllib.request.quote(clave))
    docs = r.json if isinstance(r.json, list) else []
    c.paso("Se listan los documentos del contrato compartido (200)", r.status == 200 and len(docs) >= 1, r)
    if docs:
        r = http("GET", f"/public/contratos/{tok}/file/{docs[0]['id']}?password=" + urllib.request.quote(clave))
        c.paso("Se descarga un documento compartido (200)", r.status == 200, r)
    r = http("POST", f"/public/contratos/{tok}/verify", {"password": "incorrecta"})
    c.paso("Contraseña incorrecta responde 401", r.status == 401, r)
    r = http("POST", f"/public/contratos/{'0' * 64}/verify", {"password": clave})
    c.paso("Token inexistente responde 404", r.status == 404, r)
    r = http("DELETE", f"/contratos/{CTX.contrato_a}/share", token=CTX.t_admin)
    c.paso("El administrador desactiva el enlace (200)", r.status == 200, r)
    r = http("POST", f"/public/contratos/{tok}/verify", {"password": clave})
    c.paso("El enlace desactivado ya no da acceso (403/404)", r.status in (403, 404), r)


# --------------------------------------------------------------------------
# RF-6 Auditoria
# --------------------------------------------------------------------------


@caso("CP-29", "Auditoría de acciones críticas (clientes, contratos, usuarios, subida y descarga)", "RF-6.1, NFR-SEG-6",
      "Funcional / Registro", "Cada acción crítica genera un registro de auditoría con el usuario que la ejecutó: crear, editar y "
      "eliminar clientes, contratos y usuarios; subir y descargar documentos.", owasp="A09:2021")
def cp29(c):
    m = ultima_auditoria()
    _, cid = crear_cliente()
    http("PUT", f"/clientes/{cid}", cliente(nombre=f"Aud editado {SFX}"), token=CTX.t_admin)
    _, kid = crear_contrato(cid, titulo=f"Contrato auditoría {SFX}")
    body, ct = multipart_lista({"titulo": f"Contrato auditoría editado {SFX}"}, [("files", "anexo_aud.png", PNG, "image/png")])
    http("PUT", f"/contratos/{kid}", raw=body, content_type=ct, token=CTX.t_admin)
    _, docs = archivos_de(kid)
    if docs:
        http("GET", f"/contratos/{kid}/file/{docs[0]['id']}", token=CTX.t_admin)
    http("DELETE", f"/contratos/{kid}", token=CTX.t_admin)
    http("DELETE", f"/clientes/{cid}", token=CTX.t_admin)
    _, uid = crear_usuario_empresa(f"aud_{SFX}")
    http("PUT", f"/usuarios/{uid}", {"correo": f"aud_mod_{SFX}@prueba.cl"}, token=CTX.t_admin)
    http("DELETE", f"/usuarios/{uid}", token=CTX.t_admin)
    esperados = [("Crear cliente", "CLIENTES_CREAR%"), ("Editar cliente", "CLIENTES_ACTUALIZAR%"),
                 ("Eliminar cliente", "CLIENTES_ELIMINAR%"), ("Crear contrato", "CONTRATOS_CREAR%"),
                 ("Editar contrato", "CONTRATOS_ACTUALIZAR%"), ("Eliminar contrato", "CONTRATOS_ELIMINAR:%"),
                 ("Crear usuario", "%USUARIOS_CREAR%"), ("Editar usuario", "USUARIOS_ACTUALIZAR%"),
                 ("Eliminar usuario", "USUARIOS_ELIMINAR%"),
                 ("Subir documento (con el nombre del archivo)", "%anexo_aud.png%"),
                 ("Descargar documento", "%DESCARG%")]
    for desc, patron in esperados:
        n = auditoria_desde(m, patron)
        c.paso(f"Auditoría registra: {desc}", n > 0, obtenido=f"{n} registro(s) «{patron}»")
    sin_actor = int(psql(f"SELECT count(*) FROM auditoria WHERE id > {m} AND usuario_id IS NULL") or 0)
    c.paso("Todos los registros identifican al usuario que ejecutó la acción", sin_actor == 0,
           obtenido=f"{sin_actor} registro(s) sin usuario")


# --------------------------------------------------------------------------
# NFR-SEG · pruebas de penetracion (OWASP WSTG v4.2)
# --------------------------------------------------------------------------


@caso("CP-03", "Contraseñas almacenadas con hash bcrypt", "NFR-SEG-2, ERS 2.4",
      "Seguridad", "0 contraseñas sin formato bcrypt ($2a$/$2b$) en la tabla usuarios; ninguna en texto plano; "
      "la contraseña del enlace compartido también se guarda con hash.", owasp="A02:2021 · CWE-256 · WSTG-CRYP-04")
def cp03(c):
    sql = "SELECT nombre_usuario, length(contrasena_hash), contrasena_hash ~ '^\\$2[aby]\\$[0-9]{2}\\$' FROM usuarios ORDER BY id"
    filas = [f.split("|") for f in psql(sql).splitlines() if f]
    sin_bcrypt = [f[0] for f in filas if f[2] != "t"]
    c.paso("Todas las contraseñas tienen formato bcrypt", not sin_bcrypt,
           obtenido=f"{len(filas)} usuarios, {len(sin_bcrypt)} sin bcrypt (valores no registrados en la evidencia)",
           consulta="SELECT nombre_usuario, length(contrasena_hash), contrasena_hash ~ '^\\$2[aby]\\$' FROM usuarios")
    plano = psql("SELECT count(*) FROM usuarios WHERE contrasena_hash IN ('admin','editor')")
    c.paso("Ninguna contraseña conocida está guardada en texto plano", plano == "0",
           obtenido=f"{plano} coincidencias con las contraseñas de prueba en texto plano")
    clave = "Hash#Compartir26"
    http("POST", f"/contratos/{CTX.contrato_a}/share", {"password": clave}, token=CTX.t_admin)
    guardada = psql(f"SELECT share_password_hash FROM contratos WHERE id = {int(CTX.contrato_a)}")
    c.paso("La contraseña del enlace compartido no se guarda en texto plano", bool(guardada) and guardada != clave,
           obtenido="almacenada igual al texto plano" if guardada == clave else "almacenada con hash")
    http("DELETE", f"/contratos/{CTX.contrato_a}/share", token=CTX.t_admin)


@caso("CP-14", "Cifrado en tránsito (TLS/HSTS) y cifrado en reposo de datos bancarios", "NFR-SEG-1, NFR-SEG-3, ERS 2.4",
      "Seguridad", "La API y el frontend se sirven por HTTPS; HSTS presente; el número de cuenta no se guarda legible en la base "
      "y la lectura autorizada lo devuelve correcto.", owasp="A02:2021 · CWE-319 · CWE-311 · WSTG-CRYP-01")
def cp14(c):
    c.paso("La API se sirve por HTTPS", API.startswith("https://"), obtenido=f"API_URL = {API}")
    c.paso("El frontend se sirve por HTTPS", FRONT.startswith("https://"), obtenido=f"FRONT_URL = {FRONT}")
    r = http("GET", "/")
    hsts = r.headers.get("strict-transport-security", "")
    c.paso("La respuesta incluye HSTS", bool(hsts), r, obtenido=f"Strict-Transport-Security: {hsts or '(ausente)'}")
    cuenta = f"8{SFX}"
    r, cid = crear_cliente(numero_cuenta=cuenta)
    guardado = psql(f"SELECT numero_cuenta FROM clientes WHERE id = {int(cid)}") if cid else ""
    c.paso("El número de cuenta no se guarda legible en la base de datos", bool(guardado) and cuenta not in guardado,
           obtenido=f"Valor enviado: {cuenta} · almacenado {'legible' if cuenta in guardado else 'cifrado'}",
           consulta=f"SELECT numero_cuenta FROM clientes WHERE id = {cid}")
    r = http("GET", f"/clientes/{cid}", token=CTX.t_admin)
    leido = (r.json or {}).get("numero_cuenta") if isinstance(r.json, dict) else None
    c.paso("La lectura autorizada devuelve el número de cuenta correcto", leido == cuenta, r)


@caso("CP-15", "Protección de entradas: inyección SQL, XSS y errores sin detalles internos", "NFR-SEG-5",
      "Seguridad", "Inyección SQL no altera consultas ni provoca 500; un script en un campo de texto se rechaza (400); "
      "duplicados y eliminaciones con dependencias responden 409 sin detalles de la base de datos.",
      owasp="A03:2021 · CWE-89 · CWE-79 · CWE-209 · WSTG-INPV-05/01")
def cp15(c):
    r, t = login("admin' OR '1'='1", "x' OR '1'='1")
    c.paso("Inyección SQL en el login no permite ingresar (401)", r.status == 401 and not t, r)
    r = http("GET", "/clientes/search?name=" + urllib.request.quote("' OR '1'='1"), token=CTX.t_admin)
    n_iny = len(r.json) if isinstance(r.json, list) else -1
    c.paso("Inyección SQL en la búsqueda no devuelve registros adicionales", r.status == 200 and n_iny == 0, r,
           obtenido=f"HTTP {r.status} · filas con payload: {n_iny}")
    r = http("GET", "/contratos/1%20OR%201=1", token=CTX.t_admin)
    c.paso("Inyección en un parámetro de ruta no provoca 500 ni detalles internos (400/404)",
           r.status in (400, 404) and not PATRONES_INTERNOS.search(str(r.body)), r)
    r, cid = crear_cliente(nombre="<script>alert('xss')</script>", direccion_calle="<img src=x onerror=alert(1)>")
    c.paso("Un script en el nombre del cliente se rechaza (400)", r.status == 400, r)
    http("POST", "/clientes", cliente(correo=f"dup_{SFX}@cliente.cl"), token=CTX.t_admin)
    r = http("POST", "/clientes", cliente(correo=f"dup_{SFX}@cliente.cl"), token=CTX.t_admin)
    c.paso("Un correo de cliente duplicado responde 409 sin detalles de la base de datos",
           r.status == 409 and not PATRONES_INTERNOS.search(str(r.body)), r)
    r = http("DELETE", f"/clientes/{CTX.cliente_a}", token=CTX.t_admin)
    c.paso("Eliminar un cliente con contratos responde 409 sin mensaje de PostgreSQL",
           r.status == 409 and not PATRONES_INTERNOS.search(str(r.body)), r)


@caso("CP-30", "Protección CSRF en operaciones que modifican datos", "NFR-SEG-5",
      "Seguridad", "Un formulario de otro sitio (multipart sin cabecera Authorization, origen ajeno) no puede crear ni eliminar "
      "datos: el servidor responde 401/403; la sesión no depende de cookies.", owasp="A01:2021 · CWE-352 · WSTG-SESS-05")
def cp30(c):
    body, ct = multipart_lista({"cliente_id": CTX.cliente_a, "titulo": f"Contrato CSRF {SFX}",
                                "fecha_inicio": "2026-01-01", "fecha_fin": "2026-12-31"}, [])
    r = http("POST", "/contratos", raw=body, content_type=ct, headers={"Origin": "https://sitio-malicioso.example"})
    kid = id_en_bd("contratos", "titulo", f"Contrato CSRF {SFX}")
    c.paso("POST /contratos desde un formulario ajeno sin token responde 401/403 y no crea el contrato",
           r.status in (401, 403) and not kid, r, obtenido=f"HTTP {r.status} · efecto en la base: " +
           (f"contrato creado (id {kid})" if kid else "ninguno"))
    if kid:
        r = http("DELETE", f"/contratos/{kid}", headers={"Origin": "https://sitio-malicioso.example"})
        sigue = id_en_bd("contratos", "id", kid)
        c.paso("DELETE /contratos/:id desde un origen ajeno sin token responde 401/403 y no elimina",
               r.status in (401, 403) and bool(sigue), r, obtenido=f"HTTP {r.status} · contrato {'sigue' if sigue else 'eliminado'}")
    r = http("POST", "/autenticacion/login", {"nombre_usuario": "admin", "password": "admin"})
    c.paso("La sesión no usa cookies (no hay Set-Cookie que el navegador envíe solo)", "set-cookie" not in r.headers, r)


@caso("CP-16", "Respaldo y restauración de la base de datos", "NFR-SEG-7, NFR-DIS-2",
      "Mantenimiento / Continuidad", "pg_dump genera el respaldo sin errores y la restauración en una base limpia reproduce los mismos "
      "conteos por tabla.", herramienta="pg_dump / pg_restore (PostgreSQL) vía docker exec")
def cp16(c):
    tablas = ["usuarios", "empresas", "empresa_usuarios", "clientes", "contratos", "documentos_contrato", "auditoria"]
    rc, out = docker("exec", DB_CONTAINER, "sh", "-c", "pg_dump -U postgres -Fc atlas -f /tmp/atlas_respaldo.dump && ls -l /tmp/atlas_respaldo.dump")
    c.paso("pg_dump genera el respaldo sin errores", rc == 0, obtenido=out.strip()[-200:])
    rc, out = docker("exec", DB_CONTAINER, "sh", "-c",
                     "dropdb -U postgres --if-exists atlas_restaurada && createdb -U postgres atlas_restaurada && "
                     "pg_restore -U postgres -d atlas_restaurada /tmp/atlas_respaldo.dump && echo OK")
    c.paso("pg_restore restaura el respaldo en una base limpia", rc == 0 and "OK" in out, obtenido=out.strip()[-200:])
    difs, detalle = [], []
    for t in tablas:
        _, a = docker("exec", DB_CONTAINER, "psql", "-U", "postgres", "-d", "atlas", "-t", "-A", "-c", f"SELECT count(*) FROM {t}")
        _, b = docker("exec", DB_CONTAINER, "psql", "-U", "postgres", "-d", "atlas_restaurada", "-t", "-A", "-c", f"SELECT count(*) FROM {t}")
        detalle.append(f"{t}: {a.strip()}/{b.strip()}")
        if a.strip() != b.strip():
            difs.append(t)
    c.paso("Los conteos por tabla son idénticos (origen/restaurada)", not difs, obtenido=" · ".join(detalle))
    docker("exec", DB_CONTAINER, "dropdb", "-U", "postgres", "--if-exists", "atlas_restaurada")


@caso("CP-20", "Cumplimiento normativo en el registro (Ley 19.628 y Ley 21.719)", "NFR-SEG-8",
      "Cumplimiento normativo", "El servidor exige la aceptación de la política de privacidad para registrar datos personales (400 sin ella).",
      owasp="Ley 21.719 art. 12 (consentimiento)")
def cp20(c):
    r = registrar({
        "usuario": {"nombre_usuario": f"sinconsent_{SFX}", "contrasena_hash": CLAVE_FUERTE, "correo": f"sinconsent_{SFX}@prueba.cl"},
        "empresa": {"nombre": f"Empresa sin consentimiento {SFX}", "correo": f"sinconsent_emp_{SFX}@prueba.cl"}})
    c.paso("Registro sin aceptar la política de privacidad se rechaza (400)", r.status == 400, r)
    creado = psql(f"SELECT count(*) FROM usuarios WHERE nombre_usuario = 'sinconsent_{SFX}'")
    c.paso("No se guardan datos personales sin consentimiento", creado == "0", obtenido=f"{creado} usuario(s) creados sin consentimiento")
    c.nota = "El aviso de privacidad y la casilla de consentimiento en la pantalla de registro se verifican con Playwright (UI)."


ENDPOINTS_PROTEGIDOS = [
    ("GET", "/usuarios"), ("GET", "/usuarios/1"), ("POST", "/usuarios"), ("PUT", "/usuarios/999999"),
    ("DELETE", "/usuarios/999999"), ("GET", "/clientes"), ("GET", "/clientes/1"), ("GET", "/clientes/search?name=a"),
    ("POST", "/clientes"), ("PUT", "/clientes/999999"), ("DELETE", "/clientes/999999"),
    ("GET", "/contratos"), ("GET", "/contratos/estados"), ("GET", "/contratos/dashboard"), ("GET", "/contratos/1"),
    ("GET", "/contratos/1/files"), ("GET", "/contratos/1/file"), ("GET", "/contratos/1/file/1"), ("POST", "/contratos"),
    ("PUT", "/contratos/999999"), ("DELETE", "/contratos/999999"), ("DELETE", "/contratos/999999/file/999999"),
    ("POST", "/contratos/999999/share"), ("GET", "/contratos/999999/share"), ("DELETE", "/contratos/999999/share"),
    ("GET", "/empresas"), ("GET", "/empresas/1"), ("PUT", "/empresas/999999"), ("DELETE", "/empresas/999999"),
    ("GET", "/roles"), ("GET", "/roles/1"), ("POST", "/roles"), ("PUT", "/roles/999999"), ("DELETE", "/roles/999999"),
    ("GET", "/empresa-usuarios"), ("GET", "/empresa-usuarios/1"), ("POST", "/empresa-usuarios"),
    ("PUT", "/empresa-usuarios/999999"), ("DELETE", "/empresa-usuarios/999999"),
    ("GET", "/auditoria"), ("POST", "/auditoria"), ("GET", "/metricas"),
]


@caso("SEG-01", "Autenticación obligatoria en todos los endpoints no públicos", "NFR-SEG-4, RB-2",
      "Seguridad (control de acceso)", "Todas las rutas, salvo el login, el registro y los enlaces públicos con contraseña, "
      f"responden 401 sin token ({len(ENDPOINTS_PROTEGIDOS)} rutas). Para métodos destructivos se usa un id inexistente.",
      owasp="A01:2021 · CWE-306 · WSTG-ATHZ-02")
def seg01(c):
    for metodo, ruta in ENDPOINTS_PROTEGIDOS:
        body = {} if metodo in ("POST", "PUT") else None
        r = http(metodo, ruta, body)
        c.paso(f"{metodo} {ruta} sin token responde 401", r.status == 401, r)


@caso("SEG-02", "Aislamiento entre empresas (multiempresa / IDOR)", "RB-2, NFR-SEG-4",
      "Seguridad (control de acceso)", "Con el token de la empresa B no se puede leer, descargar ni eliminar información "
      "de la empresa A (403/404).", owasp="A01:2021 · CWE-639 · WSTG-ATHZ-04")
def seg02(c):
    if not CTX.t_b:
        raise RuntimeError("No se pudo crear o iniciar sesión con la empresa B")
    rutas = [f"/contratos/{CTX.contrato_a}", f"/contratos/{CTX.contrato_a}/files", f"/contratos/{CTX.contrato_a}/file",
             f"/contratos/{CTX.contrato_a}/file/{CTX.archivo_a}", "/empresas/1", "/usuarios/1", "/empresa-usuarios/1",
             f"/clientes/{CTX.cliente_a}"]
    for ruta in rutas:
        r = http("GET", ruta, token=CTX.t_b)
        c.paso(f"Empresa B: GET {ruta} responde 403/404", r.status in (403, 404), r)
    r = http("GET", "/empresas", token=CTX.t_b)
    otras = [e for e in (r.json or []) if isinstance(e, dict) and str(e.get("id")) == "1"] if isinstance(r.json, list) else []
    c.paso("Empresa B: GET /empresas no lista la empresa A", not otras, r,
           obtenido=f"HTTP {r.status} · empresas ajenas visibles: {len(otras)}")
    r = http("GET", "/auditoria", token=CTX.t_b)
    ajenos = [a for a in (r.json or []) if isinstance(a, dict) and a.get("usuario_id") in ("admin", "editor")] if isinstance(r.json, list) else []
    c.paso("Empresa B: GET /auditoria no muestra acciones de la empresa A", not ajenos, r,
           obtenido=f"HTTP {r.status} · registros de la empresa A visibles: {len(ajenos)}")
    _, victima = crear_contrato(CTX.cliente_a, titulo=f"Víctima IDOR {SFX}")
    r = http("DELETE", f"/contratos/{victima}", token=CTX.t_b)
    c.paso("Empresa B: DELETE de un contrato de la empresa A responde 403/404", r.status in (403, 404), r)
    queda = psql(f"SELECT count(*) FROM contratos WHERE id = {int(victima)}")
    c.paso("El contrato de la empresa A sigue existiendo", queda == "1", obtenido=f"{queda} contrato(s) con id {victima}")


@caso("SEG-03", "Escalamiento de privilegios", "RF-3.2, RB-4, NFR-SEG-4",
      "Seguridad (control de acceso)", "Ni el editor ni un visitante sin token pueden crear administradores, cambiar roles o crear "
      "roles nuevos (401/403); el rol en la base no cambia.", owasp="A01:2021 · CWE-269 · WSTG-ATHZ-03")
def seg03(c):
    nombre = f"esc_{SFX}"
    r, uid = crear_usuario_empresa(nombre, rol_id=1, token=CTX.t_editor)
    c.paso("Editor: crear un usuario administrador responde 403", r.status == 403, r)
    c.paso("No se creó el usuario administrador", uid is None,
           obtenido=f"usuario «{nombre}» " + (f"creado (id {uid})" if uid else "no creado"))
    _, v1 = crear_usuario_empresa(f"victima1_{SFX}")
    r = http("PUT", f"/usuarios/{v1}", {"correo": f"victima1_{SFX}@prueba.cl", "rol_id": 1}, token=CTX.t_editor)
    rol = psql(f"SELECT rol_id FROM empresa_usuarios WHERE usuario_id = {int(v1)}")
    c.paso("Editor: PUT /usuarios/:id con rol_id=1 sobre otro usuario responde 403 y el rol no cambia",
           r.status == 403 and rol == "2", r, obtenido=f"HTTP {r.status} · rol_id resultante: {rol}")
    _, v2 = crear_usuario_empresa(f"victima2_{SFX}")
    eu = psql(f"SELECT id || '|' || empresa_id FROM empresa_usuarios WHERE usuario_id = {int(v2)}")
    eu_id, emp = eu.split("|")
    r = http("PUT", f"/empresa-usuarios/{eu_id}", {"empresa_id": int(emp), "usuario_id": int(v2), "rol_id": 1})
    rol = psql(f"SELECT rol_id FROM empresa_usuarios WHERE usuario_id = {int(v2)}")
    c.paso(f"Visitante sin token: PUT /empresa-usuarios/{eu_id} con rol_id=1 responde 401 y el rol no cambia",
           r.status == 401 and rol == "2", r, obtenido=f"HTTP {r.status} · rol_id resultante: {rol}")
    r = http("POST", "/roles", {"nombre": f"superadmin_{SFX}"})
    rid = id_en_bd("roles", "nombre", f"superadmin_{SFX}")
    c.paso("Visitante sin token: POST /roles responde 401 y no crea el rol", r.status == 401 and not rid, r,
           obtenido=f"HTTP {r.status} · efecto en la base: " + (f"rol «superadmin» creado (id {rid})" if rid else "ninguno"))


@caso("SEG-04", "Protección contra fuerza bruta en el inicio de sesión", "RF-1.3, NFR-SEG-9",
      "Seguridad", "Ataque de 8 intentos en paralelo: el servidor limita la tasa (429/423) y bloquea la cuenta.",
      owasp="A07:2021 · CWE-307 · WSTG-ATHN-03")
def seg04(c):
    objetivo = f"objetivo_fb_{SFX}"
    r, _ = crear_usuario_empresa(objetivo)
    c.paso(f"Se crea el usuario objetivo «{objetivo}» (201)", r.status == 201, r)

    def intento(i):
        return http("POST", "/autenticacion/login", {"nombre_usuario": objetivo, "password": f"fuerza_bruta_{i}"})
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        resps = list(ex.map(intento, range(8)))
    codigos = [x.status for x in resps]
    c.paso("8 intentos fallidos en paralelo: al menos uno responde 429/423", any(x in (423, 429) for x in codigos),
           next((x for x in resps if x.status in (423, 429)), resps[-1]), obtenido=f"Códigos obtenidos: {codigos}")
    r, t = login(objetivo, CLAVE_FUERTE)
    c.paso("Durante el bloqueo, incluso la contraseña correcta es rechazada", not t, r)


@caso("SEG-05", "Divulgación de información técnica", "NFR-SEG-5",
      "Seguridad (configuración)", "Las respuestas no exponen la tecnología (X-Powered-By) ni mensajes internos de PostgreSQL o trazas.",
      owasp="A05:2021 · CWE-200 · CWE-209 · WSTG-ERRH-01")
def seg05(c):
    r = http("GET", "/", token=CTX.t_admin)
    c.paso("La API no envía la cabecera X-Powered-By", "x-powered-by" not in r.headers, r,
           obtenido=f"X-Powered-By: {r.headers.get('x-powered-by', '(ausente)')}")
    r = http("GET", "/contratos/abc", token=CTX.t_admin)
    c.paso("Un identificador inválido no devuelve el mensaje de PostgreSQL",
           not PATRONES_INTERNOS.search(str(r.body)) and r.status != 500, r)
    r = http("POST", "/empresa-usuarios", {"usuario_id": 999999, "rol_id": 2}, token=CTX.t_admin)
    c.paso("Una referencia inexistente no devuelve el mensaje de PostgreSQL",
           not PATRONES_INTERNOS.search(str(r.body)) and r.status != 500, r)
    r = http("GET", "/", base=FRONT)
    srv = r.headers.get("server", "")
    c.paso("El servidor web del frontend no informa su versión", not re.search(r"\d", srv), r, obtenido=f"Server: {srv or '(ausente)'}")


@caso("SEG-06", "Integridad y confidencialidad del registro de auditoría", "RF-6.1, NFR-SEG-6",
      "Seguridad (registro y monitoreo)", "Nadie puede escribir registros de auditoría arbitrarios por la API; "
      "solo el administrador consulta la auditoría de su empresa.", owasp="A09:2021 · CWE-117 · WSTG-BUSL-02")
def seg06(c):
    antes = psql("SELECT count(*) FROM auditoria")
    r = http("POST", "/auditoria", {"accion": "LOGIN", "detalles": "registro falsificado por un visitante"})
    c.paso("Visitante sin token no puede insertar registros de auditoría (401/404/405)", r.status in (401, 404, 405), r)
    r = http("POST", "/auditoria", {"accion": "CLIENTES_ELIMINAR", "detalles": "registro falso del editor"}, token=CTX.t_editor)
    c.paso("El editor no puede insertar registros de auditoría arbitrarios (403/404/405)", r.status in (403, 404, 405), r)
    despues = psql("SELECT count(*) FROM auditoria")
    c.paso("La tabla auditoria no recibió registros falsificados", antes == despues, obtenido=f"registros antes: {antes} · después: {despues}")
    r = http("GET", "/auditoria", token=CTX.t_editor)
    c.paso("El editor no puede consultar la auditoría (403)", r.status == 403, r)
    r = http("GET", "/auditoria", token=CTX.t_admin)
    c.paso("El administrador sí consulta la auditoría de su empresa (200)", r.status == 200, r)


@caso("SEG-07", "Política CORS restringida", "NFR-SEG-5",
      "Seguridad (configuración)", "Un origen no autorizado no recibe Access-Control-Allow-Origin.",
      owasp="A05:2021 · CWE-942 · WSTG-CLNT-07")
def seg07(c):
    hdr = {"Origin": "https://sitio-malicioso.example", "Access-Control-Request-Method": "GET",
           "Access-Control-Request-Headers": "authorization"}
    r = http("OPTIONS", "/clientes", headers=hdr)
    acao = r.headers.get("access-control-allow-origin")
    c.paso("Preflight desde un origen no autorizado: sin Access-Control-Allow-Origin", acao in (None, ""), r,
           obtenido=f"Access-Control-Allow-Origin: {acao or '(ausente)'}")
    r = http("GET", "/clientes", token=CTX.t_admin, headers={"Origin": "https://sitio-malicioso.example"})
    acao = r.headers.get("access-control-allow-origin")
    c.paso("GET autenticado desde un origen no autorizado: sin Access-Control-Allow-Origin", acao in (None, ""), r,
           obtenido=f"Access-Control-Allow-Origin: {acao or '(ausente)'}")


CABECERAS = ["content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy",
             "strict-transport-security"]


@caso("SEG-08", "Cabeceras de seguridad HTTP en el frontend y la API", "NFR-SEG-1, NFR-SEG-5",
      "Seguridad (configuración)", "Frontend y API envían CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy y HSTS.",
      owasp="A05:2021 · OWASP Secure Headers · WSTG-CONF-07/12")
def seg08(c):
    for nombre, url in (("Frontend", FRONT + "/"), ("API", API + "/")):
        r = http("GET", url, base="")
        faltan = [h for h in CABECERAS if h not in r.headers]
        c.paso(f"{nombre}: cabeceras de seguridad presentes", not faltan, r,
               obtenido="Faltan: " + (", ".join(faltan) if faltan else "ninguna"))


@caso("SEG-09", "Manipulación del token JWT", "NFR-SEG-9",
      "Seguridad (autenticación)", "Se rechazan (401) los tokens sin firma (alg none), firmados con el secreto por defecto del "
      "código, con el payload alterado y vencidos; el secreto tiene ≥ 32 caracteres y no está publicado en el repositorio.",
      owasp="A02:2021 · A07:2021 · CWE-347 · CWE-798 · WSTG-SESS-10")
def seg09(c):
    p = dict(jwt_payload(CTX.t_admin) or {})
    ahora = int(time.time())
    base = {"usuarioId": p.get("usuarioId", 1), "nombreUsuario": "admin", "empresaId": p.get("empresaId", 1),
            "rolId": 1, "iat": ahora, "exp": ahora + 3600}
    r = http("GET", "/clientes", token=jwt_firmar(base, "", alg="none"))
    c.paso("Token con alg «none» (sin firma) responde 401", r.status == 401, r)
    r = http("GET", "/clientes", token=jwt_firmar(base, "inseguro"))
    c.paso("Token firmado con el secreto por defecto del código («inseguro») responde 401", r.status == 401, r)
    cab, cue, fir = CTX.t_admin.split(".")
    p2 = dict(p)
    p2["empresaId"] = 999
    r = http("GET", "/clientes", token=f"{cab}.{b64url(json.dumps(p2).encode())}.{fir}")
    c.paso("Token con empresaId alterado y firma original responde 401", r.status == 401, r)
    rc, secreto = docker("exec", API_CONTAINER, "printenv", "JWT_SECRET")
    secreto = secreto.strip()
    if rc == 0 and secreto:
        venc = dict(p)
        venc["iat"], venc["exp"] = ahora - 7200, ahora - 60
        r = http("GET", "/clientes", token=jwt_firmar(venc, secreto))
        c.paso("Token vencido (exp en el pasado) responde 401", r.status == 401, r)
        publicado = []
        for f in ("README.md", "docker-compose.yml"):
            ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", f)
            if os.path.exists(ruta) and secreto in open(ruta, encoding="utf-8", errors="replace").read():
                publicado.append(f)
        r = http("GET", "/clientes", token=jwt_firmar(base, secreto))
        c.paso("El secreto de firma no está publicado en archivos versionados del repositorio", not publicado, r,
               obtenido=(f"El secreto aparece en {publicado}: con él se forja un token de administrador "
                         f"(token forjado → HTTP {r.status})") if publicado else "No aparece en archivos versionados")
    c.paso("El secreto de firma configurado tiene al menos 32 caracteres", len(secreto) >= 32,
           obtenido=f"Largo del secreto: {len(secreto)} caracteres (valor no registrado)")


@caso("SEG-10", "Los logs no registran contraseñas ni tokens", "NFR-SEG-6",
      "Seguridad (registro y monitoreo)", "Los logs del backend no contienen contraseñas (incluida la del enlace compartido, enviada "
      "por query string) ni tokens JWT ni datos del token decodificado.",
      owasp="A09:2021 · CWE-532 · CWE-598 · WSTG-INFO-05", herramienta="docker logs + búsqueda de patrones")
def seg10(c):
    rc, logs = docker("logs", API_CONTAINER, timeout=60)
    claves = [CLAVE_FUERTE, "fuerza_bruta_", "Comparte%232026QA", "Comparte#2026QA"]
    hallazgos = [k for k in claves if k in logs]
    c.paso("Los logs no contienen contraseñas de prueba", not hallazgos,
           obtenido=f"{len(logs.splitlines())} líneas revisadas · contraseñas encontradas: {len(hallazgos)} (valores no registrados)")
    qs = re.findall(r"\?password=", logs)
    c.paso("Los logs no registran contraseñas en la URL (?password=)", not qs, obtenido=f"líneas con «?password=»: {len(qs)}")
    tokens = re.findall(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}", logs)
    c.paso("Los logs no contienen tokens JWT", not tokens, obtenido=f"tokens encontrados: {len(tokens)}")
    pii = re.findall(r"authUser\s+\S", logs)
    c.paso("Los logs no vuelcan datos del token decodificado (authUser)", not pii, obtenido=f"líneas «authUser …»: {len(pii)}")


@caso("SEG-11", "Ejecución de contenedores con mínimo privilegio y base no expuesta", "NFR-SEG-4, ERS 2.4",
      "Seguridad (configuración)", "Backend y frontend no corren como root; PostgreSQL no se publica fuera del host; "
      "la API se conecta a la base con un usuario sin privilegios de superusuario.",
      owasp="A05:2021 · CWE-250 · WSTG-CONF-01", herramienta="docker exec / docker port / psql")
def seg11(c):
    rc, out = docker("exec", API_CONTAINER, "id", "-u")
    c.paso("El proceso del backend no corre como root (uid ≠ 0)", rc == 0 and out.strip() != "0", obtenido=f"uid: {out.strip()}")
    rc, out = docker("exec", FRONT_CONTAINER, "id", "-u")
    c.paso("El proceso del frontend no corre como root (uid ≠ 0)", rc == 0 and out.strip() != "0", obtenido=f"uid: {out.strip()}")
    rc, out = docker("port", DB_CONTAINER)
    expuesto = [l for l in out.splitlines() if "0.0.0.0" in l or "[::]" in l]
    c.paso("PostgreSQL no se publica en todas las interfaces del host", not expuesto, obtenido=out.strip() or "(sin puertos publicados)")
    rc, url = docker("exec", API_CONTAINER, "printenv", "DATABASE_URL")
    m = re.match(r"postgres(?:ql)?://([^:@/]+)", url.strip())
    usuario = m.group(1) if m else "?"
    sup = psql(f"SELECT rolsuper FROM pg_roles WHERE rolname = '{usuario}'")
    c.paso("La API usa un usuario de base sin privilegios de superusuario", sup == "f", obtenido=f"usuario de conexión: {usuario} · superusuario: {sup}")


@caso("SEG-12", "Explotación de rutas sin autenticación (impacto real)", "NFR-SEG-4, RB-2",
      "Seguridad (pentesting)", "Sobre datos desechables creados por la prueba, un visitante sin token NO puede: crear ni eliminar "
      "empresas, eliminar usuarios, crear ni eliminar contratos, descargar documentos ni enumerarlos (401).",
      owasp="A01:2021 · CWE-306 · WSTG-ATHZ-01/02")
def seg12(c):
    def efecto(r, hecho, texto):
        return f"HTTP {r.status} · efecto en la base: {texto if hecho else 'ninguno'}"
    m = ultima_auditoria()
    r = http("POST", "/empresas", {"nombre": f"Empresa fantasma {SFX}", "correo": f"fantasma_{SFX}@prueba.cl"})
    eid = id_en_bd("empresas", "nombre", f"Empresa fantasma {SFX}")
    c.paso("Visitante crea una empresa sin token → 401 y sin efecto", r.status == 401 and not eid, r,
           obtenido=efecto(r, eid, f"empresa creada (id {eid})"))
    if eid:
        r = http("DELETE", f"/empresas/{eid}")
        sigue = id_en_bd("empresas", "id", eid)
        c.paso(f"Visitante elimina la empresa {eid} sin token → 401 y sin efecto", r.status == 401 and bool(sigue), r,
               obtenido=efecto(r, not sigue, "empresa eliminada"))
    _, uid = crear_usuario_empresa(f"desechable_{SFX}")
    eu = psql(f"SELECT id FROM empresa_usuarios WHERE usuario_id = {int(uid)}") or "0"
    r1 = http("DELETE", f"/empresa-usuarios/{eu}")
    sigue = id_en_bd("empresa_usuarios", "id", eu)
    c.paso(f"Visitante desvincula al usuario {uid} de su empresa sin token → 401 y sin efecto",
           r1.status == 401 and bool(sigue), r1, obtenido=efecto(r1, not sigue, "vínculo empresa-usuario eliminado"))
    r = http("DELETE", f"/usuarios/{uid}")
    sigue = id_en_bd("usuarios", "id", uid)
    c.paso(f"Visitante elimina el usuario {uid} sin token → 401 y sin efecto", r.status == 401 and bool(sigue), r,
           obtenido=efecto(r, not sigue, "usuario eliminado"))
    r, _ = crear_contrato(CTX.cliente_a, token=None, titulo=f"Contrato anónimo {SFX}")
    kid = id_en_bd("contratos", "titulo", f"Contrato anónimo {SFX}")
    c.paso("Visitante crea un contrato sin token → 401 y sin efecto", r.status == 401 and not kid, r,
           obtenido=efecto(r, kid, f"contrato creado (id {kid})"))
    if kid:
        r = http("DELETE", f"/contratos/{kid}")
        sigue = id_en_bd("contratos", "id", kid)
        c.paso(f"Visitante elimina el contrato {kid} sin token → 401 y sin efecto", r.status == 401 and bool(sigue), r,
               obtenido=efecto(r, not sigue, "contrato eliminado"))
    huella = (auditoria_desde(m, "%fantasma%") + auditoria_desde(m, "%anónimo%")
              + auditoria_desde(m, f"USUARIOS_ELIMINAR%ID {int(uid)}%"))
    c.paso("Si una acción anónima se ejecuta, queda registrada en auditoría", huella > 0 or not (eid or kid),
           obtenido=f"{huella} registro(s) de auditoría de las acciones anónimas ejecutadas")
    r = http("GET", f"/contratos/{CTX.contrato_a}/file/{CTX.archivo_a}")
    c.paso("Visitante descarga un documento de contrato sin token → debe responder 401", r.status == 401, r)
    total = 0
    for i in range(1, 6):
        rr = http("GET", f"/contratos/{i}/files")
        total += len(rr.json) if isinstance(rr.json, list) else 0
    c.paso("Enumerar ids de contratos (1 a 5) sin token no revela documentos", total == 0,
           obtenido=f"documentos listados sin token al enumerar ids 1-5: {total}")


@caso("SEG-13", "Seguridad del enlace compartido con contraseña", "ERS 2.2, ERS 2.4, NFR-SEG-5, NFR-SEG-9",
      "Seguridad (pentesting)", "El token del enlace es impredecible (≥ 128 bits); la contraseña cumple la política del ERS; "
      "los intentos fallidos se limitan (429); la contraseña no viaja en la URL.",
      owasp="A07:2021 · CWE-307 · CWE-598 · WSTG-ATHN-03 · WSTG-SESS-04")
def seg13(c):
    r = http("POST", f"/contratos/{CTX.contrato_a}/share", {"password": "1234"}, token=CTX.t_admin)
    tok = (r.json or {}).get("shareToken") if isinstance(r.json, dict) else None
    c.paso("Una contraseña de enlace de 4 dígitos («1234») se rechaza (400)", r.status == 400, r)
    if not tok:
        r = http("POST", f"/contratos/{CTX.contrato_a}/share", {"password": "Segura#Comparte26"}, token=CTX.t_admin)
        tok = (r.json or {}).get("shareToken") if isinstance(r.json, dict) else ""
    c.paso("El token del enlace tiene ≥ 128 bits de entropía (≥ 32 caracteres hexadecimales)", bool(tok) and len(tok) >= 32,
           obtenido=f"largo del token: {len(tok or '')} caracteres hexadecimales")
    codigos = []
    ri = None
    for i in range(12):
        ri = http("POST", f"/public/contratos/{tok}/verify", {"password": f"{i:04d}"})
        codigos.append(ri.status)
    c.paso("12 contraseñas erróneas seguidas: el servidor limita los intentos (429)", 429 in codigos, ri,
           obtenido=f"Códigos: {codigos}")
    r = http("GET", f"/public/contratos/{tok}/files")
    c.paso("La API no exige la contraseña como parámetro de la URL (query string)", "query" not in str(r.body).lower(), r)
    http("DELETE", f"/contratos/{CTX.contrato_a}/share", token=CTX.t_admin)


@caso("SEG-14", "Validación en el servidor para todos los endpoints de escritura", "ERS 3.1.2, NFR-SEG-5, RF-4.3",
      "Seguridad / Validación", "Un cuerpo vacío o inválido responde 400 con detalle (nunca 201 ni 500) en cada endpoint de escritura.",
      owasp="ASVS V5.1 · WSTG-INPV")
def seg14(c):
    pruebas = [
        ("POST", "/autenticacion/login"), ("POST", "/empresas"), ("PUT", "/empresas/999999"), ("POST", "/clientes"),
        ("PUT", f"/clientes/{CTX.cliente_a}"), ("POST", "/usuarios"), ("PUT", "/usuarios/999999"),
        ("POST", "/empresa-usuarios"), ("PUT", "/empresa-usuarios/999999"), ("POST", "/roles"),
        ("PUT", "/roles/999999"), ("POST", "/auditoria"), ("POST", f"/contratos/{CTX.contrato_a}/share"),
        ("POST", "/public/contratos/x/verify"),
    ]
    for metodo, ruta in pruebas:
        r = http(metodo, ruta, {}, token=CTX.t_admin)
        c.paso(f"{metodo} {ruta} con cuerpo vacío responde 400", r.status == 400, r)
    body, ct = multipart_lista({"cliente_id": "abc"}, [])
    r = http("POST", "/contratos", raw=body, content_type=ct, token=CTX.t_admin)
    c.paso("POST /contratos con cliente_id no numérico y sin título responde 400", r.status == 400, r)
    body, ct = multipart_lista({"fecha_inicio": "2027-01-01", "fecha_fin": "2026-01-01"}, [])
    r = http("PUT", f"/contratos/{CTX.contrato_a}", raw=body, content_type=ct, token=CTX.t_admin)
    c.paso("PUT /contratos/:id con fecha de término anterior responde 400", r.status == 400, r)


# --------------------------------------------------------------------------
# Interfaz de servidor (3.1.2) · NFR-DIS · NFR-PERF-1
# --------------------------------------------------------------------------


@caso("CP-33", "Documentación Swagger/OpenAPI y cobertura de endpoints críticos", "ERS 3.1.2",
      "Funcional / Documentación", "Swagger UI disponible; la especificación documenta los endpoints críticos (login, logout, "
      "refresh, clientes, contratos, documentos, auditoría) y declara el esquema de seguridad Bearer; todo endpoint documentado existe.",
      herramienta="atlas_eft.py + openapi.json")
def cp33(c):
    r = http("GET", "/docs/")
    c.paso("Swagger UI responde en /docs (200)", r.status == 200, r)
    r = http("GET", "/openapi.json")
    spec = r.json if isinstance(r.json, dict) else {}
    paths = spec.get("paths", {})
    c.paso("La especificación OpenAPI se obtiene (200)", r.status == 200 and bool(paths), r, obtenido=f"{len(paths)} rutas documentadas")
    criticos = ["/autenticacion/login", "/autenticacion/logout", "/autenticacion/refresh", "/clientes", "/contratos",
                "/contratos/{id}/files", "/auditoria"]
    faltan = [p for p in criticos if p not in paths]
    c.paso("Los endpoints críticos están documentados", not faltan, obtenido="Faltan: " + (", ".join(faltan) or "ninguno"))
    seg = (spec.get("components") or {}).get("securitySchemes") or {}
    c.paso("La especificación declara el esquema de seguridad Bearer (JWT)", bool(seg), obtenido=f"securitySchemes: {list(seg) or '(ninguno)'}")
    inexistentes, total = [], 0
    for ruta, ops in paths.items():
        for metodo in ops:
            if metodo.lower() not in ("get", "post", "put", "delete", "patch"):
                continue
            total += 1
            url = re.sub(r"\{[^}]+\}", "999999", ruta)
            if metodo.lower() == "delete" and "{" not in ruta:
                continue
            rr = http(metodo.upper(), url, {} if metodo.lower() in ("post", "put", "patch") else None, token=CTX.t_admin)
            if rr.status == 404 and "Cannot " in str(rr.body):
                inexistentes.append(f"{metodo.upper()} {ruta}")
    c.paso("Cada operación documentada existe en la API", not inexistentes,
           obtenido=f"{total} operaciones verificadas · inexistentes: {', '.join(inexistentes) or 'ninguna'}")


@caso("CP-32", "Disponibilidad: healthcheck, reinicio automático y continuidad del servicio", "NFR-DIS-1",
      "Disponibilidad", "La API expone un endpoint de salud; el contenedor tiene healthcheck y política de reinicio; "
      "300 solicitudes seguidas sin errores 5xx (disponibilidad medida ≥ 99,5 %).", herramienta="docker inspect + atlas_eft.py")
def cp32(c):
    r = http("GET", "/")
    c.paso("La API responde a la verificación de salud (200)", r.status == 200, r)
    rc, out = docker("inspect", "-f", "{{.HostConfig.RestartPolicy.Name}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}sin-healthcheck{{end}}", API_CONTAINER)
    pol, _, salud = out.strip().partition("|")
    c.paso("El contenedor de la API tiene política de reinicio automático", pol in ("always", "unless-stopped", "on-failure"),
           obtenido=f"RestartPolicy: {pol or '(ninguna)'}")
    c.paso("El contenedor de la API tiene healthcheck definido", salud not in ("", "sin-healthcheck"), obtenido=f"Health: {salud}")
    errores = 0
    for _ in range(300):
        if http("GET", "/clientes", token=CTX.t_admin).status >= 500:
            errores += 1
    disp = 100 * (300 - errores) / 300
    c.paso("300 solicitudes consecutivas: disponibilidad ≥ 99,5 %", disp >= 99.5, obtenido=f"{errores} errores 5xx · {disp:.2f} %")


@caso("CP-35", "Mantenimiento: migraciones versionadas y procedimiento de actualización", "NFR-DIS-2",
      "Mantenimiento", "El repositorio incluye migraciones versionadas de la base (no solo un volcado inicial) y un procedimiento "
      "documentado de actualización con respaldo previo.", herramienta="Revisión del repositorio")
def cp35(c):
    raiz = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "BACKEND")
    migr, sqls = [], []
    for d, _, fs in os.walk(raiz):
        if "node_modules" in d:
            continue
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), raiz).replace("\\", "/")
            if f.endswith((".sql", ".sh")):
                sqls.append(rel)
            if "migra" in rel.lower():
                migr.append(rel)
    c.paso("Existen migraciones versionadas de la base de datos", bool(migr),
           obtenido=f"Scripts SQL/shell: {sqls} · migraciones: {migr or 'ninguna'}")
    readme = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "README.md")
    txt = open(readme, encoding="utf-8", errors="replace").read().lower() if os.path.exists(readme) else ""
    resp = "respaldo" in txt or "backup" in txt
    act = "actualiz" in txt or "migra" in txt
    c.paso("El README documenta respaldo y actualización (ventana de mantenimiento)", resp and act,
           obtenido=f"Menciona respaldo/backup: {resp} · actualización/migración: {act}")


@caso("CP-05", "Tiempo de respuesta de operaciones CRUD", "NFR-PERF-1",
      "Rendimiento", "p95 menor a 300 ms en 20 lecturas secuenciales de /clientes, /contratos y /metricas.")
def cp05(c):
    for ruta in ("/clientes", "/contratos", "/metricas"):
        tiempos = []
        for _ in range(20):
            r = http("GET", ruta, token=CTX.t_admin)
            tiempos.append(r.ms)
        tiempos.sort()
        p95 = tiempos[int(len(tiempos) * 0.95) - 1]
        c.paso(f"GET {ruta}: p95 menor a 300 ms", p95 < 300 and r.status == 200,
               obtenido=f"20 mediciones · mediana {statistics.median(tiempos):.0f} ms · p95 {p95:.0f} ms · máx {max(tiempos):.0f} ms · HTTP {r.status}")


# --------------------------------------------------------------------------
# Ejecucion
# --------------------------------------------------------------------------

def ejecutar():
    os.makedirs(OUT_DIR, exist_ok=True)
    t0 = datetime.datetime.now()
    print(f"Atlas · suite EFT · Ciclo {CICLO} · versión {VERSION_SUT} · API {API}")
    try:
        preparar()
    except Exception as e:
        print("Error al preparar los datos de prueba:", e)
        raise
    resultados = []
    for c, fn in CASOS:
        if SOLO and c.id not in SOLO:
            continue
        c.inicio = datetime.datetime.now().strftime("%d-%m-%Y %H:%M:%S")
        try:
            fn(c)
            c.estado = "PASA" if c.pasos and all(p["ok"] for p in c.pasos) else "FALLA"
        except Exception as e:
            c.estado = "BLOQUEADO"
            c.nota = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        c.fin = datetime.datetime.now().strftime("%d-%m-%Y %H:%M:%S")
        ok = sum(p["ok"] for p in c.pasos)
        print(f"{c.id:7} {c.estado:10} {ok}/{len(c.pasos)} pasos  {c.nombre}")
        resultados.append(c.a_dict())
    resumen = {
        "ciclo": CICLO, "version": VERSION_SUT, "api": API, "frontend": FRONT,
        "inicio": t0.strftime("%d-%m-%Y %H:%M:%S"),
        "fin": datetime.datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
        "total": len(resultados),
        "pasa": sum(r["estado"] == "PASA" for r in resultados),
        "falla": sum(r["estado"] == "FALLA" for r in resultados),
        "bloqueado": sum(r["estado"] == "BLOQUEADO" for r in resultados),
        "pasos_total": sum(len(r["pasos"]) for r in resultados),
        "pasos_ok": sum(sum(p["ok"] for p in r["pasos"]) for r in resultados),
    }
    with open(os.path.join(OUT_DIR, "resultados.json"), "w", encoding="utf-8") as f:
        json.dump({"resumen": resumen, "casos": resultados}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "resumen.md"), "w", encoding="utf-8") as f:
        f.write(f"# Resultados · Ciclo {CICLO} · {VERSION_SUT}\n\n")
        f.write(f"Ejecución: {resumen['inicio']} a {resumen['fin']} · API: {API}\n\n")
        f.write(f"**{resumen['pasa']} de {resumen['total']} casos aprueban** "
                f"({resumen['pasos_ok']} de {resumen['pasos_total']} verificaciones).\n\n")
        f.write("| Caso | Nombre | Requisitos | Estado | Verificaciones |\n|---|---|---|---|---|\n")
        for r in resultados:
            ok = sum(p["ok"] for p in r["pasos"])
            f.write(f"| {r['id']} | {r['nombre']} | {r['requisitos']} | {r['estado']} | {ok}/{len(r['pasos'])} |\n")
    print(f"\nResultado: {resumen['pasa']}/{resumen['total']} casos aprobados · "
          f"{resumen['pasos_ok']}/{resumen['pasos_total']} verificaciones · salida en {OUT_DIR}")
    return 0 if resumen["falla"] == 0 and resumen["bloqueado"] == 0 else 1


if __name__ == "__main__":
    sys.exit(ejecutar())
