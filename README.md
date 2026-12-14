# Sports Club ERP & Statute Engine — Architecture Case Study

> **Plataforma Integral y ERP Multi-Tenant para Clubes Sociales y Deportivos Barriales, y para entrenadores personales.**  
> *Diseñado y desarrollado para resolver la realidad operativa, jurídica y financiera de clubes barriales: morosidad histórica, gobernanza estatutaria, control de accesos físico y economía inflacionaria.*

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-005571?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)](https://react.dev/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-316192?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Neon](https://img.shields.io/badge/Neon-Serverless-00E599?style=for-the-badge&logo=neon&logoColor=black)](https://neon.tech/)
[![AWS](https://img.shields.io/badge/AWS-CloudFront%20%7C%20S3%20%7C%20SES-FF9900?style=for-the-badge&logo=amazon-web-services&logoColor=white)](https://aws.amazon.com/)

---

## 📌 Contexto & Propósito del Repositorio

El código fuente completo de producción de la plataforma opera en **[Club Atlético Roberts](https://www.clubatleticoroberts.com)** y en otros tenants de la plataforma, manteniéndose en repositorios privados por acuerdos comerciales y protección de propiedad intelectual.

**Este repositorio funciona como vidriera técnica y estudio de caso de arquitectura (*Architectural Case Study*):** documenta las decisiones de diseño, patrones de modelado de dominio (DDD) y soluciones a retos de infraestructura de alta concurrencia.

---

## ⚽ El Problema Real de los Clubes de Fútbol de Barrio

Los sistemas tradicionales de gestión de socios (gimnasios, software contable genérico) fracasan en los clubes de barrio por tres razones estructurales:

1. **La Realidad Jurídica del Estatuto Social:**
   Bajo personería jurídica, un socio en mora prolongada **no deja de ser socio automáticamente**. El Estatuto Social exige intimación previa por carta documento y un acto formal de Comisión Directiva asentado en Libro de Actas (Art. 13). Como las comisiones directivas casi nunca instrumentan esas bajas formales, más del 70% del padrón histórico arrastra años de deuda pero **sigue siendo socio de pleno derecho y mantiene su antigüedad ininterrumpida**.
2. **El Bucle de Deuda e Inflación:**
   En contextos de alta inflación, almacenar la deuda como un valor fijo nominal en pesos devalúa los ingresos del club. A la inversa, pretender que un socio pague 48 cuotas históricas acumuladas para volver a la cancha genera rechazo absoluto.
3. **Múltiples Roles Simultáneos:**
   Una misma persona suele ser Socio, Jugador federado, Personal Técnico y Padre de cadete al mismo tiempo. El sistema de permisos no puede ser un rol estático por usuario.

---

## 🏛️ Diagrama de Arquitectura del Sistema

La plataforma desacopla la entrega estática en el Edge, el cómputo de backend en contenedores y el aislamiento de datos por schema:

```mermaid
flowchart LR
    subgraph Clients["Clientes & Accesos Físicos"]
        User["Usuario / Socio<br/>(Web & Mobile PWA)"]
        QR["Control en Puerta<br/>(QR Dinámico & Eventos)"]
    end

    subgraph AWS_Edge["AWS Cloud (Edge & Assets)"]
        CF["AWS CloudFront<br/>(CDN Edge & SSL)"]
        S3["Amazon S3<br/>(React 18 SPA Hosting)"]
    end

    subgraph Render_Cloud["Render.com (Backend API)"]
        API["FastAPI Core<br/>(REST API & Pydantic v2)"]
        Tenancy["Tenancy Engine<br/>(schema_translate_map)"]
    end

    subgraph Data_Cloud["Neon (Database) & AWS SES"]
        DB["PostgreSQL 15 (Neon)<br/>(Schemas Aislados)"]
        SES["Amazon SES (sa-east-1)<br/>(Emails Transaccionales)"]
    end

    subgraph DevOps["CI/CD"]
        GH["GitHub Actions<br/>(OIDC Deploy)"]
        Vite["React 18 + Vite<br/>(Tenants Branding)"]
    end

    User -->|HTTPS| CF
    CF -->|Fetch Origin| S3
    User -->|REST API / JWT Tenant| API
    QR -->|Token Rotativo / Evento| API
    API -->|SQL Session / Pooler| DB
    API -->|Resuelve Schema| Tenancy
    API -->|boto3 sesv2| SES
    GH -->|npm build| Vite
    Vite -->|Deploy SPA| S3
    GH -.->|Webhook Deploy| API
```

> 📄 **Diagrama Interactivo Standalone:** Puedes ver el diagrama técnico en alta resolución compilado con **`stack-diagram`** (logos oficiales y fuentes vectoriales inlined) en [`docs/architecture.html`](docs/architecture.html).

---

## 💡 Decisiones Críticas de Ingeniería (Trade-Offs)

### 1. Multi-Tenancy por Schema y Protección contra Contaminación de Poolers
* **El Enfoque:** Cada club/cliente opera en su propio schema de PostgreSQL (`club_a`, `entrenador_b`).
* **El Peligro Evitado:** En entornos de servidor como Neon Serverless con PgBouncer, ejecutar `SET search_path = {schema}` muta el estado de la conexión física. Si esa conexión es reutilizada por otra solicitud concurrente de otro club, se produce una fuga catastrófica de datos entre tenants (*Cross-Tenant Data Leak*).
* **La Solución:** Implementación de `schema_translate_map={None: tenant_schema}` de SQLAlchemy 2.0. Las sentencias SQL se reescriben en tiempo de compilación (`SELECT ... FROM {tenant}.usuarios`) sin modificar el estado de la sesión de conexión.
* **Seguridad Fail-Closed:** Toda solicitud entrante sin un claim `tenant` validado en el JWT es rechazada de inmediato (401/404) antes de tocar la base de datos.
* **Librería propia y compartida:** la resolución de tenant vive en una librería versionada por tag que usan varios de mis proyectos (también un sistema de gestión y facturación para ISP).
* 📂 *Ver código de ejemplo:* [`core-patterns/tenancy_resolver.py`](core-patterns/tenancy_resolver.py).

### 2. Estado Societario Puro (Sin Redundancia Mutable)
* **El Reto:** Guardar una columna `estado_socio = "deudor"` o `"regular"` genera inconsistencias cuando cambian las fechas o se aplican sanciones disciplinarias.
* **La Solución:** El estado del socio es una **función pura determinística** evaluada en tiempo de ejecución:
  $$\text{Estado} = f(\text{fechas}, \text{sanciones}, \text{licencias}, \text{mes\_cubierto\_hasta}, \text{bajas\_formales})$$
* 📂 *Ver código de ejemplo:* [`core-patterns/estatuto_engine.py`](core-patterns/estatuto_engine.py).

### 3. Modelo Financiero Anti-inflación & Regularización Atómica (Plan de Regularización)
* **Única Fuente de Verdad:** La deuda societaria **no se guarda en pesos nominales históricos**. La base de datos almacena únicamente la fecha `mes_cubierto_hasta`. La deuda exigible es calculada dinámicamente como $\text{meses adeudados} \times \text{valor cuota vigente}$.
* **Moratoria sin romper invariantes:** Cuando un socio histórico se adhiere a una moratoria (paga $N$ cuotas adelantadas), la condonación del bache de deuda no ocurre al emitir la orden, sino de forma **estrictamente atómica** (`with_for_update`) al conciliarse el pago bancario. El puntero de cobertura salta secuencialmente garantizando la integridad contable.
* 📂 *Ver código de ejemplo:* [`core-patterns/regularizacion_atomica.py`](core-patterns/regularizacion_atomica.py).

### 4. Padrón Electoral de Asambleas con Antigüedad Determinística
* El Estatuto Social exige 1 año de antigüedad como socio activo para votar en Asambleas Generales (Art. 34 inc. a).
* Los cadetes menores de 18 años no computan antigüedad electoral. La antigüedad efectiva se calcula con la cota inferior estricta:
  $$\text{Inicio Activo} = \max(\text{fecha\_ingreso}, \text{fecha\_nacimiento} + 18 \text{ años})$$
* El sistema emite un padrón provisional con corte automático a 30 días, reconstruyendo el estado de deuda a la fecha exacta de corte.

### 5. Carrito Unificado (Split-Order) y Control Físico con QR Dinámico
* **Split-Order Transaccional:** En un único checkout, el socio puede combinar:
  1. Regularización / pago de cuotas (impacta finanzas societarias).
  2. Alquiler de instalaciones / turnos de cancha (bloquea agenda deportiva).
  3. Indumentaria y productos de tienda (descuenta stock físico de talles).
* **QR Rotativo:** El carnet digital del socio contiene un QR con token efímero que rota automáticamente ante cambios en su estado financiero. En la entrada al estadio, el escaneo valida el acceso y computa la asistencia asociada al partido del día.

### 6. Una plataforma, varias sub-verticales
* El mismo bloque de módulos sirve a un **club** (socios, cuota social, planteles, canchas) y a un **entrenador personal** (alumnos, abonos, grupos, sesiones). Cambia el vocabulario y la combinación de módulos, no el código.
* Un catálogo declara cada módulo (`existe` o `futuro`) y sus dependencias, y se habilita por tenant. Todo router tiene un módulo dueño.
* Lo propio de cada cliente (marca, textos, landing, assets) vive en su carpeta de tenant. El código común **nunca nombra a un cliente**, y un test lo vigila.

### 7. Asistente con IA para administradores, con SQL validado
* El administrador hace preguntas en lenguaje natural y Gemini genera la consulta (text-to-SQL).
* Antes de ejecutarla, un validador propio rechaza cualquier escritura o cambio de configuración (incluido `set_config`, que se disfraza de `SELECT`) y exige que cada tabla venga prefijada con el schema del tenant activo. Si falla, el error vuelve al modelo para que se corrija.
* Cascada de modelos con tope de uso por tenant.

### 8. Turnos, abonos y entrenamiento
* Horarios semanales con cupo, abono por frecuencia y recuperos de clases.
* Biblioteca de ejercicios, planes por grupo, registro del alumno, progreso (mejor serie, RM estimado, récords) y anamnesis con historial.

### 9. Superficie pública protegida
* Cloudflare Turnstile en alta de socios, contacto, reservas e inscripciones, con site key por tenant y validación del hostname. En producción se exige siempre (fail-closed).
* Datos personales en el navegador (el padrón offline del escáner de puerta) se borran al cerrar sesión y ninguna descarga los escribe si cambió la cuenta.

---

## 🛠️ Stack Tecnológico

| Capa | Tecnología | Justificación de Ingeniería |
| :--- | :--- | :--- |
| **Frontend** | React 18 + Vite + Tailwind CSS + React Router | SPA modular; marca, landing y textos por tenant en `/tenants`; notificaciones web push. |
| **CDN & Storage** | AWS S3 + CloudFront | Distribución global de bajo costo con SSL y compresión brotli/gzip en el edge. |
| **Backend API** | Python 3.11 + FastAPI + Pydantic v2 | API REST de alto rendimiento con validación asíncrona estricta de esquemas. |
| **ORM / Migraciones** | SQLAlchemy 2.0 (`Mapped`) + Alembic | Control tipado de modelos relacionales (~80 tablas) y migraciones continuas. |
| **Base de Datos** | PostgreSQL 15 en Neon | PostgreSQL Serverless con branching y soporte de schemas aislados por club. |
| **Email Transaccional** | Amazon SES (`sa-east-1`) | Envío masivo y transaccional con tope operativo diario y reputación de dominio. |
| **IA** | Gemini (cascada de modelos) | Chatbot del socio y consultas del administrador con SQL validado. |
| **Anti-bot** | Cloudflare Turnstile | Formularios públicos protegidos por tenant. |
| **CI/CD & Deploy** | GitHub Actions + Render | Auto-deploy de backend en Render y despliegue continuo de frontend en AWS S3 vía OIDC. CI local en Docker con la misma batería. |
| **Testing** | pytest + Playwright | Más de 3.400 tests de backend y E2E de flujos críticos en celular (375 px) y escritorio, con datos inventados. |

---

## ✅ Calidad

* **Más de 3.400 tests de backend** sobre PostgreSQL 16 descartable, y **E2E con Playwright** de los flujos críticos (login, cuota, reserva, tienda, pago familiar, importación del padrón, aislamiento entre tenants).
* Auditoría de seguridad externa (diciembre 2026) con los hallazgos cerrados en código y tests.

---

## 📂 Patrones de Código Destacados (`core-patterns/`)

Para evaluar la calidad de código, arquitectura y tipado de la solución, puedes consultar las implementaciones desacopladas:

* [`core-patterns/estatuto_engine.py`](core-patterns/estatuto_engine.py) — Lógica funcional pura de estados societarios y reglas estatutarias sin dependencias externas.
* [`core-patterns/tenancy_resolver.py`](core-patterns/tenancy_resolver.py) — Resolución de schemas multi-tenant y middleware fail-closed evitando contaminación de poolers.
* [`core-patterns/regularizacion_atomica.py`](core-patterns/regularizacion_atomica.py) — Transacción atómica de acogimiento a moratoria y preservación de invariantes de cobertura.

---

## 👤 Autora

**Merlina Cabrera**  
Full Stack Developer & Software Architect  
*Ingeniera en Computación (UNLP). Especializada en arquitectura backend, Python/FastAPI, TypeScript/React y diseño de sistemas complejos orientados a dominio (DDD).*

* 🌐 Producción en vivo: [clubatleticoroberts.com](https://www.clubatleticoroberts.com)
* 💼 LinkedIn: [linkedin.com/in/merlina-cabrera](https://www.linkedin.com/in/merlina-cabrera)
* 🐙 GitHub: [@merlinaCabrera](https://github.com/merlinaCabrera)
