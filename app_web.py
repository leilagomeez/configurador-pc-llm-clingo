"""Interfaz local del configurador de PC con Qwen y Clingo."""

import argparse
import json
import re
import time
import webbrowser
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Timer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from openpyxl import load_workbook

import consultar_pc as pc


CARPETA = Path(__file__).resolve().parent
RECURSOS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
TIPOS = (
    ("cpu", "CPU", "Socket"),
    ("placa", "Placa", "Formato"),
    ("ram", "RAM", "Capacidad (GB)"),
    ("ssd", "SSD", "Capacidad (GB)"),
    ("grafica", "Gráfica", "VRAM (GB)"),
    ("fuente", "Fuente", "Potencia (W)"),
    ("caja", "Caja", None),
)
URL_MODELOS = ("http://127.0.0.1:1234/api/v0/models", "http://127.0.0.1:1234/v1/models")
_bloqueo = Lock()            # una consulta cada vez: el modelo elegido es un ajuste global de consultar_pc
_interpretaciones = {}       # (modelo, texto) -> petición, para no volver a llamar a Qwen al pedir el presupuesto


def importe_en_centimos(importe):
    """Acepta «1200», «1.200», «1.200,50», «1200,5» o «1 200 €» y lo pasa a céntimos."""
    texto = str(importe).replace("€", "").replace(" ", "").replace("\u00a0", "").strip()
    if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?", texto):
        texto = texto.replace(".", "")
    return pc.presupuesto_en_centimos(texto.replace(",", "."))


def modelos_disponibles():
    """Modelos de lenguaje que ofrece LM Studio; marca los que están cargados si la API lo indica."""
    for url in URL_MODELOS:
        try:
            with urlopen(url, timeout=3) as respuesta:
                datos = json.load(respuesta).get("data", [])
        except (URLError, TimeoutError, ValueError, HTTPError):
            continue
        modelos = []
        for m in datos:
            if not isinstance(m, dict) or not m.get("id") or m.get("type") in ("embeddings", "embedding"):
                continue
            modelos.append({"id": m["id"], "cargado": m.get("state") == "loaded" if "state" in m else None})
        return modelos
    return []


def metadatos_catalogo():
    """Cruza los identificadores de Clingo con la ficha comercial del Excel."""
    libro = load_workbook(CARPETA / "catalogo.xlsx", read_only=True, data_only=True)
    datos = {}
    try:
        for _, hoja, campo in TIPOS:
            filas = iter(libro[hoja].values)
            cabecera = next(filas)
            for valores in filas:
                fila = dict(zip(cabecera, valores))
                if not fila.get("ID"):
                    continue
                enlace = str(fila.get("Enlace PcComponentes") or "").strip()
                partes = urlsplit(enlace)
                if partes.scheme != "https" or partes.hostname not in {"www.pccomponentes.com", "pccomponentes.com"}:
                    enlace = None
                fecha = fila.get("Fecha precio")
                if isinstance(fecha, str):
                    fecha = fecha.strip() or None
                detalle = fila.get(campo) if campo else None
                if isinstance(detalle, (int, float)):
                    if hoja == "Fuente":
                        detalle = f"{detalle:g} W"
                    else:
                        detalle = pc.mostrar_capacidad(int(detalle))
                        if hoja == "Gráfica":
                            detalle += " de VRAM"
                elif detalle is not None:
                    detalle = str(detalle).replace("_", "-").upper()
                datos[str(fila["ID"]).strip()] = {
                    "enlace": enlace,
                    "detalle": detalle,
                    "fecha": fecha.strftime("%d/%m/%Y") if isinstance(fecha, date) else fecha,
                }
    finally:
        libro.close()
    return datos


def configurar(texto, presupuesto, fichas, modelo):
    clave = (modelo, texto)
    segundos_qwen = 0.0
    if presupuesto is not None and clave in _interpretaciones:
        guardada, segundos_qwen = _interpretaciones[clave]   # la frase ya se interpretó al pedir el presupuesto
        peticion = dict(guardada)
    else:
        inicio = time.perf_counter()
        peticion, _ = pc.interpretar_peticion(texto)
        segundos_qwen = time.perf_counter() - inicio
        _interpretaciones[clave] = (dict(peticion), segundos_qwen)
        if len(_interpretaciones) > 50:
            _interpretaciones.pop(next(iter(_interpretaciones)))
    if presupuesto is not None:
        peticion["presupuesto"] = presupuesto
    interpretacion = pc.describir_peticion(peticion)
    if peticion["presupuesto"] is None:
        return {"estado": "pide presupuesto", "interpretacion": interpretacion}

    solucion = pc.resolver(peticion)
    respuesta = {
        "estado": solucion["estado"],
        "presupuesto": peticion["presupuesto"],
        "interpretacion": interpretacion,
        "explicacion": pc.explicar(peticion, solucion),
        "modelo": modelo,
        "segundos_qwen": round(segundos_qwen, 2),
        "segundos_clingo": round(solucion["segundos"], 3),
    }
    if solucion["estado"] == "configuración":
        catalogo = pc.catalogo()
        piezas = []
        for tipo, _, _ in TIPOS:
            clave = solucion["piezas"].get(tipo)
            if clave:
                ficha = fichas.get(clave, {})
                piezas.append({
                    **ficha,
                    "tipo": tipo,
                    "categoria": pc.TEXTO_PIEZA[tipo],
                    "nombre": catalogo["nombre"][clave],
                    "precio": catalogo["precio"][clave],
                })
        respuesta.update(piezas=piezas, total=solucion["total"])
    return respuesta


class ServidorLocal(ThreadingHTTPServer):
    def __init__(self, direccion, fichas, modelo):
        self.fichas = fichas
        self.modelo = modelo
        super().__init__(direccion, Interfaz)


class Interfaz(BaseHTTPRequestHandler):
    def responder(self, estado, contenido, tipo):
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(contenido)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(contenido)

    def json(self, estado, respuesta):
        self.responder(estado, json.dumps(respuesta, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

    def do_GET(self):
        if self.path == "/api/modelos":
            self.json(HTTPStatus.OK, {"actual": self.server.modelo, "modelos": modelos_disponibles()})
            return
        recurso = RECURSOS.get(self.path)
        if recurso is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        archivo, tipo = recurso
        self.responder(HTTPStatus.OK, (CARPETA / "web" / archivo).read_bytes(), tipo)

    def do_POST(self):
        if self.path != "/api/configurar":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        origen = self.headers.get("Origin")
        if origen and origen != f"http://{self.headers.get('Host')}":
            self.json(HTTPStatus.FORBIDDEN, {"error": "Abre la interfaz desde su dirección local."})
            return
        if self.headers.get_content_type() != "application/json":
            self.json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Envía la consulta desde la interfaz."})
            return
        try:
            longitud = int(self.headers.get("Content-Length", "0"))
            if not 0 < longitud <= 8192:
                raise ValueError
            solicitud = json.loads(self.rfile.read(longitud))
            texto = solicitud.get("texto") if isinstance(solicitud, dict) else None
            if not isinstance(texto, str) or not 1 <= len(texto.strip()) <= 800:
                raise ValueError
            importe = solicitud.get("presupuesto")
            presupuesto = None if importe is None else importe_en_centimos(importe)
            modelo = solicitud.get("modelo") or self.server.modelo
            if not isinstance(modelo, str) or not re.fullmatch(r"[\w.:/@-]{1,120}", modelo):
                raise ValueError
        except (ValueError, TypeError):
            self.json(HTTPStatus.BAD_REQUEST, {"error": "Escribe una consulta de hasta 800 caracteres y un presupuesto válido."})
            return

        try:
            with _bloqueo:
                pc.MODELO_LM_STUDIO = modelo
                respuesta = configurar(texto.strip(), presupuesto, self.server.fichas, modelo)
        except HTTPError as error:
            self.json(HTTPStatus.BAD_GATEWAY, {
                "error": f"LM Studio devolvió HTTP {error.code}. Comprueba que el modelo {modelo} está cargado.",
            })
        except (URLError, TimeoutError):
            self.json(HTTPStatus.BAD_GATEWAY, {"error": "No se pudo conectar con LM Studio. Comprueba el servidor local en el puerto 1234."})
        except (ValueError, KeyError, TypeError, IndexError):
            self.json(HTTPStatus.BAD_GATEWAY, {"error": "No se pudo interpretar la consulta. Prueba una frase más concreta con tu presupuesto y el uso del PC."})
        except RuntimeError as error:
            self.log_error("%s", error)
            self.json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Clingo no pudo completar la búsqueda."})
        else:
            self.json(HTTPStatus.OK, respuesta)

    def log_request(self, code="-", size="-"):
        if str(code).startswith(("4", "5")):
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--puerto", type=int, default=8765)
    parser.add_argument("--modelo", default=pc.MODELO_LM_STUDIO, help="Identificador del modelo en LM Studio.")
    parser.add_argument("--sin-abrir", action="store_true", help="No abre el navegador al iniciar.")
    opciones = parser.parse_args()
    pc.MODELO_LM_STUDIO = opciones.modelo
    pc.catalogo()
    with ServidorLocal(("127.0.0.1", opciones.puerto), metadatos_catalogo(), opciones.modelo) as servidor:
        url = f"http://127.0.0.1:{servidor.server_port}/"
        print(f"Configurador disponible en {url}\nModelo: {opciones.modelo}", flush=True)
        if not opciones.sin_abrir:
            Timer(0.25, webbrowser.open, args=(url,)).start()
        try:
            servidor.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
