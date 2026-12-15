"""De onde veio o sol do dia: satélite ou arquivo (item 4 das melhorias).

Revision ID: 20261215_0063
Revises: 20261215_0062

Só acrescenta uma coluna opcional em ``daily_climate_observations``; nada
existente muda e as linhas antigas ficam com ``NULL`` até a próxima coleta.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261215_0063"
down_revision = "20261215_0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "daily_climate_observations",
        sa.Column("irradiation_source", sa.String(length=40), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("daily_climate_observations", "irradiation_source")
