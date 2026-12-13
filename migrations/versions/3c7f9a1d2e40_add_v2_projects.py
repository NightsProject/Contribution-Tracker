"""add v2 projects, memberships, join links, and project ledgers

Revision ID: 3c7f9a1d2e40
Revises: c185a38d4192
Create Date: 2026-12-13 22:30:00.000000

"""
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3c7f9a1d2e40"
down_revision: Union[str, None] = "c185a38d4192"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RESERVED_USERNAMES = {
    "admin",
    "administrator",
    "api",
    "account",
    "login",
    "logout",
    "signup",
    "setup",
    "dashboard",
    "contributions",
    "expenses",
    "projects",
    "invitations",
    "users",
    "user",
    "join",
    "healthz",
    "static",
    "me",
    "support",
    "root",
}


def username_base(email: str) -> str:
    local_part = (email or "").split("@", 1)[0].lower()
    cleaned = re.sub(r"[^a-z0-9_]+", "_", local_part).strip("_")
    if len(cleaned) < 3:
        cleaned = f"user_{cleaned}".strip("_")
    base = cleaned[:24]
    return f"{base}_user" if base in RESERVED_USERNAMES else base


def upgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("username", sa.String(length=30), nullable=True))

    users = sa.table("users", sa.column("id", sa.Uuid()), sa.column("email"), sa.column("username"))
    used: set[str] = set()
    rows = bind.execute(sa.select(users.c.id, users.c.email)).all()
    for user_id, email in rows:
        base = username_base(email)
        candidate = base
        suffix = 1
        while candidate in used:
            suffix += 1
            candidate = f"{base}{suffix}"[:30]
        used.add(candidate)
        bind.execute(
            sa.update(users).where(users.c.id == user_id).values(username=candidate)
        )

    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "username", existing_type=sa.String(length=30), nullable=False
        )
        batch_op.create_index("ix_users_username", ["username"], unique=True)

    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("payment_instructions", sa.String(length=5000), nullable=True),
        sa.Column(
            "visibility",
            sa.Enum(
                "PUBLIC",
                "PRIVATE",
                name="project_visibility",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "ARCHIVED",
                name="project_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_projects_owner_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
    )
    op.create_index("ix_projects_visibility_status", "projects", ["visibility", "status"])
    op.create_index("ix_projects_owner_id", "projects", ["owner_id"])

    op.create_table(
        "project_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "OWNER",
                "CO_OWNER",
                "MEMBER",
                name="project_role",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_project_members_project_id_projects")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_project_members_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_members")),
        sa.UniqueConstraint(
            "project_id", "user_id", name="uq_project_members_project_user"
        ),
    )
    op.create_index("ix_project_members_user_id", "project_members", ["user_id"])

    op.create_table(
        "project_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("inviter_id", sa.Uuid(), nullable=False),
        sa.Column("invitee_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "ACCEPTED",
                "DECLINED",
                "REVOKED",
                name="project_invitation_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_invitations_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["inviter_id"],
            ["users.id"],
            name=op.f("fk_project_invitations_inviter_id_users"),
        ),
        sa.ForeignKeyConstraint(
            ["invitee_id"],
            ["users.id"],
            name=op.f("fk_project_invitations_invitee_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_invitations")),
    )
    op.create_index(
        "ix_project_invitations_invitee_status",
        "project_invitations",
        ["invitee_id", "status"],
    )

    op.create_table(
        "project_join_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_join_links_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_project_join_links_created_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_join_links")),
        sa.UniqueConstraint("project_id", name=op.f("uq_project_join_links_project_id")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_project_join_links_token_hash")),
    )

    op.create_table(
        "project_ledger_locks",
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_ledger_locks_project_id_projects"),
        ),
        sa.PrimaryKeyConstraint("project_id", name=op.f("pk_project_ledger_locks")),
    )

    op.create_table(
        "project_contributions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount_centavos", sa.Integer(), nullable=False),
        sa.Column("payment_reference", sa.String(length=200), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("proof_file_key", sa.String(length=500), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "APPROVED",
                "REJECTED",
                "REVERSED",
                name="project_contribution_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=1000), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_reason", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "amount_centavos > 0",
            name=op.f("ck_project_contributions_amount_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_contributions_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_project_contributions_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
            name=op.f("fk_project_contributions_reviewed_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_contributions")),
    )
    op.create_index(
        "ix_project_contributions_project_status",
        "project_contributions",
        ["project_id", "status"],
    )
    op.create_index("ix_project_contributions_user_id", "project_contributions", ["user_id"])

    op.create_table(
        "project_expenses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("amount_centavos", sa.Integer(), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("receipt_file_key", sa.String(length=500), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "POSTED",
                "REVERSED",
                name="project_expense_status",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("reversed_by", sa.Uuid(), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_reason", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "amount_centavos > 0", name=op.f("ck_project_expenses_amount_positive")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_project_expenses_project_id_projects"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_project_expenses_created_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["reversed_by"], ["users.id"], name=op.f("fk_project_expenses_reversed_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_project_expenses")),
    )
    op.create_index(
        "ix_project_expenses_project_status", "project_expenses", ["project_id", "status"]
    )


def downgrade() -> None:
    op.drop_index("ix_project_expenses_project_status", table_name="project_expenses")
    op.drop_table("project_expenses")
    op.drop_index("ix_project_contributions_user_id", table_name="project_contributions")
    op.drop_index(
        "ix_project_contributions_project_status", table_name="project_contributions"
    )
    op.drop_table("project_contributions")
    op.drop_table("project_ledger_locks")
    op.drop_table("project_join_links")
    op.drop_index(
        "ix_project_invitations_invitee_status", table_name="project_invitations"
    )
    op.drop_table("project_invitations")
    op.drop_index("ix_project_members_user_id", table_name="project_members")
    op.drop_table("project_members")
    op.drop_index("ix_projects_owner_id", table_name="projects")
    op.drop_index("ix_projects_visibility_status", table_name="projects")
    op.drop_table("projects")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_username")
        batch_op.drop_column("username")
