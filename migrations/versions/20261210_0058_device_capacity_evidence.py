"""Add explicit dated device maximum AC evidence without historical backfill."""
from alembic import op
import sqlalchemy as sa

revision = "20261210_0058"
down_revision = "20261210_0057"
branch_labels = None
depends_on = None

TABLE = "device_capacity_evidence"
POLICY_NAME = "mplacas_rls_isolation"
POLICY_EXPRESSION = (
    "((EXISTS ("
    "SELECT 1 FROM public.devices AS rls_device "
    "JOIN public.plants AS rls_plant ON rls_plant.id = rls_device.plant_id "
    "WHERE rls_device.id = device_capacity_evidence.device_id "
    "AND rls_plant.organization_id = public.mplacas_current_organization_id()"
    ")) OR public.mplacas_platform_bypass_allowed())"
)


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("device_id", sa.Uuid(),
                  sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("max_ac_output_kw", sa.Numeric(10, 3), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("evidence_ref", sa.String(200), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("device_id", "valid_from", name="uq_device_capacity_evidence_start"),
        sa.CheckConstraint("valid_until > valid_from", name="ck_device_capacity_evidence_interval"),
        sa.CheckConstraint(
            "max_ac_output_kw > 0 AND max_ac_output_kw <= 9999999.999",
            name="ck_device_capacity_evidence_power",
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
    op.drop_table(TABLE)
