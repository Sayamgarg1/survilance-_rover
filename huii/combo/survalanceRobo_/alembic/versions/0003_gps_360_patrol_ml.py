"""Add GPS coordinates, 360 degree inspection photos, and autonomous patrol with ML hazard detections.

Revision ID: 0003_gps_360_patrol_ml
Revises: 0002_phase2_3_full
Create Date: 2026-11-15
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0003_gps_360_patrol_ml"
down_revision: Union[str, None] = "0002_phase2_3_full"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add GPS coordinates to reports
    op.add_column("reports", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("reports", sa.Column("longitude", sa.Float(), nullable=True))
    op.add_column("reports", sa.Column("gps_accuracy", sa.Float(), nullable=True))

    # 2. Add 360 degree flag & view angle to evidence images
    op.add_column("robot_evidence_images", sa.Column("is_360", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("robot_evidence_images", sa.Column("view_angle", sa.String(length=40), nullable=True))

    # 3. Add GPS and autonomous patrol route status to robot devices
    op.add_column("robot_devices", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("robot_devices", sa.Column("longitude", sa.Float(), nullable=True))
    op.add_column("robot_devices", sa.Column("patrol_status", sa.String(length=30), nullable=False, server_default="idle"))
    op.add_column("robot_devices", sa.Column("current_waypoint", sa.String(length=120), nullable=True))
    op.add_column("robot_devices", sa.Column("patrol_route", sa.Text(), nullable=True))

    # 4. Create patrol incidents table for autonomous ML hazard detection alerts
    op.create_table(
        "patrol_incidents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_code", sa.String(length=24), nullable=False),
        sa.Column("device_id", sa.Integer(), sa.ForeignKey("robot_devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("hazard_type", sa.String(length=40), nullable=False),
        sa.Column("hazard_label", sa.String(length=120), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False, server_default="High"),
        sa.Column("confidence_score", sa.Float(), nullable=False, server_default="0.90"),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("location_name", sa.String(length=180), nullable=False),
        sa.Column("image_filename", sa.String(length=120), nullable=False),
        sa.Column("detection_summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="active_alert"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
        sa.Column("acknowledged_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("incident_code", name="uq_patrol_incidents_code"),
    )
    op.create_index("ix_pi_incident_code", "patrol_incidents", ["incident_code"])
    op.create_index("ix_pi_device_id", "patrol_incidents", ["device_id"])
    op.create_index("ix_pi_hazard_type", "patrol_incidents", ["hazard_type"])
    op.create_index("ix_pi_status", "patrol_incidents", ["status"])
    op.create_index("ix_pi_created_at", "patrol_incidents", ["created_at"])


def downgrade() -> None:
    op.drop_table("patrol_incidents")
    with op.batch_alter_table("robot_devices", schema=None) as batch_op:
        batch_op.drop_column("patrol_route")
        batch_op.drop_column("current_waypoint")
        batch_op.drop_column("patrol_status")
        batch_op.drop_column("longitude")
        batch_op.drop_column("latitude")
    with op.batch_alter_table("robot_evidence_images", schema=None) as batch_op:
        batch_op.drop_column("view_angle")
        batch_op.drop_column("is_360")
    with op.batch_alter_table("reports", schema=None) as batch_op:
        batch_op.drop_column("gps_accuracy")
        batch_op.drop_column("longitude")
        batch_op.drop_column("latitude")
