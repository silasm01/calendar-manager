"""plugin settings in the database, and modules

Revision ID: 0006
Revises: 0005
"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel
from alembic import op


revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ("source", "target"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('settings', sqlmodel.sql.sqltypes.AutoString(), nullable=False,
                                          server_default='{}'))
            batch_op.add_column(sa.Column('secrets', sqlmodel.sql.sqltypes.AutoString(), nullable=False,
                                          server_default=''))
    op.create_table(
        'module',
        sa.Column('key', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('settings', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )


def downgrade() -> None:
    op.drop_table('module')
    for table in ("target", "source"):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('secrets')
            batch_op.drop_column('settings')
