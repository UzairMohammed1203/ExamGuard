# ExamGuard

**ExamGuard** is a Django web application where teachers create exams, students take them under server-authoritative timing and anti-cheating controls, and administrators approve accounts and supervise the system.

> **Current Status:** **Phase 2 Complete** (Anti-Cheating, Evidence, Grading & Statistics — the 80% working product). Phase 3 (admin users/branch/cancel management, branch & exam reports with CSV export, load-test seeding, and final security pass) follows next.

---

## Core Idea & Known Limits

No browser exam can make cheating impossible. A second phone, another device, or a helper off-camera cannot be stopped by any browser exam. ExamGuard prevents common browser shortcuts, detects violations, collects evidence, and leaves the final decision to the teacher. AI face detection and a locked-down desktop client are future work, with extension hooks already built into `attempts/proctoring.py` and nullable `Snapshot.analysis` / `Violation.details` fields.

---

## Features by Role (Phases 1 & 2)

- **Admin (`/manage/`):**
  - Summary cards with real database counts (pending approvals, total users, active exams, branches).
  - Approve or reject pending teacher/student registrations at `/manage/approvals/` (rejecting deletes the account).
  - Read-only inspection of student answers, grades, and proctoring logs across all exams at `/manage/attempts/` and `/manage/attempts/<id>/` (multiple admins share global access; admins cannot modify marks).
  - Full backup management and password resets via Django `/admin/`.
- **Teacher (`/teacher/`):**
  - Dashboard cards for Active, Upcoming, Completed, and Draft exams with real database counts.
  - Filtered, paginated exam lists with branch dropdown (`/teacher/exams/<status>/?branch=<id>`).
  - Exam Builder (`/teacher/exams/create/` and `/teacher/exams/<id>/`): configure schedule, duration, passing marks, result visibility (`show_correct_answers`), cheating rules (`require_camera`, `require_fullscreen`, `max_violations`, `block_copy_paste`, `shuffle_questions`, `shuffle_options`, `snapshot_mode` [`off`/`on_violation`/`periodic`], `max_snapshots_per_attempt`, `snapshot_interval_seconds` [min 60s in periodic mode]), and add **MCQ (4 options)**, **Short Answer**, and **Code** questions.
  - Validation on publish (`>= 1` question, `end_time > start_time`, `duration > 0`, `passing_marks <= total_marks`) and automatic edit/delete lock once any attempt exists.
  - **Manual Grading (`/teacher/review/` & `/teacher/review/<attempt_id>/`):** Grade short and code answers (`0..max_marks`) with optional comments; recomputes `Attempt.score` and clears the `Provisional` badge.
  - **Exam Statistics (`/teacher/exams/<id>/stats/`):** Pass/fail, participation, average/high/low scores, Chart.js doughnut & 5-band distribution bar charts, and per-question accuracy table.
  - **Student Records & Evidence (`/teacher/exams/<id>/students/` & `/teacher/attempts/<id>/`):** Paginated student scores, wrong counts, violation counts, chronological violation timeline, and webcam snapshot gallery (works cleanly with or without snapshots).
- **Student (`/student/`):**
  - Dashboard cards for Available, Upcoming, and Completed branch exams.
  - Instructions screen showing rules, duration, active cheating settings, snapshot policy notice, and live webcam check when `require_camera` is enabled (Start stays disabled if camera is denied).
  - Distraction-free exam screen (`base_exam.html`, no sidebar) with server-authoritative countdown timer, periodic `/time/` sync, debounced autosave, fullscreen blocking overlay (records `fullscreen_exit` after 10s if ignored), tab-switch/copy-paste proctoring (`proctor.js`), webcam readiness & lightweight `480x360` JPEG snapshot uploads (`webcam.js`), Bootstrap warning modal, and automatic submission at `max_violations`.
  - Automatic MCQ grading (unanswered MCQs score `0`), `Provisional` score label when written answers await teacher grading, per-question correctness markers, score & percentage, Class Comparison once `COMPLETED`, and correct-answer text shown only when `show_correct_answers=True` AND the exam is `COMPLETED`.

---

## Setup & Run Locally (Windows PowerShell)

```powershell
# 1. Enter the project folder
cd C:\Users\Admin\Desktop\ExamGuard

# 2. Create and activate the virtual environment (if not already created)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Copy environment defaults (already created as .env for local dev)
copy .env.example .env

# 5. Run database migrations
python manage.py migrate

# 6. Seed branches, demo accounts, and an active sample exam
python manage.py seed_demo_data

# 7. Start the development server
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser (it opens directly on `/login/`).

---

## Demo Accounts (`seed_demo_data`)

| Role | Email | Password | Branch |
|---|---|---|---|
| **Admin** | `admin@examguard.local` | `Admin@123` | — |
| **Teacher** | `teacher@examguard.local` | `Teacher@123` | `CO` |
| **Student 1** | `student1@examguard.local` | `Student@123` | `CO` |
| **Student 2** | `student2@examguard.local` | `Student@123` | `CO` |

---

## Running Automated Tests

```powershell
python manage.py test -v 2
```

---

## Manual Smoke Test Script

1. **Register & Approval Gate:** Visit `/register/`, create a new Student in branch `CO`, confirm login redirects to `/pending/`.
2. **Admin Approval:** Log in as `admin@examguard.local`, open `/manage/approvals/`, click **Approve** on the new student, log out, and confirm the student can now log in to `/student/`.
3. **Create & Publish Exam:** Log in as `teacher@examguard.local`, go to `/teacher/exams/create/`, create an exam with active `start_time`/`end_time`, add 1 MCQ + 1 Short Answer question, and click **Publish Exam**.
4. **Take Exam & Trigger Violations:** Log in as `student1@examguard.local`, open the exam from **Available Now**, complete the camera check (if enabled), click **Start Exam**, answer questions, verify `Saved` badge, switch tabs once to see the warning modal (`Remaining: 2`), and click **Submit Exam** (or reach `max_violations` for auto-submit).
5. **Grade Written Answers:** Log back in as `teacher@examguard.local`, open **Grade Written Answers** (`/teacher/review/`), enter marks and comment for the short/code response, save, and confirm the score updates and `Provisional` clears.
6. **View Statistics & Evidence:** Open **Statistics** (`/teacher/exams/<id>/stats/`) to inspect Chart.js charts and per-question accuracy, then open **Student Records** -> **View** to inspect the student's violation log and webcam snapshot gallery.
