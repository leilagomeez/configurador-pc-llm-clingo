"""Poda de piezas dominadas antes de llamar a Clingo.

Una pieza B está dominada por otra pieza A del mismo tipo cuando cambiar B por A en cualquier
configuración válida da otra configuración válida que no es peor en ningún criterio:

  - A es compatible con todas las piezas con las que es compatible B (todas las restricciones de
    reglas.lp son entre dos piezas, así que basta con comparar los conjuntos de compatibilidad);
  - A cuesta lo mismo o menos;
  - A tiene la misma marca (las marcas pueden ser preferencias del usuario);
  - A tiene la misma o más capacidad (RAM, SSD, VRAM) y el mismo o más rendimiento.

Si dos piezas empatan en todo, se conserva la de identificador menor. Quitar las piezas dominadas
no cambia el valor óptimo de ninguna petición: si el óptimo usaba una pieza dominada, la que la
domina da otra configuración igual de buena. La poda no depende de la petición, así que se hace
una sola vez por catálogo.

Uso como módulo:   texto_podado, eliminadas = podar(texto_catalogo)
Uso desde consola: .\\.venv\\Scripts\\python.exe .\\podar.py          (informe sobre catalogo.lp)
"""

from collections import defaultdict
from pathlib import Path

import clingo


TIPOS = ("cpu", "placa", "ram", "ssd", "gpu", "fuente", "caja")
SIN_GRAFICA = "__sin_grafica__"  # pareja ficticia: la CPU puede ir sin gráfica si tiene gráficos integrados


def leer_hechos(texto):
    """Lee los hechos del catálogo con Clingo y los agrupa por predicado."""
    control = clingo.Control(["--warn=none"])
    control.add("base", [], texto)
    control.ground([("base", [])])
    hechos = defaultdict(list)
    for atomo in control.symbolic_atoms:
        simbolo = atomo.symbol
        hechos[simbolo.name].append(simbolo)
    return hechos


def _valor(simbolo, k):
    a = simbolo.arguments[k]
    return a.number if a.type == clingo.SymbolType.Number else str(a)


def piezas(hechos):
    """Diccionario pieza -> atributos, con conjuntos para los hechos que pueden repetirse."""
    datos = {}
    for tipo in TIPOS:
        for s in hechos[tipo]:
            datos[str(s.arguments[0])] = {"tipo": tipo}
    multiples = {"placa_ssd", "placa_ram", "caja_placa", "caja_fuente", "fuente_conector"}
    for nombre, simbolos in hechos.items():
        if nombre in TIPOS or nombre == "nombre":
            continue
        for s in simbolos:
            pieza = str(s.arguments[0])
            if pieza not in datos or len(s.arguments) < 2:
                if pieza in datos and len(s.arguments) == 1:
                    datos[pieza][nombre] = True  # p. ej. cpu_igpu(X)
                continue
            if nombre in multiples:
                datos[pieza].setdefault(nombre, set()).add(_valor(s, 1))
            else:
                datos[pieza][nombre] = _valor(s, 1)
    return datos


def compatibles(a, b):
    """Compatibilidad entre dos piezas de tipos distintos, igual que las restricciones de reglas.lp."""
    par = {a["tipo"]: a, b["tipo"]: b}
    if "cpu" in par and "placa" in par:
        return par["cpu"]["cpu_socket"] == par["placa"]["placa_socket"]
    if "placa" in par and "ram" in par:
        return par["ram"]["ram_tipo"] in par["placa"].get("placa_ram", set())
    if "placa" in par and "ssd" in par:
        return par["ssd"]["ssd_interfaz"] in par["placa"].get("placa_ssd", set())
    if "placa" in par and "caja" in par:
        return par["placa"]["placa_formato"] in par["caja"].get("caja_placa", set())
    if "fuente" in par and "caja" in par:
        f, k = par["fuente"], par["caja"]
        return f["fuente_formato"] in k.get("caja_fuente", set()) and f["fuente_longitud"] <= k["caja_max_fuente"]
    if "gpu" in par and "caja" in par:
        return par["gpu"]["gpu_longitud"] <= par["caja"]["caja_max_gpu"]
    if "gpu" in par and "fuente" in par:
        g, f = par["gpu"], par["fuente"]
        return f["fuente_w"] >= g["gpu_fuente_w"] and g["gpu_conector"] in f.get("fuente_conector", set())
    return True  # el resto de parejas no tiene restricciones


def _ge(a, b, clave, defecto=0):
    return a.get(clave, defecto) >= b.get(clave, defecto)


def no_peor(a, b):
    """A es al menos tan buena como B en todo lo que miran las reglas (sin contar compatibilidad)."""
    t = a["tipo"]
    if a["precio"] > b["precio"]:
        return False
    if t == "cpu":
        if a["cpu_marca"] != b["cpu_marca"] or not _ge(a, b, "cpu_puntos"):
            return False
        if b.get("cpu_igpu") and not (a.get("cpu_igpu") and _ge(a, b, "cpu_igpu_puntos")):
            return False
    elif t == "gpu":
        if a["gpu_marca"] != b["gpu_marca"]:
            return False
        if not (_ge(a, b, "gpu_vram") and _ge(a, b, "gpu_puntos")):
            return False
    elif t == "ram":
        if not _ge(a, b, "ram_gb"):
            return False
    elif t == "ssd":
        if not _ge(a, b, "ssd_gb"):
            return False
    return True


def podar(texto):
    """Devuelve (texto del catálogo sin las piezas dominadas, lista de (eliminada, dominante))."""
    hechos = leer_hechos(texto)
    datos = piezas(hechos)
    por_tipo = defaultdict(list)
    for i, d in datos.items():
        por_tipo[d["tipo"]].append(i)

    # Conjunto de piezas compatibles de cada pieza (más la pareja ficticia «sin gráfica» para las CPU).
    compat = {}
    for i, d in datos.items():
        conjunto = {j for j, e in datos.items() if e["tipo"] != d["tipo"] and compatibles(d, e)}
        if d["tipo"] == "cpu" and d.get("cpu_igpu"):
            conjunto.add(SIN_GRAFICA)
        compat[i] = frozenset(conjunto)

    eliminadas = []
    for tipo, ids in por_tipo.items():
        ids = sorted(ids)
        for b in ids:
            for a in ids:
                if a == b or not no_peor(datos[a], datos[b]) or not compat[a] >= compat[b]:
                    continue
                # Empate completo: solo domina la de identificador menor, para no quitar las dos.
                if no_peor(datos[b], datos[a]) and compat[b] >= compat[a] and not a < b:
                    continue
                eliminadas.append((b, a))
                break

    quitar = {b for b, _ in eliminadas}
    lineas = []
    for nombre, simbolos in hechos.items():
        for s in simbolos:
            if s.arguments and str(s.arguments[0]) in quitar:
                continue
            lineas.append(f"{s}.")
    return "\n".join(lineas), eliminadas


if __name__ == "__main__":
    carpeta = Path(__file__).resolve().parent
    texto = (carpeta / "catalogo.lp").read_text(encoding="utf-8")
    _, eliminadas = podar(texto)
    nombres = {str(s.arguments[0]): s.arguments[1].string for s in leer_hechos(texto)["nombre"]}
    total = sum(len([1 for _ in leer_hechos(texto)[t]]) for t in TIPOS)
    print(f"Piezas en catalogo.lp: {total}. Dominadas: {len(eliminadas)}.")
    for b, a in eliminadas:
        print(f"  {b} ({nombres.get(b, '')}) está dominada por {a} ({nombres.get(a, '')})")
