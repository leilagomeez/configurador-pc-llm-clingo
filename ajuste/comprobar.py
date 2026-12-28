import json, re, glob
et = {x["id"]: x for x in json.load(open("etiquetas.json"))}
fr = {}
for f in sorted(glob.glob("frases_*.json")):
    fr.update({int(k): v for k, v in json.load(open(f)).items()})
assert sorted(fr) == list(range(1, 421)), "faltan frases"
EV = {"cpu": {"amd": r"\bamd\b|\bryzen\b", "intel": r"\bintel\b|\bcore\s+(?:i[3579]|ultra)\b"},
      "gpu": {"nvidia": r"\bnvidia\b|\bgeforce\b|\b[rg]tx\b", "amd": r"\bamd\b|\bradeon\b", "intel": r"\bintel\b|\barc\b"}}
PAL = {8:"ocho",16:"dieciséis",12:"doce",24:"veinticuatro",32:"treinta y dos",64:"sesenta y cuatro",500:"medio",1000:"tera",1500:"y medio",2000:"dos",4000:"cuatro"}
avisos = 0
for i in range(1, 421):
    t, e = fr[i].lower(), et[i]["etiqueta"]
    p = []
    for campo, k in (("marca_cpu", "cpu"), ("marca_gpu", "gpu")):
        m = e[campo]
        if m and not re.search(EV[k][m], t): p.append(f"{campo}={m} sin evidencia")
    for marca in ("nvidia", "intel"):
        if re.search(EV["gpu" if marca=="nvidia" else "cpu"][marca] if marca=="nvidia" else r"\bintel\b|\bcore\s+i\d", t) and marca not in (e["marca_cpu"], e["marca_gpu"]):
            p.append(f"menciona {marca} sin etiqueta")
    if re.search(r"\bamd\b|ryzen|radeon", t) and "amd" not in (e["marca_cpu"], e["marca_gpu"]): p.append("menciona amd sin etiqueta")
    if re.search(r"\barc\b", t) and e["marca_gpu"] != "intel": p.append("menciona arc")
    for campo in ("ram_min_gb","ram_preferida_gb","ssd_min_gb","ssd_preferido_gb","vram_min_gb","vram_preferida_gb"):
        v = e[campo]
        if v is None: continue
        formas = [str(v), PAL.get(v, "§")]
        if v >= 1000: formas += [str(v//1000) + " t", str(v/1000).replace(".", ",") + " t", "1,5", "tera"]
        if not any(f in t for f in formas): p.append(f"{campo}={v} no aparece")
    b = e["presupuesto_max_eur"]
    if b is not None:
        ent = int(b); s = [str(ent), f"{ent:,}".replace(",", "."), str(ent/1000).replace(".", ",")+"k"]
        if not any(x in t for x in s) and not re.search(r"mil|cientos|ochocientos|seiscientos|setecientos|novecientos|quinientos", t): p.append(f"presupuesto {b} no aparece")
    elif re.search(r"\d+\s*(€|euros|pavos)|euros|pavos", t): p.append("habla de dinero sin presupuesto")
    if p: avisos += 1; print(i, fr[i], "->", "; ".join(p))
print("avisos:", avisos)
