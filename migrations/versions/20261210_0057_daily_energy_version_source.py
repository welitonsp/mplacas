"""Record prior reading source on future changes, without backfilling history."""
from alembic import op
import sqlalchemy as sa

revision = "20261210_0057"
down_revision = "20261210_0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("daily_energy_versions", sa.Column("source", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("daily_energy_versions", "source")
