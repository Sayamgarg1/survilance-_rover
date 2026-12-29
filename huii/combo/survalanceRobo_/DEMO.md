# CampusCare 5-Minute Walkthrough Script (`DEMO.md`)

## Before Starting
1. Reset and seed the database:
   ```powershell
   .\.venv\Scripts\python.exe seed.py
   ```
2. Start the server:
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
3. Open **http://127.0.0.1:8000** in a browser.

---

## Minute 1 — Student Registration, DEV OTP & Separate Login
1. Visit **`/register`** and show the allowed domain rule (`@college.edu` or `@gmail.com`) and the **Faculty** affiliation option (no admin role choice exists).
2. Register a new student (or sign in at **`/login`** using `aarav.sharma@college.edu` / `StudentCare!2026`).
   - If registering new: read the `[CampusCare DEV MODE OTP]` line in the terminal (`Ref VRF-XXXX -> Code: XXXXXX`) and verify at `/verify`.
3. Mention that trying an admin email on `/login` is rejected, and students trying `/admin/login` or `/admin` receive HTTP 403.

## Minute 2 — Complaint Submission, Live Triage Recommendation & Tracking
1. Click **Submit Report** (`/reports/new`). Point out the non-emergency helpline banner.
2. Type a description containing urgency keywords (e.g. `"Sparks and burning smell from electric outlet in Central Library 2nd floor"`).
   - Point out the live **Recommendation** banner suggesting category & urgency.
3. Attach a JPG/PNG image (under 3 MB), check the privacy notice checkbox, and submit.
4. Show the generated reference number (`CC-2026-XXXX`), **Edit** / **Withdraw** buttons (available while `Submitted`), and **Status History**.
5. Sign out.

## Minute 3 — Administrator Sign-In, Triage, Filters & Conflict Rule
1. Open **`/admin/login`** and sign in as Superadmin: `admin@college.edu` / `AdminCare!2026`.
2. Show the distinct **Admin Dashboard** (`/admin`):
   - Summary cards (`Total`, `New`, `Unresolved`, `Urgent`, `In Progress`, `Recurring Groups`, `Resolved`).
   - Chart.js charts (`Category`, `Priority`, `Submissions Over Time`).
   - **2D Campus Building Grid** and **TF-IDF Recurring Issue Groups** (3 seeded groups).
   - Notice every reporter appears only as `CMP-XXXXXX`.
3. Note the conflict rule: report `CC-2026-0015` (which names `Marcus Vance` in `about`) is visible to `admin@college.edu` but hidden from `facilities.admin@college.edu` (`Marcus Vance`).

## Minute 4 — Overrides, Public vs Private Notes & Audited Identity Reveal
1. Open report **`CC-2026-0001`** (`/admin/reports/1`).
2. Review the **Automated Triage Recommendation** (clearly labeled *Recommendation* with keyword urgency reason).
3. Update status to **In Progress**, assign to **Campus Safety**, add a **Public Update (Visible to Submitter)**, and save.
4. Demonstrate **Audited Identity Reveal**:
   - Submitting empty/short reason is rejected.
   - Enter a valid reason (`"Need student contact to unlock Lab 204 cabinet"`) -> identity is revealed and permanently logged in the **Identity Reveal Audit Log**.

## Minute 5 — Raspberry Pi Robot Inspection (Simulator / Pi Client) & Human Review
1. On report **`CC-2026-0001`** (or **`CC-2026-0016`**), view the **Raspberry Pi Camera Inspection** section:
   - Point out `JOB-2026-0001` showing **`Evidence received, review required`** with `[SIMULATED]` camera frames.
   - Or dispatch a new job on `CampusCare Rover 01 (Simulator)` (or run `python robot_client/client.py --token demo-rpi-token-campuscare-2026 --allow-synthetic-camera --once` for `RPI-PI-01`).
2. Record a **Human Verification Outcome** (`Confirmed` + notes + optional student update).
3. Demonstrate **Emergency Stop** on `/admin` to halt robot activity safely.
4. Sign back in at `/login` as `aarav.sharma@college.edu` and open `CC-2026-0001` to confirm the student sees the status update, public staff response, and safe inspection outcome — while internal admin notes and other students' reports remain strictly hidden.

