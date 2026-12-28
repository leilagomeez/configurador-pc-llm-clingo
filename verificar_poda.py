"""Comprueba que la poda de piezas dominadas no cambia el resultado óptimo.

Para muchas peticiones aleatorias resuelve con el catálogo completo y con el catálogo podado y
compara el estado (con o sin solución) y el valor óptimo de los tres criterios (preferencias
incumplidas, rendimiento y precio). Lo hace con catalogo.lp y con catálogos sintéticos.

Uso: .\\.venv\\Scripts\\python.exe .\\verificar_poda.py
"""

import random
from pathlib import Path

import clingo

from escalabilidad import catalogo_sintetico
from podar import podar

CARPETA = Path(__file__).resolve().parent
REGLAS = (CARPETA / "reglas.lp").read_text(encoding="utf-8")


def peticion_aleatoria(r):
    h = [f"presupuesto({r.randint(300, 3000) * 100})."]
    if r.random() < 0.6:
        h.append(f"uso({r.choice(['juegos', 'edicion', 'ofimatica'])}).")
    for campo, valores in (("ram_min", [8, 16, 32, 64]), ("ram_pref", [16, 32, 64]),
                           ("ssd_min", [500, 1000, 2000]), ("ssd_pref", [1000, 2000, 4000]),
                           ("vram_min", [8, 12, 16]), ("vram_pref", [12, 16, 24])):
        if r.random() < 0.25:
            h.append(f"{campo}({r.choice(valores)}).")
    if r.random() < 0.3:
        h.append(f"marca_cpu_pref({r.choice(['amd', 'intel'])}).")
    if r.random() < 0.3:
        h.append(f"marca_gpu_pref({r.choice(['nvidia', 'amd', 'intel'])}).")
    return "\n".join(h)


def optimo(catalogo, peticion):
    control = clingo.Control(["--opt-mode=opt", "--warn=none"])
    control.add("base", [], REGLAS + "\n" + catalogo + "\n" + peticion)
    control.ground([("base", [])])
    coste = [None]
    with control.solve(yield_=True) as busqueda:
        for modelo in busqueda:
            coste[0] = tuple(modelo.cost)
        resultado = busqueda.get()
    if resultado.unsatisfiable:
        return "sin solución"
    return coste[0] if resultado.exhausted else "sin demostrar"


def comprobar(nombre, catalogo, peticiones, r):
    podado, eliminadas = podar(catalogo)
    iguales = 0
    for k in range(peticiones):
        p = peticion_aleatoria(r)
        a, b = optimo(catalogo, p), optimo(podado, p)
        if a == b:
            iguales += 1
        else:
            print(f"  DIFERENCIA en {nombre}, petición {k}:\n{p}\n  completo={a} podado={b}")
    print(f"{nombre}: {len(eliminadas)} piezas podadas; {iguales}/{peticiones} peticiones con el mismo resultado")
    return iguales == peticiones


if __name__ == "__main__":
    r = random.Random(2026)
    ok = comprobar("catalogo.lp (real)", (CARPETA / "catalogo.lp").read_text(encoding="utf-8"), 300, r)
    for tamano in (51, 100, 250):
        for semilla in range(5):
            texto, _ = catalogo_sintetico(tamano, semilla)
            ok &= comprobar(f"sintético {tamano} piezas, semilla {semilla}", texto, 40, r)
    print("\nTODO CORRECTO: la poda no cambia ningún óptimo." if ok else "\nHAY DIFERENCIAS: revisar la poda.")
