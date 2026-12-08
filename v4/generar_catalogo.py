"""Convierte catalogo.xlsx en catalogo.lp, el archivo de hechos que usa Clingo.

Uso (en la carpeta del proyecto):
  .\\.venv\\Scripts\\python.exe .\\generar_catalogo.py

Los precios se pasan a céntimos. Las puntuaciones de PassMark se escalan de 0 a 1000:
las CPU respecto a la mejor CPU del catálogo y las gráficas (dedicadas e integradas)
respecto a la mejor gráfica, para que los pesos del objetivo sean comparables.
"""

import re
import sys
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from openpyxl import load_workbook

CARPETA = Path(__file__).resolve().parent
ENTRADA = CARPETA / "catalogo.xlsx"
SALIDA = CARPETA / "catalogo.lp"
ESCALA = 1000

errores = []


def filas(libro, hoja):
    if hoja not in libro.sheetnames:
        raise SystemExit(f"Falta la hoja «{hoja}» en {ENTRADA.name}.")
    ws = libro[hoja]
    cabecera = [c.value for c in ws[1]]
    resultado = []
    for numero, valores in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not valores or valores[0] in (None, ""):
            continue
        fila = dict(zip(cabecera, valores))
        fila["_fila"] = f"{hoja}!{numero}"
        resultado.append(fila)
    return resultado


def texto(fila, columna):
    valor = fila.get(columna)
    return "" if valor is None else str(valor).strip()


def atomo(fila, columna, permitidos=None):
    valor = texto(fila, columna).lower()
    if not re.fullmatch(r"[a-z][a-z0-9_]*", valor):
        errores.append(f"{fila['_fila']}: «{columna}» debe ser un identificador en minúsculas (valor: «{valor}»).")
        return "error"
    if permitidos and valor not in permitidos:
        errores.append(f"{fila['_fila']}: «{columna}» debe ser uno de {sorted(permitidos)} (valor: «{valor}»).")
    return valor


def si_no(fila, columna):
    valor = texto(fila, columna).lower()
    if valor in ("sí", "si"):
        return True
    if valor == "no":
        return False
    errores.append(f"{fila['_fila']}: «{columna}» debe ser «sí» o «no» (valor: «{valor}»).")
    return False


def entero(fila, columna, obligatorio=True):
    valor = fila.get(columna)
    if valor in (None, "", "—", "-"):
        if obligatorio:
            errores.append(f"{fila['_fila']}: falta «{columna}».")
        return None
    try:
        numero = Decimal(str(valor).replace(",", "."))
    except Exception:
        errores.append(f"{fila['_fila']}: «{columna}» no es un número (valor: «{valor}»).")
        return None
    return int(numero.to_integral_value(rounding=ROUND_HALF_UP))


def centimos(fila):
    valor = fila.get("Precio (€)")
    try:
        importe = Decimal(str(valor).replace("€", "").replace(" ", "").replace(",", "."))
    except Exception:
        errores.append(f"{fila['_fila']}: el precio no es un número (valor: «{valor}»).")
        return 0
    return int((importe * 100).to_integral_value(rounding=ROUND_HALF_UP))


def fecha(fila):
    valor = fila.get("Fecha precio")
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    return texto(fila, "Fecha precio") or "sin fecha"


def cadena(valor):
    return '"' + str(valor).replace("\\", "\\\\").replace('"', '\\"') + '"'


def escalar(valor, maximo):
    return int((Decimal(valor) * ESCALA / Decimal(maximo)).to_integral_value(rounding=ROUND_HALF_UP))


def main():
    if not ENTRADA.exists():
        raise SystemExit(f"No encuentro {ENTRADA.name} en la carpeta del proyecto.")
    libro = load_workbook(ENTRADA, data_only=True)
    cpu, placa, ram, ssd = (filas(libro, h) for h in ("CPU", "Placa", "RAM", "SSD"))
    gpu, fuente, caja = (filas(libro, h) for h in ("Gráfica", "Fuente", "Caja"))

    ids = [texto(f, "ID") for f in cpu + placa + ram + ssd + gpu + fuente + caja]
    repetidos = sorted({i for i in ids if ids.count(i) > 1})
    if repetidos:
        errores.append(f"ID repetidos: {', '.join(repetidos)}.")

    max_cpu = max((entero(f, "CPU Mark (PassMark)") or 0) for f in cpu) or 1
    puntos_graficos = [entero(f, "G3D Mark (PassMark)") or 0 for f in gpu]
    puntos_graficos += [entero(f, "G3D Mark gráficos integrados (PassMark)", obligatorio=False) or 0 for f in cpu]
    max_gpu = max(puntos_graficos) or 1

    lineas = [
        "% Catálogo generado automáticamente por generar_catalogo.py a partir de catalogo.xlsx.",
        "% No lo edites a mano: cambia el Excel y vuelve a ejecutar el script.",
        f"% Puntuaciones PassMark escaladas de 0 a {ESCALA}: CPU respecto a {max_cpu} (CPU Mark),",
        f"% gráficos respecto a {max_gpu} (G3D Mark). Precios en céntimos de euro, sin envío.",
        "",
    ]

    def cabecera(fila):
        lineas.append(f"% {texto(fila, 'Nombre')} | {texto(fila, 'Referencia')} | {fecha(fila)} | {texto(fila, 'Enlace PcComponentes')}")

    def comunes(tipo, i, fila):
        lineas.append(f"{tipo}({i}).")
        lineas.append(f"nombre({i}, {cadena(texto(fila, 'Nombre'))}).")
        lineas.append(f"precio({i}, {centimos(fila)}).")

    lineas.append("% ---------- CPU ----------")
    for f in cpu:
        i = atomo(f, "ID")
        cabecera(f); comunes("cpu", i, f)
        lineas.append(f"cpu_marca({i}, {atomo(f, 'Marca', {'amd', 'intel'})}).")
        lineas.append(f"cpu_socket({i}, {atomo(f, 'Socket')}).")
        lineas.append(f"cpu_puntos({i}, {escalar(entero(f, 'CPU Mark (PassMark)') or 0, max_cpu)}).")
        if not si_no(f, "Disipador incluido"):
            errores.append(f"{f['_fila']}: todas las CPU deben incluir disipador.")
        if si_no(f, "Gráficos integrados"):
            lineas.append(f"cpu_igpu({i}).")
            lineas.append(f"cpu_igpu_puntos({i}, {escalar(entero(f, 'G3D Mark gráficos integrados (PassMark)') or 0, max_gpu)}).")

    lineas.append("\n% ---------- Placas ----------")
    for f in placa:
        i = atomo(f, "ID")
        cabecera(f); comunes("placa", i, f)
        lineas.append(f"placa_socket({i}, {atomo(f, 'Socket')}).")
        lineas.append(f"placa_ram({i}, {atomo(f, 'Tipo de RAM', {'ddr4', 'ddr5'})}).")
        lineas.append(f"placa_formato({i}, {atomo(f, 'Formato', {'atx', 'micro_atx', 'mini_itx'})}).")
        if si_no(f, "Admite SSD SATA"):
            lineas.append(f"placa_ssd({i}, sata).")
        if si_no(f, "Admite SSD NVMe"):
            lineas.append(f"placa_ssd({i}, nvme).")

    lineas.append("\n% ---------- RAM ----------")
    for f in ram:
        i = atomo(f, "ID")
        cabecera(f); comunes("ram", i, f)
        lineas.append(f"ram_tipo({i}, {atomo(f, 'Tipo', {'ddr4', 'ddr5'})}).")
        lineas.append(f"ram_gb({i}, {entero(f, 'Capacidad (GB)')}).")

    lineas.append("\n% ---------- SSD ----------")
    for f in ssd:
        i = atomo(f, "ID")
        cabecera(f); comunes("ssd", i, f)
        lineas.append(f"ssd_interfaz({i}, {atomo(f, 'Interfaz', {'sata', 'nvme'})}).")
        lineas.append(f"ssd_gb({i}, {entero(f, 'Capacidad (GB)')}).")

    lineas.append("\n% ---------- Gráficas ----------")
    for f in gpu:
        i = atomo(f, "ID")
        cabecera(f); comunes("gpu", i, f)
        lineas.append(f"gpu_marca({i}, {atomo(f, 'Marca', {'nvidia', 'amd', 'intel'})}).")
        lineas.append(f"gpu_vram({i}, {entero(f, 'VRAM (GB)')}).")
        lineas.append(f"gpu_longitud({i}, {entero(f, 'Longitud (mm)')}).")
        lineas.append(f"gpu_fuente_w({i}, {entero(f, 'Fuente recomendada (W)')}).")
        lineas.append(f"gpu_conector({i}, {atomo(f, 'Conector', {'pcie_8', 'pcie_16'})}).")
        lineas.append(f"gpu_puntos({i}, {escalar(entero(f, 'G3D Mark (PassMark)') or 0, max_gpu)}).")

    lineas.append("\n% ---------- Fuentes ----------")
    for f in fuente:
        i = atomo(f, "ID")
        cabecera(f); comunes("fuente", i, f)
        lineas.append(f"fuente_w({i}, {entero(f, 'Potencia (W)')}).")
        lineas.append(f"fuente_formato({i}, {atomo(f, 'Formato', {'atx', 'sfx'})}).")
        lineas.append(f"fuente_longitud({i}, {entero(f, 'Longitud (mm)')}).")
        if si_no(f, "Conector 8 pines (pcie_8)"):
            lineas.append(f"fuente_conector({i}, pcie_8).")
        if si_no(f, "Conector 16 pines (pcie_16)"):
            lineas.append(f"fuente_conector({i}, pcie_16).")

    lineas.append("\n% ---------- Cajas ----------")
    for f in caja:
        i = atomo(f, "ID")
        cabecera(f); comunes("caja", i, f)
        for columna, formato in (("Admite placa ATX", "atx"), ("Admite placa micro-ATX", "micro_atx"),
                                 ("Admite placa mini-ITX", "mini_itx")):
            if si_no(f, columna):
                lineas.append(f"caja_placa({i}, {formato}).")
        for columna, formato in (("Admite fuente ATX", "atx"), ("Admite fuente SFX", "sfx")):
            if si_no(f, columna):
                lineas.append(f"caja_fuente({i}, {formato}).")
        lineas.append(f"caja_max_gpu({i}, {entero(f, 'Longitud máx. gráfica (mm)')}).")
        lineas.append(f"caja_max_fuente({i}, {entero(f, 'Longitud máx. fuente (mm)')}).")

    if errores:
        print("No se ha generado catalogo.lp. Corrige estos datos en el Excel:")
        for error in errores:
            print("  -", error)
        sys.exit(1)

    SALIDA.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    total = len(cpu) + len(placa) + len(ram) + len(ssd) + len(gpu) + len(fuente) + len(caja)
    print(f"catalogo.lp generado con {total} productos "
          f"(CPU {len(cpu)}, placas {len(placa)}, RAM {len(ram)}, SSD {len(ssd)}, "
          f"gráficas {len(gpu)}, fuentes {len(fuente)}, cajas {len(caja)}).")


if __name__ == "__main__":
    main()
