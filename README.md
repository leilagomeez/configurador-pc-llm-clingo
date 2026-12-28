# Configurador de PC con un LLM y Clingo

Trabajo práctico de **Modelos de Razonamiento** (Máster en Inteligencia Artificial, UPM) · Grupo J · Curso 2026-27.

El usuario describe en lenguaje natural el ordenador que quiere («Tengo 1200 € para jugar y prefiero NVIDIA»).
Un modelo de lenguaje local (**Qwen 2.5**, servido con LM Studio) extrae los requisitos de la frase y
**Clingo** (programación lógica con *Answer Set Programming*) elige, de un catálogo de 51 productos reales,
la configuración compatible y óptima. El sistema explica por qué ha elegido cada cosa y, si no hay solución, qué la impide.

```
Frase del usuario ──► Qwen (interpreta) ──► comprobaciones en Python ──► Clingo (razona y optimiza) ──► configuración + explicación
```

- **Qwen solo interpreta**: devuelve 10 campos en un formato JSON fijado (presupuesto, RAM, SSD y VRAM mínimas y preferidas, uso, marca de CPU y de gráfica).
- **Python verifica** la respuesta (formatos, unidades, que las marcas aparezcan en la frase).
- **Clingo decide**: aplica 9 reglas de compatibilidad, los requisitos de cada uso y el presupuesto, y optimiza por prioridades:
  1. cumplir el mayor número de preferencias; 2. máximo rendimiento ponderado según el uso; 3. menor precio.
- **Las explicaciones salen de Clingo**, con consultas adicionales: si una preferencia no se cumple, dice si era imposible o a qué otra preferencia habría que renunciar (versión 4.2); si no hay solución, dice cuánto falta o qué requisito lo impide.

## Estructura del repositorio

| Archivo o carpeta | Qué es |
|---|---|
| `catalogo.xlsx` | Catálogo de 51 productos (precios y especificaciones de PcComponentes y fabricantes, rendimiento de PassMark), con enlace y fecha de cada dato. |
| `generar_catalogo.py` | Valida `catalogo.xlsx` y lo traduce a hechos de Clingo (`catalogo.lp`). |
| `catalogo.lp` | Hechos generados. No se edita a mano: se regenera desde el Excel. |
| `reglas.lp` | Conocimiento: compatibilidad, requisitos por uso, presupuesto y optimización. |
| `consultar_pc.py` | Programa principal: Qwen + comprobaciones + Clingo + explicaciones. |
| `evaluar.py` | Evaluación con un Excel de frases anotadas (interpretación, resultado final, verificador independiente y comparación con Qwen sin Clingo). |
| `escalabilidad.py` | Mide los tiempos de Clingo con catálogos sintéticos de 51 a 2000 piezas (con `--poda`, quitando antes las piezas dominadas). |
| `podar.py` | Poda de piezas dominadas: quita las piezas que nunca pueden formar parte del óptimo. No cambia el resultado. |
| `verificar_poda.py` | Comprueba con peticiones aleatorias que la poda da el mismo óptimo que sin poda. |
| `ajuste/` | Ajuste (LoRA) de Qwen 2.5 3B: 420 frases sintéticas de entrenamiento, scripts que las generan y comprueban, y el cuaderno de Kaggle. |
| `frases_desarrollo.xlsx` | 51 frases anotadas para desarrollar y ajustar el sistema. |
| `frases_test.xlsx` | Test A: 45 frases (generadas con IA), usadas solo en la evaluación final. |
| `frases_test_b.xlsx` | Test B: 30 frases más coloquiales, usadas solo en la evaluación final. |
| `resultados/` | Informes de todas las evaluaciones y `resultados_consolidados.xlsx` (resumen, gráficas y escalabilidad). |
| `v1/` … `v4.1/` | Copia completa de cada versión del sistema, ejecutable por separado. La raíz contiene la versión 4.2. |
| `archivo/` | Material descartado que se conserva como registro (primer test, anterior al cambio de diseño). |

## Instalación (Windows, PowerShell)

1. Python 3.10 o superior y este repositorio descargado.
2. Crear el entorno e instalar las librerías:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Instalar [LM Studio](https://lmstudio.ai), descargar **Qwen2.5-3B-Instruct** (y, opcionalmente, **Qwen2.5-7B-Instruct**) y arrancar el servidor local en el puerto 1234. Desde la terminal:
   ```powershell
   lms server start
   lms load qwen2.5-3b-instruct --context-length 8192
   ```
   El contexto de 8192 tokens solo hace falta para `evaluar.py` (la comparación sin Clingo envía el catálogo entero).

## Uso

```powershell
# Generar los hechos del catálogo (cada vez que cambie catalogo.xlsx)
.\.venv\Scripts\python.exe .\generar_catalogo.py

# Configurar un PC a partir de una frase
.\.venv\Scripts\python.exe .\consultar_pc.py --llm --texto "Tengo 1200 € para jugar y prefiero NVIDIA"

# Sin LM Studio: introducir los datos a mano (solo Clingo)
.\.venv\Scripts\python.exe .\consultar_pc.py

# Evaluar (por defecto, frases de desarrollo y modelo 3B)
.\.venv\Scripts\python.exe .\evaluar.py
.\.venv\Scripts\python.exe .\evaluar.py --frases frases_test.xlsx --modelo qwen2.5-7b-instruct

# Escalabilidad de Clingo (no necesita LM Studio; unos 20-30 minutos; con poda, unos minutos)
.\.venv\Scripts\python.exe .\escalabilidad.py
.\.venv\Scripts\python.exe .\escalabilidad.py --poda
.\.venv\Scripts\python.exe .\verificar_poda.py
```

### Modelo ajustado

El cuaderno `ajuste/ajuste_qwen_kaggle.ipynb` entrena Qwen 2.5 3B con LoRA en una GPU gratuita de Kaggle (unos 25 minutos) a partir de `ajuste/entrenamiento.jsonl` y lo exporta a GGUF (Q4_K_M). El archivo resultante (unos 2 GB) no está en el repositorio: se copia en la carpeta de modelos de LM Studio y se evalúa con `--modelo qwen25-3b-configurador`.
### Interfaz gráfica

Con LM Studio en marcha, doble clic en `Abrir_configurador.bat` (o `.\.venv\Scripts\python.exe .\app_web.py`). Se abre en el navegador en `http://127.0.0.1:8765`. El modelo se elige en el desplegable de arriba a la derecha.

## Metodología de evaluación

- **Desarrollo y test separados.** El sistema se ajustó solo con las frases de desarrollo y se congeló (versión 4.1) antes de ejecutar los tests. La versión 4.2 solo cambia el texto de las explicaciones y no afecta a ningún resultado.
- **Modelo ajustado.** Entrenado con frases sintéticas independientes de los tres conjuntos; se evaluó una sola vez con cada uno.
- **Verificador independiente.** `evaluar.py` lee `catalogo.xlsx` sin pasar por Clingo, comprueba todas las reglas y busca el óptimo probando todas las combinaciones.
- **Línea base.** Qwen recibe la frase, el catálogo y las reglas, y elige las piezas sin Clingo.
- Se mide la interpretación **sin y con** las correcciones en Python, el **resultado final** y los tiempos. Los intervalos de confianza (Wilson, 95 %) están en `resultados/resultados_consolidados.xlsx`.

## Resultados principales

| Conjunto | Modelo | Interpretación correcta | Resultado final correcto* | Qwen sin Clingo: configuraciones válidas |
|---|---|---|---|---|
| Test A (45 frases) | Qwen 3B | 78 % | 93 % | 2 % |
| Test A (45 frases) | Qwen 3B ajustado | **93 %** | **100 %** | — |
| Test A (45 frases) | Qwen 7B | 89 % | 98 % | 2 % |
| Test B (30 frases) | Qwen 3B | 47 % | 67 % | 10 % |
| Test B (30 frases) | Qwen 3B ajustado | **67 %** | **86 %** | — |
| Test B (30 frases) | Qwen 7B | 50 % | 81 % | 10 % |

\* Frases con presupuesto. En todas las evaluaciones, **Clingo dio el 100 % de configuraciones válidas y óptimas** según el verificador, en milisegundos.

- Sin Clingo, el LLM casi nunca propone una configuración que cumpla todas las reglas (incompatibilidad de RAM y placa, presupuesto superado, socket distinto…).
- El cuello de botella es la **interpretación**, sobre todo distinguir requisitos de preferencias en frases coloquiales.
- **Ajuste con LoRA:** el 3B ajustado interpreta mejor que el original (significativo en el test A, McNemar p = 0,016) e iguala al 7B con la mitad de tiempo (unos 3 s por frase).
- **Escalabilidad:** sin poda, hasta 500 piezas Clingo demuestra el óptimo en 0,14 s de mediana, pero con 2000 piezas solo lo consigue en 4 de 15 ejecuciones en 60 s. Con la poda de piezas dominadas, lo demuestra en las 15 en torno a 1 s (poda incluida).

## Limitaciones

- Modelo de compatibilidad simplificado (no considera altura del disipador, BIOS, ranuras…).
- Los usos son tres categorías fijas (juegos, edición, ofimática); otros usos no se representan.
- Test pequeños (45 y 30 frases), generados con IA: varias diferencias entre modelos no son estadísticamente concluyentes.
- La mejora de la poda se midió con catálogos sintéticos, que tienen más piezas dominadas que uno real (80 % frente a 20 %).
- Los precios del catálogo son de diciembre de 2026 y cambian con el tiempo.

## Autores

- Leila Gómez Vallejo
- Hugo Aguilar Sánchez
