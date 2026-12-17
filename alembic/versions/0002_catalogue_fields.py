"""catalogue enrichment + publish state

Revision ID: 0002_catalogue
Revises: 0001_initial
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_catalogue"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("products", sa.Column("description", sa.Text()))
    op.add_column("products", sa.Column("primary_image_path", sa.String(length=1024)))
    op.add_column("products", sa.Column("wc_image_id", sa.Integer()))
    op.add_column("products", sa.Column("wc_image_url", sa.String(length=1024)))
    op.add_column("products", sa.Column("category_name", sa.String(length=255)))
    op.add_column("products", sa.Column("wc_category_id", sa.Integer()))
    op.add_column(
        "products", sa.Column("listed", sa.Boolean(), server_default=sa.text("false"))
    )
    op.add_column(
        "products", sa.Column("publish_state", sa.String(length=32), server_default="draft")
    )
    op.add_column("products", sa.Column("publish_error", sa.Text()))
    op.add_column("products", sa.Column("last_published_at", sa.DateTime(timezone=True)))
    op.create_index("ix_products_publish_state", "products", ["publish_state"])


def downgrade() -> None:
    op.drop_index("ix_products_publish_state", table_name="products")
    for col in [
        "last_published_at",
        "publish_error",
        "publish_state",
        "listed",
        "wc_category_id",
        "category_name",
        "wc_image_url",
        "wc_image_id",
        "primary_image_path",
        "description",
    ]:
        op.drop_column("products", col)
