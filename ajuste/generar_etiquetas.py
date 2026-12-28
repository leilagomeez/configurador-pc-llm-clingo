"""Genera al azar las etiquetas (los 10 campos) de las frases de entrenamiento del ajuste de Qwen.
Cada etiqueta lleva además indicaciones de estilo para escribir la frase. Semilla fija: reproducible."""
import json, random
r = random.Random(20261228)
N = 420
def cantidad(valores, pesos):
    return r.choices(valores, pesos)[0]
def pieza(valores, pesos):
    modo = r.choices(["no", "min", "pref", "ambos"], [55, 25, 10, 10])[0]
    if modo == "no": return None, None
    if modo == "min": return cantidad(valores, pesos), None
    if modo == "pref": return None, cantidad(valores, pesos)
    a, b = sorted(r.sample(valores, 2))
    return a, b
filas = []
for i in range(1, N + 1):
    e = {}
    if r.random() < 0.8:
        base = r.randrange(400, 3501, 50)
        e["presupuesto_max_eur"] = round(base - r.choice([0.01, 0.05, 0.1, 0.5, 0.9, 0.95]), 2) if r.random() < 0.12 else base
    else:
        e["presupuesto_max_eur"] = None
    e["ram_min_gb"], e["ram_preferida_gb"] = pieza([8, 16, 32, 64], [2, 5, 4, 2])
    e["ssd_min_gb"], e["ssd_preferido_gb"] = pieza([500, 1000, 1500, 2000, 4000], [3, 5, 1, 3, 1])
    e["vram_min_gb"], e["vram_preferida_gb"] = pieza([8, 12, 16, 24], [4, 4, 3, 1])
    e["uso"] = r.choices([None, "juegos", "edicion", "ofimatica"], [50, 20, 15, 15])[0]
    e["marca_cpu"] = r.choice(["amd", "intel"]) if r.random() < 0.2 else None
    e["marca_gpu"] = r.choices(["nvidia", "amd", "intel"], [6, 3, 1])[0] if r.random() < 0.2 else None
    estilo = r.choices(["formal", "coloquial", "muy coloquial"], [35, 45, 20])[0]
    extras = []
    if r.random() < 0.12: extras.append("añade algo que el sistema no representa (WiFi, RGB, silencio, monitor, Bluetooth, tamaño de caja...)")
    if e["uso"] is None and r.random() < 0.15: extras.append("menciona un uso que no es de los tres (programar, streaming, servidor, minar...) o ninguno")
    if r.random() < 0.2: extras.append("formato raro: cifras en palabras, «1,5k», «un tera», «gigas», puntos de millar...")
    if e["marca_gpu"] and r.random() < 0.4: extras.append("nombra la marca por la gama (RTX/GeForce, Radeon, Arc)")
    if e["marca_cpu"] and r.random() < 0.4: extras.append("nombra la marca por la gama (Ryzen, Core i5/i7)")
    filas.append({"id": i, "etiqueta": e, "estilo": estilo, "extras": extras})
json.dump(filas, open("etiquetas.json", "w"), ensure_ascii=False, indent=0)
print(len(filas))
