"""Evalúa el configurador de PC (versión 4) con un Excel de frases anotadas.

Mide cuatro cosas:
  1. Interpretación: si Qwen extrae bien los 10 campos de cada frase, sin y con las
     correcciones de consultar_pc.py (una sola llamada a Qwen por frase).
  2. Resultado final: si el sistema completo (Qwen + correcciones + Clingo) llega a una
     configuración tan buena como la óptima para los datos anotados.
  3. Clingo: un verificador independiente en Python lee catalogo.xlsx, comprueba todas las
     reglas y busca el óptimo recorriendo todas las combinaciones, sin usar Clingo.
  4. Qwen sin Clingo: Qwen recibe la frase, el catálogo y las reglas y elige las piezas él mismo.

Uso (en la carpeta del proyecto, con LM Studio y Qwen en marcha):
  .\\.venv\\Scripts\\python.exe .\\evaluar.py
  .\\.venv\\Scripts\\python.exe .\\evaluar.py --limite 3        (solo las 3 primeras frases)
  .\\.venv\\Scripts\\python.exe .\\evaluar.py --sin-llm-solo   (omite la comparación sin Clingo)
  .\\.venv\\Scripts\\python.exe .\\evaluar.py --frases frases_test.xlsx --modelo qwen2.5-7b-instruct
"""

import argparse
import json
import re
import time
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from urllib.error import HTTPError, URLError

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import consultar_pc as cp


CARPETA = Path(__file__).resolve().parent
TIPOS = ["cpu", "placa", "ram", "ssd", "grafica", "fuente", "caja"]
CAMPOS = list(cp.CAMPOS)
NOMBRES_CAMPOS = {
    "presupuesto": "Presupuesto (€)", "ram_min": "RAM mínima (GB)", "ram_pref": "RAM preferida (GB)",
    "ssd_min": "SSD mínimo (GB)", "ssd_pref": "SSD preferido (GB)", "vram_min": "VRAM mínima (GB)",
    "vram_pref": "VRAM preferida (GB)", "uso": "Uso", "marca_cpu": "Marca CPU", "marca_gpu": "Marca GPU",
}


# ---------------------------------------------------------------------------
# Lectura de las frases anotadas (por nombre de columna)
# ---------------------------------------------------------------------------

def sin_tildes(texto):
    return (str(texto).strip().lower().replace("á", "a").replace("é", "e").replace("í", "i")
            .replace("ó", "o").replace("ú", "u"))


def a_centimos(valor):
    if valor is None or str(valor).strip() == "":
        return None
    texto = str(valor).strip().replace("€", "").replace(" ", "").replace(",", ".")
    try:
        centimos = Decimal(texto) * 100
    except InvalidOperation:
        raise ValueError(f"presupuesto no válido: {valor!r}")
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


def a_opcion(valor, nombre, validos):
    if valor is None or str(valor).strip() == "":
        return None
    texto = sin_tildes(valor)
    if texto not in validos:
        raise ValueError(f"{nombre} debe ser uno de {', '.join(validos)} o estar vacío: {valor!r}")
    return texto


def leer_frases(ruta):
    libro = load_workbook(ruta, data_only=True)
    if "Frases" not in libro.sheetnames:
        raise SystemExit(f"{ruta.name} no tiene una hoja llamada «Frases».")
    hoja = libro["Frases"]
    cabecera = [str(c.value).strip() if c.value is not None else "" for c in hoja[1]]
    for obligatoria in ("ID", "Frase"):
        if obligatoria not in cabecera:
            raise SystemExit(f"La hoja «Frases» de {ruta.name} no tiene la columna «{obligatoria}».")
    faltan = [n for n in NOMBRES_CAMPOS.values() if n not in cabecera]
    if faltan:
        print(f"Aviso: faltan las columnas {', '.join(faltan)}; se consideran vacías.\n")

    frases = []
    for numero_fila, valores in enumerate(hoja.iter_rows(min_row=2, values_only=True), start=2):
        fila = dict(zip(cabecera, valores))
        frase = fila.get("Frase")
        if frase is None or str(frase).strip() == "":
            continue
        try:
            esperado = {"presupuesto": a_centimos(fila.get(NOMBRES_CAMPOS["presupuesto"]))}
            for campo in ("ram_min", "ram_pref", "ssd_min", "ssd_pref", "vram_min", "vram_pref"):
                esperado[campo] = a_entero(fila.get(NOMBRES_CAMPOS[campo]), NOMBRES_CAMPOS[campo])
            esperado["uso"] = a_opcion(fila.get("Uso"), "Uso", cp.USOS)
            esperado["marca_cpu"] = a_opcion(fila.get("Marca CPU"), "Marca CPU", cp.MARCAS_CPU)
            esperado["marca_gpu"] = a_opcion(fila.get("Marca GPU"), "Marca GPU", cp.MARCAS_GPU)
        except ValueError as error:
            raise SystemExit(f"Fila {numero_fila} de la hoja Frases: {error}")
        frases.append({"id": fila.get("ID") if fila.get("ID") not in (None, "") else numero_fila - 1,
                       "frase": str(frase).strip(), "esperado": esperado, "tipo": fila.get("Tipo") or ""})
    return frases


# ---------------------------------------------------------------------------
# Interpretación: una llamada a Qwen, evaluada sin y con correcciones
# ---------------------------------------------------------------------------

def interpretar(texto):
    inicio = time.perf_counter()
    try:
        mensaje = cp.llamar_llm(texto)
    except (URLError, TimeoutError, ConnectionError) as error:
        raise SystemExit("No se pudo conectar con LM Studio. Comprueba que el servidor esté en marcha "
                         f"y que Qwen esté cargado.\nDetalle: {error}")
    segundos = time.perf_counter() - inicio
    salida = {"mensaje": mensaje, "segundos": segundos, "sin": None, "con": None, "error_sin": "", "error_con": ""}
    try:
        salida["sin"] = cp.normalizar(cp.extraer_json(mensaje))
    except Exception as error:  # respuesta que no se puede validar
        salida["error_sin"] = salida["error_con"] = f"{type(error).__name__}: {error}"
        return salida
    try:
        salida["con"] = cp.aplicar_correcciones(salida["sin"], texto)
    except Exception as error:
        salida["error_con"] = f"{type(error).__name__}: {error}"
    return salida


def resolver(peticion):
    if peticion is None:
        return {"estado": "error de interpretación"}
    if peticion["presupuesto"] is None:
        return {"estado": "pide presupuesto"}
    return cp.resolver(peticion)


# ---------------------------------------------------------------------------
# Verificador independiente: lee catalogo.xlsx y comprueba las reglas en Python
# ---------------------------------------------------------------------------

# Copia, escrita a mano, del conocimiento sobre usos de reglas.lp.
USO_REQUISITOS = {"juegos": {"ram": 16, "vram": 8}, "edicion": {"ram": 32, "vram": 8}, "ofimatica": {"ram": 8}}
USO_GRAFICA_DEDICADA = {"juegos", "edicion"}
PESOS = {"juegos": (1, 3), "edicion": (2, 1), "ofimatica": (0, 0), None: (1, 1)}


def leer_catalogo_excel(ruta):
    libro = load_workbook(ruta, data_only=True)

    def hoja(nombre):
        ws = libro[nombre]
        cabecera = [c.value for c in ws[1]]
        return [dict(zip(cabecera, f)) for f in ws.iter_rows(min_row=2, values_only=True) if f and f[0]]

    def si(valor):
        return sin_tildes(valor or "") in ("si",)

    def num(valor):
        return 0 if valor in (None, "", "—", "-") else Decimal(str(valor).replace(",", "."))

    def precio(fila):
        return int((num(str(fila["Precio (€)"]).replace("€", "").strip()) * 100).to_integral_value(ROUND_HALF_UP))

    cpus, gpus = hoja("CPU"), hoja("Gráfica")
    max_cpu = max(num(f["CPU Mark (PassMark)"]) for f in cpus)
    max_graf = max([num(f["G3D Mark (PassMark)"]) for f in gpus] +
                   [num(f["G3D Mark gráficos integrados (PassMark)"]) for f in cpus])

    def escala(valor, maximo):
        return int((num(valor) * 1000 / maximo).to_integral_value(ROUND_HALF_UP))

    cat = {"nombre": {}, "precio": {}}

    def comunes(f):
        cat["nombre"][f["ID"]] = f["Nombre"]
        cat["precio"][f["ID"]] = precio(f)
        return f["ID"]

    cat["cpu"] = {comunes(f): {"marca": sin_tildes(f["Marca"]), "socket": sin_tildes(f["Socket"]),
                               "puntos": escala(f["CPU Mark (PassMark)"], max_cpu),
                               "igpu": escala(f["G3D Mark gráficos integrados (PassMark)"], max_graf)
                               if si(f["Gráficos integrados"]) else None} for f in cpus}
    cat["placa"] = {comunes(f): {"socket": sin_tildes(f["Socket"]), "ram": sin_tildes(f["Tipo de RAM"]),
                                 "formato": sin_tildes(f["Formato"]),
                                 "ssd": {i for i, c in (("sata", "Admite SSD SATA"), ("nvme", "Admite SSD NVMe")) if si(f[c])}}
                    for f in hoja("Placa")}
    cat["ram"] = {comunes(f): {"tipo": sin_tildes(f["Tipo"]), "gb": int(num(f["Capacidad (GB)"]))} for f in hoja("RAM")}
    cat["ssd"] = {comunes(f): {"interfaz": sin_tildes(f["Interfaz"]), "gb": int(num(f["Capacidad (GB)"]))} for f in hoja("SSD")}
    cat["grafica"] = {comunes(f): {"marca": sin_tildes(f["Marca"]), "vram": int(num(f["VRAM (GB)"])),
                                   "longitud": num(f["Longitud (mm)"]), "w": num(f["Fuente recomendada (W)"]),
                                   "conector": sin_tildes(f["Conector"]), "puntos": escala(f["G3D Mark (PassMark)"], max_graf)}
                      for f in gpus}
    cat["fuente"] = {comunes(f): {"w": num(f["Potencia (W)"]), "formato": sin_tildes(f["Formato"]),
                                  "longitud": num(f["Longitud (mm)"]),
                                  "conectores": {c for c, col in (("pcie_8", "Conector 8 pines (pcie_8)"),
                                                                  ("pcie_16", "Conector 16 pines (pcie_16)")) if si(f[col])}}
                     for f in hoja("Fuente")}
    cat["caja"] = {comunes(f): {"placas": {p for p, col in (("atx", "Admite placa ATX"), ("micro_atx", "Admite placa micro-ATX"),
                                                            ("mini_itx", "Admite placa mini-ITX")) if si(f[col])},
                                "fuentes": {p for p, col in (("atx", "Admite fuente ATX"), ("sfx", "Admite fuente SFX")) if si(f[col])},
                                "max_gpu": num(f["Longitud máx. gráfica (mm)"]), "max_fuente": num(f["Longitud máx. fuente (mm)"])}
                   for f in hoja("Caja")}
    return cat


def requisitos(peticion):
    uso = USO_REQUISITOS.get(peticion["uso"], {})
    return {"ram": max(peticion["ram_min"], uso.get("ram", 0)), "ssd": peticion["ssd_min"],
            "vram": max(peticion["vram_min"], uso.get("vram", 0)),
            "dedicada": peticion["uso"] in USO_GRAFICA_DEDICADA or max(peticion["vram_min"], uso.get("vram", 0)) > 0}


def objetivo(piezas, peticion, cat):
    """Tupla que se ordena de mejor a peor: (preferencias incumplidas, -rendimiento, precio)."""
    c, r, s, g = cat["cpu"][piezas["cpu"]], cat["ram"][piezas["ram"]], cat["ssd"][piezas["ssd"]], piezas.get("grafica")
    vram = cat["grafica"][g]["vram"] if g else 0
    incumplidas = (int(bool(peticion["ram_pref"]) and r["gb"] < peticion["ram_pref"])
                   + int(bool(peticion["ssd_pref"]) and s["gb"] < peticion["ssd_pref"])
                   + int(bool(peticion["vram_pref"]) and vram < peticion["vram_pref"])
                   + int(bool(peticion["marca_cpu"]) and c["marca"] != peticion["marca_cpu"])
                   + int(bool(peticion["marca_gpu"]) and (not g or cat["grafica"][g]["marca"] != peticion["marca_gpu"])))
    peso_cpu, peso_graf = PESOS[peticion["uso"]]
    graficos = cat["grafica"][g]["puntos"] if g else (c["igpu"] or 0)
    rendimiento = peso_cpu * c["puntos"] + peso_graf * graficos
    total = sum(cat["precio"][piezas[t]] for t in TIPOS if piezas.get(t))
    return (incumplidas, -rendimiento, total)


def verificar(piezas, peticion, cat):
    """Lista de reglas que incumple una configuración (vacía si es válida)."""
    fallos = []
    for tipo in TIPOS:
        if tipo == "grafica" and not piezas.get(tipo):
            continue
        if piezas.get(tipo) not in cat[tipo]:
            fallos.append(f"{tipo}: «{piezas.get(tipo)}» no está en el catálogo")
    if fallos:
        return fallos
    req = requisitos(peticion)
    c, p, r, s = (cat[t][piezas[t]] for t in ("cpu", "placa", "ram", "ssd"))
    f, k = cat["fuente"][piezas["fuente"]], cat["caja"][piezas["caja"]]
    g = cat["grafica"][piezas["grafica"]] if piezas.get("grafica") else None
    if c["socket"] != p["socket"]:
        fallos.append("socket de CPU y placa distintos")
    if r["tipo"] != p["ram"]:
        fallos.append("tipo de RAM no admitido por la placa")
    if s["interfaz"] not in p["ssd"]:
        fallos.append("interfaz del SSD no admitida por la placa")
    if p["formato"] not in k["placas"]:
        fallos.append("la caja no admite la placa")
    if f["formato"] not in k["fuentes"]:
        fallos.append("la caja no admite el formato de la fuente")
    if f["longitud"] > k["max_fuente"]:
        fallos.append("la fuente no cabe en la caja")
    if g:
        if g["longitud"] > k["max_gpu"]:
            fallos.append("la gráfica no cabe en la caja")
        if f["w"] < g["w"]:
            fallos.append("fuente con menos potencia de la recomendada")
        if g["conector"] not in f["conectores"]:
            fallos.append("la fuente no tiene el conector de la gráfica")
    else:
        if req["dedicada"]:
            fallos.append("el uso o la VRAM pedida exigen una gráfica dedicada")
        if c["igpu"] is None:
            fallos.append("sin gráfica dedicada y la CPU no tiene gráficos integrados")
    if r["gb"] < req["ram"]:
        fallos.append("RAM por debajo del mínimo")
    if s["gb"] < req["ssd"]:
        fallos.append("SSD por debajo del mínimo")
    if (g["vram"] if g else 0) < req["vram"]:
        fallos.append("VRAM por debajo del mínimo")
    total = sum(cat["precio"][piezas[t]] for t in TIPOS if piezas.get(t))
    if peticion["presupuesto"] is not None and total > peticion["presupuesto"]:
        fallos.append("supera el presupuesto")
    return fallos


def optimo(peticion, cat):
    """Recorre todas las combinaciones válidas y devuelve el mejor valor del objetivo (None si no hay)."""
    req, mejor = requisitos(peticion), None
    presupuesto = peticion["presupuesto"]
    precio = cat["precio"]
    for ic, c in cat["cpu"].items():
        for ip, p in cat["placa"].items():
            if c["socket"] != p["socket"]:
                continue
            for ir, r in cat["ram"].items():
                if r["tipo"] != p["ram"] or r["gb"] < req["ram"]:
                    continue
                for is_, s in cat["ssd"].items():
                    if s["interfaz"] not in p["ssd"] or s["gb"] < req["ssd"]:
                        continue
                    for ik, k in cat["caja"].items():
                        if p["formato"] not in k["placas"]:
                            continue
                        for if_, f in cat["fuente"].items():
                            if f["formato"] not in k["fuentes"] or f["longitud"] > k["max_fuente"]:
                                continue
                            base = precio[ic] + precio[ip] + precio[ir] + precio[is_] + precio[ik] + precio[if_]
                            graficas = [None] if not req["dedicada"] and c["igpu"] is not None else []
                            graficas += [ig for ig, g in cat["grafica"].items()
                                         if g["longitud"] <= k["max_gpu"] and f["w"] >= g["w"]
                                         and g["conector"] in f["conectores"] and g["vram"] >= req["vram"]]
                            for ig in graficas:
                                if presupuesto is not None and base + (precio[ig] if ig else 0) > presupuesto:
                                    continue
                                piezas = {"cpu": ic, "placa": ip, "ram": ir, "ssd": is_, "grafica": ig,
                                          "fuente": if_, "caja": ik}
                                valor = objetivo(piezas, peticion, cat)
                                if mejor is None or valor < mejor:
                                    mejor = valor
    return mejor


# ---------------------------------------------------------------------------
# Qwen sin Clingo: mismo catálogo y mismas reglas
# ---------------------------------------------------------------------------

def describir_catalogo(cat):
    e = cp.mostrar_euros
    n = cat["nombre"]
    lineas = ["CPU:"]
    lineas += [f"- {i}: {n[i]}; {d['marca']}; socket {d['socket']}; rendimiento {d['puntos']}; "
               + (f"gráficos integrados {d['igpu']}" if d["igpu"] is not None else "sin gráficos integrados")
               + f"; {e(cat['precio'][i])}" for i, d in cat["cpu"].items()]
    lineas.append("PLACA:")
    lineas += [f"- {i}: {n[i]}; socket {d['socket']}; RAM {d['ram']}; formato {d['formato']}; "
               f"SSD {', '.join(sorted(d['ssd']))}; {e(cat['precio'][i])}" for i, d in cat["placa"].items()]
    lineas.append("RAM:")
    lineas += [f"- {i}: {n[i]}; {d['tipo']}; {d['gb']} GB; {e(cat['precio'][i])}" for i, d in cat["ram"].items()]
    lineas.append("SSD:")
    lineas += [f"- {i}: {n[i]}; {d['interfaz']}; {d['gb']} GB; {e(cat['precio'][i])}" for i, d in cat["ssd"].items()]
    lineas.append("GRÁFICA (opcional):")
    lineas += [f"- {i}: {n[i]}; {d['marca']}; {d['vram']} GB de VRAM; {d['longitud']} mm; fuente mínima {d['w']} W; "
               f"conector {d['conector']}; rendimiento {d['puntos']}; {e(cat['precio'][i])}" for i, d in cat["grafica"].items()]
    lineas.append("FUENTE:")
    lineas += [f"- {i}: {n[i]}; {d['w']} W; formato {d['formato']}; {d['longitud']} mm; "
               f"conectores {', '.join(sorted(d['conectores'])) or 'ninguno'}; {e(cat['precio'][i])}" for i, d in cat["fuente"].items()]
    lineas.append("CAJA:")
    lineas += [f"- {i}: {n[i]}; placas {', '.join(sorted(d['placas']))}; fuentes {', '.join(sorted(d['fuentes']))}; "
               f"gráfica hasta {d['max_gpu']} mm; fuente hasta {d['max_fuente']} mm; {e(cat['precio'][i])}"
               for i, d in cat["caja"].items()]
    return "\n".join(lineas)


def instrucciones_llm_solo(cat):
    return (
        "Eres un asistente que configura ordenadores. Elige una pieza de cada tipo (cpu, placa, ram, ssd, fuente, caja) "
        "y, si hace falta o conviene, una gráfica, usando solo los identificadores del catálogo.\n"
        "Reglas obligatorias:\n"
        "1. La CPU y la placa tienen el mismo socket; la RAM es del tipo de la placa; la placa admite la interfaz del SSD.\n"
        "2. La caja admite el formato de la placa y el formato de la fuente, y la fuente cabe en la caja.\n"
        "3. Si hay gráfica: cabe en la caja, la fuente tiene al menos su potencia mínima y su conector.\n"
        "4. Si no hay gráfica, la CPU debe tener gráficos integrados.\n"
        "5. Usos: juegos exige 16 GB de RAM, gráfica dedicada y 8 GB de VRAM; edición exige 32 GB de RAM, "
        "gráfica dedicada y 8 GB de VRAM; ofimática exige 8 GB de RAM.\n"
        "6. Se cumplen los mínimos de RAM, SSD y VRAM que pida el usuario, y la suma de precios no supera el presupuesto.\n"
        "Entre las configuraciones válidas, por este orden: cumple el mayor número de preferencias (cantidades preferidas "
        "y marcas); después maximiza el rendimiento (juegos: 1×CPU + 3×gráficos; edición: 2×CPU + 1×gráficos; ofimática: "
        "no importa; sin uso: 1×CPU + 1×gráficos; sin gráfica cuentan los gráficos integrados); después, la más barata.\n"
        'Si no existe ninguna configuración válida, responde {"imposible": true}.\n'
        'Responde solo con un objeto JSON: {"imposible": false, "cpu": "...", "placa": "...", "ram": "...", '
        '"ssd": "...", "grafica": "..." o null, "fuente": "...", "caja": "..."}.\n\n'
        "CATÁLOGO\n" + describir_catalogo(cat))


def consultar_llm_solo(texto, instrucciones):
    inicio = time.perf_counter()
    mensaje = cp.llamar_llm(texto, instrucciones=instrucciones, esquema=None, max_tokens=300, timeout=300)
    segundos = time.perf_counter() - inicio
    bloque = re.search(r"\{.*\}", mensaje, flags=re.DOTALL)
    try:
        datos = json.loads(bloque.group(0)) if bloque else None
    except json.JSONDecodeError:
        datos = None
    return datos, mensaje, segundos


def evaluar_llm_solo(datos, esperado, mejor, cat):
    if not isinstance(datos, dict):
        return {"veredicto": "respuesta no interpretable", "valida": "No", "optima": "No", "fallos": ""}
    if datos.get("imposible") is True:
        if mejor is None:
            return {"veredicto": "detecta que no hay solución", "valida": "Sí", "optima": "Sí", "fallos": ""}
        return {"veredicto": "dice que no hay solución, pero la hay", "valida": "No", "optima": "No", "fallos": ""}
    piezas = {t: (None if cp.es_nulo(datos.get(t)) else str(datos.get(t)).strip()) for t in TIPOS}
    fallos = verificar(piezas, esperado, cat)
    if fallos:
        return {"veredicto": "configuración no válida", "valida": "No", "optima": "No",
                "fallos": "; ".join(fallos), "n_fallos": len(fallos)}
    valor = objetivo(piezas, esperado, cat)
    if mejor is None:
        return {"veredicto": "válida según el verificador, pero no debería haber solución: revisar",
                "valida": "Sí", "optima": "No", "fallos": "", "n_fallos": 0}
    es_optima = valor == mejor
    return {"veredicto": "válida y óptima" if es_optima else "válida, pero no óptima", "valida": "Sí",
            "optima": "Sí" if es_optima else "No", "fallos": "", "n_fallos": 0, "sobrecoste": valor[2] - mejor[2]
            if valor[:2] == mejor[:2] else None}


# ---------------------------------------------------------------------------
# Informe en Excel
# ---------------------------------------------------------------------------

FUENTE = "Arial"
LISTA_CAMPOS = [NOMBRES_CAMPOS[c] for c in CAMPOS]
GRUPOS = [
    ("Frase", "D9D9D9", ["ID", "Frase", "Tipo"]),
    ("Esperado", "DDEBF7", LISTA_CAMPOS),
    ("Qwen sin correcciones", "FCE4D6", LISTA_CAMPOS + ["Interpretación correcta (sin correcciones)", "Error (sin correcciones)"]),
    ("Qwen con correcciones", "FFF2CC", LISTA_CAMPOS + ["Interpretación correcta (con correcciones)", "Error (con correcciones)"]),
    ("Resultado", "E2EFDA", ["¿Tiene solución?", "Resultado esperado (Clingo con datos anotados)", "Resultado del sistema",
                             "Resultado final correcto", "Mismas piezas", "Clingo cumple las reglas (verificador)",
                             "Clingo es óptimo (verificador)"]),
    ("Qwen sin Clingo", "EDE2F6", ["Veredicto (sin Clingo)", "Válida (sin Clingo)", "Óptima (sin Clingo)",
                                   "Nº de reglas incumplidas (sin Clingo)", "Sobrecoste frente al óptimo (€)",
                                   "Incumplimientos (sin Clingo)", "Respuesta de Qwen (sin Clingo)"]),
    ("Tiempos", "D9D9D9", ["Qwen interpretación (s)", "Clingo (s)", "Qwen sin Clingo (s)"]),
    ("Detalle", "D9D9D9", ["Respuesta de Qwen (interpretación)"]),
]


def describir_resultado(resultado):
    if resultado["estado"] == "configuración":
        return f"{cp.mostrar_euros(resultado['total'])}: " + ", ".join(resultado["piezas"].get(t, "sin gráfica") for t in TIPOS)
    return resultado["estado"]


def valores_campos(datos):
    if datos is None:
        return ["error"] * len(CAMPOS)
    salida = []
    for campo in CAMPOS:
        valor = datos[campo]
        if campo == "presupuesto":
            valor = None if valor is None else valor / 100
        salida.append(valor if valor else None)
    return salida


def guardar_informe(filas, ruta, sin_llm_solo, descripcion):
    libro = Workbook()
    resumen = libro.active
    resumen.title = "Resumen"
    detalle = libro.create_sheet("Detalle")

    columnas = [(g, color, n) for g, color, nombres in GRUPOS for n in nombres]
    letra = {}
    borde = Border(bottom=Side(style="thin", color="808080"))
    for indice, (grupo, color, nombre) in enumerate(columnas, start=1):
        detalle.cell(row=1, column=indice, value=grupo)
        detalle.cell(row=2, column=indice, value=nombre)
        for f in (1, 2):
            c = detalle.cell(row=f, column=indice)
            c.fill = PatternFill("solid", fgColor=color)
            c.font = Font(name=FUENTE, bold=True)
            c.alignment = Alignment(wrap_text=True, vertical="center")
            c.border = borde
        letra[(grupo, nombre)] = get_column_letter(indice)
        detalle.column_dimensions[get_column_letter(indice)].width = 14
    detalle.column_dimensions[letra[("Frase", "Frase")]].width = 55
    for clave in [("Resultado", "Resultado esperado (Clingo con datos anotados)"), ("Resultado", "Resultado del sistema"),
                  ("Qwen sin Clingo", "Incumplimientos (sin Clingo)"), ("Qwen sin Clingo", "Respuesta de Qwen (sin Clingo)"),
                  ("Qwen sin Clingo", "Veredicto (sin Clingo)"), ("Detalle", "Respuesta de Qwen (interpretación)"),
                  ("Qwen sin correcciones", "Error (sin correcciones)"), ("Qwen con correcciones", "Error (con correcciones)")]:
        detalle.column_dimensions[letra[clave]].width = 40
    detalle.row_dimensions[2].height = 45
    detalle.freeze_panes = "D3"

    rojo = PatternFill("solid", fgColor="F8CBAD")
    for numero, fila in enumerate(filas, start=3):
        v = {("Frase", "ID"): fila["id"], ("Frase", "Frase"): fila["frase"], ("Frase", "Tipo"): fila["tipo"]}
        for grupo, datos in (("Esperado", fila["esperado"]), ("Qwen sin correcciones", fila["sin"]),
                             ("Qwen con correcciones", fila["con"])):
            for nombre, valor in zip(LISTA_CAMPOS, valores_campos(datos)):
                v[(grupo, nombre)] = valor
        v[("Qwen sin correcciones", "Interpretación correcta (sin correcciones)")] = fila["ok_sin"]
        v[("Qwen sin correcciones", "Error (sin correcciones)")] = fila["error_sin"]
        v[("Qwen con correcciones", "Interpretación correcta (con correcciones)")] = fila["ok_con"]
        v[("Qwen con correcciones", "Error (con correcciones)")] = fila["error_con"]
        estado = fila["res_esperado"]["estado"]
        v[("Resultado", "¿Tiene solución?")] = ("Sí" if estado == "configuración" else "No" if estado == "sin solución"
                                               else "Falta presupuesto")
        v[("Resultado", "Resultado esperado (Clingo con datos anotados)")] = describir_resultado(fila["res_esperado"])
        v[("Resultado", "Resultado del sistema")] = describir_resultado(fila["res_sistema"])
        v[("Resultado", "Resultado final correcto")] = fila["ok_final"]
        v[("Resultado", "Mismas piezas")] = fila["mismas_piezas"]
        v[("Resultado", "Clingo cumple las reglas (verificador)")] = fila["clingo_valido"]
        v[("Resultado", "Clingo es óptimo (verificador)")] = fila["clingo_optimo"]
        llm = fila["llm_solo"]
        v[("Qwen sin Clingo", "Veredicto (sin Clingo)")] = llm["veredicto"]
        v[("Qwen sin Clingo", "Válida (sin Clingo)")] = llm["valida"]
        v[("Qwen sin Clingo", "Óptima (sin Clingo)")] = llm["optima"]
        v[("Qwen sin Clingo", "Nº de reglas incumplidas (sin Clingo)")] = llm.get("n_fallos")
        v[("Qwen sin Clingo", "Sobrecoste frente al óptimo (€)")] = (llm["sobrecoste"] / 100
                                                                     if llm.get("sobrecoste") is not None else None)
        v[("Qwen sin Clingo", "Incumplimientos (sin Clingo)")] = llm["fallos"]
        v[("Qwen sin Clingo", "Respuesta de Qwen (sin Clingo)")] = llm.get("mensaje", "")
        v[("Tiempos", "Qwen interpretación (s)")] = round(fila["seg_qwen"], 2)
        v[("Tiempos", "Clingo (s)")] = round(fila["seg_clingo"], 3) if fila["seg_clingo"] is not None else None
        v[("Tiempos", "Qwen sin Clingo (s)")] = round(llm["segundos"], 2) if llm.get("segundos") else None
        v[("Detalle", "Respuesta de Qwen (interpretación)")] = fila["mensaje"]

        for (grupo, nombre), valor in v.items():
            celda = detalle[f"{letra[(grupo, nombre)]}{numero}"]
            celda.value = valor
            celda.font = Font(name=FUENTE)
            celda.alignment = Alignment(vertical="top", wrap_text=(nombre == "Frase"))
            if nombre in ("Presupuesto (€)", "Sobrecoste frente al óptimo (€)"):
                celda.number_format = '#,##0.00 "€"'
        for grupo, datos in (("Qwen sin correcciones", fila["sin"]), ("Qwen con correcciones", fila["con"])):
            for campo in CAMPOS:
                if datos is None or datos[campo] != fila["esperado"][campo]:
                    detalle[f"{letra[(grupo, NOMBRES_CAMPOS[campo])]}{numero}"].fill = rojo
        for clave, valor in v.items():
            if valor == "No" and clave[1] != "¿Tiene solución?":
                detalle[f"{letra[clave]}{numero}"].fill = rojo

    ultima = max(3, len(filas) + 2)

    def rango(grupo, nombre):
        col = letra[(grupo, nombre)]
        return f"Detalle!${col}$3:${col}${ultima}"

    resumen.column_dimensions["A"].width = 70
    for col in "BCD":
        resumen.column_dimensions[col].width = 16
    resumen["A1"] = "Evaluación del configurador de PC (versión 4)"
    resumen["A1"].font = Font(name=FUENTE, bold=True, size=14)
    resumen["A2"] = (f"Generado el {datetime.now():%d/%m/%Y a las %H:%M} con {len(filas)} frases. {descripcion} "
                     "Los porcentajes se calculan sobre las frases en las que la métrica se aplica.")
    resumen["A2"].font = Font(name=FUENTE, italic=True, color="595959")

    bloques = [
        ("Interpretación", None),
        ("Frase completa bien interpretada, sin correcciones", rango("Qwen sin correcciones", "Interpretación correcta (sin correcciones)")),
        ("Frase completa bien interpretada, con correcciones", rango("Qwen con correcciones", "Interpretación correcta (con correcciones)")),
        ("Resultado del sistema completo", None),
        ("Resultado final tan bueno como el óptimo (Qwen + correcciones + Clingo)", rango("Resultado", "Resultado final correcto")),
        ("Resultado final con las mismas piezas que el esperado", rango("Resultado", "Mismas piezas")),
        ("Configuraciones de Clingo que cumplen todas las reglas (verificador)", rango("Resultado", "Clingo cumple las reglas (verificador)")),
        ("Resultados de Clingo óptimos según la búsqueda exhaustiva (verificador)", rango("Resultado", "Clingo es óptimo (verificador)")),
        ("Qwen sin Clingo (mismo catálogo y mismas reglas)", None),
        ("Respuestas válidas (cumplen todas las reglas o detectan que no hay solución)", rango("Qwen sin Clingo", "Válida (sin Clingo)")),
        ("Respuestas óptimas (igual de buenas que el óptimo)", rango("Qwen sin Clingo", "Óptima (sin Clingo)")),
    ]
    fila_actual = 4
    for i, texto in enumerate(["Métrica", "Aciertos", "Evaluadas", "Porcentaje"]):
        c = resumen.cell(row=fila_actual, column=i + 1, value=texto)
        c.font = Font(name=FUENTE, bold=True)
        c.fill = PatternFill("solid", fgColor="D9D9D9")
    for texto, r in bloques:
        fila_actual += 1
        celda = resumen.cell(row=fila_actual, column=1, value=texto)
        celda.font = Font(name=FUENTE, bold=r is None)
        if r is None:
            continue
        resumen.cell(row=fila_actual, column=2, value=f'=COUNTIF({r},"Sí")')
        resumen.cell(row=fila_actual, column=3, value=f'=COUNTIF({r},"Sí")+COUNTIF({r},"No")')
        resumen.cell(row=fila_actual, column=4, value=f'=IF(C{fila_actual}=0,"-",B{fila_actual}/C{fila_actual})')
        resumen.cell(row=fila_actual, column=4).number_format = "0.0%"
        for col in (2, 3, 4):
            resumen.cell(row=fila_actual, column=col).font = Font(name=FUENTE)

    fila_actual += 1
    r = rango("Qwen sin Clingo", "Nº de reglas incumplidas (sin Clingo)")
    resumen.cell(row=fila_actual, column=1, value="Media de reglas incumplidas por configuración propuesta (sin Clingo)").font = Font(name=FUENTE)
    celda = resumen.cell(row=fila_actual, column=2, value=f'=IF(COUNT({r})=0,"-",AVERAGE({r}))')
    celda.number_format = "0.00"
    celda.font = Font(name=FUENTE)
    resumen.cell(row=fila_actual, column=3, value=f"=COUNT({r})").font = Font(name=FUENTE)

    fila_actual += 2
    resumen.cell(row=fila_actual, column=1, value="Aciertos por campo").font = Font(name=FUENTE, bold=True)
    fila_actual += 1
    for i, texto in enumerate(["Campo", "Sin correcciones", "Con correcciones", "Frases"]):
        c = resumen.cell(row=fila_actual, column=i + 1, value=texto)
        c.font = Font(name=FUENTE, bold=True)
        c.fill = PatternFill("solid", fgColor="D9D9D9")
    for nombre in LISTA_CAMPOS:
        fila_actual += 1
        resumen.cell(row=fila_actual, column=1, value=nombre).font = Font(name=FUENTE)
        esperado = rango("Esperado", nombre)
        for col, grupo in ((2, "Qwen sin correcciones"), (3, "Qwen con correcciones")):
            # Un campo es correcto si coincide con el esperado (dos celdas vacías también coinciden).
            formula = f'=IF(D{fila_actual}=0,"-",SUMPRODUCT(--({rango(grupo, nombre)}&""={esperado}&""))/D{fila_actual})'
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
        "Sin correcciones: se usa el JSON de Qwen tal cual (solo se validan y convierten formatos, por ejemplo TB a GB).",
        "Con correcciones: se aplican además las correcciones de consultar_pc.py (aplicar_correcciones): la verificación de que cada marca aparece en la frase y los patrones de la versión 1.",
        "Resultado final correcto: la configuración del sistema cumple las reglas para los datos anotados y es tan buena como "
        "la óptima (mismas preferencias cumplidas, mismo rendimiento y mismo precio). Si hay empates, las piezas pueden diferir.",
        "Verificador: lee catalogo.xlsx sin pasar por Clingo, comprueba las reglas y busca el óptimo probando todas las combinaciones.",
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
    parser.add_argument("--modelo", default=None, help="Modelo de LM Studio (por defecto, el de consultar_pc.py).")
    opciones = parser.parse_args()
    if opciones.modelo:
        cp.MODELO_LM_STUDIO = opciones.modelo

    ruta_frases = Path(opciones.frases)
    if not ruta_frases.is_absolute():
        ruta_frases = CARPETA / ruta_frases
    if not ruta_frases.exists():
        raise SystemExit(f"No encuentro {ruta_frases.name}. Guarda el Excel de frases en la carpeta del proyecto.")
    frases = leer_frases(ruta_frases)[:opciones.limite] if opciones.limite else leer_frases(ruta_frases)
    if not frases:
        raise SystemExit("La hoja «Frases» no tiene ninguna frase.")

    cat = leer_catalogo_excel(CARPETA / "catalogo.xlsx")
    instrucciones = instrucciones_llm_solo(cat)
    print(f"Evaluando {len(frases)} frases de {ruta_frases.name} con el modelo {cp.MODELO_LM_STUDIO}.")
    print("Cada frase tarda unos segundos; no cierres LM Studio.\n")

    filas = []
    for numero, item in enumerate(frases, start=1):
        esperado = item["esperado"]
        inter = interpretar(item["frase"])
        res_esperado = resolver(esperado)
        res_sistema = resolver(inter["con"])
        mejor = optimo(esperado, cat) if esperado["presupuesto"] is not None else None

        clingo_valido = clingo_optimo = "No aplica"
        if esperado["presupuesto"] is not None:
            if res_esperado["estado"] == "configuración":
                clingo_valido = "No" if verificar(res_esperado["piezas"], esperado, cat) else "Sí"
                clingo_optimo = "Sí" if objetivo(res_esperado["piezas"], esperado, cat) == mejor else "No"
            else:
                clingo_optimo = "Sí" if mejor is None else "No"

        if esperado["presupuesto"] is None:
            ok_final = "Sí" if res_sistema["estado"] == "pide presupuesto" else "No"
        elif res_sistema["estado"] == "configuración":
            ok_final = ("Sí" if not verificar(res_sistema["piezas"], esperado, cat)
                        and objetivo(res_sistema["piezas"], esperado, cat) == mejor else "No")
        else:
            ok_final = "Sí" if res_sistema["estado"] == res_esperado["estado"] else "No"
        mismas = res_esperado["estado"] == res_sistema["estado"] and res_esperado.get("piezas") == res_sistema.get("piezas")

        llm = {"veredicto": "no aplica (falta el presupuesto)", "valida": "No aplica", "optima": "No aplica", "fallos": ""}
        if opciones.sin_llm_solo:
            llm = {"veredicto": "omitido", "valida": "No aplica", "optima": "No aplica", "fallos": ""}
        elif esperado["presupuesto"] is not None:
            try:
                datos, mensaje, segundos = consultar_llm_solo(item["frase"], instrucciones)
                llm = evaluar_llm_solo(datos, esperado, mejor, cat)
                llm["mensaje"], llm["segundos"] = mensaje, segundos
            except HTTPError as error:
                llm = {"veredicto": f"error HTTP {error.code} (¿contexto del modelo demasiado corto?)",
                       "valida": "No", "optima": "No", "fallos": ""}

        filas.append({
            "id": item["id"], "frase": item["frase"], "tipo": item["tipo"], "esperado": esperado,
            "sin": inter["sin"], "error_sin": inter["error_sin"], "con": inter["con"], "error_con": inter["error_con"],
            "ok_sin": "Sí" if inter["sin"] == esperado else "No", "ok_con": "Sí" if inter["con"] == esperado else "No",
            "res_esperado": res_esperado, "res_sistema": res_sistema, "ok_final": ok_final,
            "mismas_piezas": "Sí" if mismas else "No", "clingo_valido": clingo_valido, "clingo_optimo": clingo_optimo,
            "llm_solo": llm, "seg_qwen": inter["segundos"], "seg_clingo": res_sistema.get("segundos"),
            "mensaje": inter["mensaje"],
        })
        f = filas[-1]
        print(f"[{numero}/{len(frases)}] ID {item['id']}: interpretación sin/con correcciones {f['ok_sin']}/{f['ok_con']} · "
              f"resultado final {ok_final} · Clingo óptimo {clingo_optimo} · Qwen sin Clingo: {llm['veredicto']}")

    def porcentaje(clave, subclave=None):
        datos = [f[clave] if subclave is None else f[clave][subclave] for f in filas]
        evaluadas = [d for d in datos if d in ("Sí", "No")]
        if not evaluadas:
            return "-"
        aciertos = sum(d == "Sí" for d in evaluadas)
        return f"{aciertos}/{len(evaluadas)} ({100 * aciertos / len(evaluadas):.0f} %)"

    print("\nRESUMEN")
    print(f"  Interpretación correcta sin correcciones: {porcentaje('ok_sin')}")
    print(f"  Interpretación correcta con correcciones: {porcentaje('ok_con')}")
    print(f"  Resultado final correcto:                 {porcentaje('ok_final')}")
    print(f"  Clingo cumple las reglas (verificador):   {porcentaje('clingo_valido')}")
    print(f"  Clingo es óptimo (verificador):           {porcentaje('clingo_optimo')}")
    if not opciones.sin_llm_solo:
        print(f"  Qwen sin Clingo, respuestas válidas:      {porcentaje('llm_solo', 'valida')}")
        print(f"  Qwen sin Clingo, respuestas óptimas:      {porcentaje('llm_solo', 'optima')}")
        fallos = [f["llm_solo"]["n_fallos"] for f in filas if f["llm_solo"].get("n_fallos") is not None]
        if fallos:
            print(f"  Qwen sin Clingo, reglas incumplidas/media: {sum(fallos) / len(fallos):.2f}")

    ruta = CARPETA / f"resultados_{ruta_frases.stem}_{cp.MODELO_LM_STUDIO}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    guardar_informe(filas, ruta, opciones.sin_llm_solo, f"Frases: {ruta_frases.name}. Modelo: {cp.MODELO_LM_STUDIO}.")
    print(f"\nInforme guardado en: {ruta.name}")


if __name__ == "__main__":
    main()
