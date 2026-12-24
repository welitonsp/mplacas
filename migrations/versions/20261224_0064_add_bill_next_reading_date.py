"""Add next_reading_date to utility_bills.

Revision ID: 20261224_0064
Revises: 20261215_0063

ADR-104: a fatura traz impressa a data da próxima leitura; a previsão da
próxima fatura passa a usá-la em vez da mediana dos intervalos. Coluna
nullable, sem backfill: fatura antiga (`NULL`) segue pela mediana até o PDF
completar os campos vazios (`billing/completion.py`).
"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_0064"
down_revision = "20261215_0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("utility_bills") as batch:
        batch.add_column(sa.Column("next_reading_date", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("utility_bills") as batch:
        batch.drop_column("next_reading_date")
