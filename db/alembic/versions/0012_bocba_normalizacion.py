"""BOCBA — normaliza organismos y reclasifica avisos tomados como normas

Revision ID: 0012_bocba_normalizacion
Revises: 0011_alerta_fuentes
Create Date: 2026-12-11

Corrige datos ya cargados con dos defectos del conector (arreglados en
``vigia_connectors.bocba``):

- La API deja guiones colgados en el organismo ("Ministerio de Salud-"), que
  partían en dos al mismo organismo en estadísticas y reportes.
- En las secciones que no publican normas (Comunicados y Avisos,
  Licitaciones, Edictos) el "tipo" es un rótulo temático: una convocatoria
  bajo "Ley 1624 - …" quedaba clasificada como LEY.

Solo toca filas de la fuente ``bocba``. No tiene downgrade útil: los valores
viejos eran errores.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0012_bocba_normalizacion"
down_revision: Union[str, None] = "0011_alerta_fuentes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BOCBA = "source_id IN (SELECT id FROM source_catalog WHERE code = 'bocba')"


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE norma
        SET organismo = btrim(rtrim(btrim(organismo), '-'))
        WHERE {_BOCBA}
          AND organismo ~ '[-[:space:]]$'
        """
    )
    op.execute(
        f"""
        UPDATE norma
        SET tipo = 'OTRA'
        WHERE {_BOCBA}
          AND tipo <> 'OTRA'
          AND bora_seccion IN (
            'Comunicados y Avisos', 'Licitaciones',
            'Edictos Oficiales', 'Edictos Particulares'
          )
        """
    )


def downgrade() -> None:
    pass
