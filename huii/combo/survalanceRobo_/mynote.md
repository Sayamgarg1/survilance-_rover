Build a working full-stack web app called CampusCare, a campus complaint and suggestion platform for a college. This is a prototype, so keep it small, runnable with one command, and finish each phase before moving to the next. Do not add features that are not listed here.

## Stack (fixed, do not change)
- Backend: Python FastAPI
- Database: SQLite with SQLAlchemy and migrations (Alembic or a simple schema script)
- Frontend: server-rendered Jinja2 templates, plain CSS, Chart.js from a CDN. No Node build step.
- Auth: session cookies, bcrypt password hashing, CSRF protection
- Secrets in environment variables, with an .env.example

## Roles (only two)
- Student (teachers register as students with a "faculty" label, no special features)
- Admin (has an is_superadmin flag for managing accounts and device tokens)
Admin accounts are created only by the seed script or a CLI command, never by public registration.

## Registration and login
- Require a college email domain set in .env
- Email verification code in DEV MODE: the code prints in the server console. Label this clearly in the UI and README. Do not claim real email delivery works.

## Complaint submission
Form fields: type (complaint or suggestion), description, category (auto-predicted, user can change), building, floor, location text, optional image, privacy notice checkbox.
- Categories: infrastructure, sanitation, academics, student services, safety, accessibility, other
- Image upload: JPG or PNG only, max 3 MB, random filenames, stored outside the web root, EXIF metadata stripped
- Show an emergency banner on the form with placeholder security and helpline numbers: "Reports are not monitored in real time. In an emergency, call: ..."
- Rate limit submissions per user

## Triage (rule-based, in one module with a simple function interface)
- Category prediction using keyword rules, with a confidence level
- Urgency flag using transparent keyword rules (e.g. fire, injury, electric, leak, locked, harassment), and always show the reason for the flag
- Duplicate detection using TF-IDF cosine similarity against reports in the same building, with a threshold in config. Group duplicates into recurring issue groups.
- Admins can correct category, priority and duplicate grouping
- Label all automated output "Recommendation", never as confirmed fact

## Statuses
Submitted, Under Review, In Progress, Awaiting Inspection, Resolved, Rejected. Record who changed each status and when. Students see their own reports and status history.

## Privacy and accountability (most important, keep strict)
- Students see only their own reports. Other users' names and emails are never shown in lists, details, analytics, logs or API responses.
- Admins see an anonymised ID by default. To reveal a complainant identity, the admin must enter a reason. Save an audit log entry with admin, report, reason and timestamp.
- All access checks run on the server, not only in the UI.
- Conflict rule: a report that names a specific admin in its "about" field is hidden from that admin.
- Do not log private data.
- Retention: a config value for evidence retention days and a cleanup script (no settings UI).

## Admin dashboard
- Cards: total, unresolved, urgent, resolved
- Charts: reports by category, reports by priority, submissions over time
- Recurring issue groups with counts
- Filters: date, category, priority, building, status
- Report detail page with status history, admin notes, triage recommendations and the identity reveal action
- Robot panel: robot online/offline, job list, evidence awaiting review
- Location view: a simple list or 2D grid of buildings with report counts (no 3D)

## Robot inspection (Raspberry Pi, with simulator)
Hardware available: Raspberry Pi with a camera. Motors and sensors are optional and NOT part of this prototype's scope.
Workflow:
1. Admin requests an inspection for a report. The server checks that the device is online, the location is supported and the admin is authorised.
2. The Pi polls the server over HTTPS using a device token and receives a time-limited job. No open ports on the Pi.
3. The Pi reports job status: queued, accepted, in progress, evidence uploaded, failed, cancelled.
4. A person carries or places the Pi at the location. The Pi captures 1 to 3 still images and uploads them. No video, no facial recognition, no person identification.
5. The job shows "Evidence received, review required" until an admin records a human outcome (confirmed, not confirmed, inconclusive), notes and timestamp. The robot never decides whether a complaint is true.
Include: device registration with a hashed token, heartbeat and online status, job queue with retry and cancel, error reporting, audit trail.
Include a SIMULATOR MODE (config flag) that returns sample robot status and placeholder images so the whole workflow can be demonstrated without hardware. Clearly label simulated activity in the UI.
Put the Pi client in a separate folder (robot_client/) with its own README. Use picamera2 or OpenCV for capture. Keep the web app, robot client and simulator separated.

## Design
Clean, accessible, mobile-friendly design with cards and soft shadows. Add one small animated robot status indicator (online, busy, offline). Respect prefers-reduced-motion. Keyboard accessible. Clear loading and error states.

## Seed data and demo
- seed.py: one command that resets the database and creates 2 admins, 8 students, 25 realistic complaints across categories and buildings, 3 duplicate groups, varied statuses, and 3 robot jobs (one with simulated evidence)
- Print demo credentials after seeding
- DEMO.md: a 5-minute walkthrough script

## Tests (pytest)
At least these: a student cannot fetch another student's report; an identity reveal without a reason is rejected; a non-admin cannot access admin endpoints; an invalid device token is rejected; oversized or wrong-type uploads are rejected.

## Documentation
README with setup and run steps, dev OTP explanation, how to connect a Raspberry Pi, and a one-page THREAT_MODEL.md (assets, attackers, mitigations).

## Build order (stop and confirm after each phase)
Phase 1: project setup, auth and roles, complaint form with upload, student tracking, status history, seed data.
Phase 2: admin dashboard and filters, triage module, duplicate groups, admin overrides, identity reveal with reason and audit log.
Phase 3: robot jobs, simulator, Pi client, evidence review, tests, README, threat model, demo script.

## Out of scope (do not build)
3D view, video, motor control or autonomous navigation, real email delivery, notifications, appeals, anonymous mode, "me too" button, separate system-admin role, retention settings UI, external AI services.


use these skills or use and reffrence 
https://github.com/nextlevelbuilder/ui-ux-pro-max-skill.git
https://github.com/vercel-labs/agent-skills.git
https://github.com/anthropics/skills.git
https://github.com/sanidhyy/modern-portfolio.git



and crete kind of this design ![alt text](image-1.png)    like wave effect 


<audio controls src="Recording (2).m4a" title=" "></audio>  lisiten it and do