# ExamGuard — Change Request Report

**Scope:** Post-Phase 2 Change Request (Teacher-controlled correct answers, optional lighter snapshots, unskippable fullscreen overlay, and admin read-only grading rules).

---

## 1. Files Changed

| File | Change Summary |
|---|---|
| `exams/models.py` | Added `Exam.SnapshotMode` choices, `show_correct_answers` (`default=False`), `snapshot_mode` (`default='on_violation'`), `max_snapshots_per_attempt` (`default=20`), updated `snapshot_interval_seconds` default to `180` |
| `exams/migrations/0002_exam_max_snapshots_per_attempt_and_more.py` | Schema migration adding the three new `Exam` fields and updating `snapshot_interval_seconds` default |
| `exams/forms.py` | Added `show_correct_answers`, `snapshot_mode`, `max_snapshots_per_attempt` to `ExamForm`; enforced `>= 60s` interval in `periodic` mode and `>= 1` snapshot cap |
| `templates/exams/exam_form.html` | Rendered the new rule inputs and added inline JS toggling interval/cap visibility by `snapshot_mode` |
| `attempts/services.py` | Updated `build_result_review` (percentage, `result_marker`, conditional `correct_option`), `save_snapshot` (`off` rejection + `max_snapshots_per_attempt` cap replacing half-interval limit), and `grade_written_answers` (`actor` role check raising `PermissionDenied`) |
| `attempts/views.py` | Passed `for_student=True` to `build_result_review` in `attempt_result_view`; returned HTTP 429 on `snapshot_limit_reached` |
| `templates/attempts/result.html` | Always displays score, percentage, Pass/Fail, and per-question marker; reveals correct answer text only when `reveal_correct_answers` is True |
| `templates/attempts/instructions.html` | Plainly informs students whether snapshots are `off`, `on_violation`, or `periodic` |
| `templates/attempts/take_exam.html` | Added `data-snapshot-mode` and replaced the warning banner with `#fullscreen-blocking-overlay` |
| `static/css/theme.css` | Added `.eg-fullscreen-overlay` fixed blocking overlay styling (`z-index: 1040`) |
| `static/js/proctor.js` | Added fullscreen blocking overlay sync, 10-second `fullscreen_exit` penalty timer, and `ExamGuardWebcam.onViolationRecorded()` trigger; verified `blockCopyPaste` gate |
| `static/js/webcam.js` | Reduced capture to `480x360` JPEG quality `0.5`; implemented `off` / `on_violation` / `periodic` capture modes independently of `require_camera` |
| `dashboard/services.py`, `dashboard/views.py`, `dashboard/urls.py` | Passed `actor=request.user` to `grade_written_answers`; added read-only admin views `/manage/attempts/` and `/manage/attempts/<id>/` rejecting non-GET requests |
| `templates/base.html`, `templates/dashboard/admin_dashboard.html`, `templates/dashboard/admin_attempts.html`, `templates/dashboard/attempt_detail.html` | Added read-only admin navigation and `read_only` mode on attempt detail |
| `exams/tests.py`, `attempts/tests.py`, `dashboard/tests.py` | Added tests for correct-answer visibility, 3 snapshot modes + cap, fullscreen overlay + instructions text, and multi-admin read-only enforcement |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/CHANGE_REQUEST_REPORT.md` | Updated project documentation and wrote this change report |

---

## 2. End-to-End Request Chains

### A. Teacher-Controlled Correct Answer Visibility
1. **Template:** `templates/exams/exam_form.html` renders `show_correct_answers` checkbox via `ExamForm`.
2. **URL & View:** `/teacher/exams/create/` or `/teacher/exams/<id>/edit/` -> `exams.views.exam_create_view` / `exam_edit_view`.
3. **Service & Model:** `exams.services.create_exam` / `update_exam` persists `Exam.show_correct_answers`.
4. **Student Result Chain:** `/attempt/<id>/result/` -> `attempts.views.attempt_result_view` -> `attempts.services.build_result_review(attempt, for_student=True)` computes `percentage`, `result_marker`, and `reveal_correct_answers = (exam.show_correct_answers and exam.status == 'completed')`, stripping `correct_option` unless `reveal_correct_answers` is True -> `templates/attempts/result.html`.

### B. Optional Lighter Snapshots (`off`, `on_violation`, `periodic`) + Cap
1. **JS:** `static/js/webcam.js` reads `data-snapshot-mode` and `data-snapshot-interval`. In `on_violation` mode it captures once at exam start and on `ExamGuardWebcam.onViolationRecorded()` (called by `proctor.js`); in `periodic` mode it captures every `snapshot_interval_seconds`; in `off` mode it skips capture while keeping `require_camera` `readyState` checks active. Captures use `480x360` canvas and JPEG quality `0.5`.
2. **URL & View:** `POST /attempt/<id>/snapshot/` -> `attempts.views.upload_snapshot_view`.
3. **Service & Model:** `attempts.services.save_snapshot` checks `exam.snapshot_mode != 'off'`, checks `attempt.snapshots.count() < exam.max_snapshots_per_attempt`, validates size (`<= 300 KB`) and image bytes via Pillow, saves `Snapshot`, and calls `analyze_snapshot`.

### C. Unskippable Fullscreen Overlay & 10-Second Violation Rule
1. **Template & CSS:** `templates/attempts/take_exam.html` renders `#fullscreen-blocking-overlay` styled by `.eg-fullscreen-overlay` in `static/css/theme.css`.
2. **JS:** `static/js/proctor.js` keeps `#fullscreen-blocking-overlay` visible whenever `requireFullscreen` is true and `!document.fullscreenElement`, runs a 10-second `setTimeout` calling `reportViolation("fullscreen_exit")` (respecting 2s debounce) if still not fullscreen, and clears the timer on `fullscreenchange` when fullscreen is entered.
3. **URL, View, Service, Model:** `POST /attempt/<id>/violation/` -> `record_violation_view` -> `attempts.services.record_violation` -> `Violation` / `finalize_attempt`.

### D. Admin Read-Only Access to Answers & Grades
1. **Template & URL:** Admin sidebar (`templates/base.html`) and dashboard (`admin_dashboard.html`) link to `/manage/attempts/` (`admin_attempts_list`) and `/manage/attempts/<id>/` (`admin_attempt_detail`).
2. **View:** `dashboard.views.admin_attempt_detail_view` allows only `GET` (returning `403 Forbidden` on non-GET), and `teacher_review_detail_view` uses `@role_required(User.Role.TEACHER)` (blocking admins with `403`) while passing `actor=request.user` to `grade_written_answers`.
3. **Service:** `attempts.services.grade_written_answers(..., actor=...)` raises `PermissionDenied` whenever `actor.role != User.Role.TEACHER` or `actor.id != attempt.exam.created_by_id`.

---

## 3. Migrations

- `exams/migrations/0002_exam_max_snapshots_per_attempt_and_more.py`:
  - Adds `Exam.max_snapshots_per_attempt` (`PositiveSmallIntegerField`, default `20`).
  - Adds `Exam.show_correct_answers` (`BooleanField`, default `False`).
  - Adds `Exam.snapshot_mode` (`CharField`, choices `off`/`on_violation`/`periodic`, default `'on_violation'`).
  - Alters `Exam.snapshot_interval_seconds` default from `60` to `180`.

---

## 4. Assumptions

- When `Exam.require_camera` is `False`, the student's browser does not prompt for webcam access even if `snapshot_mode` defaults to `on_violation`, keeping `require_camera` independent while respecting student browser privacy when camera is not required.
- For written questions (`short`/`code`) on the result page, `result_marker` shows `Correct` for full marks, `Partial` for `0 < marks_awarded < question.marks`, `Wrong` for `0`, and `Pending` before teacher grading.
- `snapshot_interval_seconds` remains non-null (default `180`) on `Exam` so toggling between modes never loses a valid fallback value; `ExamForm` enforces `>= 60` strictly when `snapshot_mode == 'periodic'`.

---

## 5. How to Run and Test

```powershell
cd C:\Users\Admin\Desktop\ExamGuard
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test -v 2
```

---

## 6. Known Gaps

- Browser-side JS behaviors (`proctor.js` 10-second overlay timer, `480x360` canvas resize in `webcam.js`, and DOM event prevention when `block_copy_paste` is toggled) are verified via code inspection and server-side template/endpoint tests; automated headless browser (Playwright/Selenium) JS tests are not configured in this stack.
- Admin user management/filtering, branch management UI, and admin exam cancellation remain Phase 3 deliverables.
