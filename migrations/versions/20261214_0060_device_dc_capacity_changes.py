"""Histórico da potência DC por inversor: só acrescenta, sem preencher o passado."""
from alembic import op
import sqlalchemy as sa

revision = "20261214_0060"
down_revision = "20261213_0059"
branch_labels = None
depends_on = None

TABLE = "device_dc_capacity_changes"
POLICY_NAME = "mplacas_rls_isolation"
POLICY_EXPRESSION = (
    "((EXISTS ("
    "SELECT 1 FROM public.devices AS rls_device "
    "JOIN public.plants AS rls_plant ON rls_plant.id = rls_device.plant_id "
    "WHERE rls_device.id = device_dc_capacity_changes.device_id "
    "AND rls_plant.organization_id = public.mplacas_current_organization_id()"
    ")) OR public.mplacas_platform_bypass_allowed())"
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("device_id", sa.Uuid(),
                  sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("changed_on", sa.Date(), nullable=False),
        sa.Column("previous_dc_capacity_kwp", sa.Numeric(10, 3), nullable=True),
        sa.Column("new_dc_capacity_kwp", sa.Numeric(10, 3), nullable=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "previous_dc_capacity_kwp IS NULL OR previous_dc_capacity_kwp > 0",
            name="ck_device_dc_capacity_changes_previous_positive",
        ),
        sa.CheckConstraint(
            "new_dc_capacity_kwp IS NULL OR new_dc_capacity_kwp > 0",
            name="ck_device_dc_capacity_changes_new_positive",
        ),
    )
    op.create_index(
        "ix_device_dc_capacity_changes_device_day", TABLE, ["device_id", "changed_on"]
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f'ALTER TABLE public."{TABLE}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE public."{TABLE}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f'CREATE POLICY "{POLICY_NAME}" ON public."{TABLE}" '
            f"FOR ALL USING ({POLICY_EXPRESSION}) WITH CHECK ({POLICY_EXPRESSION})"
        )


def downgrade() -> None:
    op.drop_index("ix_device_dc_capacity_changes_device_day", table_name=TABLE)
    op.drop_table(TABLE)
