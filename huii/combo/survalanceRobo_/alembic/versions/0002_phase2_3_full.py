"""Phase 2 & 3 schema: triage, duplicate groups, notes, reveal audits, robot devices and jobs.

Revision ID: 0002_phase2_3_full
Revises: 0001_phase1_initial
Create Date: 2026-11-12
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_phase2_3_full"
down_revision: Union[str, None] = "0001_phase1_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "duplicate_groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("group_code", sa.String(length=24), nullable=False),
        sa.Column("building", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("group_code", name="uq_duplicate_groups_code"),
    )
    op.create_index("ix_duplicate_groups_code", "duplicate_groups", ["group_code"])
    op.create_index("ix_duplicate_groups_building", "duplicate_groups", ["building"])

    with op.batch_alter_table("reports", schema=None) as batch_op:
        batch_op.add_column(sa.Column("is_withdrawn", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("withdrawn_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("priority", sa.String(length=20), nullable=False, server_default="Normal"))
        batch_op.add_column(sa.Column("recommended_category", sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column("recommendation_confidence", sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column("recommended_urgent", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("urgency_reason", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("duplicate_group_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("assigned_to", sa.String(length=120), nullable=True))
        batch_op.create_foreign_key(
            "fk_reports_duplicate_group_id",
            "duplicate_groups",
            ["duplicate_group_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_reports_priority", ["priority"])
        batch_op.create_index("ix_reports_duplicate_group_id", ["duplicate_group_id"])

    op.create_table(
        "report_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("author_label", sa.String(length=80), nullable=False),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_report_notes_report_id", "report_notes", ["report_id"])

    op.create_table(
        "identity_reveal_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("admin_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("revealed_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_ira_report_id", "identity_reveal_audits", ["report_id"])
    op.create_index("ix_ira_admin_user_id", "identity_reveal_audits", ["admin_user_id"])

    op.create_table(
        "admin_account_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_admin_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "robot_devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("device_uid", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("supported_buildings", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="offline"),
        sa.Column("emergency_stop", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("last_heartbeat_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("device_uid", name="uq_robot_devices_uid"),
        sa.UniqueConstraint("token_hash", name="uq_robot_devices_token_hash"),
    )
    op.create_index("ix_robot_devices_uid", "robot_devices", ["device_uid"])
    op.create_index("ix_robot_devices_token_hash", "robot_devices", ["token_hash"])

    op.create_table(
        "robot_inspection_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_code", sa.String(length=24), nullable=False),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("robot_devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by_admin_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("device_notes", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("review_outcome", sa.String(length=32), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_by_admin_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("job_code", name="uq_robot_jobs_code"),
    )
    op.create_index("ix_rij_job_code", "robot_inspection_jobs", ["job_code"])
    op.create_index("ix_rij_report_id", "robot_inspection_jobs", ["report_id"])
    op.create_index("ix_rij_device_id", "robot_inspection_jobs", ["device_id"])
    op.create_index("ix_rij_status", "robot_inspection_jobs", ["status"])

    op.create_table(
        "robot_evidence_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("robot_inspection_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(length=120), nullable=False),
        sa.Column("mime_type", sa.String(length=40), nullable=False),
        sa.Column("caption", sa.String(length=200), nullable=True),
        sa.Column("is_simulated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("captured_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_rei_job_id", "robot_evidence_images", ["job_id"])

    op.create_table(
        "robot_job_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("robot_inspection_jobs.id", ondelete="CASCADE"), nullable=True),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("robot_devices.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_label", sa.String(length=80), nullable=False),
        sa.Column("action", sa.String(length=60), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_rja_job_id", "robot_job_audits", ["job_id"])
    op.create_index("ix_rja_device_id", "robot_job_audits", ["device_id"])


def downgrade() -> None:
    op.drop_table("robot_job_audits")
    op.drop_table("robot_evidence_images")
    op.drop_table("robot_inspection_jobs")
    op.drop_table("robot_devices")
    op.drop_table("admin_account_audits")
    op.drop_table("identity_reveal_audits")
    op.drop_table("report_notes")
    with op.batch_alter_table("reports", schema=None) as batch_op:
        batch_op.drop_constraint("fk_reports_duplicate_group_id", type_="foreignkey")
        batch_op.drop_column("assigned_to")
        batch_op.drop_column("duplicate_group_id")
        batch_op.drop_column("urgency_reason")
        batch_op.drop_column("recommended_urgent")
        batch_op.drop_column("recommendation_confidence")
        batch_op.drop_column("recommended_category")
        batch_op.drop_column("priority")
        batch_op.drop_column("withdrawn_at")
        batch_op.drop_column("is_withdrawn")
    op.drop_table("duplicate_groups")

