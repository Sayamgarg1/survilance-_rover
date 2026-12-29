# CampusCare — College Complaint, Triage & Robot Inspection Platform

CampusCare is a privacy-first prototype built with **Python FastAPI**, **SQLite + SQLAlchemy + Alembic**, **server-rendered Jinja2 templates**, **plain CSS**, and **Chart.js** (CDN), with no Node build step.

It connects three distinct roles:
- **Students & Faculty**: register with an allowed email domain (`COLLEGE_EMAIL_DOMAIN` in `.env`), verify via DEV MODE console OTP, submit complaints or suggestions with optional EXIF-stripped images, edit/withdraw while allowed, and track updates privately.
- **Administrators**: sign in separately at `/admin/login`, triage anonymised submissions (`CMP-XXXXXX`), review rule-based recommendations and TF-IDF recurring issue groups, update statuses/assignments, post public updates or private internal notes, reveal complainant identities only with a logged reason, and dispatch/review robot inspections.
- **Raspberry Pi Inspection Robot (or Simulator Mode)**: polls the backend over HTTP/HTTPS with a per-device Bearer token (no open ports on the Pi), captures 1–3 still JPEG images via `picamera2` or OpenCV in a stationary/guided workflow, and uploads them for human administrator verification.

---

## Quick Start (One Command)

### 1. Setup virtual environment and install dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

### 2. Seed demo data (optional, resets SQLite and creates demo users, reports, duplicate groups & robot jobs)
```powershell
.\.venv\Scripts\python.exe seed.py
```

### 3. Run the application
```powershell
.\.venv\Scripts\python.exe run.py
```
`run.py` automatically runs Alembic migrations (`alembic upgrade head`) and starts the server at **http://127.0.0.1:8000**.

---

## Key Portals & Endpoints
- **Landing Page**: `http://127.0.0.1:8000/`
- **Student / Faculty Registration**: `http://127.0.0.1:8000/register`
- **Student / Faculty Sign-In**: `http://127.0.0.1:8000/login`
- **Administrator Sign-In**: `http://127.0.0.1:8000/admin/login`
- **Administrator Dashboard**: `http://127.0.0.1:8000/admin`
- **Superadmin Device & Account Management**: `http://127.0.0.1:8000/admin/manage`

---

## DEV MODE Email Verification
Real email delivery is **not** enabled in this prototype. When `DEV_MODE=true`:
- Registering or requesting a resend prints a 6-digit verification code and opaque reference tag (`VRF-XXXX`) directly to the server terminal (no personal emails are written to logs).
- Enter the code at `/verify` to activate your account.

---

## Creating the First Administrator Account
Public registration always creates `student` accounts (with optional `faculty` label). Admin accounts are created only via:
1. **Seed script**: `.\.venv\Scripts\python.exe seed.py`
2. **CLI command**:
   ```powershell
   .\.venv\Scripts\python.exe manage.py create-admin --email admin@college.edu --name "Lead Admin" --superadmin
   ```
3. **Superadmin UI promotion**: sign in as a superadmin at `/admin/login`, open **Devices & Accounts** (`/admin/manage`), and promote a verified user account (logged to `admin_account_audits`).

---

## Connecting a Raspberry Pi or Using Simulator Mode

### Option A: Built-In Simulator Mode (`SIMULATOR_MODE=true`)
- Enabled by default in `.env`.
- A simulated unit (`RPI-SIM-01`) appears online in the admin dashboard clearly labeled **SIMULATED**.
- When dispatching an inspection on `/admin/reports/<id>`, select `CampusCare Rover 01 (Simulator)` to generate `[SIMULATED]` still placeholder frames and practice human review without hardware.

### Option B: Physical Raspberry Pi Camera Client (`robot_client/`)
1. Sign in as Superadmin at `/admin/manage` and register a device (or use seeded `RPI-PI-01` token printed by `seed.py`).
2. Follow [robot_client/README.md](robot_client/README.md) on your Raspberry Pi:
   ```bash
   cd robot_client
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   export CAMPUSCARE_SERVER_URL="http://YOUR_SERVER_IP:8000"
   export CAMPUSCARE_DEVICE_TOKEN="demo-rpi-token-campuscare-2026"
   python client.py --guided --frames 2
   ```
   - No inbound ports are opened on the Pi.
   - Only 1–3 still JPEG frames are captured (no video, no facial recognition).
   - An administrator must still record a human verification outcome (`Confirmed`, `Not Confirmed`, or `Inconclusive`).
   - Trigger **Emergency Stop** anytime from `/admin` to halt polling and cancel active jobs.

---

## Evidence Retention Cleanup & Tests
- **Cleanup script** (deletes uploaded report/evidence images older than `EVIDENCE_RETENTION_DAYS`):
  ```powershell
  .\.venv\Scripts\python.exe cleanup_retention.py --dry-run
  .\.venv\Scripts\python.exe cleanup_retention.py
  ```
- **Run pytest suite**:
  ```powershell
  .\.venv\Scripts\pytest.exe -v
  ```

