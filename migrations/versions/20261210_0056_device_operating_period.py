"""Add nullable device operating dates; no inferred historical backfill."""

from alembic import op
import sqlalchemy as sa

revision = "20261210_0056"
down_revision = "20261111_0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("devices") as batch:
        batch.add_column(sa.Column("active_from", sa.Date(), nullable=True))
        batch.add_column(sa.Column("retired_on", sa.Date(), nullable=True))
        batch.create_check_constraint(
            "ck_devices_operating_period",
            "retired_on IS NULL OR (active_from IS NOT NULL AND retired_on > active_from)",
        )


def downgrade() -> None:
    with op.batch_alter_table("devices") as batch:
        batch.drop_constraint("ck_devices_operating_period", type_="check")
        batch.drop_column("retired_on")
        batch.drop_column("active_from")
