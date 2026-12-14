# Resultados · Ciclo ETA · eta-base

Ejecución: 14-12-2026 00:04:10 a 14-12-2026 00:04:37 · API: http://127.0.0.1:4451

**6 de 42 casos aprueban** (118 de 253 verificaciones).

| Caso | Nombre | Requisitos | Estado | Verificaciones |
|---|---|---|---|---|
| CP-01 | Inicio de sesión exitoso con credenciales válidas | RF-1.1, NFR-SEG-9 | PASA | 5/5 |
| CP-02 | Rechazo de credenciales inválidas sin enumeración de usuarios | RF-1.1, NFR-SEG-9 | PASA | 4/4 |
| CP-13 | Cierre de sesión y revocación del token | RF-1.2, NFR-SEG-9 | FALLA | 1/3 |
| CP-21 | Bloqueo temporal tras 5 intentos fallidos (15 minutos) | RF-1.3, NFR-SEG-9 | FALLA | 2/4 |
| CP-22 | Renovación de sesión mediante refresh token | ERS 3.1.2, NFR-SEG-9 | FALLA | 0/3 |
| CP-09 | Registro de usuario y creación de empresa | RF-2.1, RF-2.2, RF-2.3, RB-1 | FALLA | 3/5 |
| CP-23 | Política de contraseñas (12 caracteres, mayúscula, minúscula, número y símbolo) | ERS 2.4, RF-2.1, RF-3.1 | FALLA | 1/6 |
| CP-10 | Gestión de usuarios y roles de la empresa | RF-3.1, RF-3.3, RB-2 | FALLA | 4/6 |
| CP-04 | Rol editor de solo lectura | RF-3.2, RB-4, RB-5, NFR-SEG-4 | FALLA | 2/8 |
| CP-11 | Validación de campos de clientes en el servidor | RF-4.1, RF-4.3, NFR-USAB-4 | FALLA | 5/8 |
| CP-06 | Edición y eliminación lógica de clientes con auditoría | RF-4.2, RF-6.1 | FALLA | 5/6 |
| CP-24 | Listado de clientes con paginación y filtro por nombre | RF-4.2 | FALLA | 1/3 |
| CP-12 | Contratos con múltiples documentos (PDF, DOC, PPT, JPG, PNG) | RF-5.1, RF-5.2, RB-3 | FALLA | 4/9 |
| CP-25 | Documentos en almacenamiento interno referenciado en la base | RF-5.3, ERS 2.4 | FALLA | 0/2 |
| CP-26 | Estado del contrato calculado según fechas (activo, vence, expirado) | RF-5.4 | FALLA | 2/4 |
| CP-27 | Subida y descarga de documentos en 10 segundos o menos | RF-5.2 (criterio de aceptación RF-5) | PASA | 3/3 |
| CP-28 | Compartir documentos de un contrato mediante invitación con contraseña | ERS 2.2, RF-5.2 | PASA | 8/8 |
| CP-29 | Auditoría de acciones críticas (clientes, contratos, usuarios, subida y descarga) | RF-6.1, NFR-SEG-6 | FALLA | 9/12 |
| CP-03 | Contraseñas almacenadas con hash bcrypt | NFR-SEG-2, ERS 2.4 | FALLA | 0/3 |
| CP-14 | Cifrado en tránsito (TLS/HSTS) y cifrado en reposo de datos bancarios | NFR-SEG-1, NFR-SEG-3, ERS 2.4 | FALLA | 1/5 |
| CP-15 | Protección de entradas: inyección SQL, XSS y errores sin detalles internos | NFR-SEG-5 | FALLA | 2/6 |
| CP-30 | Protección CSRF en operaciones que modifican datos | NFR-SEG-5 | FALLA | 1/3 |
| CP-16 | Respaldo y restauración de la base de datos | NFR-SEG-7, NFR-DIS-2 | PASA | 3/3 |
| CP-20 | Cumplimiento normativo en el registro (Ley 19.628 y Ley 21.719) | NFR-SEG-8 | FALLA | 0/2 |
| SEG-01 | Autenticación obligatoria en todos los endpoints no públicos | NFR-SEG-4, RB-2 | FALLA | 17/42 |
| SEG-02 | Aislamiento entre empresas (multiempresa / IDOR) | RB-2, NFR-SEG-4 | FALLA | 3/12 |
| SEG-03 | Escalamiento de privilegios | RF-3.2, RB-4, NFR-SEG-4 | FALLA | 0/5 |
| SEG-04 | Protección contra fuerza bruta en el inicio de sesión | RF-1.3, NFR-SEG-9 | FALLA | 1/3 |
| SEG-05 | Divulgación de información técnica | NFR-SEG-5 | FALLA | 0/4 |
| SEG-06 | Integridad y confidencialidad del registro de auditoría | RF-6.1, NFR-SEG-6 | FALLA | 1/5 |
| SEG-07 | Política CORS restringida | NFR-SEG-5 | FALLA | 0/2 |
| SEG-08 | Cabeceras de seguridad HTTP en el frontend y la API | NFR-SEG-1, NFR-SEG-5 | FALLA | 0/2 |
| SEG-09 | Manipulación del token JWT | NFR-SEG-9 | FALLA | 5/6 |
| SEG-10 | Los logs no registran contraseñas ni tokens | NFR-SEG-6 | FALLA | 1/4 |
| SEG-11 | Ejecución de contenedores con mínimo privilegio y base no expuesta | NFR-SEG-4, ERS 2.4 | FALLA | 0/4 |
| SEG-12 | Explotación de rutas sin autenticación (impacto real) | NFR-SEG-4, RB-2 | FALLA | 0/9 |
| SEG-13 | Seguridad del enlace compartido con contraseña | ERS 2.2, ERS 2.4, NFR-SEG-5, NFR-SEG-9 | FALLA | 1/4 |
| SEG-14 | Validación en el servidor para todos los endpoints de escritura | ERS 3.1.2, NFR-SEG-5, RF-4.3 | FALLA | 13/16 |
| CP-33 | Documentación Swagger/OpenAPI y cobertura de endpoints críticos | ERS 3.1.2 | FALLA | 4/5 |
| CP-32 | Disponibilidad: healthcheck, reinicio automático y continuidad del servicio | NFR-DIS-1 | FALLA | 3/4 |
| CP-35 | Mantenimiento: migraciones versionadas y procedimiento de actualización | NFR-DIS-2 | FALLA | 0/2 |
| CP-05 | Tiempo de respuesta de operaciones CRUD | NFR-PERF-1 | PASA | 3/3 |
