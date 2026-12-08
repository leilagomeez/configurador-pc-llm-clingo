"""Evalúa el configurador de PC con las frases de frases_prueba.xlsx.

Mide tres cosas:
  1. Interpretación: si Qwen extrae bien los datos de cada frase, sin y con las
     correcciones en Python de consultar_pc.py.
  2. Resultado final: si el sistema completo (Qwen + correcciones + Clingo) llega
     a la misma configuración que Clingo con los datos esperados.
  3. LLM sin Clingo: si Qwen, con el mismo catálogo y las mismas reglas, propone
     configuraciones válidas. Lo comprueba un verificador independiente escrito en
     Python, que también revisa las configuraciones de Clingo.

Uso (en la carpeta del proyecto, con LM Studio y Qwen en marcha):
  .\\.venv\\Scripts\\python.exe .\\evaluar.py
  .\\.venv\\Scripts\\python.exe .\\evaluar.py --limite 3        (solo las 3 primeras frases)
  .\\.venv\\Scripts\\python.exe .\\evaluar.py --sin-llm-solo   (omite la comparación sin Clingo)
  .\\.venv\\Scripts\\python.exe .\\evaluar.py --frases frases_test.xlsx --modelo qwen2.5-7b-instruct
"""

import argparse
import io
import json
import re
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen as urlopen_real

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import consultar_pc as cp


CARPETA = Path(__file__).resolve().parent
TIPOS = ["cpu", "placa", "ram", "ssd", "gpu", "fuente", "caja"]
NOMBRES_CAMPOS = ["Presupuesto (€)", "RAM mínima (GB)", "RAM preferida (GB)",
                  "SSD mínimo (GB)", "SSD preferido (GB)", "VRAM mínima (GB)"]
PREDICADOS = {"cpu", "placa", "ram", "ssd", "gpu", "fuente", "caja", "nombre_componente",
              "placa_admite_ssd", "formato_placa", "caja_admite_placa",
              "caja_admite_fuente", "fuente_incluye_conector"}


# ---------------------------------------------------------------------------
# Lectura de las frases de prueba
# ---------------------------------------------------------------------------

def a_centimos(valor):
    """Convierte el presupuesto esperado (número o texto) a céntimos; None si está vacío."""
    if valor is None or str(valor).strip() == "":
        return None
    texto = str(valor).strip().replace("€", "").replace(" ", "").replace(",", ".")
    try:
        importe = Decimal(texto)
    except InvalidOperation:
        raise ValueError(f"presupuesto no válido: {valor!r}")
    centimos = importe * 100
    if centimos != centimos.to_integral_value() or centimos < 0:
        raise ValueError(f"presupuesto con más de dos decimales: {valor!r}")
    return int(centimos)


def a_entero(valor, nombre):
    if valor is None or str(valor).strip() == "":
        return 0
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"{nombre} no válido: {valor!r}")
    if numero != numero.to_integral_value() or numero < 0:
        raise ValueError(f"{nombre} debe ser un número entero: {valor!r}")
    return int(numero)


def leer_frases(ruta):
    libro = load_workbook(ruta, data_only=True)
    if "Frases" not in libro.sheetnames:
        raise SystemExit(f"{ruta.name} no tiene una hoja llamada «Frases».")
    hoja = libro["Frases"]
    frases = []
    for numero_fila, fila in enumerate(hoja.iter_rows(min_row=2, max_col=10, values_only=True), start=2):
        id_frase, frase, *valores, tipo, notas = fila
        if frase is None or str(frase).strip() == "":
            continue
        try:
            esperado = (a_centimos(valores[0]),) + tuple(
                a_entero(v, n) for v, n in zip(valores[1:], NOMBRES_CAMPOS[1:]))
        except ValueError as error:
            raise SystemExit(f"Fila {numero_fila} de la hoja Frases: {error}")
        frases.append({
            "id": id_frase if id_frase not in (None, "") else numero_fila - 1,
            "frase": str(frase).strip(),
            "esperado": esperado,
            "tipo": tipo or "",
        })
    return frases


# ---------------------------------------------------------------------------
# Interpretación con Qwen: una sola llamada, evaluada sin y con correcciones
# ---------------------------------------------------------------------------

class _RespuestaGuardada(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def normalizar(resultado):
    presupuesto, ram_min, ram_pref, ssd_min, ssd_pref, vram_min = resultado
    centimos = None if presupuesto is None else cp.presupuesto_en_centimos(presupuesto)
    return (centimos, int(ram_min), int(ram_pref), int(ssd_min), int(ssd_pref), int(vram_min))


def quitar_bloque_markdown(mensaje):
    lineas = mensaje.strip().splitlines()
    if len(lineas) >= 3 and lineas[0].strip().lower() in {"```", "```json"} and lineas[-1].strip() == "```":
        return "\n".join(lineas[1:-1])
    return mensaje


def interpretar_sin_correcciones(mensaje):
    """Usa el JSON de Qwen tal cual: solo convierte formatos, sin patrones sobre la frase."""
    datos = json.loads(quitar_bloque_markdown(mensaje), parse_float=str)
    if not isinstance(datos, dict):
        raise ValueError("la respuesta no es un objeto JSON")
    presupuesto = datos.get("presupuesto_max_eur")
    es_nulo = getattr(cp, "es_nulo", lambda valor: valor is None)
    return (
        None if es_nulo(presupuesto) else cp.presupuesto_en_centimos(presupuesto),
        cp.interpretar_capacidad_ram(datos.get("ram_min_gb")),
        cp.interpretar_capacidad_ram(datos.get("ram_preferida_gb")),
        cp.interpretar_capacidad_ssd(datos.get("ssd_minimo")),
        cp.interpretar_capacidad_ssd(datos.get("ssd_preferido")),
        cp.interpretar_capacidad_ram(datos.get("vram_min_gb")),
    )


def interpretar(texto):
    """Llama a Qwen una vez y devuelve la interpretación sin y con correcciones."""
    capturado = {}

    def urlopen_capturador(peticion, timeout=None):
        with urlopen_real(peticion, timeout=timeout) as respuesta:
            datos = respuesta.read()
        capturado["bytes"] = datos
        return _RespuestaGuardada(datos)

    original = cp.urlopen
    cp.urlopen = urlopen_capturador
    inicio = time.perf_counter()
    try:
        con, error_con = normalizar(cp.interpretar_peticion(texto)), ""
    except (URLError, TimeoutError, ConnectionError) as error:
        if "bytes" not in capturado:
            raise SystemExit(
                "No se pudo conectar con LM Studio. Comprueba que el servidor esté en marcha "
                f"(LM Studio Server: Running) y que Qwen esté cargado.\nDetalle: {error}")
        con, error_con = None, f"{type(error).__name__}: {error}"
    except Exception as error:  # respuesta que el programa no puede validar
        con, error_con = None, f"{type(error).__name__}: {error}"
    finally:
        cp.urlopen = original
    segundos = time.perf_counter() - inicio

    mensaje = ""
    try:
        mensaje = json.loads(capturado["bytes"])["choices"][0]["message"]["content"]
        sin, error_sin = interpretar_sin_correcciones(mensaje), ""
    except Exception as error:
        sin, error_sin = None, f"{type(error).__name__}: {error}"
    return {"sin": sin, "error_sin": error_sin, "con": con, "error_con": error_con,
            "mensaje": mensaje, "segundos": segundos}


# ---------------------------------------------------------------------------
# Resolución con Clingo
# ---------------------------------------------------------------------------

def resolver(datos):
    """Devuelve el resultado del configurador para unos datos interpretados."""
    if datos is None:
        return {"estado": "error de interpretación"}
    presupuesto, ram_min, ram_pref, ssd_min, ssd_pref, vram_min = datos
    if presupuesto is None:
        return {"estado": "pide presupuesto"}
    euros = f"{presupuesto // 100}.{presupuesto % 100:02d}"
    inicio = time.perf_counter()
    configuracion = cp.resolver_configuracion(euros, ram_min, ram_pref, ssd_min, ssd_pref, vram_min)
    segundos = time.perf_counter() - inicio
    if configuracion is None:
        return {"estado": "sin solución", "segundos": segundos}
    piezas = {tipo: str(configuracion[f"elegir_{tipo}"]) for tipo in TIPOS}
    return {"estado": "configuración", "piezas": piezas,
            "total": configuracion["total"].number, "segundos": segundos}


def mismo_resultado(a, b):
    if a["estado"] != b["estado"]:
        return False
    return a["estado"] != "configuración" or a["piezas"] == b["piezas"]


# ---------------------------------------------------------------------------
# Verificador independiente: lee los hechos del .lp y comprueba las reglas en Python
# ---------------------------------------------------------------------------

def separar_argumentos(texto):
    argumentos, actual, entre_comillas = [], "", False
    for caracter in texto:
        if caracter == '"':
            entre_comillas = not entre_comillas
        elif caracter == "," and not entre_comillas:
            argumentos.append(actual.strip())
            actual = ""
            continue
        actual += caracter
    argumentos.append(actual.strip())
    resultado = []
    for argumento in argumentos:
        if argumento.startswith('"') and argumento.endswith('"'):
            resultado.append(argumento[1:-1])
        elif re.fullmatch(r"-?[0-9]+", argumento):
            resultado.append(int(argumento))
        else:
            resultado.append(argumento)
    return resultado


def leer_catalogo(ruta):
    hechos = {predicado: [] for predicado in PREDICADOS}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea.startswith("%"):
            continue
        coincidencia = re.fullmatch(r"([a-z_]+)\((.*)\)\.", linea)
        if coincidencia and coincidencia.group(1) in PREDICADOS:
            hechos[coincidencia.group(1)].append(separar_argumentos(coincidencia.group(2)))

    catalogo = {
        "cpu": {i: {"socket": s, "precio": p} for i, s, p in hechos["cpu"]},
        "placa": {i: {"socket": s, "tipo_ram": t, "precio": p} for i, s, t, p in hechos["placa"]},
        "ram": {i: {"tipo": t, "gb": g, "precio": p} for i, t, g, p in hechos["ram"]},
        "ssd": {i: {"interfaz": t, "gb": g, "precio": p} for i, t, g, p in hechos["ssd"]},
        "gpu": {i: {"vram": v, "longitud": l, "fuente_rec": f, "conector": c, "precio": p}
                for i, v, l, f, c, p in hechos["gpu"]},
        "fuente": {i: {"potencia": w, "formato": f, "longitud": l, "precio": p}
                   for i, w, f, l, p in hechos["fuente"]},
        "caja": {i: {"max_gpu": g, "max_fuente": f, "precio": p} for i, g, f, p in hechos["caja"]},
    }
    relaciones = {
        "nombre": {i: n for i, n in hechos["nombre_componente"]},
        "placa_admite_ssd": {tuple(h) for h in hechos["placa_admite_ssd"]},
        "formato_placa": {i: f for i, f in hechos["formato_placa"]},
        "caja_admite_placa": {tuple(h) for h in hechos["caja_admite_placa"]},
        "caja_admite_fuente": {tuple(h) for h in hechos["caja_admite_fuente"]},
        "fuente_incluye_conector": {tuple(h) for h in hechos["fuente_incluye_conector"]},
    }
    if not all(catalogo.values()):
        raise SystemExit("El verificador no ha podido leer el catálogo de configurador_pc.lp.")
    return catalogo, relaciones


def verificar(piezas, requisitos, catalogo, relaciones):
    """Devuelve (incumplimientos, total en céntimos, preferencias no cumplidas)."""
    presupuesto, ram_min, ram_pref, ssd_min, ssd_pref, vram_min = requisitos
    fallos = []
    for tipo in TIPOS:
        if piezas.get(tipo) not in catalogo[tipo]:
            fallos.append(f"{tipo}: «{piezas.get(tipo)}» no está en el catálogo")
    if fallos:
        return fallos, None, None

    c, pl, r, s, g, f, k = (catalogo[t][piezas[t]] for t in TIPOS)
    if c["socket"] != pl["socket"]:
        fallos.append("socket de CPU y placa distintos")
    if r["tipo"] != pl["tipo_ram"]:
        fallos.append("tipo de RAM no admitido por la placa")
    if (piezas["placa"], s["interfaz"]) not in relaciones["placa_admite_ssd"]:
        fallos.append("interfaz del SSD no admitida por la placa")
    if r["gb"] < ram_min:
        fallos.append("RAM por debajo del mínimo")
    if s["gb"] < ssd_min:
        fallos.append("SSD por debajo del mínimo")
    if g["vram"] < vram_min:
        fallos.append("VRAM por debajo del mínimo")
    if g["longitud"] > k["max_gpu"]:
        fallos.append("la gráfica no cabe en la caja")
    if f["potencia"] < g["fuente_rec"]:
        fallos.append("fuente con menos potencia de la recomendada")
    if (piezas["fuente"], g["conector"]) not in relaciones["fuente_incluye_conector"]:
        fallos.append("la fuente no tiene el conector de la gráfica")
    formato = relaciones["formato_placa"].get(piezas["placa"])
    if formato is None or (piezas["caja"], formato) not in relaciones["caja_admite_placa"]:
        fallos.append("la caja no admite la placa")
    if (piezas["caja"], f["formato"]) not in relaciones["caja_admite_fuente"]:
        fallos.append("la caja no admite el formato de la fuente")
    if f["longitud"] > k["max_fuente"]:
        fallos.append("la fuente no cabe en la caja")
    total = sum(catalogo[t][piezas[t]]["precio"] for t in TIPOS)
    if presupuesto is not None and total > presupuesto:
        fallos.append("supera el presupuesto")
    no_cumplidas = int(r["gb"] < ram_pref) + int(s["gb"] < ssd_pref)
    return fallos, total, no_cumplidas


# ---------------------------------------------------------------------------
# Comparación: Qwen sin Clingo, con el mismo catálogo y las mismas reglas
# ---------------------------------------------------------------------------

def euros(centimos):
    return cp.mostrar_euros(centimos)


def describir_catalogo(catalogo, relaciones):
    n = relaciones["nombre"]
    lineas = ["CPU:"]
    lineas += [f"- {i}: {n[i]}; socket {d['socket']}; {euros(d['precio'])}" for i, d in catalogo["cpu"].items()]
    lineas.append("PLACA:")
    for i, d in catalogo["placa"].items():
        ssd = ", ".join(sorted(t for p, t in relaciones["placa_admite_ssd"] if p == i))
        lineas.append(f"- {i}: {n[i]}; socket {d['socket']}; RAM {d['tipo_ram']}; "
                      f"formato {relaciones['formato_placa'].get(i)}; SSD admitidos: {ssd}; {euros(d['precio'])}")
    lineas.append("RAM:")
    lineas += [f"- {i}: {n[i]}; {d['tipo']}; {d['gb']} GB; {euros(d['precio'])}" for i, d in catalogo["ram"].items()]
    lineas.append("SSD:")
    lineas += [f"- {i}: {n[i]}; {d['interfaz']}; {d['gb']} GB; {euros(d['precio'])}" for i, d in catalogo["ssd"].items()]
    lineas.append("GPU:")
    lineas += [f"- {i}: {n[i]}; {d['vram']} GB de VRAM; longitud {d['longitud']} mm; "
               f"fuente recomendada {d['fuente_rec']} W; conector {d['conector']}; {euros(d['precio'])}"
               for i, d in catalogo["gpu"].items()]
    lineas.append("FUENTE:")
    for i, d in catalogo["fuente"].items():
        conectores = ", ".join(sorted(c for fu, c in relaciones["fuente_incluye_conector"] if fu == i))
        lineas.append(f"- {i}: {n[i]}; {d['potencia']} W; formato {d['formato']}; longitud {d['longitud']} mm; "
                      f"conectores: {conectores}; {euros(d['precio'])}")
    lineas.append("CAJA:")
    for i, d in catalogo["caja"].items():
        placas = ", ".join(sorted(fm for c, fm in relaciones["caja_admite_placa"] if c == i))
        fuentes = ", ".join(sorted(fm for c, fm in relaciones["caja_admite_fuente"] if c == i))
        lineas.append(f"- {i}: {n[i]}; gráfica de hasta {d['max_gpu']} mm; fuente de hasta {d['max_fuente']} mm; "
                      f"placas {placas}; fuentes {fuentes}; {euros(d['precio'])}")
    return "\n".join(lineas)


def instrucciones_llm_solo(catalogo, relaciones):
    return (
        "Eres un asistente que configura ordenadores. Elige exactamente una pieza de cada tipo "
        "(cpu, placa, ram, ssd, gpu, fuente, caja) usando solo los identificadores del catálogo.\n"
        "Reglas obligatorias:\n"
        "1. La CPU y la placa tienen el mismo socket.\n"
        "2. La RAM es del tipo que admite la placa.\n"
        "3. La placa admite la interfaz del SSD.\n"
        "4. La gráfica cabe en la caja (longitud) y la fuente tiene al menos la potencia recomendada "
        "por la gráfica y su conector.\n"
        "5. La caja admite el formato de la placa y el formato y la longitud de la fuente.\n"
        "6. La suma de precios no supera el presupuesto.\n"
        "7. Se cumplen los mínimos de RAM, SSD y VRAM que pida el usuario.\n"
        "Entre las configuraciones válidas, cumple el mayor número posible de preferencias de RAM y SSD "
        "y, después, elige la más barata. Si no existe ninguna configuración válida, responde "
        '{"imposible": true}.\n'
        'Responde solo con un objeto JSON: {"imposible": false, "cpu": "...", "placa": "...", '
        '"ram": "...", "ssd": "...", "gpu": "...", "fuente": "...", "caja": "..."}.\n\n'
        "CATÁLOGO\n" + describir_catalogo(catalogo, relaciones)
    )


def consultar_llm_solo(texto, instrucciones):
    cuerpo = {
        "model": cp.MODELO_LM_STUDIO,
        "messages": [{"role": "system", "content": instrucciones},
                     {"role": "user", "content": texto}],
        "temperature": 0,
        "max_tokens": 300,
    }
    peticion = Request(cp.URL_LM_STUDIO, data=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8"),
                       headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
    inicio = time.perf_counter()
    with urlopen_real(peticion, timeout=180) as respuesta:
        mensaje = json.load(respuesta)["choices"][0]["message"]["content"]
    segundos = time.perf_counter() - inicio
    bloque = re.search(r"\{.*\}", quitar_bloque_markdown(mensaje), flags=re.DOTALL)
    try:
        datos = json.loads(bloque.group(0)) if bloque else None
    except json.JSONDecodeError:
        datos = None
    return datos, mensaje, segundos


def evaluar_llm_solo(datos, esperado, resultado_clingo, catalogo, relaciones):
    """Clasifica la respuesta de Qwen sin Clingo."""
    if not isinstance(datos, dict):
        return {"veredicto": "respuesta no interpretable", "valida": "No", "optima": "No", "fallos": ""}
    if datos.get("imposible") is True:
        if resultado_clingo["estado"] == "sin solución":
            return {"veredicto": "detecta que no hay solución", "valida": "Sí", "optima": "Sí", "fallos": ""}
        return {"veredicto": "dice que no hay solución, pero la hay", "valida": "No", "optima": "No", "fallos": ""}
    piezas = {tipo: str(datos.get(tipo)) for tipo in TIPOS}
    fallos, total, no_cumplidas = verificar(piezas, esperado, catalogo, relaciones)
    if fallos:
        return {"veredicto": "configuración no válida", "valida": "No", "optima": "No",
                "fallos": "; ".join(fallos), "n_fallos": len(fallos), "total": total}
    if resultado_clingo["estado"] != "configuración":
        return {"veredicto": "válida según el verificador, pero Clingo no encontró solución: revisar",
                "valida": "Sí", "optima": "No", "fallos": "", "total": total}
    _, total_clingo, no_cumplidas_clingo = verificar(resultado_clingo["piezas"], esperado, catalogo, relaciones)
    optima = (no_cumplidas, total) == (no_cumplidas_clingo, total_clingo)
    return {"veredicto": "válida y óptima" if optima else "válida, pero no óptima",
            "valida": "Sí", "optima": "Sí" if optima else "No", "fallos": "", "n_fallos": 0, "total": total,
            "sobrecoste": total - total_clingo}


# ---------------------------------------------------------------------------
# Informe en Excel
# ---------------------------------------------------------------------------

FUENTE = "Arial"
GRUPOS = [  # (título del grupo, color de cabecera, columnas)
    ("Frase", "D9D9D9", ["ID", "Frase", "Tipo"]),
    ("Esperado", "DDEBF7", NOMBRES_CAMPOS),
    ("Qwen sin correcciones", "FCE4D6", NOMBRES_CAMPOS + ["Interpretación correcta (sin correcciones)", "Error (sin correcciones)"]),
    ("Qwen con correcciones", "FFF2CC", NOMBRES_CAMPOS + ["Interpretación correcta (con correcciones)", "Error (con correcciones)"]),
    ("Resultado", "E2EFDA", ["¿Tiene solución? (catálogo actual)", "Resultado esperado", "Resultado del sistema", "Resultado final correcto",
                              "Clingo cumple las reglas (verificador)"]),
    ("Qwen sin Clingo", "EDE2F6", ["Veredicto (sin Clingo)", "Válida (sin Clingo)", "Óptima (sin Clingo)",
                                    "Nº de reglas incumplidas (sin Clingo)",
                                    "Sobrecoste frente a Clingo (€)", "Incumplimientos (sin Clingo)",
                                    "Respuesta de Qwen (sin Clingo)"]),
    ("Tiempos", "D9D9D9", ["Qwen interpretación (s)", "Clingo (s)", "Qwen sin Clingo (s)"]),
    ("Detalle", "D9D9D9", ["Respuesta de Qwen (interpretación)"]),
]


def describir_resultado(resultado):
    if resultado["estado"] == "configuración":
        return f"{euros(resultado['total'])}: " + ", ".join(resultado["piezas"][t] for t in TIPOS)
    return resultado["estado"]


def valores_campos(datos):
    if datos is None:
        return ["error"] * 6
    presupuesto = None if datos[0] is None else datos[0] / 100
    return [presupuesto] + [v if v else None for v in datos[1:]]


def guardar_informe(filas, ruta, sin_llm_solo, descripcion=""):
    libro = Workbook()
    resumen = libro.active
    resumen.title = "Resumen"
    detalle = libro.create_sheet("Detalle")

    columnas = []
    for grupo, color, nombres in GRUPOS:
        for nombre in nombres:
            columnas.append((grupo, color, nombre))
    letra = {}
    borde = Border(bottom=Side(style="thin", color="808080"))
    for indice, (grupo, color, nombre) in enumerate(columnas, start=1):
        detalle.cell(row=1, column=indice, value=grupo)
        celda = detalle.cell(row=2, column=indice, value=nombre)
        for fila_cabecera in (1, 2):
            c = detalle.cell(row=fila_cabecera, column=indice)
            c.fill = PatternFill("solid", fgColor=color)
            c.font = Font(name=FUENTE, bold=True)
            c.alignment = Alignment(wrap_text=True, vertical="center")
            c.border = borde
        letra[(grupo, nombre)] = get_column_letter(indice)
        detalle.column_dimensions[get_column_letter(indice)].width = 14
    detalle.column_dimensions[letra[("Frase", "Frase")]].width = 55
    for clave in [("Resultado", "Resultado esperado"), ("Resultado", "Resultado del sistema"),
                  ("Qwen sin Clingo", "Incumplimientos (sin Clingo)"), ("Qwen sin Clingo", "Respuesta de Qwen (sin Clingo)"),
                  ("Detalle", "Respuesta de Qwen (interpretación)"), ("Qwen sin correcciones", "Error (sin correcciones)"),
                  ("Qwen con correcciones", "Error (con correcciones)"), ("Qwen sin Clingo", "Veredicto (sin Clingo)")]:
        detalle.column_dimensions[letra[clave]].width = 40
    detalle.row_dimensions[2].height = 45
    detalle.freeze_panes = "D3"

    rojo = PatternFill("solid", fgColor="F8CBAD")
    for numero, fila in enumerate(filas, start=3):
        valores = {}
        valores[("Frase", "ID")] = fila["id"]
        valores[("Frase", "Frase")] = fila["frase"]
        valores[("Frase", "Tipo")] = fila["tipo"]
        for grupo, datos in (("Esperado", fila["esperado"]), ("Qwen sin correcciones", fila["sin"]),
                             ("Qwen con correcciones", fila["con"])):
            for nombre, valor in zip(NOMBRES_CAMPOS, valores_campos(datos)):
                valores[(grupo, nombre)] = valor
        valores[("Qwen sin correcciones", "Interpretación correcta (sin correcciones)")] = fila["ok_sin"]
        valores[("Qwen sin correcciones", "Error (sin correcciones)")] = fila["error_sin"]
        valores[("Qwen con correcciones", "Interpretación correcta (con correcciones)")] = fila["ok_con"]
        valores[("Qwen con correcciones", "Error (con correcciones)")] = fila["error_con"]
        estado_esperado = fila["res_esperado"]["estado"]
        valores[("Resultado", "¿Tiene solución? (catálogo actual)")] = (
            "Sí" if estado_esperado == "configuración" else "No" if estado_esperado == "sin solución" else "Falta presupuesto")
        valores[("Resultado", "Resultado esperado")] = describir_resultado(fila["res_esperado"])
        valores[("Resultado", "Resultado del sistema")] = describir_resultado(fila["res_sistema"])
        valores[("Resultado", "Resultado final correcto")] = fila["ok_final"]
        valores[("Resultado", "Clingo cumple las reglas (verificador)")] = fila["clingo_valido"]
        llm = fila["llm_solo"]
        valores[("Qwen sin Clingo", "Veredicto (sin Clingo)")] = llm["veredicto"]
        valores[("Qwen sin Clingo", "Válida (sin Clingo)")] = llm["valida"]
        valores[("Qwen sin Clingo", "Óptima (sin Clingo)")] = llm["optima"]
        valores[("Qwen sin Clingo", "Nº de reglas incumplidas (sin Clingo)")] = llm.get("n_fallos")
        valores[("Qwen sin Clingo", "Sobrecoste frente a Clingo (€)")] = (
            llm["sobrecoste"] / 100 if llm.get("sobrecoste") is not None else None)
        valores[("Qwen sin Clingo", "Incumplimientos (sin Clingo)")] = llm["fallos"]
        valores[("Qwen sin Clingo", "Respuesta de Qwen (sin Clingo)")] = llm.get("mensaje", "")
        valores[("Tiempos", "Qwen interpretación (s)")] = round(fila["seg_qwen"], 2)
        valores[("Tiempos", "Clingo (s)")] = round(fila["seg_clingo"], 3) if fila["seg_clingo"] is not None else None
        valores[("Tiempos", "Qwen sin Clingo (s)")] = round(llm["segundos"], 2) if llm.get("segundos") else None
        valores[("Detalle", "Respuesta de Qwen (interpretación)")] = fila["mensaje"]

        for (grupo, nombre), valor in valores.items():
            celda = detalle[f"{letra[(grupo, nombre)]}{numero}"]
            celda.value = valor
            celda.font = Font(name=FUENTE)
            celda.alignment = Alignment(vertical="top", wrap_text=nombre in ("Frase",))
            if nombre == "Presupuesto (€)" or nombre == "Sobrecoste frente a Clingo (€)":
                celda.number_format = '#,##0.00 "€"'
        # Marca en rojo los campos mal interpretados y los «No».
        for grupo, datos in (("Qwen sin correcciones", fila["sin"]), ("Qwen con correcciones", fila["con"])):
            for i, nombre in enumerate(NOMBRES_CAMPOS):
                if datos is None or datos[i] != fila["esperado"][i]:
                    detalle[f"{letra[(grupo, nombre)]}{numero}"].fill = rojo
        for clave in [("Qwen sin correcciones", "Interpretación correcta (sin correcciones)"),
                      ("Qwen con correcciones", "Interpretación correcta (con correcciones)"),
                      ("Resultado", "Resultado final correcto"),
                      ("Resultado", "Clingo cumple las reglas (verificador)"),
                      ("Qwen sin Clingo", "Válida (sin Clingo)"), ("Qwen sin Clingo", "Óptima (sin Clingo)")]:
            if valores[clave] == "No":
                detalle[f"{letra[clave]}{numero}"].fill = rojo

    ultima = max(3, len(filas) + 2)

    def rango(grupo, nombre):
        col = letra[(grupo, nombre)]
        return f"Detalle!${col}$3:${col}${ultima}"

    # Hoja de resumen: fórmulas sobre la hoja Detalle, para que se actualicen si se corrige algo a mano.
    resumen.column_dimensions["A"].width = 58
    for col in "BCD":
        resumen.column_dimensions[col].width = 16
    resumen["A1"] = "Evaluación del configurador de PC"
    resumen["A1"].font = Font(name=FUENTE, bold=True, size=14)
    resumen["A2"] = (f"Generado el {datetime.now():%d/%m/%Y a las %H:%M} con {len(filas)} frases. {descripcion}"
                     "Los porcentajes se calculan sobre las frases en las que la métrica se aplica.")
    resumen["A2"].font = Font(name=FUENTE, italic=True, color="595959")

    cabecera = ["Métrica", "Aciertos", "Evaluadas", "Porcentaje"]
    filas_resumen = [
        ("Interpretación", None),
        ("Frase completa bien interpretada, sin correcciones",
         rango("Qwen sin correcciones", "Interpretación correcta (sin correcciones)")),
        ("Frase completa bien interpretada, con correcciones",
         rango("Qwen con correcciones", "Interpretación correcta (con correcciones)")),
        ("Resultado del sistema completo", None),
        ("Resultado final igual al esperado (Qwen + correcciones + Clingo)",
         rango("Resultado", "Resultado final correcto")),
        ("Configuraciones de Clingo que cumplen todas las reglas (verificador)",
         rango("Resultado", "Clingo cumple las reglas (verificador)")),
        ("Qwen sin Clingo (mismo catálogo y mismas reglas)", None),
        ("Respuestas válidas (cumplen todas las reglas o detectan que no hay solución)",
         rango("Qwen sin Clingo", "Válida (sin Clingo)")),
        ("Respuestas óptimas (igual de buenas que la de Clingo)",
         rango("Qwen sin Clingo", "Óptima (sin Clingo)")),
    ]
    fila_actual = 4
    for i, texto in enumerate(cabecera):
        c = resumen.cell(row=fila_actual, column=i + 1, value=texto)
        c.font = Font(name=FUENTE, bold=True)
        c.fill = PatternFill("solid", fgColor="D9D9D9")
    for texto, rango_si in filas_resumen:
        fila_actual += 1
        celda = resumen.cell(row=fila_actual, column=1, value=texto)
        if rango_si is None:
            celda.font = Font(name=FUENTE, bold=True)
            continue
        celda.font = Font(name=FUENTE)
        resumen.cell(row=fila_actual, column=2, value=f'=COUNTIF({rango_si},"Sí")')
        resumen.cell(row=fila_actual, column=3, value=f'=COUNTIF({rango_si},"Sí")+COUNTIF({rango_si},"No")')
        resumen.cell(row=fila_actual, column=4, value=f"=IF(C{fila_actual}=0,\"-\",B{fila_actual}/C{fila_actual})")
        resumen.cell(row=fila_actual, column=4).number_format = "0.0%"
        for col in (2, 3, 4):
            resumen.cell(row=fila_actual, column=col).font = Font(name=FUENTE)

    fila_actual += 1
    resumen.cell(row=fila_actual, column=1, value="Media de reglas incumplidas por configuración propuesta").font = Font(name=FUENTE)
    r = rango("Qwen sin Clingo", "Nº de reglas incumplidas (sin Clingo)")
    celda = resumen.cell(row=fila_actual, column=2, value=f'=IF(COUNT({r})=0,"-",AVERAGE({r}))')
    celda.number_format = "0.00"
    celda.font = Font(name=FUENTE)
    celda = resumen.cell(row=fila_actual, column=3, value=f"=COUNT({r})")
    celda.font = Font(name=FUENTE)

    fila_actual += 2
    resumen.cell(row=fila_actual, column=1, value="Aciertos por campo").font = Font(name=FUENTE, bold=True)
    fila_actual += 1
    for i, texto in enumerate(["Campo", "Sin correcciones", "Con correcciones", "Frases"]):
        c = resumen.cell(row=fila_actual, column=i + 1, value=texto)
        c.font = Font(name=FUENTE, bold=True)
        c.fill = PatternFill("solid", fgColor="D9D9D9")
    for nombre in NOMBRES_CAMPOS:
        fila_actual += 1
        resumen.cell(row=fila_actual, column=1, value=nombre).font = Font(name=FUENTE)
        esperado = rango("Esperado", nombre)
        for col, grupo in ((2, "Qwen sin correcciones"), (3, "Qwen con correcciones")):
            obtenido = rango(grupo, nombre)
            # Un campo es correcto si coincide con el esperado (dos celdas vacías también coinciden).
            formula = f"=IF(D{fila_actual}=0,\"-\",SUMPRODUCT(--({obtenido}&\"\"={esperado}&\"\"))/D{fila_actual})"
            celda = resumen.cell(row=fila_actual, column=col, value=formula)
            celda.number_format = "0.0%"
            celda.font = Font(name=FUENTE)
        resumen.cell(row=fila_actual, column=4, value=len(filas)).font = Font(name=FUENTE)

    fila_actual += 2
    resumen.cell(row=fila_actual, column=1, value="Tiempos medios (segundos)").font = Font(name=FUENTE, bold=True)
    for nombre in ["Qwen interpretación (s)", "Clingo (s)", "Qwen sin Clingo (s)"]:
        fila_actual += 1
        resumen.cell(row=fila_actual, column=1, value=nombre).font = Font(name=FUENTE)
        r = rango("Tiempos", nombre)
        celda = resumen.cell(row=fila_actual, column=2, value=f'=IF(COUNT({r})=0,"-",AVERAGE({r}))')
        celda.number_format = "0.000"
        celda.font = Font(name=FUENTE)

    fila_actual += 2
    notas = [
        "Notas",
        "Sin correcciones: se usa el JSON de Qwen tal cual (solo se convierten formatos, por ejemplo TB a GB).",
        "Con correcciones: se usa interpretar_peticion de consultar_pc.py, que corrige la salida de Qwen con patrones sobre la frase.",
        "Resultado final: se compara con lo que devuelve Clingo usando los datos esperados de la hoja de frases.",
        "Verificador: comprueba en Python, sin usar Clingo, las reglas de compatibilidad, mínimos y presupuesto.",
        "Qwen sin Clingo: recibe la frase, el catálogo y las reglas, y elige las piezas él mismo.",
    ]
    if sin_llm_solo:
        notas.append("En esta ejecución se omitió la comparación con Qwen sin Clingo (--sin-llm-solo).")
    for i, texto in enumerate(notas):
        celda = resumen.cell(row=fila_actual + i, column=1, value=texto)
        celda.font = Font(name=FUENTE, bold=(i == 0), color="000000" if i == 0 else "595959")
    libro.save(ruta)


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Evalúa el configurador de PC.")
    parser.add_argument("--frases", default="frases_desarrollo.xlsx", help="Excel con la hoja «Frases».")
    parser.add_argument("--limite", type=int, default=None, help="Evalúa solo las primeras N frases.")
    parser.add_argument("--sin-llm-solo", action="store_true", help="Omite la comparación con Qwen sin Clingo.")
    parser.add_argument("--modelo", default=None,
                        help="Modelo de LM Studio para todas las llamadas (por defecto, el de consultar_pc.py).")
    opciones = parser.parse_args()
    if opciones.modelo:
        cp.MODELO_LM_STUDIO = opciones.modelo

    ruta_frases = Path(opciones.frases)
    if not ruta_frases.is_absolute():
        ruta_frases = CARPETA / ruta_frases
    if not ruta_frases.exists():
        raise SystemExit(f"No encuentro {ruta_frases}. Guarda el Excel de frases en la carpeta del proyecto.")
    frases = leer_frases(ruta_frases)
    if opciones.limite:
        frases = frases[:opciones.limite]
    if not frases:
        raise SystemExit("La hoja «Frases» no tiene ninguna frase.")

    catalogo, relaciones = leer_catalogo(cp.ARCHIVO_REGLAS)
    instrucciones = instrucciones_llm_solo(catalogo, relaciones)
    filas = []
    print(f"Evaluando {len(frases)} frases de {ruta_frases.name} con el modelo {cp.MODELO_LM_STUDIO}.")
    print("Cada frase tarda unos segundos; no cierres LM Studio.\n")

    for numero, item in enumerate(frases, start=1):
        interpretacion = interpretar(item["frase"])
        esperado = item["esperado"]
        res_esperado = resolver(esperado)
        res_sistema = resolver(interpretacion["con"])

        clingo_valido = "No aplica"
        if res_esperado["estado"] == "configuración":
            fallos, _, _ = verificar(res_esperado["piezas"], esperado, catalogo, relaciones)
            clingo_valido = "No" if fallos else "Sí"

        llm = {"veredicto": "no aplica (falta el presupuesto)", "valida": "No aplica",
               "optima": "No aplica", "fallos": ""}
        if opciones.sin_llm_solo:
            llm = {"veredicto": "omitido", "valida": "No aplica", "optima": "No aplica", "fallos": ""}
        elif esperado[0] is not None:
            datos, mensaje, segundos = consultar_llm_solo(item["frase"], instrucciones)
            llm = evaluar_llm_solo(datos, esperado, res_esperado, catalogo, relaciones)
            llm["mensaje"], llm["segundos"] = mensaje, segundos

        fila = {
            "id": item["id"], "frase": item["frase"], "tipo": item["tipo"], "esperado": esperado,
            "sin": interpretacion["sin"], "error_sin": interpretacion["error_sin"],
            "con": interpretacion["con"], "error_con": interpretacion["error_con"],
            "ok_sin": "Sí" if interpretacion["sin"] == esperado else "No",
            "ok_con": "Sí" if interpretacion["con"] == esperado else "No",
            "res_esperado": res_esperado, "res_sistema": res_sistema,
            "ok_final": "Sí" if mismo_resultado(res_esperado, res_sistema) else "No",
            "clingo_valido": clingo_valido, "llm_solo": llm,
            "seg_qwen": interpretacion["segundos"], "seg_clingo": res_sistema.get("segundos"),
            "mensaje": interpretacion["mensaje"],
        }
        filas.append(fila)
        print(f"[{numero}/{len(frases)}] ID {item['id']}: interpretación sin/con correcciones "
              f"{fila['ok_sin']}/{fila['ok_con']} · resultado final {fila['ok_final']} · "
              f"Qwen sin Clingo: {llm['veredicto']}")

    def porcentaje(clave, valor="Sí", subclave=None):
        datos = [f[clave] if subclave is None else f[clave][subclave] for f in filas]
        evaluadas = [d for d in datos if d in ("Sí", "No")]
        if not evaluadas:
            return "-"
        return f"{sum(d == valor for d in evaluadas)}/{len(evaluadas)} ({100 * sum(d == valor for d in evaluadas) / len(evaluadas):.0f} %)"

    print("\nRESUMEN")
    print(f"  Interpretación correcta sin correcciones: {porcentaje('ok_sin')}")
    print(f"  Interpretación correcta con correcciones: {porcentaje('ok_con')}")
    print(f"  Resultado final correcto:                 {porcentaje('ok_final')}")
    print(f"  Clingo cumple las reglas (verificador):   {porcentaje('clingo_valido')}")
    if not opciones.sin_llm_solo:
        print(f"  Qwen sin Clingo, respuestas válidas:      {porcentaje('llm_solo', subclave='valida')}")
        print(f"  Qwen sin Clingo, respuestas óptimas:      {porcentaje('llm_solo', subclave='optima')}")
        fallos = [f["llm_solo"]["n_fallos"] for f in filas if f["llm_solo"].get("n_fallos") is not None]
        if fallos:
            print(f"  Qwen sin Clingo, reglas incumplidas/media: {sum(fallos) / len(fallos):.2f}")

    ruta_informe = CARPETA / f"resultados_{ruta_frases.stem}_{cp.MODELO_LM_STUDIO}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    guardar_informe(filas, ruta_informe, opciones.sin_llm_solo,
                    f"Frases: {ruta_frases.name}. Modelo: {cp.MODELO_LM_STUDIO}.")
    print(f"\nInforme guardado en: {ruta_informe.name}")


if __name__ == "__main__":
    main()
