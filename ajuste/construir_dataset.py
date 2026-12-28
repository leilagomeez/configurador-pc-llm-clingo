"""Construye el conjunto de entrenamiento (formato de chat) para ajustar Qwen con LoRA.
Usa exactamente las mismas instrucciones que consultar_pc.py, para que el modelo ajustado reciba lo mismo en uso real."""
import glob, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # consultar_pc.py está en la carpeta Practica
from consultar_pc import INSTRUCCIONES_LLM
ORDEN = ["presupuesto_max_eur","ram_min_gb","ram_preferida_gb","ssd_min_gb","ssd_preferido_gb",
         "vram_min_gb","vram_preferida_gb","uso","marca_cpu","marca_gpu"]
et = {x["id"]: x["etiqueta"] for x in json.load(open("etiquetas.json"))}
fr = {}
for f in sorted(glob.glob("frases_*.json")):
    fr.update({int(k): v for k, v in json.load(open(f)).items()})
with open("entrenamiento.jsonl", "w", encoding="utf-8") as salida:
    for i in sorted(fr):
        respuesta = json.dumps({k: et[i][k] for k in ORDEN}, ensure_ascii=False, separators=(",", ":"))
        salida.write(json.dumps({"id": i, "messages": [
            {"role": "system", "content": INSTRUCCIONES_LLM},
            {"role": "user", "content": fr[i]},
            {"role": "assistant", "content": respuesta}]}, ensure_ascii=False) + "\n")
print(len(fr), "ejemplos")
