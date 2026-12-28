"""Configurador de PC: Qwen interpreta la petición y Clingo elige las piezas (versión 4).

Uso (en la carpeta del proyecto):
  .\\.venv\\Scripts\\python.exe .\\consultar_pc.py                 (datos introducidos a mano)
  .\\.venv\\Scripts\\python.exe .\\consultar_pc.py --llm           (petición en lenguaje natural)
  .\\.venv\\Scripts\\python.exe .\\consultar_pc.py --llm --texto "Tengo 1200 € para jugar"

Necesita catalogo.lp (generado con generar_catalogo.py) y reglas.lp en la misma carpeta.
"""

import argparse
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import clingo


CARPETA = Path(__file__).resolve().parent
ARCHIVO_REGLAS = CARPETA / "reglas.lp"
ARCHIVO_CATALOGO = CARPETA / "catalogo.lp"
URL_LM_STUDIO = "http://127.0.0.1:1234/v1/chat/completions"
MODELO_LM_STUDIO = "qwen2.5-3b-instruct"
MAXIMO_ENTERO_CLINGO = 2_147_483_647

USOS = ("juegos", "edicion", "ofimatica")
MARCAS_CPU = ("amd", "intel")
MARCAS_GPU = ("nvidia", "amd", "intel")
CAMPOS = ("presupuesto", "ram_min", "ram_pref", "ssd_min", "ssd_pref", "vram_min", "vram_pref",
          "uso", "marca_cpu", "marca_gpu")
CLAVES_JSON = {
    "presupuesto": "presupuesto_max_eur", "ram_min": "ram_min_gb", "ram_pref": "ram_preferida_gb",
    "ssd_min": "ssd_min_gb", "ssd_pref": "ssd_preferido_gb", "vram_min": "vram_min_gb",
    "vram_pref": "vram_preferida_gb", "uso": "uso", "marca_cpu": "marca_cpu", "marca_gpu": "marca_gpu",
}
TEXTO_USO = {"juegos": "juegos", "edicion": "edición", "ofimatica": "ofimática"}
TEXTO_MARCA = {"amd": "AMD", "intel": "Intel", "nvidia": "NVIDIA"}
TEXTO_PIEZA = {"cpu": "Procesador", "placa": "Placa base", "ram": "Memoria RAM", "ssd": "SSD",
               "grafica": "Tarjeta gráfica", "fuente": "Fuente de alimentación", "caja": "Caja"}

# Esquema que LM Studio impone a la respuesta de Qwen: solo admite estas claves, estos tipos y estos valores.
_entero_o_nulo = {"type": ["integer", "null"], "minimum": 0}
ESQUEMA_JSON = {
    "type": "object",
    "properties": {
        "presupuesto_max_eur": {"type": ["number", "null"], "minimum": 0},
        "ram_min_gb": _entero_o_nulo, "ram_preferida_gb": _entero_o_nulo,
        "ssd_min_gb": _entero_o_nulo, "ssd_preferido_gb": _entero_o_nulo,
        "vram_min_gb": _entero_o_nulo, "vram_preferida_gb": _entero_o_nulo,
        # null va primero: los modelos pequeños tienden a elegir la primera opción de la lista.
        "uso": {"enum": [None] + list(USOS)},
        "marca_cpu": {"enum": [None] + list(MARCAS_CPU)},
        "marca_gpu": {"enum": [None] + list(MARCAS_GPU)},
    },
    "required": list(CLAVES_JSON.values()),
    "additionalProperties": False,
}

# Los ejemplos usan expresiones que no aparecen en las frases de desarrollo, para no ajustar
# las instrucciones a ellas; los dos primeros son los ejemplos originales de la versión 1.
INSTRUCCIONES_LLM = """Extrae los datos de una petición para configurar un PC de sobremesa.
Devuelve solo un objeto JSON con las claves indicadas. Usa null para todo dato que la petición no diga explícitamente. No inventes datos ni deduzcas requisitos que la persona no haya dicho.

QUÉ SIGNIFICA CADA CLAVE
- presupuesto_max_eur: dinero máximo para todo el ordenador, en euros, como número. Conserva los céntimos: «718,05 €» es 718.05.
- RAM: memoria del ordenador. VRAM: memoria de la tarjeta gráfica. SSD: almacenamiento o disco. Asigna cada cantidad a la pieza a la que se refiere.
- Claves «min»: lo que la persona exige o considera suficiente («necesito al menos», «me vale»).
- Claves «preferida» o «preferido»: lo que la persona desea, pero aceptaría no tener («prefiero»).
- uso: «juegos» (jugar, videojuegos), «edicion» (edición de vídeo, diseño, fotografía, 3D) u «ofimatica» (ofimática, estudios, navegar, oficina). Cualquier otro uso es null.
- marca_cpu: «amd» o «intel», si la persona quiere esa marca de procesador. marca_gpu: «nvidia», «amd» o «intel», si quiere esa marca de tarjeta gráfica.

REGLAS
1. Si de una pieza solo se da una cantidad exigida, va en la clave «min» y la preferida es null. No copies el mismo valor en las dos.
2. Si solo se expresa un deseo, el mínimo de esa pieza es null.
3. Un requisito sin matices («un PC con 32 GB de RAM») es un mínimo.
4. Las capacidades van en GB enteros: 1 TB son 1000 GB. Las cantidades escritas con palabras o fracciones se convierten a número: «un tera y medio» son 1500.
5. El uso solo se clasifica: no lo conviertas en cantidades de RAM, VRAM o SSD.
6. No recomiendes piezas ni calcules precios.

EJEMPLOS
Petición: «Tengo 800 €. Con 16 GB de RAM me vale, pero prefiero 32 GB.»
JSON: {"presupuesto_max_eur":800,"ram_min_gb":16,"ram_preferida_gb":32,"ssd_min_gb":null,"ssd_preferido_gb":null,"vram_min_gb":null,"vram_preferida_gb":null,"uso":null,"marca_cpu":null,"marca_gpu":null}
Petición: «Necesito al menos 16 GB de RAM y una gráfica con al menos 12 GB de VRAM.»
JSON: {"presupuesto_max_eur":null,"ram_min_gb":16,"ram_preferida_gb":null,"ssd_min_gb":null,"ssd_preferido_gb":null,"vram_min_gb":12,"vram_preferida_gb":null,"uso":null,"marca_cpu":null,"marca_gpu":null}
Petición: «A ser posible, quiero un tera y medio de espacio; con 500 GB me conformo. Mi límite son 2100 euros.»
JSON: {"presupuesto_max_eur":2100,"ram_min_gb":null,"ram_preferida_gb":null,"ssd_min_gb":500,"ssd_preferido_gb":1500,"vram_min_gb":null,"vram_preferida_gb":null,"uso":null,"marca_cpu":null,"marca_gpu":null}
Petición: «Busco algo para echar partidas online con una tarjeta de 12 GB de memoria gráfica, y me tira más AMD. Cuento con 1650 €.»
JSON: {"presupuesto_max_eur":1650,"ram_min_gb":null,"ram_preferida_gb":null,"ssd_min_gb":null,"ssd_preferido_gb":null,"vram_min_gb":12,"vram_preferida_gb":null,"uso":"juegos","marca_cpu":null,"marca_gpu":"amd"}
Petición: «Lo usaré para retocar fotos de bodas. Procesador Intel, por favor, y no quiero pasar de 1999,90 €.»
JSON: {"presupuesto_max_eur":1999.90,"ram_min_gb":null,"ram_preferida_gb":null,"ssd_min_gb":null,"ssd_preferido_gb":null,"vram_min_gb":null,"vram_preferida_gb":null,"uso":"edicion","marca_cpu":"intel","marca_gpu":null}
Petición: «Un equipo para los trabajos de clase con 1 TB de disco; si la gráfica tuviera 8 GB, estaría genial.»
JSON: {"presupuesto_max_eur":null,"ram_min_gb":null,"ram_preferida_gb":null,"ssd_min_gb":1000,"ssd_preferido_gb":null,"vram_min_gb":null,"vram_preferida_gb":8,"uso":"ofimatica","marca_cpu":null,"marca_gpu":null}"""


# ---------------------------------------------------------------------------
# Conversión y validación de valores
# ---------------------------------------------------------------------------

def es_nulo(valor):
    """Qwen a veces escribe null como texto ("null", "None", "") en lugar de null en JSON."""
    return valor is None or str(valor).strip().lower() in {"", "null", "none", "n/a", "nan"}


def presupuesto_en_centimos(presupuesto):
    """Convierte un presupuesto en euros a céntimos sin redondearlo."""
    importe = str(presupuesto).strip().replace(",", ".")
    if not re.fullmatch(r"[+]?[0-9]+(?:\.[0-9]{1,2})?", importe):
        raise ValueError("El presupuesto debe ser un importe con hasta dos decimales.")
    euros, _, decimales = importe.partition(".")
    centimos = int(euros) * 100 + int(decimales.ljust(2, "0"))
    if centimos > MAXIMO_ENTERO_CLINGO:
        raise ValueError("El presupuesto está fuera del rango admitido.")
    return centimos


def mostrar_euros(centimos):
    euros, resto = divmod(centimos, 100)
    return f"{euros},{resto:02d} €"


def capacidad_gb(valor):
    """Devuelve una capacidad en GB enteros. Acepta 16, 16.0, "16 GB", "1 TB" o "1,5 TB"; nulo es 0."""
    if es_nulo(valor):
        return 0
    medida = re.fullmatch(r"([0-9]{1,10})(?:[.,]([0-9]{1,3}))?\s*(GB|gigas?|TB|teras?)?",
                          str(valor).strip(), flags=re.IGNORECASE)
    if not medida:
        raise ValueError(f"Capacidad no válida: {valor!r}.")
    entero, decimales, unidad = medida.groups()
    if unidad and unidad.lower().startswith(("tb", "tera")):
        gb = int(entero) * 1000 + int((decimales or "").ljust(3, "0"))
    else:
        if decimales and int(decimales):
            raise ValueError(f"La capacidad en GB debe ser un número entero: {valor!r}.")
        gb = int(entero)
    if gb > MAXIMO_ENTERO_CLINGO:
        raise ValueError("La capacidad está fuera del rango admitido.")
    return gb


def mostrar_capacidad(gb):
    return f"{gb // 1000} TB" if gb >= 1000 and gb % 1000 == 0 else f"{gb} GB"


def peticion_vacia():
    return {campo: (0 if campo.endswith(("_min", "_pref")) else None) for campo in CAMPOS}


def normalizar(datos):
    """Convierte el JSON de Qwen en una petición validada. Lanza ValueError si algo no es válido."""
    if not isinstance(datos, dict):
        raise ValueError("La respuesta no es un objeto JSON.")
    peticion = peticion_vacia()
    presupuesto = datos.get(CLAVES_JSON["presupuesto"])
    peticion["presupuesto"] = None if es_nulo(presupuesto) else presupuesto_en_centimos(presupuesto)
    for campo in ("ram_min", "ram_pref", "ssd_min", "ssd_pref", "vram_min", "vram_pref"):
        peticion[campo] = capacidad_gb(datos.get(CLAVES_JSON[campo]))
    for campo, validos in (("uso", USOS), ("marca_cpu", MARCAS_CPU), ("marca_gpu", MARCAS_GPU)):
        valor = datos.get(CLAVES_JSON[campo])
        if es_nulo(valor):
            continue
        valor = str(valor).strip().lower().replace("ó", "o").replace("á", "a")
        if valor not in validos:
            raise ValueError(f"Valor no válido para {campo}: {valor!r}.")
        peticion[campo] = valor
    return peticion


# ---------------------------------------------------------------------------
# Interpretación con Qwen
# ---------------------------------------------------------------------------

_usar_esquema = True


def llamar_llm(texto, instrucciones=INSTRUCCIONES_LLM, esquema=ESQUEMA_JSON, max_tokens=256, timeout=120):
    """Envía la petición a LM Studio y devuelve el texto de la respuesta."""
    global _usar_esquema
    cuerpo = {
        "model": MODELO_LM_STUDIO,
        "messages": [{"role": "system", "content": instrucciones}, {"role": "user", "content": texto}],
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if esquema is not None and _usar_esquema:
        cuerpo["response_format"] = {"type": "json_schema",
                                     "json_schema": {"name": "respuesta", "strict": True, "schema": esquema}}

    def enviar(datos):
        peticion = Request(URL_LM_STUDIO, data=json.dumps(datos, ensure_ascii=False).encode("utf-8"),
                           headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
        with urlopen(peticion, timeout=timeout) as respuesta:
            return json.load(respuesta)["choices"][0]["message"]["content"]

    try:
        return enviar(cuerpo)
    except HTTPError as error:
        if error.code == 400 and "response_format" in cuerpo:
            # Versiones antiguas de LM Studio no admiten el esquema: se repite sin él.
            _usar_esquema = False
            del cuerpo["response_format"]
            return enviar(cuerpo)
        raise


def extraer_json(mensaje):
    """Quita un posible bloque Markdown y lee el JSON."""
    lineas = mensaje.strip().splitlines()
    if len(lineas) >= 3 and lineas[0].strip().lower() in {"```", "```json"} and lineas[-1].strip() == "```":
        mensaje = "\n".join(lineas[1:-1])
    return json.loads(mensaje, parse_float=str)


# ---------------------------------------------------------------------------
# Correcciones sobre la frase original: verificación de marcas (versión 4.1) y patrones de la versión 1
# ---------------------------------------------------------------------------

# Palabras que demuestran que la frase nombra una marca (o una gama exclusiva de esa marca).
EVIDENCIA_MARCA = {
    "marca_cpu": {"amd": r"\bamd\b|\bryzen\b", "intel": r"\bintel\b|\bcore\s+(?:i[3579]|ultra)\b"},
    "marca_gpu": {"nvidia": r"\bnvidia\b|\bgeforce\b|\b[rg]tx\b", "amd": r"\bamd\b|\bradeon\b",
                  "intel": r"\bintel\b|\barc\b"},
}


def verificar_marcas(peticion, texto):
    """Anula una marca si la frase no la menciona: Qwen no puede añadir datos que el usuario no ha dado."""
    p = dict(peticion)
    for campo, patrones in EVIDENCIA_MARCA.items():
        marca = p[campo]
        if marca and not re.search(patrones[marca], texto, flags=re.IGNORECASE):
            p[campo] = None
    return p


CAPACIDAD_TEXTO = r"[0-9]+(?:[.,][0-9]{1,3})?\s*(?:GB|TB)"


def ajustar_presupuesto_al_texto(centimos, texto):
    """Recupera los céntimos de un importe explícito; devuelve None si hay dudas."""
    importes = set()
    for importe in re.findall(r"(?<![\w.,+-])([0-9]+(?:\.[0-9]{3})*(?:[,.][0-9]{1,2})?)\s*(?:€|euros?\b)",
                              texto, flags=re.IGNORECASE):
        sin_miles = re.sub(r"\.(?=[0-9]{3}(?:[,.]|$))", "", importe)
        importes.add(presupuesto_en_centimos(sin_miles))
    if not any(importe % 100 for importe in importes):
        return centimos
    if centimos % 100:
        return centimos if centimos in importes else None
    # Qwen puede truncar o redondear un importe explícito a euros enteros.
    candidatos = {i for i in importes if i // 100 == centimos // 100 or (i + 50) // 100 == centimos // 100}
    return candidatos.pop() if len(candidatos) == 1 else None


def aplicar_correcciones(peticion, texto):
    """Corrige con patrones sobre la frase algunos fallos conocidos de Qwen. No modifica la entrada."""
    p = verificar_marcas(peticion, texto)
    if p["presupuesto"] is not None:
        p["presupuesto"] = ajustar_presupuesto_al_texto(p["presupuesto"], texto)

    if not p["ram_min"] and p["ram_pref"]:
        # Qwen puede omitir una capacidad aceptable al reconocer la preferencia.
        minimo = re.search(r"\bcon\s+([0-9]{1,10})\s*(?:gb|gigas)\s+de\s+(?:memoria\s+)?ram\s+"
                           r"me\s+(?:vale|basta|sirve)\b", texto, flags=re.IGNORECASE)
        if minimo and int(minimo.group(1)) <= p["ram_pref"]:
            p["ram_min"] = int(minimo.group(1))

    # En una preferencia explícita con alternativa, conserva las unidades de la frase.
    alternativa = re.search(
        rf"\bcon\s+({CAPACIDAD_TEXTO})\s+de\s+(?:almacenamiento|espacio|disco|ssd)\s+me\s+(?:vale|basta|sirve)"
        rf"\s*[,;]?\s+(?:pero|aunque)\s+prefiero\s+({CAPACIDAD_TEXTO})\b", texto, flags=re.IGNORECASE)
    if alternativa:
        p["ssd_min"] = capacidad_gb(alternativa.group(1))
        p["ssd_pref"] = capacidad_gb(alternativa.group(2))

    minimo_grafico = re.search(r"\b(?:al\s+menos|m[ií]nimo(?:\s+de)?)\s+([0-9]{1,10})\s*(?:gb|gigas)\s+"
                               r"de\s+(?:vram|memoria\s+(?:gr[aá]fica|de\s+v[ií]deo))\b", texto, flags=re.IGNORECASE)
    if minimo_grafico:
        capacidad = int(minimo_grafico.group(1))
        contexto = re.split(r"[,;.!?]|\b(?:pero|aunque)\b", texto[:minimo_grafico.start()], flags=re.IGNORECASE)[-1]
        if re.search(r"\b(?:prefiero|preferir[ií]a|si\s+se\s+puede)\b", contexto, re.IGNORECASE):
            # Es una preferencia, no un mínimo.
            if p["vram_min"] == capacidad:
                p["vram_min"], p["vram_pref"] = 0, max(p["vram_pref"], capacidad)
        else:
            p["vram_min"] = capacidad
            minimo_ram = re.search(r"\b(?:al\s+menos|m[ií]nimo(?:\s+de)?)\s+([0-9]{1,10})\s*(?:gb|gigas)\s+"
                                   r"de\s+(?:memoria\s+)?ram\b", texto, flags=re.IGNORECASE)
            if minimo_ram:
                p["ram_min"] = int(minimo_ram.group(1))
            elif p["ram_min"] == capacidad and not re.search(r"\bram\b", texto, re.IGNORECASE):
                p["ram_min"] = 0
    return p


def interpretar_peticion(texto, correcciones=True):
    """Devuelve (petición, respuesta bruta de Qwen)."""
    mensaje = llamar_llm(texto)
    peticion = normalizar(extraer_json(mensaje))
    if correcciones:
        peticion = aplicar_correcciones(peticion, texto)
    return peticion, mensaje


# ---------------------------------------------------------------------------
# Razonamiento con Clingo
# ---------------------------------------------------------------------------

_catalogo = None


def catalogo():
    """Nombres, precios y capacidades máximas del catálogo, leídos de catalogo.lp."""
    global _catalogo
    if _catalogo is None:
        if not ARCHIVO_CATALOGO.exists():
            raise SystemExit("Falta catalogo.lp. Genéralo con: .\\.venv\\Scripts\\python.exe .\\generar_catalogo.py")
        texto = ARCHIVO_CATALOGO.read_text(encoding="utf-8")
        _catalogo = {
            "nombre": {i: n.replace('\\"', '"') for i, n in re.findall(r'^nombre\((\w+), "((?:[^"\\]|\\.)*)"\)\.', texto, re.M)},
            "precio": {i: int(p) for i, p in re.findall(r"^precio\((\w+), (\d+)\)\.", texto, re.M)},
            "max": {
                "ram": max(int(g) for g in re.findall(r"^ram_gb\(\w+, (\d+)\)\.", texto, re.M)),
                "ssd": max(int(g) for g in re.findall(r"^ssd_gb\(\w+, (\d+)\)\.", texto, re.M)),
                "vram": max(int(g) for g in re.findall(r"^gpu_vram\(\w+, (\d+)\)\.", texto, re.M)),
            },
            "texto": texto,
        }
    return _catalogo


def hechos(peticion, sin=()):
    """Hechos de Clingo que describen la petición. «sin» indica campos que se omiten."""
    lineas = []
    if peticion["presupuesto"] is not None and "presupuesto" not in sin:
        lineas.append(f"presupuesto({peticion['presupuesto']}).")
    for campo in ("ram_min", "ram_pref", "ssd_min", "ssd_pref", "vram_min", "vram_pref"):
        if peticion[campo] and campo not in sin:
            lineas.append(f"{campo}({peticion[campo]}).")
    if peticion["uso"] and "uso" not in sin:
        lineas.append(f"uso({peticion['uso']}).")
    for campo in ("marca_cpu", "marca_gpu"):
        if peticion[campo] and campo not in sin:
            lineas.append(f"{campo}_pref({peticion[campo]}).")
    return "\n".join(lineas)


def resolver(peticion, sin=(), extra="", minimizar_precio=False):
    """Busca la mejor configuración para la petición.

    Devuelve un diccionario con «estado» («configuración» o «sin solución») y, si hay configuración,
    las piezas elegidas, el total en céntimos, las capacidades, los requisitos aplicados y las
    preferencias incumplidas.
    """
    datos = catalogo()
    control = clingo.Control(["--opt-mode=opt", "--warn=none"])
    programa = ARCHIVO_REGLAS.read_text(encoding="utf-8") + "\n" + datos["texto"] + "\n" + hechos(peticion, sin) + "\n" + extra
    if minimizar_precio:
        programa += "\n#minimize { P@10, X : sel(X), precio(X, P) }.\n"
    control.add("base", [], programa)
    inicio = time.perf_counter()
    control.ground([("base", [])])
    ultimo = None
    with control.solve(yield_=True) as busqueda:
        for modelo in busqueda:
            ultimo = modelo.symbols(shown=True)
        resultado = busqueda.get()
    segundos = time.perf_counter() - inicio
    if resultado.unsatisfiable:
        return {"estado": "sin solución", "segundos": segundos}
    if not resultado.exhausted or ultimo is None:
        raise RuntimeError("Clingo no pudo confirmar una solución óptima.")

    salida = {"estado": "configuración", "piezas": {}, "capacidad": {}, "req": {}, "puntos": {},
              "prefs_incumplidas": [], "tiene_grafica": False, "segundos": segundos}
    for simbolo in ultimo:
        argumentos = [str(a) for a in simbolo.arguments]
        if simbolo.name == "elegida":
            salida["piezas"][argumentos[0]] = argumentos[1]
        elif simbolo.name in ("capacidad", "req", "puntos"):
            salida[simbolo.name][argumentos[0]] = simbolo.arguments[1].number
        elif simbolo.name == "pref_incumplida":
            salida["prefs_incumplidas"].append(argumentos[0])
        elif simbolo.name == "tiene_grafica":
            salida["tiene_grafica"] = True
    salida["total"] = sum(datos["precio"][i] for i in salida["piezas"].values())
    return salida


# ---------------------------------------------------------------------------
# Explicaciones (generadas a partir de lo que decide Clingo, no por el LLM)
# ---------------------------------------------------------------------------

def describir_preferencia(campo, peticion):
    if campo in ("ram", "ssd", "vram"):
        nombre = {"ram": "de RAM", "ssd": "de almacenamiento", "vram": "de memoria en la gráfica"}[campo]
        return f"{mostrar_capacidad(peticion[campo + '_pref'])} {nombre}"
    if campo == "marca_cpu":
        return f"un procesador {TEXTO_MARCA[peticion['marca_cpu']]}"
    return f"una gráfica {TEXTO_MARCA[peticion['marca_gpu']]}"


def explicar(peticion, resultado):
    """Devuelve una lista de frases que explican la configuración o la ausencia de solución."""
    frases = []
    uso = peticion["uso"]
    if resultado["estado"] == "configuración":
        if uso == "juegos":
            frases.append("Como es para juegos, se ha dado prioridad a la tarjeta gráfica.")
        elif uso == "edicion":
            frases.append("Como es para edición, se ha dado prioridad al procesador.")
        elif uso == "ofimatica":
            frases.append("Como es para ofimática, se ha buscado la configuración más barata que cumple los requisitos.")
        else:
            frases.append("Se ha buscado el mejor equilibrio entre procesador y gráfica dentro del presupuesto.")
        if uso:
            for campo, nombre in (("ram", "RAM"), ("vram", "memoria en la gráfica")):
                exigido, pedido = resultado["req"].get(campo, 0), peticion[campo + "_min"]
                if exigido > pedido:
                    detalle = f"; pedías {pedido} GB" if pedido else ""
                    frases.append(f"Para {TEXTO_USO[uso]} se necesitan al menos {exigido} GB de {nombre}{detalle}.")
        if not resultado["tiene_grafica"]:
            frases.append("No lleva tarjeta gráfica dedicada: usa los gráficos integrados del procesador.")
        for campo in resultado["prefs_incumplidas"]:
            alternativa = resolver(peticion, extra=f":- pref_incumplida({campo}).")
            descripcion = describir_preferencia(campo, peticion)
            if alternativa["estado"] != "configuración":
                frases.append(f"No hay ninguna configuración con {descripcion} que cumpla el presupuesto y el resto de requisitos.")
                continue
            # v4.2: se nombran las preferencias que habría que perder para cumplir esta.
            perdidas = [c for c in alternativa["prefs_incumplidas"] if c not in resultado["prefs_incumplidas"]]
            if perdidas:
                otras = " y ".join(describir_preferencia(c, peticion) for c in perdidas)
                frases.append(f"Se puede tener {descripcion}, pero obliga a renunciar a {otras}.")
            else:
                frases.append(f"Hay otra opción con {descripcion}, pero rinde menos o cuesta más que la elegida.")
        return frases

    # Sin solución: primero se mira el presupuesto y después cada requisito por separado.
    if peticion["presupuesto"] is not None:
        sin_limite = resolver(peticion, sin=("presupuesto",), minimizar_precio=True)
        if sin_limite["estado"] == "configuración":
            falta = sin_limite["total"] - peticion["presupuesto"]
            frases.append(f"Con tus requisitos, el PC más barato cuesta {mostrar_euros(sin_limite['total'])}: "
                          f"faltan {mostrar_euros(falta)} sobre tu presupuesto de {mostrar_euros(peticion['presupuesto'])}.")
            return frases
    maximo = catalogo()["max"]
    bloqueantes = []
    for campo in ("ram_min", "ssd_min", "vram_min", "uso"):
        if not peticion[campo]:
            continue
        if resolver(peticion, sin=("presupuesto", campo))["estado"] == "configuración":
            bloqueantes.append(campo)
    for campo in bloqueantes:
        if campo == "uso":
            frases.append(f"Los requisitos del uso {TEXTO_USO[uso]} no se pueden cumplir junto con el resto de lo que pides.")
        else:
            pieza = campo.split("_")[0]
            nombre = {"ram": "RAM", "ssd": "almacenamiento", "vram": "memoria en la gráfica"}[pieza]
            frases.append(f"El catálogo no tiene ninguna opción con {mostrar_capacidad(peticion[campo])} de {nombre}: "
                          f"el máximo disponible es {mostrar_capacidad(maximo[pieza])}.")
    if not frases:
        frases.append("Ninguna combinación del catálogo cumple a la vez todos tus requisitos.")
    return frases


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def describir_peticion(peticion):
    lineas = []
    if peticion["presupuesto"] is not None:
        lineas.append(f"Presupuesto máximo: {mostrar_euros(peticion['presupuesto'])}")
    for campo, minimo, preferido in (("ram", "RAM mínima", "RAM preferida"),
                                     ("ssd", "Almacenamiento mínimo", "Almacenamiento preferido"),
                                     ("vram", "Memoria de la gráfica mínima", "Memoria de la gráfica preferida")):
        if peticion[campo + "_min"]:
            lineas.append(f"{minimo}: {mostrar_capacidad(peticion[campo + '_min'])}")
        if peticion[campo + "_pref"]:
            lineas.append(f"{preferido}: {mostrar_capacidad(peticion[campo + '_pref'])}")
    if peticion["uso"]:
        lineas.append(f"Uso: {TEXTO_USO[peticion['uso']]}")
    if peticion["marca_cpu"]:
        lineas.append(f"Marca de procesador preferida: {TEXTO_MARCA[peticion['marca_cpu']]}")
    if peticion["marca_gpu"]:
        lineas.append(f"Marca de gráfica preferida: {TEXTO_MARCA[peticion['marca_gpu']]}")
    return lineas


def pedir(pregunta, convertir, por_defecto=None):
    while True:
        entrada = input(pregunta).strip()
        if not entrada and por_defecto is not None:
            return por_defecto
        try:
            return convertir(entrada)
        except ValueError:
            print("Valor no válido. Inténtalo de nuevo.")


def pedir_uso(texto):
    texto = texto.lower().replace("ó", "o")
    if texto not in USOS:
        raise ValueError
    return texto


def main():
    parser = argparse.ArgumentParser(description="Configura un PC con Qwen y Clingo.")
    parser.add_argument("--llm", action="store_true", help="Interpreta una petición en lenguaje natural con Qwen.")
    parser.add_argument("--texto", help="Petición en lenguaje natural (con --llm), sin preguntarla.")
    parser.add_argument("--sin-correcciones", action="store_true", help="No aplica las correcciones de la versión 1.")
    opciones = parser.parse_args()

    peticion = None
    if opciones.llm:
        texto = opciones.texto or input("Describe lo que buscas (Enter para usar la entrada manual): ").strip()
        if texto:
            print("Qwen está interpretando la petición…", flush=True)
            try:
                peticion, _ = interpretar_peticion(texto, correcciones=not opciones.sin_correcciones)
            except HTTPError as error:
                print(f"LM Studio devolvió el error HTTP {error.code}. Comprueba el modelo cargado.")
            except (URLError, TimeoutError):
                print("No se pudo conectar. Comprueba que el servidor de LM Studio esté activo en el puerto 1234.")
            except (ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError):
                print("No se pudo validar la respuesta de Qwen. Introduce los datos manualmente.")
    if peticion is None:
        peticion = peticion_vacia()
        peticion["presupuesto"] = pedir("¿Cuál es tu presupuesto máximo en euros? ", presupuesto_en_centimos)
        peticion["ram_min"] = pedir("¿Cuánta RAM necesitas como mínimo, en GB? (Enter para omitir) ", capacidad_gb, 0)
        peticion["uso"] = pedir("¿Para qué lo usarás? (juegos, edicion, ofimatica; Enter para omitir) ", pedir_uso, "") or None
    elif peticion["presupuesto"] is None:
        print("La petición no indica el presupuesto.")
        peticion["presupuesto"] = pedir("¿Cuál es tu presupuesto máximo en euros? ", presupuesto_en_centimos)

    print("\nPetición interpretada:")
    for linea in describir_peticion(peticion):
        print(f"  {linea}")

    resultado = resolver(peticion)
    datos = catalogo()
    if resultado["estado"] == "configuración":
        print("\nConfiguración:")
        for tipo in ("cpu", "placa", "ram", "ssd", "grafica", "fuente", "caja"):
            if tipo in resultado["piezas"]:
                i = resultado["piezas"][tipo]
                print(f"  {TEXTO_PIEZA[tipo]}: {datos['nombre'][i]} · {mostrar_euros(datos['precio'][i])}")
            elif tipo == "grafica":
                print(f"  {TEXTO_PIEZA[tipo]}: ninguna (gráficos integrados)")
        print(f"  Precio total: {mostrar_euros(resultado['total'])}")
    else:
        print("\nNo hay ninguna configuración que cumpla la petición.")
    print("\nExplicación:")
    for frase in explicar(peticion, resultado):
        print(f"  - {frase}")


if __name__ == "__main__":
    main()
