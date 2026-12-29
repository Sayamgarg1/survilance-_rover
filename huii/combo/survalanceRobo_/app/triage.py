"""Rule-based triage and TF-IDF duplicate detection module.

All automated outputs are strictly labeled 'Recommendation' and never presented as confirmed facts.
"""

import secrets
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import DuplicateGroup, Report, utc_now

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "safety": (
        "fire", "smoke", "spark", "sparks", "burning", "injury", "injured", "bleeding",
        "electric", "exposed wire", "wiring", "hazard", "locked", "trapped", "harassment",
        "threat", "assault", "unsafe", "emergency", "handrail", "mirror", "dark", "floodlight",
        "reverse", "gas", "alarm", "exit",
    ),
    "sanitation": (
        "washroom", "restroom", "toilet", "bathroom", "leak", "leaking", "pipe", "sewage",
        "overflow", "trash", "garbage", "waste", "flies", "odor", "smell", "dirty", "soap",
        "clean", "hygiene", "drain", "mold", "tiles",
    ),
    "accessibility": (
        "ramp", "elevator", "lift", "wheelchair", "braille", "accessible", "disability",
        "door opener", "push-plate", "automatic door", "tactile", "mobility", "handicap",
    ),
    "academics": (
        "lecture", "projector", "hdmi", "classroom", "lab", "whiteboard", "exam", "seminar",
        "workstation", "cad", "faculty", "syllabus", "course", "grades", "audio",
    ),
    "student services": (
        "registrar", "transcript", "id card", "smartcard", "counseling", "advising", "hostel office",
        "scholarship", "financial aid", "counter", "desk", "cafeteria", "dining", "hostel access",
    ),
    "infrastructure": (
        "power", "outlet", "socket", "flicker", "led", "window", "seeping", "rainwater", "fan",
        "ventilation", "ac", "air conditioning", "wifi", "network", "roof", "wall", "chair",
        "desk", "acoustic", "panel", "plumbing", "broken",
    ),
}

URGENCY_KEYWORDS: tuple[str, ...] = (
    "fire",
    "smoke",
    "spark",
    "sparks",
    "burning",
    "injury",
    "injured",
    "bleeding",
    "electric",
    "exposed wire",
    "wiring",
    "gas",
    "leak",
    "flood",
    "locked",
    "trapped",
    "harassment",
    "assault",
    "threat",
    "slip hazard",
    "emergency",
)


def predict_category(text: str) -> tuple[str, str, list[str]]:
    """Predict best-fit category using transparent keyword matching."""
    lowered = text.lower()
    scores: dict[str, list[str]] = {}
    for category, keywords in CATEGORY_KEYWORDS.items():
        hits = [kw for kw in keywords if kw in lowered]
        if hits:
            scores[category] = hits

    if not scores:
        return "other", "Low", []

    best_cat, best_hits = max(scores.items(), key=lambda kv: (len(kv[1]), kv[0]))
    count = len(best_hits)
    confidence = "High" if count >= 3 else ("Medium" if count == 2 else "Low")
    return best_cat, confidence, best_hits


def assess_urgency(text: str, report_type: str = "complaint") -> tuple[bool, str, str | None]:
    """Flag urgent reports using transparent keyword rules and return the explicit reason."""
    lowered = text.lower()
    matched = [kw for kw in URGENCY_KEYWORDS if kw in lowered]
    if matched:
        unique_hits = list(dict.fromkeys(matched))[:5]
        reason = f"Recommendation: Flagged Urgent (matched keywords: {', '.join(unique_hits)})."
        return True, "Urgent", reason

    default_priority = "Low" if report_type == "suggestion" else "Normal"
    return False, default_priority, None


def analyze_report_text(text: str, report_type: str = "complaint") -> dict:
    """Single-function triage interface returning category + urgency recommendations."""
    rec_cat, confidence, cat_hits = predict_category(text)
    is_urgent, priority, urgency_reason = assess_urgency(text, report_type=report_type)
    return {
        "recommended_category": rec_cat,
        "confidence": confidence,
        "category_keywords": cat_hits,
        "recommended_urgent": is_urgent,
        "recommended_priority": priority,
        "urgency_reason": urgency_reason,
    }


def _report_corpus_text(report: Report) -> str:
    return f"{report.description} {report.location_text} {report.floor}".strip()


def assign_duplicate_group(
    db: Session,
    report: Report,
    threshold: float | None = None,
) -> DuplicateGroup | None:
    """Cluster report into a recurring DuplicateGroup via TF-IDF cosine similarity within same building."""
    if report.is_withdrawn:
        return None

    settings = get_settings()
    cutoff = threshold if threshold is not None else settings.duplicate_similarity_threshold

    candidates = list(
        db.scalars(
            select(Report)
            .where(
                Report.building == report.building,
                Report.id != report.id,
                Report.is_withdrawn.is_(False),
            )
            .order_by(Report.created_at.asc(), Report.id.asc())
        )
    )
    if not candidates:
        return None

    corpus = [_report_corpus_text(c) for c in candidates] + [_report_corpus_text(report)]
    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    try:
        matrix = vectorizer.fit_transform(corpus)
    except ValueError:
        return None

    sims = cosine_similarity(matrix[-1:], matrix[:-1]).flatten()
    if len(sims) == 0:
        return None

    best_idx = int(sims.argmax())
    best_score = float(sims[best_idx])
    if best_score < cutoff:
        return None

    matched = candidates[best_idx]
    if matched.duplicate_group_id is not None:
        group = db.get(DuplicateGroup, matched.duplicate_group_id)
        if group is not None:
            report.duplicate_group_id = group.id
            return group

    snippet = matched.description.strip().splitlines()[0][:72]
    group = DuplicateGroup(
        group_code=f"GRP-{utc_now().year}-{secrets.token_hex(2).upper()}",
        building=report.building,
        title=f"{report.building}: {snippet}",
    )
    db.add(group)
    db.flush()
    matched.duplicate_group_id = group.id
    report.duplicate_group_id = group.id
    return group

