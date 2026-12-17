"""named catalogues, membership, product tags

Revision ID: 0003_catalogues
Revises: 0002_catalogue
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_catalogues"
down_revision: Union[str, None] = "0002_catalogue"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("products", sa.Column("tags", sa.String(length=1024)))
    op.create_table(
        "catalogues",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=255), nullable=False, unique=True),
        sa.Column("slug", sa.String(length=255), nullable=False, unique=True),
        sa.Column("note", sa.String(length=512)),
        sa.Column("wc_category_id", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_catalogues_slug", "catalogues", ["slug"])
    op.create_table(
        "product_catalogues",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "catalogue_id",
            sa.Integer(),
            sa.ForeignKey("catalogues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("product_id", "catalogue_id", name="uq_product_catalogue"),
    )
    op.create_index("ix_product_catalogues_product_id", "product_catalogues", ["product_id"])
    op.create_index("ix_product_catalogues_catalogue_id", "product_catalogues", ["catalogue_id"])


def downgrade() -> None:
    op.drop_table("product_catalogues")
    op.drop_index("ix_catalogues_slug", table_name="catalogues")
    op.drop_table("catalogues")
    op.drop_column("products", "tags")
