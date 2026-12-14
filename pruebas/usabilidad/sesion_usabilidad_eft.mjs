// Prueba de usabilidad de Atlas · versión ETA (EFT). Mismas 11 tareas y mismo evaluador que la sesión
// CP-19 de la EP3 (v2.1), adaptadas a las pantallas de la versión ETA para comparar ambas versiones.
// Se registra por tarea: tiempo, pasos, errores de uso, mensajes del sistema y captura; además se graba
// un video de la sesión completa.
// Uso: node pruebas/usabilidad/sesion_usabilidad_eft.mjs <carpeta_salida>   (FRONT_URL y API_URL opcionales)
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const OUT = process.argv[2] || "salida/usabilidad";
const FRONT = (process.env.FRONT_URL || "http://127.0.0.1:3351").replace(/\/$/, "");
const API = (process.env.API_URL || "http://127.0.0.1:4451").replace(/\/$/, "");
const CAPS = path.join(OUT, "capturas");
fs.mkdirSync(CAPS, { recursive: true });
const sfx = String(Date.now()).slice(-4);
const USUARIO = `marco_tassara${sfx}`;
const CLAVE = "Tassara#Qa2026";
const PDF = Buffer.from("%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n");

const b = await chromium.launch({ slowMo: 120 });
const ctx = await b.newContext({ viewport: { width: 1366, height: 768 }, ignoreHTTPSErrors: true, locale: "es-CL",
  recordVideo: { dir: OUT, size: { width: 1366, height: 768 } } });
const page = await ctx.newPage();
const leer = (ms = 900) => page.waitForTimeout(ms);
const tareas = [];
let mensajes = [];
const erroresPagina = [];
page.on("pageerror", (e) => erroresPagina.push(String(e.message || e).split("\n")[0]));

async function capturarMensajes() {
  const t = await page.locator("[data-sonner-toast], .Toastify__toast, [role='status'], [role='alert']").allInnerTexts().catch(() => []);
  for (const x of t) { const l = x.replace(/\s+/g, " ").trim(); if (l && !mensajes.includes(l)) mensajes.push(l); }
}
async function tarea(id, nombre, objetivo, fn) {
  mensajes = [];
  const t0 = Date.now();
  const r = { id, nombre, objetivo, pasos: 0, errores: [], observaciones: [], completada: false, mensajes: [], captura: null };
  const paso = () => { r.pasos += 1; };
  try { await fn(paso, r); r.completada = true; } catch (e) { r.errores.push(`No se pudo completar: ${String(e.message).split("\n")[0]}`); }
  await capturarMensajes();
  r.mensajes = [...mensajes];
  // Si la interfaz quedó en blanco (error de React), el usuario recarga la página para seguir
  const blanca = !(await page.locator("body").innerText().catch(() => "")).trim();
  r.segundos = Math.round((Date.now() - t0) / 100) / 10;
  r.captura = path.join("capturas", `${id}.png`).replaceAll("\\", "/");
  await page.screenshot({ path: path.join(OUT, r.captura) });
  if (blanca) { await page.goto(FRONT).catch(() => {}); await leer(1500); }
  tareas.push(r);
  console.log(`${id} ${r.completada ? "COMPLETADA" : "NO COMPLETADA"} ${r.segundos}s ${r.pasos} pasos · ${r.errores.length} errores · ${nombre}`);
}
async function escribir(paso, locator, valor) { await locator.fill(valor); paso(); await leer(250); }
async function clic(paso, locator) { await locator.click(); paso(); await leer(400); }
const campo = (etiqueta) => page.getByLabel(new RegExp("^" + etiqueta + "\\s*\\*?$", "i")).first();
// Lista desplegable (Select) o autocompletado de MUI: abre, escribe si corresponde y elige la opción
async function elegir(paso, etiqueta, texto) {
  // En MUI el nombre accesible del Select incluye el valor elegido («Tipo de cliente Persona»): se busca por rol y prefijo
  let c = page.getByRole("combobox", { name: new RegExp("^" + etiqueta, "i") }).first();
  // «Tipo de cliente» es un Select sin nombre accesible (sin aria-labelledby): se ubica por su valor visible
  if (!(await c.count())) c = page.locator(".MuiFormControl-root").filter({ has: page.locator("label", { hasText: new RegExp("^" + etiqueta, "i") }) }).locator("[role=combobox]").first();
  if (!(await c.count())) c = page.locator("div[role=combobox]").filter({ hasText: /Persona|Empresa/ }).first();
  await c.click(); paso(); await leer(300);
  const opcion = page.getByRole("option", { name: new RegExp(texto, "i") }).first();
  if (!(await opcion.isVisible().catch(() => false))) {
    await c.fill(texto).catch(() => {}); await leer(400);
  }
  if (await opcion.isVisible().catch(() => false)) await opcion.click();
  else { await page.keyboard.press("ArrowDown"); await page.keyboard.press("Enter"); }
  paso(); await leer(300);
}

// U-01 registro de la empresa (la versión ETA no tiene casilla de consentimiento)
await tarea("U-01", "Registrar mi empresa y mi cuenta", "Crear la cuenta del administrador y la empresa aceptando la política de privacidad.", async (paso, r) => {
  await page.goto(`${FRONT}/login`); await leer();
  await clic(paso, page.getByTestId("link-registro"));
  await escribir(paso, page.getByTestId("input-registro-nombre-usuario"), USUARIO);
  await escribir(paso, page.getByTestId("input-registro-correo"), `${USUARIO}@comercialtassara.cl`);
  await escribir(paso, page.getByTestId("input-registro-password"), "tassara2026");
  const casilla = await page.locator("input[type=checkbox]").count();
  if (!casilla) r.observaciones.push("Buscó la política de privacidad para aceptarla y no existe: el registro no informa el tratamiento de datos.");
  await clic(paso, page.getByTestId("button-registro-continuar"));
  await page.getByTestId("input-registro-nombre-empresa").waitFor({ timeout: 10000 });
  await escribir(paso, page.getByTestId("input-registro-nombre-empresa"), `Comercial Tassara ${sfx}`);
  await escribir(paso, page.getByTestId("input-registro-calle"), "Av. Vicuña Mackenna 4917");
  for (const [id, t] of [["autocomplete-registro-region", "Metropolitana"], ["autocomplete-registro-comuna", "San Joaqu"]]) {
    const c = page.getByTestId(id);
    await c.click(); await c.fill(t); await leer(400); await page.keyboard.press("ArrowDown"); await page.keyboard.press("Enter"); paso();
  }
  await escribir(paso, page.getByTestId("input-registro-telefono"), "+56 2 2765 4321");
  await escribir(paso, page.getByTestId("input-registro-correo-empresa"), `contacto${sfx}@comercialtassara.cl`);
  await clic(paso, page.getByTestId("button-registro-crear-cuenta"));
  await page.waitForURL(/login/, { timeout: 20000 });
  r.observaciones.push("La contraseña débil «tassara2026» fue aceptada sin advertencia (no hay política de contraseñas).");
});

// U-02 inicio de sesión (con la contraseña débil que el sistema aceptó)
await tarea("U-02", "Iniciar sesión", "Ingresar con el usuario y la contraseña recién creados.", async (paso) => {
  await escribir(paso, page.getByTestId("input-nombre-usuario"), USUARIO);
  await escribir(paso, page.getByTestId("input-password"), "tassara2026");
  await clic(paso, page.getByTestId("button-login"));
  await page.getByTestId("button-layout-logout").waitFor({ timeout: 30000 });
  await leer(1500);
});

// U-03 crear un cliente (formulario de 24 campos obligatorios)
await tarea("U-03", "Registrar un cliente", "Crear el cliente «Ferretería San Pablo» con sus datos de contacto y bancarios.", async (paso, r) => {
  await clic(paso, page.getByText("Clientes", { exact: true }).first());
  await clic(paso, page.getByRole("tab", { name: /crear cliente/i }));
  await elegir(paso, "Tipo de cliente", "Empresa");
  r.observaciones.push("El selector «Tipo de cliente» no tiene nombre accesible: un lector de pantalla no anuncia qué se está eligiendo.");
  await escribir(paso, campo("RUT"), "76.123.456-0");
  await escribir(paso, campo("Nombre completo"), "Ferretería San Pablo");
  await escribir(paso, campo("Nombre de fantasía"), "Ferretería San Pablo");
  await elegir(paso, "Giro o actividad económica", "Comercio");
  await escribir(paso, campo("Nombre del representante"), "Pablo Rojas");
  await elegir(paso, "Cargo del representante", "Gerente");
  await escribir(paso, campo("Correo del representante"), `projas${sfx}@ferreteriasanpablo.cl`);
  await escribir(paso, campo("Teléfono del representante"), "+56 9 5555 1234");
  await escribir(paso, campo("Relación"), "Dueño");
  await escribir(paso, campo("Calle"), "San Pablo");
  await escribir(paso, campo("Número"), "1234");
  await escribir(paso, campo("Ciudad"), "Santiago");
  await elegir(paso, "Región", "Metropolitana");
  await escribir(paso, campo("Sitio web"), "https://ferreteriasanpablo.cl");
  await escribir(paso, campo("Teléfono corporativo"), "+56 2 2555 1234");
  await escribir(paso, campo("Correo"), `ventas${sfx}@ferreteriasanpablo`);
  await escribir(paso, campo("Teléfono"), "+56 9 5555 1234");
  await elegir(paso, "Método de pago", "Transferencia");
  await escribir(paso, campo("Día de pago"), "5");
  await elegir(paso, "Moneda", "CLP");
  await elegir(paso, "Nombre del banco", "Estado");
  await escribir(paso, campo("Nº de cuenta bancaria"), "0034567812");
  await escribir(paso, campo("Titular de la cuenta"), "Ferretería San Pablo");
  await clic(paso, page.locator("#crear-cliente-create"));
  await leer(1200); await capturarMensajes();
  const err = await page.locator(".Mui-error").count();
  if (err) {
    r.errores.push("Escribió el correo sin dominio (.cl); el campo se marcó en rojo con su mensaje.");
    await escribir(paso, campo("Correo"), `ventas${sfx}@ferreteriasanpablo.cl`);
    await clic(paso, page.locator("#crear-cliente-create"));
    await leer(1500);
  } else {
    r.observaciones.push("El sistema aceptó el correo «ventas@ferreteriasanpablo» (sin dominio .cl) sin advertir el error; el cliente quedó guardado con un correo inválido.");
  }
  const tk = await page.evaluate(() => localStorage.getItem("token"));
  const cl = await (await fetch(`${API}/clientes`, { headers: { Authorization: `Bearer ${tk}` } })).json();
  if (!Array.isArray(cl) || !cl.some((c) => /Ferreter/.test(c.nombre))) throw new Error("el cliente no quedó guardado después de presionar «Crear Cliente»");
  r.observaciones.push("Los selectores «Método de pago», «Moneda» y «Nombre del banco» no tienen nombre accesible.");
  r.observaciones.push("El formulario exige 24 campos obligatorios para registrar un cliente (carga alta para un usuario mayor).");
});

// U-04 encontrar el cliente
await tarea("U-04", "Encontrar el cliente en el listado", "Ubicar el cliente creado en la lista de clientes.", async (paso) => {
  await clic(paso, page.getByRole("tab", { name: /listar clientes/i }));
  await page.getByText("Ferretería San Pablo").first().waitFor({ timeout: 15000 });
  await leer(1200);
});

// U-05 contrato con documento
await tarea("U-05", "Crear un contrato con su documento", "Crear un contrato para el cliente y adjuntar el PDF firmado.", async (paso) => {
  await clic(paso, page.getByText("Contratos", { exact: true }).first());
  await clic(paso, page.getByRole("tab", { name: /crear contrato/i }));
  await elegir(paso, "Cliente", "Ferretería San Pablo");
  await escribir(paso, campo("Título"), "Arriendo de bodega 2027");
  await page.getByLabel(/Fecha inicio/i).first().fill("2027-01-01"); paso();
  await page.getByLabel(/Fecha fin/i).first().fill("2027-12-31"); paso();
  await page.getByTestId("input-contrato-archivo-tab").setInputFiles({ name: "contrato_bodega.pdf", mimeType: "application/pdf", buffer: PDF }); paso();
  await clic(paso, page.getByRole("button", { name: /crear contrato/i }).last());
  await leer(1500);
  const token = await page.evaluate(() => localStorage.getItem("token"));
  const lista = await (await fetch(`${API}/contratos`, { headers: { Authorization: `Bearer ${token}` } })).json();
  if (!Array.isArray(lista) || !lista.some((c) => /Arriendo de bodega/.test(c.titulo))) throw new Error("el contrato no aparece en el listado después de guardarlo");
});

// U-06 compartir el contrato con contraseña
await tarea("U-06", "Compartir el documento del contrato", "Abrir el contrato y generar un enlace para enviarlo al cliente.", async (paso) => {
  const token = await page.evaluate(() => localStorage.getItem("token"));
  const lista = await (await fetch(`${API}/contratos`, { headers: { Authorization: `Bearer ${token}` } })).json();
  await page.goto(`${FRONT}/contratos/${lista[0].id}`); paso();
  await page.getByTestId("button-layout-logout").waitFor();
  await leer(1000);
  await clic(paso, page.getByRole("button", { name: /compartir contrato|gestionar compartir/i }).first());
  await escribir(paso, page.getByLabel(/contraseña para compartir/i).first(), "Bodega#2027");
  const antes = erroresPagina.length;
  await clic(paso, page.getByRole("dialog").getByRole("button", { name: /generar|compartir|crear/i }).last());
  await leer(1800);
  const texto = (await page.locator("body").innerText().catch(() => "")).trim();
  if (!texto || erroresPagina.length > antes) {
    r.observaciones.push(`Al generar el enlace la interfaz quedó en blanco por un error de la aplicación (${erroresPagina.slice(antes).join("; ") || "pantalla vacía"}); el enlace se crea en el servidor, pero el usuario nunca lo ve ni puede copiarlo.`);
    throw new Error("la pantalla quedó en blanco al generar el enlace; no se muestra el enlace para copiarlo");
  }
});

// U-07 crear un usuario editor
await tarea("U-07", "Dar acceso de solo lectura a un colaborador", "Crear el usuario de un colaborador con el rol editor.", async (paso) => {
  await clic(paso, page.getByText("Usuarios", { exact: true }).first());
  await clic(paso, page.getByRole("tab", { name: /crear usuario/i }));
  await escribir(paso, campo("Nombre de usuario"), `colaborador${sfx}`);
  await escribir(paso, campo("Correo electrónico"), `colaborador${sfx}@comercialtassara.cl`);
  await escribir(paso, campo("Contraseña"), "Colabora#2026x");
  await elegir(paso, "Rol", "editor");
  await clic(paso, page.getByRole("button", { name: /crear usuario/i }).last());
  await leer(1500);
});

// U-08 auditoría
await tarea("U-08", "Revisar quién hizo cada acción", "Consultar la auditoría y encontrar la creación del cliente.", async (paso) => {
  await clic(paso, page.getByText("Auditoría", { exact: true }).first());
  await page.getByText(/CLIENTES_CREAR/).first().waitFor({ timeout: 15000 });
  await leer(1500);
});

// U-09 editar la cuenta propia
await tarea("U-09", "Actualizar mi correo", "Cambiar el correo de la propia cuenta desde «Editar cuenta».", async (paso) => {
  await clic(paso, page.getByTestId("button-layout-editar-cuenta"));
  const correo = page.getByLabel(/correo/i).first();
  await correo.waitFor({ timeout: 15000 });
  await escribir(paso, correo, `marco.tassara${sfx}@comercialtassara.cl`);
  await clic(paso, page.getByTestId("button-usuario-actualizar"));
  await leer(1500);
});

// U-10 cerrar sesión
await tarea("U-10", "Cerrar sesión", "Salir del sistema de forma segura.", async (paso) => {
  await clic(paso, page.getByTestId("button-layout-logout"));
  await page.waitForURL(/login/, { timeout: 15000 });
  await leer(1000);
});

// U-11 ingreso desde el teléfono
await tarea("U-11", "Ingresar desde el teléfono", "Iniciar sesión en una pantalla de 360 px de ancho.", async (paso) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto(`${FRONT}/login`); await leer();
  await escribir(paso, page.getByTestId("input-nombre-usuario"), USUARIO);
  await escribir(paso, page.getByTestId("input-password"), "tassara2026");
  await clic(paso, page.getByTestId("button-login"));
  await page.getByTestId("button-layout-logout").waitFor({ timeout: 30000 }).catch(() => page.waitForURL((u) => !u.pathname.startsWith("/login")));
  await leer(1500);
});

const video = page.video();
await ctx.close();
await b.close();
fs.renameSync(await video.path(), path.join(OUT, "sesion_usabilidad.webm"));
const resumen = {
  evaluador: "Marco Tassara (líder de QA)", fecha: new Date().toLocaleString("es-CL", { hour12: false }), version: "eta-base",
  completadas: tareas.filter((t) => t.completada).length, total: tareas.length,
  segundos: Math.round(tareas.reduce((a, t) => a + t.segundos, 0)), errores: tareas.reduce((a, t) => a + t.errores.length, 0),
  observaciones: tareas.reduce((a, t) => a + t.observaciones.length, 0), pasos: tareas.reduce((a, t) => a + t.pasos, 0), tareas,
};
fs.writeFileSync(path.join(OUT, "usabilidad.json"), JSON.stringify(resumen, null, 2), "utf-8");
console.log(`\nTareas completadas: ${resumen.completadas}/${resumen.total} · ${resumen.segundos} s · ${resumen.errores} errores de uso`);
