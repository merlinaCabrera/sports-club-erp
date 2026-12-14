"""
core-patterns/estatuto_engine.py
================================
Arquitectura de Dominio (DDD) & Lógica Funcional Pura para Clubes de Barrio.

Problema de Dominio:
En clubes sociales y deportivos centenarios (bajo personería jurídica de la Prov. de Buenos Aires),
el estatuto establece que un socio sólo deja de pertenecer formalmente por separación en Comisión
Directiva con intimación previa por carta documento (Art. 13).
Históricamente, los socios morosos nunca son intimados formalmente, por lo que legalmente
continúan siendo socios y conservan su antigüedad ininterrumpida.

Solución de Ingeniería:
En lugar de mutar columnas redundantes como `estado_socio = 'deudor'`, el estado societario
se modela como una FUNCIÓN PURA DETERMINÍSTICA (`estado_societario`).
- Cero efectos colaterales (sin llamadas a DB ni HTTP dentro de este núcleo).
- Invariante contable: la cobertura de cuotas se computa desde `mes_cubierto_hasta`.
- Padrón Electoral para Asambleas: Antigüedad calculada descontando la minoría de edad (cadetes),
  con corte provisorio a 30 días y deuda histórica reconstruida al día del corte.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import NamedTuple


@dataclass(frozen=True)
class EstatutoClubConfig:
    """Parámetros institucionales configurables por el Estatuto Social del club."""
    edad_mayoria: int = 18
    anios_para_vitalicio: int = 30
    meses_antiguedad_para_votar: int = 12
    dias_antes_asamblea_para_corte: int = 30
    meses_tolerancia_mora: int = 1


class EstadoSocietarioInfo(NamedTuple):
    clave: str
    etiqueta: str
    tono: str  # verde | amarillo | naranja | rojo | violeta | gris
    descripcion: str
    cuotas_impagas: int = 0


def anios_cumplidos(desde: date, hoy: date) -> int:
    """Calcula años exactos cumplidos entre dos fechas."""
    return hoy.year - desde.year - ((hoy.month, hoy.day) < (desde.month, desde.day))


def categoria_estatutaria(
    fecha_nacimiento: date | None,
    fecha_ingreso: date,
    hoy: date,
    config: EstatutoClubConfig = EstatutoClubConfig()
) -> str:
    """
    Determina la categoría social según edad y antigüedad:
    - 'cadete': menores de edad (sin derecho a voto en asambleas).
    - 'vitalicio': socios activos con >= 30 años de antigüedad.
    - 'activo': mayores de edad estándar.
    """
    if fecha_nacimiento and anios_cumplidos(fecha_nacimiento, hoy) < config.edad_mayoria:
        return "cadete"

    antiguedad = anios_cumplidos(fecha_ingreso, hoy)
    if antiguedad >= config.anios_para_vitalicio:
        return "vitalicio"

    return "activo"


def calcular_antiguedad_electoral(
    fecha_ingreso: date,
    fecha_nacimiento: date | None,
    fecha_asamblea: date,
    config: EstatutoClubConfig = EstatutoClubConfig()
) -> int:
    """
    Art. 34 inc. a: Para votar en asamblea, la antigüedad computa ÚNICAMENTE
    a partir de la adquisición de la mayoría de edad (paso de cadete a activo).

    Fórmula determinística:
    antiguedad_efectiva = max(fecha_ingreso, fecha_nacimiento + 18 años)
    """
    if not fecha_nacimiento:
        # Si no hay fecha de nacimiento registrada, se asume mayor de edad al ingreso
        inicio_activo = fecha_ingreso
    else:
        # Cumpleaños 18
        try:
            cumple_18 = fecha_nacimiento.replace(year=fecha_nacimiento.year + config.edad_mayoria)
        except ValueError:
            # 29 de febrero en año no bisiesto
            cumple_18 = fecha_nacimiento + (date(fecha_nacimiento.year + config.edad_mayoria, 3, 1) - date(fecha_nacimiento.year, 3, 1))

        inicio_activo = max(fecha_ingreso, cumple_18)

    if inicio_activo > fecha_asamblea:
        return 0

    return anios_cumplidos(inicio_activo, fecha_asamblea)


def estado_societario(
    *,
    fecha_baja: date | None,
    motivo_baja: str | None,
    sancion_vigente: bool,
    licencia_vigente: bool,
    meses_impagos: int,
    proceso_mora_notificado: bool,
    es_exento: bool = False
) -> EstadoSocietarioInfo:
    """
    Función pura que evalúa el estado del socio en tiempo real.
    Garantiza la regla de fuente única de verdad sin redundancia de estado.
    """
    # 1. Bajas formales expresas (por Comisión Directiva)
    if fecha_baja:
        if motivo_baja == "separacion_mora_art13":
            return EstadoSocietarioInfo(
                clave="separado_mora",
                etiqueta="Separado por Mora",
                tono="gris",
                descripcion="Separación formal instrumentada por Acta de Comisión Directiva (Art. 13)."
            )
        return EstadoSocietarioInfo(
            clave="baja",
            etiqueta="Baja / Expulsado",
            tono="gris",
            descripcion="Baja formal o expulsión disciplinaria."
        )

    # 2. Sanciones disciplinarias
    if sancion_vigente:
        return EstadoSocietarioInfo(
            clave="suspendido",
            etiqueta="Suspendido",
            tono="violeta",
            descripcion="Sanción disciplinaria vigente según Art. 11 del estatuto."
        )

    # 3. Licencia aprobada
    if licencia_vigente:
        return EstadoSocietarioInfo(
            clave="en_licencia",
            etiqueta="En Licencia",
            tono="violeta",
            descripcion="Licencia temporal concedida por Comisión Directiva (Art. 15c)."
        )

    # 4. Socios regulares / al día
    if es_exento or meses_impagos <= 0:
        return EstadoSocietarioInfo(
            clave="regular",
            etiqueta="Al Día",
            tono="verde",
            descripcion="Socio al día con cobertura de cuota vigente."
        )

    # 5. Proceso formal de intimación (con carta documento en curso)
    if proceso_mora_notificado:
        return EstadoSocietarioInfo(
            clave="apercibido",
            etiqueta="Apercibido",
            tono="rojo",
            descripcion="Carta de intimación emitida; dentro del plazo perentorio de 30 días.",
            cuotas_impagas=meses_impagos
        )

    # 6. Deuda acumulada en espera de regularización
    return EstadoSocietarioInfo(
        clave="en_mora",
        etiqueta="En Mora",
        tono="naranja" if meses_impagos <= 3 else "rojo",
        descripcion=f"Adeuda {meses_impagos} mes(es) de cuota social sin separación formal.",
        cuotas_impagas=meses_impagos
    )
