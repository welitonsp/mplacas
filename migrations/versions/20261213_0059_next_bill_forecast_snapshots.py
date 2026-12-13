"""Add next_bill_forecast_snapshots (previsão da próxima fatura guardada por dia).

Revision ID: 20261213_0059
Revises: 20261210_0058

INT-014, etapa 6 (ADR-104): o job diário guarda a previsão da próxima fatura
de cada usina, uma linha por dia, nunca reescrita. Quando a fatura chegar dá
para comparar o previsto com o que veio. Só acrescenta uma tabela nova; nada
existente muda. RLS forçado com a mesma política de escopo por usina de
``meter_readings``.
"""

from alembic import op
import sqlalchemy as sa

revision = "20261213_0059"
down_revision = "20261210_0058"
branch_labels = None
depends_on = None

TABLE = "next_bill_forecast_snapshots"
INDEX = "ix_next_bill_forecast_snapshots_plant_id"
POLICY_NAME = "mplacas_rls_isolation"
POLICY_EXPRESSION = (
    "((EXISTS ("
    "SELECT 1 FROM public.plants AS rls_plant "
    "WHERE rls_plant.id = next_bill_forecast_snapshots.plant_id "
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
        sa.Column("forecast_date", sa.Date(), nullable=False),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False),
        sa.Column("reference_month", sa.String(7), nullable=True),
        sa.Column("cycle_start", sa.Date(), nullable=True),
        sa.Column("expected_reading_date", sa.Date(), nullable=True),
        sa.Column("likely_production_kwh", sa.Numeric(12, 3), nullable=True),
        sa.Column("likely_credit_balance_end_kwh", sa.Numeric(12, 3), nullable=True),
        sa.Column("likely_bill_estimate_brl", sa.Numeric(12, 2), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "plant_id", "forecast_date", name="uq_next_bill_forecast_snapshots_plant_date"
        ),
    )
    op.create_index(INDEX, TABLE, ["plant_id"])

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
