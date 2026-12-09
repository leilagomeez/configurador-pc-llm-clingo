"use strict";

const form = document.querySelector("#busqueda");
const consulta = document.querySelector("#consulta");
const ejemplos = document.querySelector("#ejemplos");
const extra = document.querySelector("#presupuesto-extra");
const presupuesto = document.querySelector("#presupuesto");
const resultado = document.querySelector("#resultado");
const aviso = document.querySelector("#aviso");
const enviarTexto = document.querySelector("#enviar-texto");
const selectorModelo = document.querySelector("#modelo");
const moneda = new Intl.NumberFormat("es-ES", { style: "currency", currency: "EUR", useGrouping: "always" });

async function cargarModelos() {
  try {
    const respuesta = await fetch("/api/modelos");
    const datos = await respuesta.json();
    const lista = datos.modelos.length ? datos.modelos : [{ id: datos.actual, cargado: null }];
    if (!lista.some((m) => m.id === datos.actual)) lista.unshift({ id: datos.actual, cargado: null });
    selectorModelo.replaceChildren(...lista.map((m) => {
      const opcion = elemento("option", m.cargado === false ? `${m.id} (no cargado)` : m.id);
      opcion.value = m.id;
      opcion.selected = m.id === datos.actual;
      return opcion;
    }));
  } catch {
    /* sin conexión con la interfaz: se queda el modelo por defecto */
  }
}

function segundos(valor) {
  return valor.toLocaleString("es-ES", { maximumFractionDigits: 3 });
}

function euros(centimos) {
  return moneda.format(centimos / 100);
}

function elemento(etiqueta, texto, clase) {
  const nodo = document.createElement(etiqueta);
  if (texto) nodo.textContent = texto;
  if (clase) nodo.className = clase;
  return nodo;
}

function componente(pieza) {
  const fila = elemento("li");
  const descripcion = elemento("div");
  descripcion.append(
    elemento("p", pieza.categoria, "comp-tipo"),
    elemento("p", pieza.nombre, "comp-nombre"),
  );
  if (pieza.detalle) descripcion.append(elemento("p", pieza.detalle, "meta"));
  const compra = elemento("div", "", "comp-precio");
  compra.append(elemento("strong", euros(pieza.precio)));
  if (pieza.enlace) {
    const enlace = elemento("a", "Ver en tienda ↗");
    enlace.href = pieza.enlace;
    enlace.target = "_blank";
    enlace.rel = "noopener noreferrer";
    enlace.setAttribute("aria-label", `Ver ${pieza.nombre} en PcComponentes (nueva pestaña)`);
    if (pieza.fecha) enlace.title = `Precio registrado el ${pieza.fecha}`;
    compra.append(enlace);
  }
  fila.append(descripcion, compra);
  return fila;
}

function lista(frases) {
  const items = elemento("ul");
  for (const frase of frases) items.append(elemento("li", frase));
  return items;
}

function mostrar(datos) {
  const encontrada = datos.estado === "configuración";
  const titulo = elemento("h2", encontrada ? "Tu configuración" : "No se encontró una configuración");
  titulo.id = "resultado-titulo";
  titulo.tabIndex = -1;
  const cabecera = elemento("div", "", "result-head");
  cabecera.append(titulo);
  resultado.replaceChildren(cabecera);
  if (encontrada) {
    const total = elemento("div", "", "total");
    total.append(elemento("p", "Total del catálogo"), elemento("strong", euros(datos.total)),
      elemento("p", `Presupuesto: ${euros(datos.presupuesto)}`));
    cabecera.append(total);
    const piezas = elemento("ul", "", "piezas");
    for (const pieza of datos.piezas) piezas.append(componente(pieza));
    resultado.append(piezas);
  }
  const explicacion = elemento("div", "", "result-block");
  const tiempos = elemento("p", `Modelo: ${datos.modelo} · Qwen: ${segundos(datos.segundos_qwen)} s · Clingo: ${segundos(datos.segundos_clingo)} s`, "tiempos");
  explicacion.append(elemento("h3", encontrada ? "Por qué esta configuración" : "Qué limita la búsqueda"), lista(datos.explicacion));
  const interpretacion = elemento("details", "", "result-block");
  interpretacion.append(elemento("summary", "Cómo se interpretó tu búsqueda"), lista(datos.interpretacion));
  resultado.append(explicacion, interpretacion, tiempos);
  resultado.hidden = false;
  titulo.focus({ preventScroll: true });
  const reducirMovimiento = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  resultado.scrollIntoView({ behavior: reducirMovimiento ? "auto" : "smooth", block: "start" });
}

function cancelarPresupuesto() {
  extra.hidden = true;
  presupuesto.required = false;
  presupuesto.value = "";
  aviso.textContent = "";
}

ejemplos.addEventListener("click", (evento) => {
  const frase = evento.target.closest("[data-frase]")?.dataset.frase;
  if (!frase) return;
  consulta.value = frase;
  cancelarPresupuesto();
  consulta.focus();
});

consulta.addEventListener("input", cancelarPresupuesto);
selectorModelo.addEventListener("change", cancelarPresupuesto);
cargarModelos();
consulta.addEventListener("keydown", (evento) => {
  if (evento.key === "Enter" && !evento.shiftKey && !evento.isComposing) {
    evento.preventDefault();
    form.requestSubmit();
  }
});

form.addEventListener("submit", async (evento) => {
  evento.preventDefault();
  const texto = consulta.value.trim();
  if (!texto || form.getAttribute("aria-busy") === "true") return;
  const entrada = { texto, modelo: selectorModelo.value || undefined };
  if (!extra.hidden) entrada.presupuesto = presupuesto.value.trim();

  const controles = form.querySelectorAll("button, textarea, input");
  controles.forEach((control) => { control.disabled = true; });
  form.setAttribute("aria-busy", "true");
  enviarTexto.textContent = "Buscando…";
  aviso.classList.remove("error");
  aviso.textContent = "Interpretando tu búsqueda y comprobando compatibilidad…";
  resultado.hidden = true;

  let pedirPresupuesto = false;
  try {
    const respuesta = await fetch("/api/configurar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(entrada),
    });
    const datos = await respuesta.json();
    if (!respuesta.ok) throw new Error(datos.error || "La búsqueda no se pudo completar.");
    aviso.textContent = "";
    if (datos.estado === "pide presupuesto") {
      extra.hidden = false;
      presupuesto.required = true;
      pedirPresupuesto = true;
    } else {
      cancelarPresupuesto();
      mostrar(datos);
    }
  } catch (error) {
    aviso.classList.add("error");
    aviso.textContent = error instanceof TypeError
      ? "Se perdió la conexión con el configurador local. Comprueba que sigue abierto."
      : error.message;
  } finally {
    controles.forEach((control) => { control.disabled = false; });
    form.removeAttribute("aria-busy");
    enviarTexto.textContent = "Buscar configuración";
    if (pedirPresupuesto) presupuesto.focus();
  }
});
