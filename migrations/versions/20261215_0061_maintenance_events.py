"""Diário de manutenção da usina: limpezas, visitas e outras (ADR-107).

Revision ID: 20261215_0061
Revises: 20261214_0060

Só acrescenta uma tabela nova; nada existente muda. RLS forçado com a mesma
política de escopo por usina de ``next_bill_forecast_snapshots``.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261215_0061"
down_revision = "20261214_0060"
branch_labels = None
depends_on = None

TABLE = "maintenance_events"
INDEX = "ix_maintenance_events_plant_day"
POLICY_NAME = "mplacas_rls_isolation"
POLICY_EXPRESSION = (
    "((EXISTS ("
    "SELECT 1 FROM public.plants AS rls_plant "
    "WHERE rls_plant.id = maintenance_events.plant_id "
    "AND rls_plant.organization_id = public.mplacas_current_organization_id()"
    ")) OR public.mplacas_platform_bypass_allowed())"
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "plant_id",
            sa.Uuid(),
            sa.ForeignKey("plants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("note", sa.String(280), nullable=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('CLEANING', 'TECHNICIAN_VISIT', 'OTHER')",
            name="ck_maintenance_events_kind",
        ),
    )
    op.create_index(INDEX, TABLE, ["plant_id", "occurred_on"])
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
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_table(TABLE)
