"""Curva de potência do dia por inversor, a cada ~5 minutos (item 3 das melhorias).

Revision ID: 20261215_0062
Revises: 20261215_0061

Só acrescenta uma tabela nova; nada existente muda. Uma linha por inversor e
dia, com os pontos num JSON compacto (~170 pares por dia). RLS forçado com a
mesma política de escopo por inversor de ``device_dc_capacity_changes``.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261215_0062"
down_revision = "20261215_0061"
branch_labels = None
depends_on = None

TABLE = "device_day_curves"
POLICY_NAME = "mplacas_rls_isolation"
POLICY_EXPRESSION = (
    "((EXISTS ("
    "SELECT 1 FROM public.devices AS rls_device "
    "JOIN public.plants AS rls_plant ON rls_plant.id = rls_device.plant_id "
    "WHERE rls_device.id = device_day_curves.device_id "
    "AND rls_plant.organization_id = public.mplacas_current_organization_id()"
    ")) OR public.mplacas_platform_bypass_allowed())"
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "device_id",
            sa.Uuid(),
            sa.ForeignKey("devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("curve_date", sa.Date(), nullable=False),
        sa.Column("points", sa.JSON(), nullable=False),
        sa.Column("reported_as", sa.String(20), nullable=False),
        sa.Column("curve_kwh", sa.Numeric(10, 3), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "device_id", "curve_date", name="uq_device_day_curves_device_date"
        ),
        sa.CheckConstraint(
            "reported_as IN ('POWER_W', 'POWER_KW', 'CUMULATIVE_KWH', 'CUMULATIVE_WH')",
            name="ck_device_day_curves_reported_as",
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f'ALTER TABLE public."{TABLE}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE public."{TABLE}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f'CREATE POLICY "{POLICY_NAME}" ON public."{TABLE}" '
            f"FOR ALL USING ({POLICY_EXPRESSION}) WITH CHECK ({POLICY_EXPRESSION})"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."{TABLE}"')
    op.drop_table(TABLE)
