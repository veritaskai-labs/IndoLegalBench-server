"""add language to users

Revision ID: a3c5e7f91d24
Revises: ff8f38c22a8e
Create Date: 2026-11-28 22:00:00.000000

Perubahan:
- Buat enum user_language_enum (en, id)
- Tambah kolom users.language NOT NULL dengan bawaan 'en', sehingga akun
  yang sudah ada otomatis berbahasa Inggris (PBI-26 AC1)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a3c5e7f91d24"  # pragma: allowlist secret
down_revision: str | None = "ff8f38c22a8e"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

user_language_enum = postgresql.ENUM("en", "id", name="user_language_enum", create_type=False)


def upgrade() -> None:
    user_language_enum.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "users",
        sa.Column("language", user_language_enum, nullable=False, server_default="en"),
    )


def downgrade() -> None:
    op.drop_column("users", "language")
    user_language_enum.drop(op.get_bind(), checkfirst=True)
