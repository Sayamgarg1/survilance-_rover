"""Domain constants shared across models, forms, triage, robot jobs, and templates."""

REPORT_TYPES: tuple[tuple[str, str], ...] = (
    ("complaint", "Complaint"),
    ("suggestion", "Suggestion"),
)
ALLOWED_REPORT_TYPES: frozenset[str] = frozenset(k for k, _ in REPORT_TYPES)

REPORT_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("infrastructure", "Infrastructure"),
    ("sanitation", "Sanitation"),
    ("academics", "Academics"),
    ("student services", "Student Services"),
    ("safety", "Safety"),
    ("accessibility", "Accessibility"),
    ("other", "Other"),
)
ALLOWED_CATEGORIES: frozenset[str] = frozenset(k for k, _ in REPORT_CATEGORIES)

REPORT_STATUSES: tuple[str, ...] = (
    "Submitted",
    "Under Review",
    "In Progress",
    "Awaiting Inspection",
    "Resolved",
    "Rejected",
)
ALLOWED_STATUSES: frozenset[str] = frozenset(REPORT_STATUSES)

PRIORITY_LEVELS: tuple[str, ...] = ("Urgent", "High", "Normal", "Low")
ALLOWED_PRIORITIES: frozenset[str] = frozenset(PRIORITY_LEVELS)

ASSIGNABLE_TEAMS: tuple[str, ...] = (
    "Facilities Team",
    "Campus Safety",
    "IT & AV Support",
    "Sanitation Services",
    "Accessibility Office",
    "Student Affairs",
)

STATUS_BADGE_MAP: dict[str, str] = {
    "Submitted": "badge-info",
    "Under Review": "badge-indigo",
    "In Progress": "badge-amber",
    "Awaiting Inspection": "badge-cyan",
    "Resolved": "badge-emerald",
    "Rejected": "badge-rose",
}

PRIORITY_BADGE_MAP: dict[str, str] = {
    "Urgent": "badge-rose",
    "High": "badge-amber",
    "Normal": "badge-indigo",
    "Low": "badge-info",
}

BUILDING_FLOORS: tuple[str, ...] = (
    "Basement",
    "Ground Floor",
    "1st Floor",
    "2nd Floor",
    "3rd Floor",
    "4th Floor",
    "Outdoor / Courtyard",
)

AFFILIATIONS: tuple[tuple[str, str], ...] = (
    ("student", "Student"),
    ("faculty", "Faculty (Student Portal)"),
)
ALLOWED_AFFILIATIONS: frozenset[str] = frozenset(k for k, _ in AFFILIATIONS)

ROBOT_JOB_STATUSES: tuple[str, ...] = (
    "queued",
    "accepted",
    "travelling",
    "in_progress",
    "evidence_uploaded",
    "failed",
    "cancelled",
)
ALLOWED_ROBOT_JOB_STATUSES: frozenset[str] = frozenset(ROBOT_JOB_STATUSES)

ROBOT_JOB_LABELS: dict[str, str] = {
    "queued": "Queued",
    "accepted": "Accepted by Robot",
    "travelling": "Travelling to Exact Location",
    "in_progress": "Arrived & Capturing Photo",
    "evidence_uploaded": "Evidence received, review required",
    "failed": "Failed",
    "cancelled": "Cancelled",
}

ROBOT_JOB_BADGES: dict[str, str] = {
    "queued": "badge-info",
    "accepted": "badge-indigo",
    "travelling": "badge-amber",
    "in_progress": "badge-cyan",
    "evidence_uploaded": "badge-emerald",
    "failed": "badge-rose",
    "cancelled": "badge-rose",
}

# Campus GPS Coordinates (Latitude, Longitude) for Rajiv Gandhi Government College Nagrota Bagwan
CAMPUS_NAME = "Rajiv Gandhi Government College Nagrota Bagwan"
DEFAULT_CAMPUS_LAT: float = 32.086200
DEFAULT_CAMPUS_LON: float = 76.354000

CAMPUS_BUILDINGS: tuple[str, ...] = (
    "Main Academic Wing",
    "Administrative Block",
    "Central Library & Reading Hall",
    "Science & Computer Engineering Block",
    "Canteen & Student Activity Center",
    "Mechanical & Civil Workshops",
    "Sports Ground & Gymnasium",
    "Campus Main Gate & Security",
)

CAMPUS_GPS_COORDINATES: dict[str, tuple[float, float]] = {
    "Main Academic Wing": (32.086200, 76.353800),
    "Administrative Block": (32.086000, 76.353400),
    "Central Library & Reading Hall": (32.086550, 76.354250),
    "Science & Computer Engineering Block": (32.086850, 76.354600),
    "Canteen & Student Activity Center": (32.086350, 76.354900),
    "Mechanical & Civil Workshops": (32.085800, 76.354300),
    "Sports Ground & Gymnasium": (32.085400, 76.354500),
    "Campus Main Gate & Security": (32.085600, 76.353600),
}

# Fixed Autonomous Robot Patrol Path for Rajiv Gandhi Govt College Nagrota Bagwan
DEFAULT_PATROL_ROUTE: list[dict] = [
    {"index": 1, "name": "Academic Wing Pathway", "building": "Main Academic Wing", "lat": 32.086200, "lon": 76.353800, "zone": "Academics"},
    {"index": 2, "name": "Library Plaza Walkway", "building": "Central Library & Reading Hall", "lat": 32.086550, "lon": 76.354250, "zone": "Study Areas"},
    {"index": 3, "name": "Science Block Courtyard", "building": "Science & Computer Engineering Block", "lat": 32.086850, "lon": 76.354600, "zone": "Laboratories"},
    {"index": 4, "name": "Canteen Quadrangle", "building": "Canteen & Student Activity Center", "lat": 32.086350, "lon": 76.354900, "zone": "Dining & Activity"},
    {"index": 5, "name": "Workshop & Ground Perimeter", "building": "Mechanical & Civil Workshops", "lat": 32.085800, "lon": 76.354300, "zone": "Workshops & Field"},
    {"index": 6, "name": "Administrative & Main Gate Corridor", "building": "Administrative Block", "lat": 32.085600, "lon": 76.353600, "zone": "Administration"},
]

# Machine Learning Anomaly & Hazard Detections (Including Plastic Packet / Bottle under Garbage)
ML_HAZARD_TYPES: tuple[tuple[str, str, str], ...] = (
    ("garbage", "Overflowing Garbage & Litter Waste", "Warning"),
    ("plastic_packet", "Plastic Packet / Food Wrapper (Garbage)", "Warning"),
    ("plastic_bottle", "Plastic Bottle (PET Waste / Garbage)", "Warning"),
    ("fire", "Active Fire / Smoke Hazard (Siren Pins 10,14)", "Critical"),
    ("broken_bench", "Damaged College Bench / Furniture", "High"),
    ("emergency", "Emergency Obstacle / Passage Blocked", "Critical"),
    ("surveillance", "Surveillance Patrol Photo (2m Dispatch)", "Info"),
)
ALLOWED_HAZARD_TYPES: frozenset[str] = frozenset(k for k, _, _ in ML_HAZARD_TYPES)

PHOTO_ANGLES: tuple[str, ...] = (
    "0° North",
    "90° East",
    "180° South",
    "270° West",
    "360° Panoramic Scan",
)

REVIEW_OUTCOMES: tuple[tuple[str, str], ...] = (
    ("confirmed", "Confirmed — Hazard / defect verified on site"),
    ("not_confirmed", "Not Confirmed — Site issue cleared or absent"),
    ("inconclusive", "Inconclusive — Site photos unclear or obstructed"),
)
ALLOWED_REVIEW_OUTCOMES: frozenset[str] = frozenset(k for k, _ in REVIEW_OUTCOMES)
