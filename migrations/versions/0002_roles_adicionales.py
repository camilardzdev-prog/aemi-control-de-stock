"""Roles adicionales: caja, depósito y auditor.

Solo amplía el ENUM ``usuarios.rol`` (agregar valores al final no reescribe datos).
Los permisos de cada rol están en app/security/permisos.py; la base solo guarda el rol.

Volver atrás (``downgrade``) solo es posible si ningún usuario tiene uno de los roles
nuevos: así nunca se pierde ni se cambia el rol de nadie sin que lo decida el negocio.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ANTERIORES = ("admin", "empleado")
NUEVOS = ("admin", "empleado", "caja", "deposito", "auditor")


def upgrade() -> None:
    op.alter_column(
        "usuarios",
        "rol",
        existing_type=sa.Enum(*ANTERIORES, name="rol_usuario"),
        type_=sa.Enum(*NUEVOS, name="rol_usuario"),
        existing_nullable=False,
    )


def downgrade() -> None:
    conexion = op.get_bind()
    en_uso = conexion.execute(
        sa.text("SELECT COUNT(*) FROM usuarios WHERE rol NOT IN ('admin', 'empleado')")
    ).scalar()
    if en_uso:
        raise RuntimeError(
            f"Hay {en_uso} usuario(s) con roles caja, deposito o auditor: asignales "
            "admin o empleado antes de volver a la versión anterior del esquema."
        )
    op.alter_column(
        "usuarios",
        "rol",
        existing_type=sa.Enum(*NUEVOS, name="rol_usuario"),
        type_=sa.Enum(*ANTERIORES, name="rol_usuario"),
        existing_nullable=False,
    )
