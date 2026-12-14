"""
core-patterns/tenancy_resolver.py
=================================
Aislamiento Multi-Tenant por Schema en PostgreSQL con Protección de Connection Pooling.

Problema de Arquitectura:
En plataformas multi-tenant basadas en PostgreSQL existen dos enfoques comunes:
1. 'tenant_id' en cada tabla: propenso a fugas catastróficas de datos si se omite un WHERE.
2. Una base de datos por tenant: costos desmedidos de infraestructura para clubes barriales.
3. Schemas separados ('club_a', 'entrenador_b') sobre una misma base de datos.

El Peligro Crítico de 'SET search_path':
Al usar herramientas de pooling como Neon Serverless / PgBouncer en modo transacción,
ejecutar `SET search_path = tenant_schema` modifica el estado de la sesión física de conexión.
Si la conexión se recicla para otra petición concurrente de otro tenant, las consultas
pueden dirigirse al schema equivocado (Cross-Tenant Data Leak).

Solución de Ingeniería:
Implementación de 'schema_translate_map={None: schema}' nativo de SQLAlchemy 2.0.
- Reescribe las sentencias SQL en compilación antes de enviarlas al servidor.
- Modifica la consulta SELECT ... FROM {tenant}.usuarios en vez de depender del estado de sesión.
- Filosofía Fail-Closed: Petición sin claim de tenant válido -> rechazo 401/404 sin consultar la base.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger("tenancy")


class TenantNotFoundException(Exception):
    """Lanzada cuando el subdominio o claim de tenant no existe."""
    pass


class TenantSuspendedException(Exception):
    """Lanzada cuando el tenant está inactivo o suspendido administrativamente."""
    pass


class TenancyContext:
    """Contexto inmutable que viaja con la petición HTTP."""
    def __init__(self, tenant_slug: str, schema_name: str, activo: bool = True):
        self.tenant_slug = tenant_slug
        self.schema_name = schema_name
        self.activo = activo


class TenancyEngine:
    """
    Motor central de tenancy que gobierna la creación de sesiones aisladas.
    """
    def __init__(self, database_url: str):
        # Pooler configurado para PostgreSQL / Neon
        self.engine: Engine = create_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20
        )
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def get_tenant_session(self, context: TenancyContext) -> Generator[Session, None, None]:
        """
        Generador de sesión SQLAlchemy vinculada estricta y únicamente al schema del tenant.
        
        Usa schema_translate_map para traducir las tablas del MetaData base (None)
        hacia el schema específico del club ('club_a', etc.).
        """
        if not context.activo:
            raise TenantSuspendedException(f"El club '{context.tenant_slug}' está suspendido.")

        # PROHIBIDO: connection.execute(text(f"SET search_path TO {context.schema_name}"))
        # REGLA: schema_translate_map traslada los objetos en el pipeline de compilación SQL
        session: Session = self._session_factory(
            execution_options={"schema_translate_map": {None: context.schema_name}}
        )

        try:
            yield session
            session.commit()
        except Exception as exc:
            session.rollback()
            logger.error("Error en transacción multi-tenant [%s]: %s", context.tenant_slug, exc)
            raise
        finally:
            session.close()


def resolver_tenant_fail_closed(jwt_claims: dict[str, Any], allowed_tenants: dict[str, str]) -> TenancyContext:
    """
    Middleware de autorización fail-closed.
    Si el token JWT no contiene el claim obligatorio de tenant, se interrumpe
    la ejecución inmediatamente antes de tocar cualquier recurso de persistencia.
    """
    tenant_claim = jwt_claims.get("tenant")
    if not tenant_claim:
        raise TenantNotFoundException("Petición rechazada: Claim 'tenant' ausente en JWT (Fail-Closed).")

    schema = allowed_tenants.get(tenant_claim)
    if not schema:
        raise TenantNotFoundException(f"Petición rechazada: Tenant '{tenant_claim}' no registrado.")

    return TenancyContext(tenant_slug=tenant_claim, schema_name=schema, activo=True)
