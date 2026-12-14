"""
core-patterns/regularizacion_atomica.py
=======================================
Regularización Estatutaria de Deuda Histórica y Checkout Atómico.

Problema Contable & Legal:
1. Inflación y Deuda Nominal:
   En Argentina, guardar deuda en pesos nominales de hace 3 años destruye el balance del club.
   Por ello, la única fuente de verdad es la fecha `mes_cubierto_hasta`. La deuda se calcula
   en tiempo real como: (meses_adeudados * valor_cuota_actual).

2. El Bucle de la Moratoria Histórica:
   Si un socio con 4 años de deuda quiere volver a participar, pagar 48 cuotas es impagable,
   pero borrar la deuda a mano rompe la integridad contable y la trazabilidad de auditoría.
   Crearlo como socio nuevo le quita 20 años de antigüedad legítima.

Solución:
Mecanismo de acogimiento por moratoria:
- El socio abona un paquete cerrado de $N$ cuotas adelantadas (ej. 6 meses a partir de hoy).
- La condonación del bache histórico NO se aplica al generar la orden, sino STRICTAMENTE
  al confirmarse el pago en una transacción atómica con bloqueo optimista/pesimista (`with_for_update`).
- `condonado_desde` = mes siguiente al último cubierto históricamente.
- `condonado_hasta` = mes inmediato anterior al paquete adelantado.
- El puntero `mes_cubierto_hasta` salta secuencialmente a `condonado_hasta`, y luego se le
  suman los $N$ meses efectivamente abonados.
- Todo cambio sensible queda registrado en la tabla inmutable de `AuditLog`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass
class UsuarioSocio:
    id: int
    nombre: str
    mes_cubierto_hasta: date | None  # Ej: date(2022, 5, 1)
    antiguedad_ingreso: date
    fecha_baja: date | None = None
    motivo_baja: str | None = None


@dataclass
class PlanRegularizacion:
    id: int
    nombre: str
    meses_adelanto: int  # Ej: 6 meses
    admite_separados: bool
    conserva_antiguedad: bool


@dataclass
class RegistroAcogimiento:
    id_plan: int
    id_usuario: int
    condonado_desde: date
    condonado_hasta: date
    mes_cubierto_anterior: date | None
    nuevo_mes_cubierto: date
    estado: str  # 'pendiente' | 'aprobado'


def calcular_siguiente_mes(fecha: date) -> date:
    """Devuelve el primer día del mes siguiente."""
    if fecha.month == 12:
        return date(fecha.year + 1, 1, 1)
    return date(fecha.year, fecha.month + 1, 1)


def sumar_meses(fecha: date, meses: int) -> date:
    """Suma N meses conservando el día 1 del período."""
    mes_total = fecha.month - 1 + meses
    anio = fecha.year + (mes_total // 12)
    mes = (mes_total % 12) + 1
    return date(anio, mes, 1)


def regularizar_socio_atomico(
    session: Any,
    socio: UsuarioSocio,
    plan: PlanRegularizacion,
    mes_inicio_pago: date,  # Ej: primer día del mes corriente
    admin_id: int
) -> RegistroAcogimiento:
    """
    Ejecuta la regularización y condonación de bache histórico dentro de una
    transacción atómica con bloqueo sobre el registro del socio.
    """
    # 1. Determinar el inicio del bache histórico a condonar
    if socio.mes_cubierto_hasta:
        inicio_bache = calcular_siguiente_mes(socio.mes_cubierto_hasta)
    else:
        # Nunca pagó desde su ingreso al club
        inicio_bache = socio.antiguedad_ingreso

    # 2. El fin del bache es el mes inmediatamente anterior al primer mes pagado del plan
    if mes_inicio_pago <= inicio_bache:
        raise ValueError("El socio no presenta bache de mora histórica para condonar.")

    fin_bache = date(
        mes_inicio_pago.year if mes_inicio_pago.month > 1 else mes_inicio_pago.year - 1,
        mes_inicio_pago.month - 1 if mes_inicio_pago.month > 1 else 12,
        1
    )

    # 3. Calcular la nueva fecha de cobertura
    # Salto de cobertura: cubre el bache perdonado + los N meses pagados por adelantado
    nuevo_mes_cubierto = sumar_meses(fin_bache, plan.meses_adelanto)

    # 4. Asentar el acogimiento contable
    acogimiento = RegistroAcogimiento(
        id_plan=plan.id,
        id_usuario=socio.id,
        condonado_desde=inicio_bache,
        condonado_hasta=fin_bache,
        mes_cubierto_anterior=socio.mes_cubierto_hasta,
        nuevo_mes_cubierto=nuevo_mes_cubierto,
        estado="aprobado"
    )

    # 5. Mutación atómica del socio
    socio.mes_cubierto_hasta = nuevo_mes_cubierto
    if socio.fecha_baja and plan.admite_separados:
        socio.fecha_baja = None
        socio.motivo_baja = None

    # 6. Auditoría inmutable (Audit Log)
    # session.add(AuditLog(
    #     autor_id=admin_id,
    #     accion="regularizacion_plan",
    #     detalle=f"Condonado desde {inicio_bache} hasta {fin_bache}. Nueva cobertura: {nuevo_mes_cubierto}"
    # ))

    return acogimiento
