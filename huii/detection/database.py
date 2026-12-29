import sqlite3
import json
import csv
import io
import time
import uuid
import logging
from typing import List, Dict, Any, Optional, Tuple
from config import DB_PATH

logger = logging.getLogger("Database")

def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Create all necessary tables and indexes if they do not exist."""
    conn = get_connection()
    cursor = conn.cursor()

    # Detections table for captured items
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS detections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        detection_uid TEXT UNIQUE NOT NULL,
        timestamp TEXT NOT NULL,
        class_name TEXT NOT NULL,
        category TEXT NOT NULL,
        confidence REAL NOT NULL,
        raw_image_path TEXT NOT NULL,
        annotated_image_path TEXT NOT NULL,
        latitude REAL,
        longitude REAL,
        area_name TEXT,
        sharpness REAL,
        bbox_json TEXT,
        metadata_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Alerts log for fire, smoke, and critical events
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        alert_type TEXT NOT NULL,
        severity TEXT NOT NULL,
        message TEXT NOT NULL,
        location TEXT,
        siren_activated INTEGER DEFAULT 0,
        resolved_at TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Telemetry history for rover path tracking
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS telemetry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        speed REAL,
        heading REAL,
        obstacle_front_cm REAL,
        obstacle_back_cm REAL,
        battery_pct REAL
    );
    """)

    # Indices for fast queries and filtering
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_detections_category ON detections(category);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_detections_class ON detections(class_name);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_detections_timestamp ON detections(timestamp);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_alerts_timestamp ON alerts(timestamp);")

    conn.commit()
    conn.close()
    logger.info("Database initialized successfully.")

def json_serializer(obj):
    """Ensure numpy numbers, sets, and custom types serialize cleanly."""
    if hasattr(obj, "item"):
        return obj.item()
    if hasattr(obj, "tolist"):
        return obj.tolist()
    return str(obj)

def insert_detection(data: Dict[str, Any]) -> int:
    """Insert a new validated capture record into SQLite."""
    conn = get_connection()
    cursor = conn.cursor()

    uid = data.get("detection_uid") or str(uuid.uuid4())[:8]
    ts = data.get("timestamp") or time.strftime("%Y-%m-%d %H:%M:%S")

    bbox_val = [int(v) if hasattr(v, "item") else v for v in data.get("bbox", [])]

    cursor.execute("""
    INSERT INTO detections (
        detection_uid, timestamp, class_name, category, confidence,
        raw_image_path, annotated_image_path, latitude, longitude,
        area_name, sharpness, bbox_json, metadata_json
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        uid,
        ts,
        data.get("class_name", "Unknown"),
        data.get("category", "general"),
        float(data.get("confidence", 0.0)),
        data.get("raw_image_path", ""),
        data.get("annotated_image_path", ""),
        data.get("latitude"),
        data.get("longitude"),
        data.get("area_name", "Campus"),
        float(data.get("sharpness", 0.0)),
        json.dumps(bbox_val, default=json_serializer),
        json.dumps(data.get("metadata", {}), default=json_serializer)
    ))

    det_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return det_id

def get_detections(
    limit: int = 50,
    offset: int = 0,
    category: Optional[str] = None,
    class_name: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None
) -> Tuple[List[Dict[str, Any]], int]:
    """Fetch paginated detections with filtering."""
    conn = get_connection()
    cursor = conn.cursor()

    query = "SELECT * FROM detections WHERE 1=1"
    count_query = "SELECT COUNT(*) FROM detections WHERE 1=1"
    params = []

    if category and category.lower() != "all":
        query += " AND category = ?"
        count_query += " AND category = ?"
        params.append(category)

    if class_name and class_name.lower() != "all":
        query += " AND LOWER(class_name) = LOWER(?)"
        count_query += " AND LOWER(class_name) = LOWER(?)"
        params.append(class_name)

    if date_from:
        query += " AND timestamp >= ?"
        count_query += " AND timestamp >= ?"
        params.append(date_from)

    if date_to:
        query += " AND timestamp <= ?"
        count_query += " AND timestamp <= ?"
        params.append(date_to + " 23:59:59")

    if search:
        query += " AND (class_name LIKE ? OR area_name LIKE ?)"
        count_query += " AND (class_name LIKE ? OR area_name LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])

    # Get total count
    cursor.execute(count_query, params)
    total_count = cursor.fetchone()[0]

    # Get results ordered by newest first
    query += " ORDER BY id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    cursor.execute(query, params)
    rows = cursor.fetchall()
    conn.close()

    results = []
    for r in rows:
        item = dict(r)
        try:
            item["bbox"] = json.loads(item["bbox_json"]) if item["bbox_json"] else []
        except Exception:
            item["bbox"] = []
        try:
            item["metadata"] = json.loads(item["metadata_json"]) if item["metadata_json"] else {}
        except Exception:
            item["metadata"] = {}
        results.append(item)

    return results, total_count

def get_detection_by_id(detection_id: int) -> Optional[Dict[str, Any]]:
    """Retrieve full details of a specific detection."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM detections WHERE id = ?", (detection_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    item = dict(row)
    try:
        item["bbox"] = json.loads(item["bbox_json"]) if item["bbox_json"] else []
        item["metadata"] = json.loads(item["metadata_json"]) if item["metadata_json"] else {}
    except Exception:
        pass
    return item

def delete_detection(detection_id: int) -> bool:
    """Delete a detection record from SQLite."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM detections WHERE id = ?", (detection_id,))
    deleted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return deleted

def get_stats_summary() -> Dict[str, Any]:
    """Summary counts for the dashboard cards and reports."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM detections")
    total_captures = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM detections WHERE category = 'fire' OR LOWER(class_name) LIKE '%fire%'")
    fire_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM detections WHERE category = 'garbage_object' AND LOWER(class_name) LIKE '%garbage%'")
    garbage_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM detections WHERE category = 'garbage_object' AND LOWER(class_name) LIKE '%bench%'")
    bench_count = cursor.fetchone()[0]

    cursor.execute("SELECT class_name, COUNT(*) as count FROM detections GROUP BY class_name ORDER BY count DESC LIMIT 10")
    top_classes = [{"class_name": r["class_name"], "count": r["count"]} for r in cursor.fetchall()]

    conn.close()

    return {
        "total_captures": total_captures,
        "fire_count": fire_count,
        "garbage_count": garbage_count,
        "bench_count": bench_count,
        "top_classes": top_classes
    }

def insert_alert(alert_type: str, severity: str, message: str, location: str = "Campus", siren_activated: bool = False):
    """Log an alert event."""
    conn = get_connection()
    cursor = conn.cursor()
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute("""
    INSERT INTO alerts (timestamp, alert_type, severity, message, location, siren_activated)
    VALUES (?, ?, ?, ?, ?, ?)
    """, (ts, alert_type, severity, message, location, 1 if siren_activated else 0))
    alert_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return alert_id

def get_recent_alerts(limit: int = 15) -> List[Dict[str, Any]]:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def export_csv(category: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None) -> str:
    """Generate CSV string of all captured detections for download."""
    records, _ = get_detections(limit=10000, offset=0, category=category, date_from=date_from, date_to=date_to)
    
    output = io.StringIO()
    writer = csv.writer(output)
    
    # CSV Header
    writer.writerow([
        "ID", "UID", "Timestamp", "Class Name", "Category", 
        "Confidence (%)", "Latitude", "Longitude", "Area / Zone",
        "Sharpness Score", "Raw Image", "Annotated Image"
    ])
    
    for r in records:
        writer.writerow([
            r["id"],
            r["detection_uid"],
            r["timestamp"],
            r["class_name"],
            r["category"],
            f"{r['confidence'] * 100:.1f}%",
            r["latitude"] or "N/A",
            r["longitude"] or "N/A",
            r["area_name"] or "N/A",
            f"{r['sharpness']:.1f}" if r["sharpness"] else "N/A",
            r["raw_image_path"],
            r["annotated_image_path"]
        ])
        
    return output.getvalue()

# Initialize upon module load
init_db()
