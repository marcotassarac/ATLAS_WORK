// Pruebas de interfaz automatizadas - Sistema Atlas (ISY1102 EFT, version ETA)
// Hereda los casos de interfaz de la EP3 y agrega los criterios de la ERS v2.0.
// Playwright (Chromium, Firefox y WebKit) + axe-core (WCAG 2.1 AA).
//
// Variables de entorno:
//   FRONT_URL   URL del frontend (por defecto http://localhost:3350)
//   API_URL     URL de la API    (por defecto http://localhost:4450)
//   OUT_DIR     carpeta de resultados (por defecto resultados/)
//   CICLO, VERSION_SUT  datos que se registran en el resultado
//
// Salida: OUT_DIR/e2e.json y capturas en OUT_DIR/capturas/
import { chromium, firefox, webkit } from "playwright";
import AxeBuilder from "@axe-core/playwright";
import fs from "node:fs";
import path from "node:path";

const FRONT = (process.env.FRONT_URL || "http://127.0.0.1:3351").replace(/\/$/, "");
const API = (process.env.API_URL || "http://127.0.0.1:4451").replace(/\/$/, "");
const OUT = process.env.OUT_DIR || "resultados";
const CICLO = process.env.CICLO || "ETA";
const VERSION = process.env.VERSION_SUT || "eta-base";
const CAPS = path.join(OUT, "capturas");
fs.mkdirSync(CAPS, { recursive: true });
process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0"; // certificado autofirmado del laboratorio

const ahora = () => new Date().toLocaleString("es-CL", { hour12: false }).replace(",", "");
const casos = [];

function nuevoCaso(id, nombre, requisitos, tipo, esperado, herramienta) {
  const c = { id, nombre, requisitos, tipo, esperado, herramienta, estado: null, nota: "",
    pasos: [], inicio: ahora(), fin: null, ciclo: CICLO, version: VERSION };
  casos.push(c);
  return c;
}
function paso(c, descripcion, ok, obtenido = "", captura = null) {
  c.pasos.push({ descripcion, ok: !!ok, obtenido, captura });
  return ok;
}
function cerrar(c) {
  c.fin = ahora();
  if (!c.estado) c.estado = c.pasos.length && c.pasos.every((p) => p.ok) ? "PASA" : "FALLA";
  console.log(`${c.id.padEnd(9)} ${c.estado.padEnd(10)} ${c.pasos.filter((p) => p.ok).length}/${c.pasos.length}  ${c.nombre}`);
}
async function captura(page, nombre) {
  const f = path.join(CAPS, `${nombre}.png`);
  await page.screenshot({ path: f, fullPage: false });
  return path.relative(OUT, f).replaceAll("\\", "/");
}
async function loginUI(page, usuario, clave) {
  await page.goto(`${FRONT}/login`, { waitUntil: "networkidle" });
  await page.getByTestId("input-nombre-usuario").fill(usuario);
  await page.getByTestId("input-password").fill(clave);
  await page.getByTestId("button-login").click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 }).catch(() => {});
  // Desde la v1.22 las pantallas se cargan bajo demanda: se espera a que el menú esté visible
  await page.getByTestId("button-layout-logout").waitFor({ state: "visible", timeout: 30000 }).catch(() => {});
  await page.waitForLoadState("networkidle").catch(() => {});
}
async function apiLogin(usuario, clave) {
  const r = await fetch(`${API}/autenticacion/login`, { method: "POST",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ nombre_usuario: usuario, password: clave }) });
  return (await r.json().catch(() => ({}))).token;
}

let _n = 0;
function clienteCompleto(cambios = {}) {
  const n = `${Date.now()}${_n++}`;
  return { nombre: `Cliente UI ${n}`, correo: `ui_${n}@cliente.cl`, telefono: "+56922223333", direccion: "Av. Prueba 100",
    es_empresa: true, rut: "11.111.111-1", nombre_fantasia: `Fantasia ${n}`, giro_actividad_economica: "Servicios informaticos",
    nombre_representante: "Ana Prueba", cargo_representante: "Gerente", correo_representante: `rep_${n}@cliente.cl`,
    telefono_representante: "+56933334444", relacion_representante: "Representante legal", direccion_calle: "Av. Prueba",
    direccion_numero: "100", direccion_ciudad: "Santiago", direccion_region: "Metropolitana", sitio_web: "https://cliente.example.cl",
    telefono_corporativo: "+56224445555", nombre_banco: "Banco de Prueba", numero_cuenta: `9${n}`, titular_cuenta: "Titular Prueba",
    metodo_pago: "transferencia", dia_pago: "5", moneda: "CLP", ...cambios };
}
async function apiJson(metodo, ruta, token, body) {
  const r = await fetch(`${API}${ruta}`, { method: metodo, headers: { "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: body ? JSON.stringify(body) : undefined });
  return { status: r.status, json: await r.json().catch(() => null) };
}
async function apiContrato(token, clienteId, titulo, inicio, fin) {
  const fd = new FormData();
  for (const [k, v] of Object.entries({ cliente_id: clienteId, titulo, descripcion: "Contrato UI", fecha_inicio: inicio, fecha_fin: fin })) fd.append(k, String(v));
  fd.append("files", new Blob([Buffer.from("%PDF-1.4\n%%EOF\n")], { type: "application/pdf" }), "documento_ui.pdf");
  const r = await fetch(`${API}/contratos`, { method: "POST", headers: { Authorization: `Bearer ${token}` }, body: fd });
  return (await r.json().catch(() => ({}))).id;
}
const dias = (d) => new Date(Date.now() + d * 86400000).toISOString().slice(0, 10);

const navegador = await chromium.launch();
const ctxOpts = { ignoreHTTPSErrors: true, locale: "es-CL", viewport: { width: 1366, height: 768 } };

// ---------------------------------------------------------------- CP-01 UI
{
  const c = nuevoCaso("CP-01-UI", "Inicio de sesión del administrador desde la interfaz", "RF-1.1",
    "Funcional (interfaz)", "El administrador ingresa con sus credenciales y llega al panel principal.",
    "Playwright 1.x + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await loginUI(page, "admin", "admin");
    const url = new URL(page.url()).pathname;
    paso(c, "Tras ingresar, la aplicación sale de /login", !url.startsWith("/login"), `Ruta actual: ${url}`,
      await captura(page, `CP-01-UI_panel_admin`));
    const menu = await page.getByText("Clientes", { exact: true }).first().isVisible().catch(() => false);
    paso(c, "El menú lateral muestra el módulo Clientes", menu, menu ? "Menú visible" : "Menú no visible");
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-04 UI
{
  const c = nuevoCaso("CP-04-UI", "La interfaz del editor no ofrece acciones de administración", "RF-3.2, RB-4, NFR-USAB-3",
    "Seguridad (control de acceso en la interfaz)", "Al ingresar como editor no aparecen el módulo Usuarios ni los botones para crear, editar o eliminar.",
    "Playwright 1.x + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await loginUI(page, "editor", "editor");
    const rol = await page.evaluate(() => localStorage.getItem("role"));
    await page.waitForTimeout(1500);
    const visibles = (t) => page.evaluate((txt) => [...document.querySelectorAll("body *")]
      .filter((e) => e.children.length === 0 && e.textContent.trim() === txt && e.getClientRects().length > 0).length, t);
    const usuarios = (await visibles("Usuarios")) > 0;
    paso(c, "El menú del editor no muestra el módulo Usuarios", !usuarios,
      `Módulo Usuarios visible: ${usuarios ? "sí" : "no"} · rol que usa la interfaz (localStorage): «${rol}»`, await captura(page, "CP-04-UI_menu_editor"));
    const etiquetaAdmin = (await visibles("Administrador")) > 0;
    paso(c, "El perfil del editor no se muestra como «Administrador»", !etiquetaAdmin,
      `Etiqueta de rol en el perfil: ${etiquetaAdmin ? "Administrador" : "otra"}`);
    await page.goto(`${FRONT}/clientes`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    const crear = await page.getByText(/nuevo cliente|crear cliente/i).first().isVisible().catch(() => false);
    const acciones = await page.locator("[data-testid^='button-cliente'], button:has-text('Eliminar'), [aria-label*='liminar'], [aria-label*='ditar']").count();
    paso(c, "En Clientes el editor no ve botones para crear, editar o eliminar", !crear && acciones === 0,
      `Botón crear visible: ${crear ? "sí" : "no"} · controles de edición/eliminación: ${acciones}`,
      await captura(page, "CP-04-UI_clientes_editor"));
    await page.goto(`${FRONT}/usuarios`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1000);
    const bloqueo = await page.getByText(/no autorizado/i).first().isVisible().catch(() => false);
    paso(c, "Al abrir /usuarios directamente, la interfaz indica «No autorizado»", bloqueo,
      bloqueo ? "Mensaje «No autorizado» visible" : "La pantalla de usuarios se muestra al editor",
      await captura(page, "CP-04-UI_usuarios_editor"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-07 accesibilidad
{
  const c = nuevoCaso("CP-07", "Accesibilidad WCAG 2.1 AA (adultos mayores)", "NFR-USAB-1",
    "Usabilidad / Accesibilidad", "axe-core no reporta infracciones críticas ni graves en login, registro y clientes; " +
    "el botón de ingreso tiene contraste ≥ 4,5:1; el formulario se completa solo con teclado.", "axe-core 4.x + Playwright (Chromium)");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  const resumenAxe = {};
  try {
    for (const [nombre, ruta, requiereLogin] of [["login", "/login", false], ["registro", "/registro", false], ["clientes", "/clientes", true]]) {
      if (requiereLogin) await loginUI(page, "admin", "admin");
      await page.goto(`${FRONT}${ruta}`, { waitUntil: "networkidle" });
      await page.waitForTimeout(1200);
      const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      const graves = r.violations.filter((v) => ["critical", "serious"].includes(v.impact));
      resumenAxe[nombre] = r.violations.map((v) => ({ id: v.id, impacto: v.impact, nodos: v.nodes.length, ayuda: v.help }));
      paso(c, `Pantalla ${ruta}: sin infracciones críticas o graves de WCAG 2.1 AA`, graves.length === 0,
        `${r.violations.length} infracciones (${graves.length} críticas/graves): ` +
        (r.violations.map((v) => `${v.id} [${v.impact}, ${v.nodes.length}]`).join("; ") || "ninguna"),
        await captura(page, `CP-07_${nombre}`));
    }
    await ctx.clearCookies();
    await page.goto(`${FRONT}/login`, { waitUntil: "networkidle" });
    await page.evaluate(() => localStorage.clear());
    await page.goto(`${FRONT}/login`, { waitUntil: "networkidle" });
    const contraste = await page.getByTestId("button-login").evaluate((b) => {
      const rgb = (s) => (s.match(/\d+(\.\d+)?/g) || []).slice(0, 3).map(Number);
      const lum = ([r, g, bb]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(bb); };
      const cs = getComputedStyle(b);
      const L1 = lum(rgb(cs.color)), L2 = lum(rgb(cs.backgroundColor));
      return { ratio: (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05), color: cs.color, fondo: cs.backgroundColor };
    });
    paso(c, "El botón «Entrar» tiene contraste de al menos 4,5:1", contraste.ratio >= 4.5,
      `Contraste ${contraste.ratio.toFixed(2)}:1 (texto ${contraste.color} sobre ${contraste.fondo})`, await captura(page, "CP-07_contraste_boton"));
    await page.keyboard.press("Tab");
    await page.keyboard.type("admin");
    await page.keyboard.press("Tab");
    await page.keyboard.type("admin");
    await page.keyboard.press("Enter");
    await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30000 }).catch(() => {});
    const dentro = !new URL(page.url()).pathname.startsWith("/login");
    paso(c, "El inicio de sesión se completa solo con el teclado (Tab y Enter)", dentro,
      dentro ? "Ingreso correcto usando solo el teclado" : "No se pudo ingresar con el teclado");
    c.axe = resumenAxe;
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-08 compatibilidad
{
  const c = nuevoCaso("CP-08", "Compatibilidad entre navegadores y diseño responsivo", "NFR-COMPAT-1, NFR-COMPAT-2",
    "Compatibilidad", "En Chromium, Firefox y WebKit (motor de Safari), en escritorio, tablet y móvil (360 px), " +
    "el login no tiene desborde horizontal y el botón es visible con tamaño táctil mínimo de 44×44 px (WCAG 2.5.5).", "Playwright (Chromium, Firefox, WebKit)");
  const motores = { Chromium: chromium, Firefox: firefox, WebKit: webkit };
  const vistas = [["escritorio", 1366, 768], ["tablet", 768, 1024], ["movil", 360, 740]];
  for (const [nombreMotor, motor] of Object.entries(motores)) {
    let b;
    try { b = await motor.launch(); } catch (e) { paso(c, `${nombreMotor}: el navegador se inicia`, false, String(e)); continue; }
    for (const [vista, w, h] of vistas) {
      const ctx = await b.newContext({ ...ctxOpts, viewport: { width: w, height: h } });
      const page = await ctx.newPage();
      try {
        await page.goto(`${FRONT}/login`, { waitUntil: "networkidle" });
        const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
        const boton = page.getByTestId("button-login");
        const caja = await boton.boundingBox();
        const visible = await boton.isVisible();
        const ancho = caja ? Math.round(caja.width) : 0;
        const alto = caja ? Math.round(caja.height) : 0;
        // Tamaño mínimo de objetivo táctil: 44 × 44 px (WCAG 2.1, criterio 2.5.5)
        const ok = m.sw <= m.iw + 1 && visible && ancho >= 44 && alto >= 44;
        paso(c, `${nombreMotor} · ${vista} (${w}×${h}): sin desborde y con controles utilizables`, ok,
          `scrollWidth ${m.sw} px / ventana ${m.iw} px · botón visible: ${visible ? "sí" : "no"} · botón ${ancho}×${alto} px (mínimo táctil 44×44)`,
          await captura(page, `CP-08_${nombreMotor}_${vista}`));
      } catch (e) { paso(c, `${nombreMotor} · ${vista}`, false, String(e)); }
      await ctx.close();
    }
    await b.close();
  }
  cerrar(c);
}

// ---------------------------------------------------------------- CP-13 UI
{
  const c = nuevoCaso("CP-13-UI", "Cierre de sesión desde la interfaz", "RF-1.2",
    "Funcional (interfaz) / Seguridad", "Al cerrar sesión se vuelve al login, el token desaparece del navegador y el servidor deja de aceptarlo.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await loginUI(page, "admin", "admin");
    const token = await page.evaluate(() => localStorage.getItem("token"));
    await page.getByTestId("button-layout-logout").click();
    await page.waitForURL((u) => u.pathname.startsWith("/login"), { timeout: 15000 }).catch(() => {});
    const enLogin = new URL(page.url()).pathname.startsWith("/login");
    const tokenDespues = await page.evaluate(() => localStorage.getItem("token"));
    paso(c, "Tras «Cerrar sesión» la aplicación vuelve a /login y borra el token del navegador", enLogin && !tokenDespues,
      `Ruta: ${new URL(page.url()).pathname} · token en localStorage: ${tokenDespues ? "presente" : "eliminado"}`,
      await captura(page, "CP-13-UI_logout"));
    const r = await fetch(`${API}/clientes`, { headers: { Authorization: `Bearer ${token}` } });
    paso(c, "El token usado antes del cierre ya no es aceptado por la API (401)", r.status === 401, `HTTP ${r.status}`);
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-15 UI (XSS en el navegador)
{
  const c = nuevoCaso("CP-15-UI", "XSS almacenado: ejecución en el navegador", "NFR-SEG-5",
    "Seguridad", "Un nombre de cliente con código HTML/JavaScript no se ejecuta al mostrarse en la lista de clientes.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  let ejecutado = false;
  page.on("dialog", async (d) => { ejecutado = true; await d.dismiss(); });
  try {
    const token = await apiLogin("admin", "admin");
    const sfx = Date.now();
    const r = await fetch(`${API}/clientes`, { method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(clienteCompleto({ nombre: `<img src=x onerror=alert('XSS-${sfx}')>` })) });
    paso(c, "La API rechaza el payload (400) o, si lo guarda, queda registrado para la verificación en pantalla",
      r.status === 400, `POST /clientes con payload XSS: HTTP ${r.status}`);
    await loginUI(page, "admin", "admin");
    await page.goto(`${FRONT}/clientes`, { waitUntil: "networkidle" });
    await page.waitForTimeout(6000);
    paso(c, "Al listar los clientes no se ejecuta ningún script (sin cuadros de alerta)", !ejecutado,
      ejecutado ? "Se ejecutó alert(): XSS explotable" : "No se ejecutó código: React escapa el contenido al mostrarlo",
      await captura(page, "CP-15-UI_lista_clientes"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-20 UI (normativa)
{
  const c = nuevoCaso("CP-20-UI", "Aviso de privacidad y consentimiento en el registro", "NFR-SEG-8",
    "Cumplimiento normativo", "El registro informa la finalidad del tratamiento, enlaza la política de privacidad y pide aceptar " +
    "el consentimiento antes de crear la cuenta (Ley 19.628 y Ley 21.719).", "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await page.goto(`${FRONT}/registro`, { waitUntil: "networkidle" });
    const texto = (await page.textContent("body")) || "";
    const aviso = /privacidad|datos personales/i.test(texto);
    paso(c, "La pantalla de registro informa sobre el tratamiento de datos personales", aviso,
      aviso ? "Aviso presente" : "No hay aviso de privacidad en la pantalla", await captura(page, "CP-20-UI_registro"));
    const casilla = await page.locator("input[type=checkbox]").count();
    paso(c, "Existe una casilla para aceptar la política de privacidad", casilla > 0, `Casillas de verificación: ${casilla}`);
    await page.goto(`${FRONT}/privacidad`, { waitUntil: "networkidle" });
    const p = (await page.textContent("body")) || "";
    const pol = /21\.719/.test(p) && /19\.628/.test(p);
    paso(c, "La política de privacidad está publicada y cita las leyes 19.628 y 21.719", pol,
      pol ? "Política publicada en /privacidad" : `/privacidad redirige a ${new URL(page.url()).pathname}`,
      await captura(page, "CP-20-UI_politica"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ================================================================ Casos nuevos de la ERS v2.0 (EFT)
const T_ADMIN = await apiLogin("admin", "admin");

// ---------------------------------------------------------------- CP-09 UI (RF-2, NFR-USAB-2)
{
  const c = nuevoCaso("CP-09-UI", "Flujo de registro de usuario y empresa hasta el dashboard", "RF-2.1, RF-2.2, RF-2.3, NFR-USAB-2",
    "Funcional (interfaz) / Usabilidad", "El registro en dos pasos (usuario y empresa) crea la cuenta; el usuario inicia sesión y ve el dashboard.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    const n = Date.now();
    const usuario = `ui_reg_${n}`, clave = "Atlas#Prueba2026";
    await page.goto(`${FRONT}/registro`, { waitUntil: "networkidle" });
    await page.getByTestId("input-registro-nombre-usuario").fill(usuario);
    await page.getByTestId("input-registro-correo").fill(`${usuario}@prueba.cl`);
    await page.getByTestId("input-registro-password").fill(clave);
    const paso1 = await captura(page, "CP-09-UI_paso1_usuario");
    await page.getByTestId("button-registro-continuar").click();
    await page.getByTestId("input-registro-nombre-empresa").waitFor({ timeout: 10000 });
    paso(c, "El paso 1 (usuario) avanza al paso 2 (empresa)", true, "Indicador de progreso en 2 pasos", paso1);
    await page.getByTestId("input-registro-nombre-empresa").fill(`Empresa UI ${n}`);
    await page.getByTestId("input-registro-calle").fill("Av. Prueba 123");
    for (const [id, texto] of [["autocomplete-registro-region", "Metropolitana"], ["autocomplete-registro-comuna", "Santiago"]]) {
      const campo = page.getByTestId(id);
      if (await campo.count()) { await campo.click(); await campo.fill(texto); await page.waitForTimeout(400);
        await page.keyboard.press("ArrowDown"); await page.keyboard.press("Enter"); }
    }
    await page.getByTestId("input-registro-telefono").fill("+56911112222");
    await page.getByTestId("input-registro-correo-empresa").fill(`empresa_${n}@prueba.cl`);
    const paso2 = await captura(page, "CP-09-UI_paso2_empresa");
    await page.getByTestId("button-registro-crear-cuenta").click();
    await page.waitForURL((u) => u.pathname.startsWith("/login"), { timeout: 15000 }).catch(() => {});
    const enLogin = new URL(page.url()).pathname.startsWith("/login");
    paso(c, "Al crear la cuenta la aplicación confirma y vuelve al login", enLogin, `Ruta: ${new URL(page.url()).pathname}`, paso2);
    await loginUI(page, usuario, clave);
    const ruta = new URL(page.url()).pathname;
    paso(c, "El usuario recién registrado inicia sesión y ve su dashboard", !ruta.startsWith("/login"), `Ruta: ${ruta}`,
      await captura(page, "CP-09-UI_dashboard"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-02 UI (NFR-USAB-3)
{
  const c = nuevoCaso("CP-02-UI", "Mensajes de error amigables y ayuda contextual", "NFR-USAB-3",
    "Usabilidad", "Un error de ingreso muestra un mensaje comprensible y sin detalles técnicos; las pantallas ofrecen ayuda contextual.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await page.goto(`${FRONT}/login`, { waitUntil: "networkidle" });
    await page.getByTestId("input-nombre-usuario").fill("admin");
    await page.getByTestId("input-password").fill("clave-incorrecta");
    await page.getByTestId("button-login").click();
    await page.waitForTimeout(1500);
    const cuerpo = (await page.textContent("body")) || "";
    const amigable = /credenciales inválidas|incorrect/i.test(cuerpo);
    const tecnico = /stack|exception|sql|postgres|undefined|null value/i.test(cuerpo);
    paso(c, "El login fallido muestra un mensaje comprensible sin detalles técnicos", amigable && !tecnico,
      `Mensaje comprensible: ${amigable ? "sí" : "no"} · detalles técnicos: ${tecnico ? "sí" : "no"}`, await captura(page, "CP-02-UI_error_login"));
    await loginUI(page, "admin", "admin");
    let ayudas = 0;
    for (const ruta of ["/clientes/nuevo", "/contratos/nuevo"]) {
      await page.goto(`${FRONT}${ruta}`, { waitUntil: "networkidle" });
      await page.waitForTimeout(800);
      ayudas += await page.locator("[data-testid='HelpOutlineIcon'], [data-testid='HelpIcon'], [data-testid='InfoOutlinedIcon'], [role='tooltip'], a:has-text('Ayuda'), button:has-text('Ayuda'), [aria-label*='yuda']").count();
    }
    paso(c, "Los formularios de clientes y contratos ofrecen ayuda contextual (íconos o enlaces de ayuda)", ayudas > 0,
      `Elementos de ayuda encontrados: ${ayudas}`, await captura(page, "CP-02-UI_formulario_contrato"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-11 UI (NFR-USAB-4, RF-4.3)
{
  const c = nuevoCaso("CP-11-UI", "Validación directa en los campos del formulario de clientes", "NFR-USAB-4, RF-4.3",
    "Usabilidad / Validación", "Al ingresar un correo inválido el campo muestra el error junto al campo y el formulario no se envía.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await loginUI(page, "admin", "admin");
    const antes = (await apiJson("GET", "/clientes", T_ADMIN)).json?.length ?? -1;
    await page.goto(`${FRONT}/clientes/nuevo`, { waitUntil: "networkidle" });
    const correo = page.getByTestId("input-cliente-correo");
    await correo.fill("correo-sin-arroba");
    await correo.blur();
    await page.getByTestId("input-cliente-nombre").fill("Cliente validación UI");
    await page.getByTestId("input-cliente-nombre").blur();
    await page.waitForTimeout(500);
    const errores = await page.locator(".Mui-error").count();
    const texto = (await page.locator(".MuiFormHelperText-root.Mui-error").allTextContents()).join(" | ");
    paso(c, "El campo correo muestra un mensaje de error al perder el foco", errores > 0 && /correo|válid/i.test(texto),
      `Mensajes de error visibles: ${texto || "ninguno"}`, await captura(page, "CP-11-UI_error_correo"));
    await page.getByTestId("button-cliente-guardar").click();
    await page.waitForTimeout(1500);
    const despues = (await apiJson("GET", "/clientes", T_ADMIN)).json?.length ?? -1;
    const sigue = new URL(page.url()).pathname.includes("/clientes/nuevo");
    paso(c, "Con errores, «Guardar» no envía el formulario ni crea el cliente", sigue && antes === despues,
      `Ruta: ${new URL(page.url()).pathname} · clientes antes ${antes} / después ${despues}`, await captura(page, "CP-11-UI_guardar_bloqueado"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-24 UI (RF-4.2)
{
  const c = nuevoCaso("CP-24-UI", "Listado de clientes paginado, filtro y confirmación antes de eliminar", "RF-4.2",
    "Funcional (interfaz)", "La tabla de clientes pagina y permite buscar; eliminar pide confirmación y «Cancelar» conserva el cliente.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    const nombre = `Cliente Confirmar ${Date.now()}`;
    const r = await apiJson("POST", "/clientes", T_ADMIN, clienteCompleto({ nombre }));
    const id = r.json?.id;
    await loginUI(page, "admin", "admin");
    await page.goto(`${FRONT}/clientes`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    const paginacion = await page.locator(".MuiTablePagination-root").count();
    paso(c, "La tabla de clientes muestra controles de paginación", paginacion > 0, `Controles de paginación: ${paginacion}`,
      await captura(page, "CP-24-UI_tabla_clientes"));
    const buscar = page.locator("input[placeholder*='uscar'], input[placeholder*='earch']").first();
    if (!(await buscar.isVisible().catch(() => false))) {
      await page.locator("[aria-label*='uscar'], [aria-label*='earch'], [data-testid='SearchIcon']").first().click().catch(() => {});
    }
    await buscar.fill(nombre).catch(() => {});
    await page.waitForTimeout(800);
    const filas = await page.locator("tbody tr").count();
    const visible = await page.getByText(nombre).first().isVisible().catch(() => false);
    paso(c, "El buscador filtra la tabla por nombre", visible && filas >= 1, `Filas tras filtrar: ${filas} · cliente visible: ${visible ? "sí" : "no"}`,
      await captura(page, "CP-24-UI_filtro"));
    await page.getByTestId(`button-cliente-eliminar-${id}`).click();
    const dialogo = await page.getByTestId("button-cliente-eliminar-confirmar").isVisible().catch(() => false);
    paso(c, "Eliminar abre un diálogo de confirmación", dialogo, dialogo ? "Diálogo visible con «Cancelar» y «Eliminar»" : "Sin diálogo",
      await captura(page, "CP-24-UI_dialogo_confirmacion"));
    await page.getByTestId("button-cliente-eliminar-cancelar").click();
    await page.waitForTimeout(800);
    const sigue = (await apiJson("GET", `/clientes/${id}`, T_ADMIN)).status === 200;
    paso(c, "«Cancelar» conserva el cliente", sigue, sigue ? "El cliente sigue existiendo" : "El cliente fue eliminado");
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-26 UI (RF-5.4)
{
  const c = nuevoCaso("CP-26-UI", "Estado de cada contrato en la lista de contratos", "RF-5.4",
    "Funcional (interfaz)", "La lista muestra el estado de cada contrato: vigente/activo, por vencer y vencido/expirado según sus fechas.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    const cli = (await apiJson("POST", "/clientes", T_ADMIN, clienteCompleto())).json?.id;
    const sfx = Date.now();
    const titulos = { activo: `UI activo ${sfx}`, vence: `UI vence ${sfx}`, expirado: `UI expirado ${sfx}` };
    await apiContrato(T_ADMIN, cli, titulos.activo, dias(-30), dias(200));
    await apiContrato(T_ADMIN, cli, titulos.vence, dias(-30), dias(10));
    await apiContrato(T_ADMIN, cli, titulos.expirado, dias(-400), dias(-10));
    await loginUI(page, "admin", "admin");
    await page.goto(`${FRONT}/contratos`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    const esperado = { activo: /vigente|activo/i, vence: /vence/i, expirado: /vencido|expirado/i };
    const obtenidos = {};
    for (const [k, t] of Object.entries(titulos)) {
      const fila = page.locator("tbody tr", { hasText: t }).first();
      obtenidos[k] = ((await fila.textContent().catch(() => "")) || "").replace(/\s+/g, " ").slice(-60);
    }
    const ok = Object.entries(esperado).every(([k, re]) => re.test(obtenidos[k]));
    paso(c, "Cada contrato muestra el estado que corresponde a sus fechas", ok,
      Object.entries(obtenidos).map(([k, v]) => `${k}: «…${v.trim()}»`).join(" · "), await captura(page, "CP-26-UI_estados"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-28 UI (ERS 2.2)
{
  const c = nuevoCaso("CP-28-UI", "Acceso a un contrato compartido mediante enlace y contraseña", "ERS 2.2, RF-5.2",
    "Funcional (interfaz)", "Quien recibe la invitación abre el enlace, ingresa la contraseña y ve la lista de documentos; una contraseña errónea muestra un error.",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    const cli = (await apiJson("POST", "/clientes", T_ADMIN, clienteCompleto())).json?.id;
    const kid = await apiContrato(T_ADMIN, cli, `UI compartido ${Date.now()}`, dias(-10), dias(100));
    const clave = "Comparte#UI2026";
    const tok = (await apiJson("POST", `/contratos/${kid}/share`, T_ADMIN, { password: clave })).json?.shareToken;
    await page.goto(`${FRONT}/contratos/compartido/${tok}`, { waitUntil: "networkidle" });
    const campo = page.locator("input[type=password]").first();
    await campo.fill("incorrecta");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1200);
    const error = /incorrecta|inválid|error/i.test((await page.textContent("body")) || "");
    paso(c, "Una contraseña errónea muestra un mensaje de error", error, error ? "Mensaje de error visible" : "Sin mensaje",
      await captura(page, "CP-28-UI_clave_erronea"));
    await campo.fill(clave);
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1500);
    const doc = await page.getByText("documento_ui.pdf").first().isVisible().catch(() => false);
    paso(c, "Con la contraseña correcta se muestra la lista de documentos", doc, doc ? "documento_ui.pdf visible" : "Documento no visible",
      await captura(page, "CP-28-UI_documentos"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

// ---------------------------------------------------------------- CP-29 UI (RF-6.1)
{
  const c = nuevoCaso("CP-29-UI", "Consulta de la auditoría desde la interfaz", "RF-6.1",
    "Funcional (interfaz)", "El administrador abre Auditoría y ve las acciones registradas (por ejemplo LOGIN y creación de clientes).",
    "Playwright + Chromium");
  const ctx = await navegador.newContext(ctxOpts);
  const page = await ctx.newPage();
  try {
    await loginUI(page, "admin", "admin");
    await page.goto(`${FRONT}/auditoria`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    const cuerpo = (await page.textContent("body")) || "";
    const ok = /LOGIN/.test(cuerpo) && /CLIENTES_CREAR/.test(cuerpo);
    paso(c, "La pantalla Auditoría lista acciones registradas (LOGIN, CLIENTES_CREAR)", ok,
      `LOGIN: ${/LOGIN/.test(cuerpo) ? "sí" : "no"} · CLIENTES_CREAR: ${/CLIENTES_CREAR/.test(cuerpo) ? "sí" : "no"}`,
      await captura(page, "CP-29-UI_auditoria"));
  } catch (e) { c.estado = "BLOQUEADO"; c.nota = String(e); }
  cerrar(c);
  await ctx.close();
}

await navegador.close();
fs.writeFileSync(path.join(OUT, "e2e.json"), JSON.stringify({ ciclo: CICLO, version: VERSION, casos }, null, 2), "utf-8");
console.log(`\nInterfaz: ${casos.filter((c) => c.estado === "PASA").length}/${casos.length} casos aprobados · salida en ${OUT}`);
