# CampusCare Threat Model (One-Page Summary)

## 1. Key Assets to Protect
1. **Complainant Identity & Personal Data**: `users.full_name`, `users.email`, `affiliation`, and linkage to sensitive `reports` (e.g., harassment or staff complaints).
2. **Evidence Attachments & Robot Still Frames**: uploaded JPG/PNG images and Raspberry Pi camera captures stored in `storage/uploads/`.
3. **Authentication & Privilege Boundaries**: `user_sessions`, `bcrypt` password hashes, CSRF tokens, `is_superadmin` privileges, and per-device robot tokens (`robot_devices.token_hash`).
4. **Audit Integrity**: `report_status_history`, `identity_reveal_audits`, `admin_account_audits`, and `robot_job_audits`.

## 2. Threat Actors & Attack Scenarios
- **Curious / Malicious Student**: attempts to read another student's complaint (`GET /reports/<other_id>`), view their attachment, edit/withdraw locked reports, or escalate privileges via `/register` or `/admin/*`.
- **Conflicted Administrator**: attempts to view or suppress a complaint submitted `about` themselves, or silently peek at complainant identity without accountability.
- **Unauthenticated / External Attacker**: attempts CSRF attacks, brute-force OTP/login guessing, file upload bombs, polyglot/SVG XSS uploads, path traversal on image download, or logging PII leaks.
- **Compromised / Rogue Robot Client**: attempts to impersonate a device with a stolen/invalid token, upload malformed/oversized payloads, continue moving after Emergency Stop, or query student PII.

## 3. Mitigations Implemented
| Threat | Mitigation in CampusCare |
|---|---|
| Cross-student report / image snooping | Every `/my-reports`, `/reports/{id}`, `/edit`, `/withdraw`, `/image` handler enforces `user.role == "student"` and `report.user_id == current_user.id` on the server (`403 Forbidden`). |
| Privilege escalation on registration | Public `/register` hardcodes `role="student"`, `is_superadmin=False`. Admins are created only via `seed.py`, `manage.py create-admin`, or audited Superadmin promotion. |
| Role confusion at login | Separate portals (`/login` rejects admins; `/admin/login` rejects students). Standard admins cannot access `/admin/manage` (`403`). |
| Silent admin identity snooping | Admins see `anon_id` (`CMP-XXXXXX`) by default. Viewing name/email requires `POST /admin/reports/{id}/reveal` with a >=10 char reason logged permanently in `identity_reveal_audits`. |
| Conflict of interest | `is_admin_conflicted()` hides any report naming an admin in `report.about` from their dashboard, charts, groups, and detail/image/robot endpoints (`403`). |
| Malicious / metadata-leaking uploads | `process_and_save_image()` streams with a strict 3 MB cap, verifies JPEG/PNG via Pillow, rebuilds pixel buffers to strip all EXIF/GPS/XMP metadata, saves under random UUID names outside `/static`, and serves with `X-Content-Type-Options: nosniff`. |
| CSRF & Session theft | HttpOnly `SameSite=Lax` session cookies backed by SHA-256 HMAC DB sessions + per-session CSRF token validation on state-changing routes. |
| Rogue robot / unsafe movement | Per-device tokens hashed via HMAC-SHA256 (`authenticate_robot_device`), no open inbound ports on Pi, zero student PII in job poll payloads, mandatory `emergency_stop` checks, and human-only verification outcomes. |
| PII in logs | DEV MODE OTP prints an opaque `VRF-XXXX` reference without user emails or report text. |

