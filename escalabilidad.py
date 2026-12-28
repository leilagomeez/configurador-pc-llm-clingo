"""Prueba de escalabilidad de Clingo con catálogos sintéticos cada vez más grandes.

Genera catálogos inventados pero realistas (mismos predicados que catalogo.lp y la misma
proporción de piezas de cada tipo), resuelve varias peticiones típicas con reglas.lp y mide
el tiempo de instanciación (grounding) y de resolución. No usa Qwen ni LM Studio.

Uso (en la carpeta del proyecto):
  .\\.venv\\Scripts\\python.exe .\\escalabilidad.py
  .\\.venv\\Scripts\\python.exe .\\escalabilidad.py --tamanos 51 100 250 --repeticiones 1   (prueba rápida)
  .\\.venv\\Scripts\\python.exe .\\escalabilidad.py --poda   (quita antes las piezas dominadas, ver podar.py)
"""

import argparse
import random
import statistics
import time
from datetime import datetime
from pathlib import Path

import clingo
from openpyxl import Workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.styles import Alignment, Font, PatternFill

from podar import podar

CARPETA = Path(__file__).resolve().parent
REGLAS = (CARPETA / "reglas.lp").read_text(encoding="utf-8")
CATALOGO_REAL = CARPETA / "catalogo.lp"
FUENTE = "Arial"

# Proporción de cada tipo en el catálogo real (51 piezas).
PROPORCION = {"cpu": 9, "placa": 7, "ram": 9, "ssd": 5, "gpu": 11, "fuente": 5, "caja": 5}

PETICIONES = {
    "Sin uso, 1500 €": "presupuesto(150000).",
    "Juegos, 1200 €": "presupuesto(120000). uso(juegos).",
    "Edición, 2000 €, prefs.": "presupuesto(200000). uso(edicion). ram_pref(64). marca_cpu_pref(amd). marca_gpu_pref(nvidia).",
    "Ofimática, 600 €": "presupuesto(60000). uso(ofimatica). ssd_min(1000).",
    "Sin solución (128 GB)": "presupuesto(300000). ram_min(128).",
}

PLATAFORMAS = [  # (marca, socket, tipos de RAM que admiten sus placas)
    ("amd", "am4", ["ddr4"]), ("amd", "am5", ["ddr5"]),
    ("intel", "lga1700", ["ddr4", "ddr5"]), ("intel", "lga1851", ["ddr5"]),
]


def reparto(total):
    """Número de piezas de cada tipo para un catálogo de «total» piezas (al menos 2 de cada)."""
    suma = sum(PROPORCION.values())
    n = {t: max(2, round(total * p / suma)) for t, p in PROPORCION.items()}
    n["gpu"] += total - sum(n.values())  # ajusta el redondeo
    return n


def catalogo_sintetico(total, semilla):
    r = random.Random(semilla)
    n = reparto(total)
    h = []

    def pieza(tipo, i, precio):
        h.append(f"{tipo}({i}). precio({i}, {precio}).")

    for k in range(n["cpu"]):
        i = f"cpu{k}"
        marca, socket, _ = r.choice(PLATAFORMAS)
        puntos = r.randint(150, 1000)
        pieza("cpu", i, int(5000 + puntos * r.uniform(40, 70)))
        h.append(f"cpu_marca({i}, {marca}). cpu_socket({i}, {socket}). cpu_puntos({i}, {puntos}).")
        if r.random() < 0.6:
            h.append(f"cpu_igpu({i}). cpu_igpu_puntos({i}, {r.randint(20, 120)}).")
    for k in range(n["placa"]):
        i = f"placa{k}"
        _, socket, rams = r.choice(PLATAFORMAS)
        pieza("placa", i, r.randint(5000, 30000))
        h.append(f"placa_socket({i}, {socket}). placa_ram({i}, {r.choice(rams)}). "
                 f"placa_formato({i}, {r.choice(['atx', 'micro_atx', 'micro_atx', 'mini_itx'])}). placa_ssd({i}, nvme).")
        if r.random() < 0.9:
            h.append(f"placa_ssd({i}, sata).")
    for k in range(n["ram"]):
        i, gb = f"ram{k}", r.choice([8, 16, 16, 32, 32, 64])
        pieza("ram", i, int(gb * r.uniform(300, 1200)))
        h.append(f"ram_tipo({i}, {r.choice(['ddr4', 'ddr5'])}). ram_gb({i}, {gb}).")
    for k in range(n["ssd"]):
        i, gb = f"ssd{k}", r.choice([500, 1000, 1000, 2000, 4000])
        pieza("ssd", i, int(gb * r.uniform(6, 15)) + 2000)
        h.append(f"ssd_interfaz({i}, {r.choice(['nvme', 'nvme', 'sata'])}). ssd_gb({i}, {gb}).")
    for k in range(n["gpu"]):
        i = f"gpu{k}"
        puntos = r.randint(150, 1000)
        pieza("gpu", i, int(15000 + puntos * r.uniform(80, 160)))
        h.append(f"gpu_marca({i}, {r.choice(['nvidia', 'nvidia', 'amd', 'intel'])}). "
                 f"gpu_vram({i}, {r.choice([8, 8, 12, 16, 16, 24])}). gpu_longitud({i}, {r.randint(170, 340)}). "
                 f"gpu_fuente_w({i}, {r.choice([450, 550, 650, 750, 850])}). "
                 f"gpu_conector({i}, {'pcie_16' if puntos > 700 else 'pcie_8'}). gpu_puntos({i}, {puntos}).")
    for k in range(n["fuente"]):
        i, w = f"fuente{k}", r.choice([450, 550, 650, 750, 850, 1000])
        formato = "sfx" if r.random() < 0.2 else "atx"
        pieza("fuente", i, int(w * r.uniform(8, 18)))
        h.append(f"fuente_w({i}, {w}). fuente_formato({i}, {formato}). "
                 f"fuente_longitud({i}, {100 if formato == 'sfx' else r.randint(140, 180)}). fuente_conector({i}, pcie_8).")
        if w >= 750 or r.random() < 0.3:
            h.append(f"fuente_conector({i}, pcie_16).")
    for k in range(n["caja"]):
        i = f"caja{k}"
        pequena = r.random() < 0.25
        pieza("caja", i, r.randint(3000, 15000))
        placas = ["mini_itx"] if pequena else ["atx", "micro_atx", "mini_itx"]
        h += [f"caja_placa({i}, {p})." for p in placas]
        h += [f"caja_fuente({i}, {f})." for f in (["sfx"] if pequena else ["atx", "sfx"])]
        h.append(f"caja_max_gpu({i}, {r.randint(200, 330) if pequena else r.randint(300, 420)}). "
                 f"caja_max_fuente({i}, {120 if pequena else r.randint(160, 220)}).")
    return "\n".join(h), n


def combinaciones(n):
    total = 1
    for tipo, cantidad in n.items():
        total *= cantidad + (1 if tipo == "gpu" else 0)  # la gráfica es opcional
    return total


def medir(catalogo, peticion, limite):
    """Devuelve (s. de grounding, s. de resolución, s. hasta la mejor solución, estado, átomos, reglas)."""
    control = clingo.Control(["--opt-mode=opt", "--warn=none"])
    control.add("base", [], REGLAS + "\n" + catalogo + "\n" + peticion)
    inicio = time.perf_counter()
    control.ground([("base", [])])
    grounding = time.perf_counter() - inicio
    inicio = time.perf_counter()
    mejor = [None]

    def al_encontrar(modelo):
        mejor[0] = time.perf_counter() - inicio  # momento en que aparece cada solución mejor

    with control.solve(async_=True, on_model=al_encontrar) as busqueda:
        terminado = busqueda.wait(limite)
        if not terminado:
            busqueda.cancel()
        resultado = busqueda.get()
    resolucion = time.perf_counter() - inicio
    if not terminado:
        estado = "límite (sin demostrar)" if mejor[0] is not None else "límite (sin solución)"
    elif resultado.unsatisfiable:
        estado = "sin solución"
    else:
        estado = "óptimo" if resultado.exhausted else "no óptimo"
    lp = control.statistics["problem"]["lp"]
    return grounding, resolucion, mejor[0], estado, int(lp["atoms"]), int(lp["rules"])


def guardar(filas, ruta, limite):
    libro = Workbook()
    resumen = libro.active
    resumen.title = "Resumen"
    detalle = libro.create_sheet("Detalle")
    gris = PatternFill("solid", fgColor="D9D9D9")

    cab = ["Catálogo", "Semilla", "Piezas", "CPU", "Placas", "RAM", "SSD", "Gráficas", "Fuentes", "Cajas",
           "Combinaciones posibles", "Petición", "Estado", "Átomos", "Reglas", "Grounding (s)", "Resolución (s)", "Total (s)",
           "Hasta la mejor solución (s)", "Piezas tras la poda", "Poda (s)"]
    for j, texto in enumerate(cab, 1):
        c = detalle.cell(1, j, texto)
        c.font, c.fill = Font(name=FUENTE, bold=True), gris
        c.alignment = Alignment(wrap_text=True, vertical="center")
        detalle.column_dimensions[c.column_letter].width = 12
    detalle.column_dimensions["L"].width = 26
    detalle.column_dimensions["K"].width = 22
    for i, f in enumerate(filas, 2):
        valores = [f["catalogo"], f["semilla"], f["piezas"], *f["n"].values(), f["combinaciones"], f["peticion"],
                   f["estado"], f["atomos"], f["reglas"], f["grounding"], f["resolucion"], None, f["mejor"],
                   f["tras_poda"], f["poda"]]
        for j, v in enumerate(valores, 1):
            detalle.cell(i, j, v).font = Font(name=FUENTE)
        detalle.cell(i, 18, f"=P{i}+Q{i}").font = Font(name=FUENTE)
        detalle.cell(i, 11).number_format = "#,##0"
        for col in (16, 17, 18, 19, 21):
            detalle.cell(i, col).number_format = "0.000"
    detalle.freeze_panes = "A2"
    ultima = len(filas) + 1

    resumen["A1"] = "Escalabilidad de Clingo con catálogos sintéticos"
    resumen["A1"].font = Font(name=FUENTE, bold=True, size=14)
    resumen["A2"] = (f"Generado el {datetime.now():%d/%m/%Y a las %H:%M}. Mediana de las peticiones y semillas de cada tamaño; "
                     f"límite de {limite} s por resolución. La fila «real» es catalogo.lp.")
    resumen["A2"].font = Font(name=FUENTE, italic=True, color="595959")
    cab = ["Piezas", "Combinaciones posibles", "Átomos (mediana)", "Grounding (s, mediana)", "Resolución (s, mediana)",
           "Total (s, mediana)", "Total (s, máximo)", "Hasta la mejor solución (s, mediana)",
           "Óptimos o sin solución demostrados", "Ejecuciones", "Piezas tras la poda (mediana)", "Poda (s, mediana)"]
    for j, texto in enumerate(cab, 1):
        c = resumen.cell(4, j, texto)
        c.font, c.fill = Font(name=FUENTE, bold=True), gris
        c.alignment = Alignment(wrap_text=True, vertical="center")
        resumen.column_dimensions[c.column_letter].width = 16
    resumen.column_dimensions["A"].width = 14
    resumen.row_dimensions[4].height = 45

    grupos = []
    for f in filas:
        clave = (f["catalogo"], f["piezas"])
        if clave not in grupos:
            grupos.append(clave)
    for k, (cat, piezas) in enumerate(grupos, 5):
        g = [f for f in filas if (f["catalogo"], f["piezas"]) == (cat, piezas)]
        totales = [f["grounding"] + f["resolucion"] for f in g]
        valores = [f"{piezas} ({cat})" if cat == "real" else piezas,
                   statistics.median(f["combinaciones"] for f in g),
                   statistics.median(f["atomos"] for f in g),
                   statistics.median(f["grounding"] for f in g),
                   statistics.median(f["resolucion"] for f in g),
                   statistics.median(totales), max(totales),
                   statistics.median([f["mejor"] for f in g if f["mejor"] is not None] or [0]),
                   sum(f["estado"] in ("óptimo", "sin solución") for f in g), len(g),
                   statistics.median(f["tras_poda"] for f in g), statistics.median(f["poda"] for f in g)]
        for j, v in enumerate(valores, 1):
            c = resumen.cell(k, j, v)
            c.font = Font(name=FUENTE)
            c.number_format = "#,##0" if j in (2, 3) else "0.000" if j in (4, 5, 6, 7, 8, 12) else "General"
    fin = 4 + len(grupos)

    # Gráfica: tiempo total (mediana) frente al número de piezas, solo catálogos sintéticos.
    primera = 6 if grupos and grupos[0][0] == "real" else 5
    grafica = ScatterChart()
    grafica.title = "Tiempo de Clingo frente al tamaño del catálogo"
    grafica.style = 13
    grafica.x_axis.title = "Número de piezas"
    grafica.y_axis.title = "Segundos (mediana)"
    x = Reference(resumen, min_col=1, min_row=primera, max_row=fin)
    for col, nombre in ((4, "Grounding"), (5, "Resolución"), (6, "Total")):
        serie = Series(Reference(resumen, min_col=col, min_row=primera, max_row=fin), x, title=nombre)
        serie.marker.symbol = "circle"
        grafica.series.append(serie)
    grafica.roundedCorners = False
    grafica.legend.overlay = False
    grafica.title.overlay = False
    grafica.x_axis.title.overlay = False
    grafica.y_axis.title.overlay = False
    grafica.x_axis.delete = False
    grafica.y_axis.delete = False
    grafica.height, grafica.width = 9, 18
    resumen.add_chart(grafica, f"A{fin + 3}")
    libro.save(ruta)


def main():
    parser = argparse.ArgumentParser(description="Mide cómo escala Clingo con el tamaño del catálogo.")
    parser.add_argument("--tamanos", type=int, nargs="+", default=[51, 100, 250, 500, 1000, 2000])
    parser.add_argument("--repeticiones", type=int, default=3, help="Catálogos distintos (semillas) por tamaño.")
    parser.add_argument("--limite", type=int, default=60, help="Segundos máximos por resolución.")
    parser.add_argument("--poda", action="store_true",
                        help="Quita las piezas dominadas (podar.py) antes de llamar a Clingo.")
    opciones = parser.parse_args()

    filas = []
    casos = []
    if CATALOGO_REAL.exists():
        texto = CATALOGO_REAL.read_text(encoding="utf-8")
        n_real = {t: texto.count(f"\n{t}(") for t in PROPORCION}
        casos.append(("real", 0, texto, n_real))
    for tamano in opciones.tamanos:
        for semilla in range(1, opciones.repeticiones + 1):
            texto, n = catalogo_sintetico(tamano, semilla)
            casos.append(("sintético", semilla, texto, n))

    print(f"{len(casos)} catálogos × {len(PETICIONES)} peticiones. Límite: {opciones.limite} s por resolución."
          f" Poda de piezas dominadas: {'sí' if opciones.poda else 'no'}.\n")
    for cat, semilla, texto, n in casos:
        piezas = sum(n.values())
        tras_poda, segundos_poda = piezas, 0.0
        if opciones.poda:
            inicio = time.perf_counter()
            texto, eliminadas = podar(texto)
            segundos_poda = time.perf_counter() - inicio
            tras_poda = piezas - len(eliminadas)
            print(f"{cat:>9} {piezas:>5} piezas (semilla {semilla}) · poda: quedan {tras_poda} piezas en {segundos_poda:.3f} s")
        for nombre, peticion in PETICIONES.items():
            g, s, m, estado, atomos, reglas = medir(texto, peticion, opciones.limite)
            filas.append({"catalogo": cat, "semilla": semilla, "piezas": piezas, "n": n,
                          "combinaciones": combinaciones(n), "peticion": nombre, "estado": estado,
                          "atomos": atomos, "reglas": reglas, "grounding": round(g, 4), "resolucion": round(s, 4),
                          "mejor": None if m is None else round(m, 4),
                          "tras_poda": tras_poda, "poda": round(segundos_poda, 4)})
            print(f"{cat:>9} {piezas:>5} piezas (semilla {semilla}) · {nombre:<24} · {estado:<16} · "
                  f"grounding {g:7.3f} s · resolución {s:7.3f} s" + ("" if m is None else f" · mejor solución a los {m:.3f} s"))

    sufijo = "_poda" if opciones.poda else ""
    ruta = CARPETA / f"resultados_escalabilidad{sufijo}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    guardar(filas, ruta, opciones.limite)
    print(f"\nInforme guardado en: {ruta.name}")


if __name__ == "__main__":
    main()
