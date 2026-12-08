import argparse
import json
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import clingo


ARCHIVO_REGLAS = Path(__file__).with_name("configurador_pc.lp")
MAXIMO_ENTERO_CLINGO = 2_147_483_647
URL_LM_STUDIO = "http://127.0.0.1:1234/v1/chat/completions"
MODELO_LM_STUDIO = "qwen2.5-3b-instruct"
CAPACIDAD_ALMACENAMIENTO = r"[0-9]+(?:[.,][0-9]{1,3})?\s*(?:GB|TB)"
# v3: instrucciones reorganizadas en definiciones, reglas y ejemplos. Para no ajustar el sistema a las
# frases de desarrollo, los ejemplos nuevos usan expresiones que no aparecen en ellas; las únicas
# expresiones concretas que se mencionan son las que ya figuraban en las instrucciones originales.
INSTRUCCIONES_LLM = """Extrae los datos de una petición para configurar un PC.
Devuelve solo un objeto JSON con estas claves: presupuesto_max_eur, ram_min_gb, ram_preferida_gb, ssd_minimo, ssd_preferido, vram_min_gb.
Usa null, sin comillas, para cada dato que la petición no mencione. No inventes datos que la petición no dé.

QUÉ SIGNIFICA CADA DATO
- presupuesto_max_eur: el dinero máximo para todo el ordenador, en euros, como número, sin símbolo ni separador de miles. Conserva los céntimos sin redondear: «718,05 €» es 718.05.
- RAM: la memoria del ordenador. VRAM: la memoria de la tarjeta gráfica. SSD: el almacenamiento o disco. Son piezas distintas: asigna cada cantidad a la pieza a la que se refiere.
- Campos «min» o «minimo»: lo que la persona exige o considera suficiente. Por ejemplo, «necesito al menos 32 GB de RAM» o «con 16 GB me vale».
- Campos «preferida» o «preferido»: lo que la persona desea, pero aceptaría no tener. Por ejemplo, «prefiero 32 GB».

REGLAS
1. Un mismo dato puede tener mínimo y preferido: el mínimo es lo suficiente y el preferido, lo deseado.
2. Si solo se expresa un deseo, el mínimo de esa pieza es null.
3. Un requisito sin matices («un PC con 32 GB de RAM») es un mínimo.
4. La VRAM solo tiene mínimo. Si la VRAM es solo un deseo, vram_min_gb es null.
5. RAM y VRAM en GB enteros. El SSD como texto con su unidad, sin convertir: «500 GB», «1 TB».
6. Las cantidades escritas con palabras o fracciones se convierten a número: «un tera y medio» es «1,5 TB».
7. No recomiendes piezas ni calcules precios.

EJEMPLOS
Petición: «Tengo 800 €. Con 16 GB de RAM me vale, pero prefiero 32 GB.»
JSON: {"presupuesto_max_eur":800,"ram_min_gb":16,"ram_preferida_gb":32,"ssd_minimo":null,"ssd_preferido":null,"vram_min_gb":null}
Petición: «Cuento con 950 €. Con 8 GB de RAM tiro, aunque me encantaría llegar a 16.»
JSON: {"presupuesto_max_eur":950,"ram_min_gb":8,"ram_preferida_gb":16,"ssd_minimo":null,"ssd_preferido":null,"vram_min_gb":null}
Petición: «A ser posible, quiero un tera y medio de espacio; con 500 GB me conformo. Mi límite son 2100 euros.»
JSON: {"presupuesto_max_eur":2100,"ram_min_gb":null,"ram_preferida_gb":null,"ssd_minimo":"500 GB","ssd_preferido":"1,5 TB","vram_min_gb":null}
Petición: «Necesito al menos 16 GB de RAM y una gráfica con al menos 12 GB de VRAM.»
JSON: {"presupuesto_max_eur":null,"ram_min_gb":16,"ram_preferida_gb":null,"ssd_minimo":null,"ssd_preferido":null,"vram_min_gb":12}
Petición: «La gráfica tiene que traer 10 GB de memoria propia y no quiero pasar de 1999,90 €.»
JSON: {"presupuesto_max_eur":1999.90,"ram_min_gb":null,"ram_preferida_gb":null,"ssd_minimo":null,"ssd_preferido":null,"vram_min_gb":10}"""


def es_nulo(valor):
    """v2: Qwen a veces escribe null como texto ("null", "None", "") en lugar de null en JSON."""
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


def ajustar_presupuesto_al_texto(presupuesto, texto):
    """Recupera los céntimos de un importe explícito o pide confirmación si hay dudas."""
    centimos = presupuesto_en_centimos(presupuesto)
    importes = set()
    for importe in re.findall(
        r"(?<![\w.,+-])([0-9]+(?:\.[0-9]{3})*(?:[,.][0-9]{1,2})?)\s*(?:€|euros?\b)",
        texto,
        flags=re.IGNORECASE,
    ):
        sin_miles = re.sub(r"\.(?=[0-9]{3}(?:[,.]|$))", "", importe)
        importes.add(presupuesto_en_centimos(sin_miles))

    if not any(importe % 100 for importe in importes):
        return presupuesto

    if centimos % 100:
        return presupuesto if centimos in importes else None

    # Qwen puede truncar o redondear un importe explícito a euros enteros.
    candidatos = {
        importe
        for importe in importes
        if importe // 100 == centimos // 100 or (importe + 50) // 100 == centimos // 100
    }
    if len(candidatos) != 1:
        return None
    euros, resto = divmod(candidatos.pop(), 100)
    return f"{euros}.{resto:02d}"


def interpretar_capacidad_ram(valor):
    if es_nulo(valor):
        return 0
    # v2: acepta también 16.0 o "16 GB", que Qwen devuelve a veces.
    medida = re.fullmatch(r"([0-9]{1,10})(?:[.,]0+)?\s*(?:GB|gigas?)?", str(valor).strip(), flags=re.IGNORECASE)
    if not medida or int(medida.group(1)) > MAXIMO_ENTERO_CLINGO:
        raise ValueError("La capacidad de memoria debe ser un número entero válido.")
    return int(medida.group(1))


def interpretar_capacidad_ssd(valor):
    if es_nulo(valor):
        return 0
    medida = re.fullmatch(
        r"([0-9]{1,10})(?:[.,]([0-9]{1,3}))?\s*(GB|TB)?",
        str(valor).strip(),
        flags=re.IGNORECASE,
    )
    if not medida:
        raise ValueError("La capacidad del SSD debe expresarse en GB o TB.")
    entero, decimales, unidad = medida.groups()
    if (unidad or "GB").upper() == "TB":
        capacidad = int(entero) * 1000 + int((decimales or "").ljust(3, "0"))
    elif decimales and int(decimales):
        raise ValueError("La capacidad en GB debe ser un número entero.")
    else:
        capacidad = int(entero)
    if capacidad > MAXIMO_ENTERO_CLINGO:
        raise ValueError("La capacidad del SSD está fuera del rango admitido.")
    return capacidad


def mostrar_capacidad_ssd(capacidad):
    if capacidad and capacidad % 1000 == 0:
        return f"{capacidad // 1000} TB"
    return f"{capacidad} GB"


def interpretar_peticion(texto):
    cuerpo = {
        "model": MODELO_LM_STUDIO,
        "messages": [
            {"role": "system", "content": INSTRUCCIONES_LLM},
            {"role": "user", "content": texto},
        ],
        "temperature": 0,
        "max_tokens": 192,
    }
    peticion = Request(
        URL_LM_STUDIO,
        data=json.dumps(cuerpo, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urlopen(peticion, timeout=90) as respuesta:
        mensaje = json.load(respuesta)["choices"][0]["message"]["content"]

    # Qwen puede encerrar el JSON en un bloque Markdown.
    lineas = mensaje.strip().splitlines()
    if len(lineas) >= 3 and lineas[0].lower() in {"```", "```json"} and lineas[-1] == "```":
        mensaje = "\n".join(lineas[1:-1])
    datos = json.loads(mensaje, parse_float=str)
    campos_ram = {"presupuesto_max_eur", "ram_min_gb", "ram_preferida_gb"}
    campos_opcionales = {"ssd_minimo", "ssd_preferido", "vram_min_gb"}
    if not isinstance(datos, dict) or not (campos_ram <= datos.keys() <= campos_ram | campos_opcionales):
        raise ValueError("La respuesta de Qwen no tiene los campos esperados.")

    presupuesto = datos["presupuesto_max_eur"]
    if es_nulo(presupuesto):
        presupuesto = None
    if presupuesto is not None:
        presupuesto = ajustar_presupuesto_al_texto(presupuesto, texto)

    ram_minima_gb = interpretar_capacidad_ram(datos["ram_min_gb"])
    ram_preferida_gb = interpretar_capacidad_ram(datos["ram_preferida_gb"])
    if not ram_minima_gb and ram_preferida_gb:
        # Qwen puede omitir una capacidad aceptable al reconocer la preferencia.
        minimo_explicito = re.search(
            r"\bcon\s+([0-9]{1,10})\s*(?:gb|gigas)\s+de\s+(?:memoria\s+)?ram\s+"
            r"me\s+(?:vale|basta|sirve)\b",
            texto,
            flags=re.IGNORECASE,
        )
        if minimo_explicito:
            capacidad_aceptable = interpretar_capacidad_ram(minimo_explicito.group(1))
            if capacidad_aceptable <= ram_preferida_gb:
                ram_minima_gb = capacidad_aceptable
    ssd_minimo_gb = interpretar_capacidad_ssd(datos.get("ssd_minimo"))
    ssd_preferido_gb = interpretar_capacidad_ssd(datos.get("ssd_preferido"))
    # En una preferencia explícita con alternativa, conserva las unidades de la frase.
    alternativa_ssd = re.search(
        rf"\bcon\s+({CAPACIDAD_ALMACENAMIENTO})\s+de\s+(?:almacenamiento|espacio|disco|ssd)"
        rf"\s+me\s+(?:vale|basta|sirve)\s*[,;]?\s+(?:pero|aunque)\s+prefiero\s+"
        rf"({CAPACIDAD_ALMACENAMIENTO})\b",
        texto,
        flags=re.IGNORECASE,
    )
    if alternativa_ssd:
        ssd_minimo_gb = interpretar_capacidad_ssd(alternativa_ssd.group(1))
        ssd_preferido_gb = interpretar_capacidad_ssd(alternativa_ssd.group(2))

    vram_minima_gb = interpretar_capacidad_ram(datos.get("vram_min_gb"))
    minimo_grafico = re.search(
        r"\b(?:al\s+menos|m[ií]nimo(?:\s+de)?)\s+([0-9]{1,10})\s*(?:gb|gigas)\s+"
        r"de\s+(?:vram|memoria\s+(?:gr[aá]fica|de\s+v[ií]deo))\b",
        texto,
        flags=re.IGNORECASE,
    )
    if minimo_grafico:
        # Conserva el mínimo explícito cuando Qwen lo omite o lo confunde con RAM.
        capacidad = interpretar_capacidad_ram(minimo_grafico.group(1))
        contexto = re.split(r"[,;.!?]|\b(?:pero|aunque)\b", texto[:minimo_grafico.start()],
                            flags=re.IGNORECASE)[-1]
        if re.search(r"\b(?:prefiero|preferir[ií]a|si\s+se\s+puede)\b", contexto, re.IGNORECASE):
            if vram_minima_gb == capacidad:
                vram_minima_gb = 0
        else:
            vram_minima_gb = capacidad
            minimo_ram = re.search(
                r"\b(?:al\s+menos|m[ií]nimo(?:\s+de)?)\s+([0-9]{1,10})\s*(?:gb|gigas)\s+"
                r"de\s+(?:memoria\s+)?ram\b",
                texto,
                flags=re.IGNORECASE,
            )
            if minimo_ram:
                ram_minima_gb = interpretar_capacidad_ram(minimo_ram.group(1))
            elif ram_minima_gb == capacidad and not re.search(r"\bram\b", texto, re.IGNORECASE):
                ram_minima_gb = 0
    return presupuesto, ram_minima_gb, ram_preferida_gb, ssd_minimo_gb, ssd_preferido_gb, vram_minima_gb


def cargar_modelo(opciones=()):
    control = clingo.Control(opciones)
    # v2: Python lee el archivo y se lo pasa a Clingo. Clingo en Windows no abre rutas con tildes.
    control.add("base", [], ARCHIVO_REGLAS.read_text(encoding="utf-8"))
    control.ground([("base", [])])
    return control


def capacidades_ram_del_catalogo():
    control = cargar_modelo()
    return sorted({
        atomo.symbol.arguments[2].number
        for atomo in control.symbolic_atoms.by_signature("ram", 4)
    })


def resolver_configuracion(presupuesto, ram_minima_gb=0, ram_preferida_gb=0,
                           ssd_minimo_gb=0, ssd_preferido_gb=0, vram_minima_gb=0):
    """Cumple tantos objetivos de capacidad como sea posible y luego minimiza el precio."""
    centimos = presupuesto_en_centimos(presupuesto)
    control = cargar_modelo([
        "--opt-mode=opt",
        "-c", f"presupuesto_centimos={centimos}",
        "-c", f"ram_minima_gb={ram_minima_gb}",
        "-c", f"ram_preferida_gb={ram_preferida_gb}",
        "-c", f"ssd_minimo_gb={ssd_minimo_gb}",
        "-c", f"ssd_preferido_gb={ssd_preferido_gb}",
        "-c", f"vram_minima_gb={vram_minima_gb}",
    ])

    mejor_configuracion = None

    # Clingo puede entregar varias soluciones cada vez mejores según las prioridades.
    # Guardamos los datos de la última y dejamos terminar la búsqueda.
    with control.solve(yield_=True) as busqueda:
        for modelo in busqueda:
            mejor_configuracion = {
                simbolo.name: simbolo.arguments[0]
                for simbolo in modelo.symbols(shown=True)
            }
        resultado = busqueda.get()

    if resultado.unsatisfiable:
        return None
    if not resultado.exhausted or mejor_configuracion is None:
        raise RuntimeError("Clingo no pudo confirmar una solución óptima.")

    return mejor_configuracion


def pedir_entero_no_negativo(pregunta, valor_por_defecto=None):
    while True:
        entrada = input(pregunta).strip()
        if not entrada and valor_por_defecto is not None:
            return valor_por_defecto
        try:
            valor = int(entrada)
            if 0 <= valor <= MAXIMO_ENTERO_CLINGO:
                return valor
        except ValueError:
            pass
        print(f"Escribe un número entero entre 0 y {MAXIMO_ENTERO_CLINGO}.")


def pedir_presupuesto():
    while True:
        presupuesto = input("¿Cuál es tu presupuesto máximo en euros? ").strip()
        try:
            presupuesto_en_centimos(presupuesto)
            return presupuesto
        except ValueError:
            print("Escribe un importe válido en euros, por ejemplo 750 o 750,50.")


def main():
    parser = argparse.ArgumentParser(description="Configura un PC con Clingo.")
    parser.add_argument("--llm", action="store_true", help="Interpreta la petición con Qwen en LM Studio.")
    parser.add_argument("--vram-minima", type=int, default=0, metavar="GB",
                        help="Exige esta cantidad mínima de memoria en la tarjeta gráfica.")
    opciones = parser.parse_args()
    if not 0 <= opciones.vram_minima <= MAXIMO_ENTERO_CLINGO:
        parser.error("--vram-minima debe ser un número entero no negativo dentro del rango de Clingo.")
    presupuesto, ram_minima_gb = None, None
    ram_preferida_gb = 0
    ssd_minimo_gb = ssd_preferido_gb = 0
    vram_minima_gb = 0

    if opciones.llm:
        texto = input("Describe lo que buscas (Enter para usar la entrada manual): ").strip()
        if texto:
            print("Qwen está interpretando la petición…", flush=True)
            try:
                (presupuesto, ram_minima_gb, ram_preferida_gb,
                 ssd_minimo_gb, ssd_preferido_gb, vram_minima_gb) = interpretar_peticion(texto)
            except HTTPError as error:
                print(f"LM Studio devolvió el error HTTP {error.code}. Comprueba el modelo cargado.")
            except (URLError, TimeoutError):
                print("No se pudo completar la llamada. Comprueba que LM Studio esté activo en el puerto 1234.")
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                print("Qwen devolvió datos que no se pudieron validar. Introduce los valores manualmente.")
            else:
                if presupuesto is None:
                    print("Confirma el presupuesto máximo para continuar.")

    if presupuesto is None:
        presupuesto = pedir_presupuesto()
    if ram_minima_gb is None:
        capacidades = ", ".join(f"{gb} GB" for gb in capacidades_ram_del_catalogo())
        ram_minima_gb = pedir_entero_no_negativo(
            f"¿Cuánta RAM necesitas como mínimo? ({capacidades} · Enter para omitir) ",
            valor_por_defecto=0,
        )
    if opciones.llm:
        print(f"Presupuesto máximo: {mostrar_euros(presupuesto_en_centimos(presupuesto))}")
        print(f"RAM mínima: {f'{ram_minima_gb} GB' if ram_minima_gb else 'sin mínimo'}")
        if ram_preferida_gb:
            print(f"RAM preferida: {ram_preferida_gb} GB")
        if ssd_minimo_gb:
            print(f"Almacenamiento mínimo: {mostrar_capacidad_ssd(ssd_minimo_gb)}")
        if ssd_preferido_gb:
            print(f"Almacenamiento preferido: {mostrar_capacidad_ssd(ssd_preferido_gb)}")
    vram_minima_gb = max(vram_minima_gb, opciones.vram_minima)
    if vram_minima_gb:
        print(f"VRAM mínima de la gráfica: {vram_minima_gb} GB")
    configuracion = resolver_configuracion(
        presupuesto, ram_minima_gb, ram_preferida_gb, ssd_minimo_gb, ssd_preferido_gb,
        vram_minima_gb=vram_minima_gb,
    )
    if configuracion is None:
        print("No hay una configuración compatible con el presupuesto y los requisitos indicados.")
        return

    print(f"Procesador: {configuracion['nombre_cpu'].string} · {mostrar_euros(configuracion['precio_cpu'].number)}")
    print(f"Placa base: {configuracion['nombre_placa'].string} · {mostrar_euros(configuracion['precio_placa'].number)}")
    print(
        f"Memoria RAM: {configuracion['nombre_ram'].string} "
        f"({configuracion['capacidad_ram'].number} GB) · {mostrar_euros(configuracion['precio_ram'].number)}"
    )
    print(f"SSD: {configuracion['nombre_ssd'].string} · {mostrar_euros(configuracion['precio_ssd'].number)}")
    print(
        f"Tarjeta gráfica: {configuracion['nombre_gpu'].string} "
        f"({configuracion['capacidad_vram'].number} GB de VRAM) · {mostrar_euros(configuracion['precio_gpu'].number)}"
    )
    print(f"Fuente de alimentación: {configuracion['nombre_fuente'].string} · {mostrar_euros(configuracion['precio_fuente'].number)}")
    print(f"Caja: {configuracion['nombre_caja'].string} · {mostrar_euros(configuracion['precio_caja'].number)}")
    print(f"Precio total: {mostrar_euros(configuracion['total'].number)}")
    for componente, capacidad, objetivo, formato, min_ram, min_ssd in (
        ("RAM", configuracion["capacidad_ram"].number, ram_preferida_gb,
         lambda gb: f"{gb} GB", max(ram_minima_gb, ram_preferida_gb), ssd_minimo_gb),
        ("almacenamiento", configuracion["capacidad_ssd"].number, ssd_preferido_gb,
         mostrar_capacidad_ssd, ram_minima_gb, max(ssd_minimo_gb, ssd_preferido_gb)),
    ):
        if not objetivo:
            continue
        if capacidad >= objetivo:
            print(f"La configuración cumple tu preferencia de {componente} ({formato(objetivo)}).")
            continue

        # Comprobar la preferencia como mínimo, conservando el presupuesto y los requisitos.
        alternativa = resolver_configuracion(
            presupuesto, ram_minima_gb=min_ram, ssd_minimo_gb=min_ssd,
            vram_minima_gb=vram_minima_gb,
        )
        print(f"La configuración tiene {formato(capacidad)} de {componente}.")
        if alternativa is None:
            print(
                f"No hay ninguna configuración con al menos {formato(objetivo)} de {componente} "
                f"dentro de tu presupuesto de {mostrar_euros(presupuesto_en_centimos(presupuesto))} "
                "que cumpla el resto de tus requisitos."
            )
        else:
            print(
                f"Hay una alternativa con {formato(objetivo)} o más de {componente} dentro del presupuesto. "
                "La configuración mostrada es la más barata entre las que cumplen "
                "el máximo número de preferencias."
            )


if __name__ == "__main__":
    main()
