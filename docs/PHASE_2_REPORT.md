# ExamGuard — Phase 2 Report

**Phase:** Phase 2 — Anti-Cheating, Evidence, Grading, and Statistics  
**Status:** Complete  

---

## 1. Summary

### Delivered in Phase 2
- **Browser Anti-Cheating & Webcam (`proctor.js`, `webcam.js`):**
  - Pre-exam live camera permission check on `instructions.html` keeping **Start Exam** disabled with a clear message when `require_camera` is on and access is denied.
  - Active exam detection of `visibilitychange` + `window.blur` (`tab_switch`), `fullscreenchange` (`fullscreen_exit`), `copy`/`paste`/`cut`/`contextmenu` (`copy_paste`), and 3-second video track `readyState` checks (`camera_off`), with 2-second client-side debounce.
  - Bootstrap warning modal displaying remaining violation chances and a "Return to Exam" button, plus automatic redirect upon reaching `max_violations`.
  - Periodic `640x480` JPEG (quality `0.6`) webcam snapshot captures uploaded to Django.
- **Server-Side Violation & Snapshot Enforcement (`attempts/services.py`, `attempts/views.py`):**
  - `record_violation`: ignores non-`in_progress` attempts, enforces 2-second per-type server debounce, warns below `max_violations`, and atomically calls `finalize_attempt(..., AUTO_SUBMITTED)` at the limit.
  - `save_snapshot`: validates `<= 300 KB` size, verifies `JPEG`/`PNG` image bytes via Pillow, enforces half-interval rate limiting, saves via `ImageField`, and invokes `analyze_snapshot(snapshot)`.
- **Teacher Manual Grading (`dashboard/views.py`, `attempts/services.py`):**
  - Grading queue (`/teacher/review/`) and attempt grading page (`/teacher/review/<attempt_id>/`) validating `0 <= marks <= question.marks` and optional `teacher_comment`, recomputing `Attempt.score`, and clearing the `Provisional` label on student results once all written answers are graded.
- **Statistics, Student Records, Evidence & Class Comparison (`dashboard/services.py`, `charts.js`):**
  - Teacher Exam Statistics (`/teacher/exams/<id>/stats/`) with participation, pass/fail, average/high/low scores, Chart.js doughnut + 5-band distribution bar charts, and per-question accuracy table (all zero-safe when 0 attempts exist).
  - Student Records (`/teacher/exams/<id>/students/`, paginated 25/page) with wrong counts, violation counts, and **View** button to Attempt Detail (`/teacher/attempts/<id>/`) showing answers, chronological violation log, and webcam snapshot gallery.
  - Student result page Class Comparison card shown strictly once `exam.status == 'completed'`.

### Deliberately Left Out (Deferred to Phase 3)
- Admin user directory with filters, branch CRUD UI, all-exams list with Cancel exam, admin branch/exam reports + CSV export, `seed_load_test` (500 students / 50 exams), and consolidated `docs/PROJECT_REPORT.md`.

---

## 2. File Map

| File | Job |
|---|---|
| `static/js/proctor.js` | Browser tab-switch, fullscreen, copy/paste detection, 2s debounce, warning modal, auto-redirect |
| `static/js/webcam.js` | Instructions camera test, 3s `readyState` camera monitor, and 640x480 JPEG snapshot uploader |
| `static/js/charts.js` | Chart.js Pass vs Fail doughnut and 5-band Score Distribution bar chart renderer |
| `static/css/theme.css` | Added `.eg-no-select` text-selection guard (keeping textareas editable) and webcam preview style |
| `attempts/services.py` | Added `record_violation`, `save_snapshot` (Pillow + rate limit), `grade_written_answers`, `get_class_comparison_for_attempt` |
| `attempts/views.py`, `attempts/urls.py` | Added `/attempt/<id>/violation/`, `/attempt/<id>/snapshot/`, and class comparison on result page |
| `dashboard/services.py` | Added `compute_score_bands`, `get_exam_statistics_context`, `get_student_records_context`, `get_teacher_review_queryset` |
| `dashboard/views.py`, `dashboard/urls.py` | Added `/teacher/exams/<id>/stats/`, `/students/`, `/teacher/attempts/<id>/`, `/teacher/review/` |
| `templates/base.html`, `templates/exams/exam_detail.html`, `templates/dashboard/teacher_exam_list.html` | Added navigation links for Grade Written Answers, Statistics, and Student Records |
| `templates/attempts/instructions.html`, `take_exam.html`, `result.html` | Added camera test UI, warning modal, fullscreen prompt, proctoring config, and class comparison card |
| `templates/dashboard/exam_stats.html`, `exam_students.html`, `attempt_detail.html`, `teacher_review_list.html`, `teacher_review_detail.html` | Added Phase 2 teacher statistics, student records, evidence gallery, and manual grading UIs |
| `attempts/tests.py`, `dashboard/tests.py` | Added tests for violations, debounce, termination, snapshots, grading, 3-student stats, and constant query counts |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/PHASE_2_REPORT.md` | Updated documentation for Phase 2 features and flows |

---

## 3. How It Connects (End-to-End Request Chains)

### A. Browser Violation -> Warning or Auto-Submit
1. **JS:** `proctor.js` catches `visibilitychange`/`blur`, `fullscreenchange`, or `copy`/`paste`/`cut`/`contextmenu` (or `webcam.js` catches stopped video track), debounces for 2 seconds, and sends `POST /attempt/<id>/violation/` with `{type}` and `X-CSRFToken`.
2. **URL & View:** `attempts/urls.py` -> `attempts.views.record_violation_view` (`@role_required('student')` + owner check).
3. **Service & Model:** `attempts.services.record_violation` locks the `Attempt`, checks `status == 'in_progress'`, checks 2s DB debounce on `Violation.timestamp`, inserts `Violation`, and counts total violations. Below `max_violations` it returns `{warn: true, remaining: N}`; at `max_violations` it calls `finalize_attempt(..., AUTO_SUBMITTED)` and returns `{terminate: true, redirect: url}`.
4. **JS:** `proctor.js` opens `#violation-warning-modal` on `warn`, or redirects to the result page on `terminate`.

### B. Periodic Webcam Snapshot -> Storage & AI Hook
1. **JS:** `webcam.js` draws `#exam-webcam-video` onto a `640x480` `<canvas>`, encodes JPEG (`0.6`), and POSTs multipart `FormData` to `/attempt/<id>/snapshot/`.
2. **URL & View:** `attempts.views.upload_snapshot_view` enforces student ownership.
3. **Service & Model:** `attempts.services.save_snapshot` checks `<= 300 KB`, rate-limits to one upload per `snapshot_interval_seconds / 2`, verifies real `JPEG`/`PNG` bytes via Pillow `Image.verify()`, saves `Snapshot` via `ImageField`, and invokes `attempts.proctoring.analyze_snapshot(snapshot)`.

### C. Teacher Manual Grading -> Score Recomputation
1. **Template & URL:** Teacher submits marks and comments on `templates/dashboard/teacher_review_detail.html` to `/teacher/review/<attempt_id>/`.
2. **View & Service:** `dashboard.views.teacher_review_detail_view` verifies `exam.created_by == request.user` and calls `attempts.services.grade_written_answers`.
3. **Model:** Validates `0 <= marks <= question.marks`, updates/creates `Answer` rows, recomputes `Attempt.score`, and clears `Provisional` on `result.html` once all written answers are graded.

### D. Exam Statistics & Student Records
1. **URL & View:** `/teacher/exams/<id>/stats/` -> `exam_statistics_view`; `/teacher/exams/<id>/students/` -> `exam_student_records_view`.
2. **Service & Model:** `dashboard.services.get_exam_statistics_context` and `get_student_records_context` lazily finalize expired attempts, compute pass/fail, average/high/low, 5 score bands, per-question aggregates, and violation counts in SQL, passing serialized chart JSON via `json_script` to `charts.js`.

---

## 4. Data Model Changes

No schema migrations were required in Phase 2 because Phase 1 already created `Violation`, `Snapshot`, `Answer.marks_awarded`, `Answer.teacher_comment`, and all `Exam` proctoring rule fields.

---

## 5. Key Business Rules & Enforcement Locations

| Rule | Enforced In |
|---|---|
| Client & server 2-second violation debounce | `static/js/proctor.js` (`reportViolation`), `attempts/services.py` (`record_violation`) |
| Auto-submit (`auto_submitted`) at `max_violations` | `attempts/services.py` (`record_violation` -> `finalize_attempt`) |
| Ignore violations/snapshots when not `in_progress` | `attempts/services.py` (`record_violation`, `save_snapshot`) |
| Snapshot type (`JPEG`/`PNG`), `<= 300 KB`, half-interval rate limit | `attempts/services.py` (`save_snapshot`) |
| Written grading bounds `0 <= marks <= question.marks` & score recompute | `attempts/services.py` (`grade_written_answers`) |
| Teacher object-level ownership on stats/records/detail/grading | `dashboard/views.py` (`_get_teacher_exam_or_403`, `_get_teacher_attempt_or_403`) |
| Class comparison hidden until exam `COMPLETED` | `attempts/services.py` (`get_class_comparison_for_attempt`) |

---

## 6. Technology Decisions

- **Chart.js 4.4.4 (CDN):** Pre-approved in baseline stack (`Section 3`) for doughnut and bar charts in `exam_stats.html` via `static/js/charts.js`.
- **Pillow (`13.0.0`, already pinned):** Used inside `save_snapshot` with `Image.verify()` to reject spoofed non-image uploads.

---

## 7. Assumptions & Deviations

- **Written question "correct" definition in per-question stats:** For `per_question_rows`, `correct` counts finished answers where `marks_awarded == question.marks` (full marks), while `wrong` is `attempted - correct` (consistent with Section 14's rule that unanswered items count as wrong). Partial-credit written answers count toward `Attempt.score` and pass/fail, while `accuracy %` reflects full-score mastery.
- **Fullscreen arming on `/take/`:** Because a standard form POST redirect from `/instructions/` to `/take/` clears browser fullscreen on navigation, `proctor.js` attempts `requestFullscreen()` on load, displays an "Enter Fullscreen" prompt banner if a click gesture is required, and arms `fullscreen_exit` violation tracking once fullscreen has been entered so initial page load does not trigger a false violation.
- **Camera test enforcement:** `instructions.html` disables `#start-exam-btn` until `webcam.js` obtains a live camera stream when `exam.require_camera` is enabled; students with camera disabled by the teacher see an enabled Start button immediately.

---

## 8. How to Run and Test

### Commands & Test Result
```powershell
cd C:\Users\Admin\Desktop\ExamGuard
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test -v 2
.\.venv\Scripts\python.exe manage.py runserver
```

- `manage.py check`: `0 silenced` issues.
- `manage.py test -v 2`: **24 tests** ran in `55.794s` — **OK** (zero failures, zero warnings).

### Acceptance Checklist
| Acceptance Criterion | Status | Evidence |
|---|---|---|
| Switching tabs warns and saves a `Violation`; reaching `max_violations` auto-submits and redirects to result | **PASS** | `attempts.tests.AttemptLoopTests.test_violation_debounce_warnings_and_termination_at_max` + `static/js/proctor.js` |
| Snapshots are saved at chosen interval and teacher can view them per student | **PASS** | `attempts.tests.AttemptLoopTests.test_snapshot_upload_validation_rate_limit_and_hook` + `dashboard.views.teacher_attempt_detail_view` |
| Changing a rule changes behaviour for the next attempt | **PASS** | Rules are read from `Exam` on `/instructions/`, `/take/`, and in `record_violation`/`save_snapshot` |
| Statistics (passed, failed, average, per-question accuracy) are correct for a 3-student test | **PASS** | `dashboard.tests.DashboardCountsAndScalabilityTests.test_three_student_statistics_accuracy_and_zero_attempts` |
| Teacher can grade a written answer and score updates | **PASS** | `dashboard.tests.DashboardCountsAndScalabilityTests.test_manual_grading_updates_score_and_clears_provisional_and_blocks_other_teacher` |

---

## 9. Known Gaps & Risks (Phase 2)

- **Admin actions deferred to Phase 3:** Admin user filtering, branch management UI, exam cancellation (`terminated` attempt status), and CSV reports are not built yet (available via Django `/admin/` only).
- **Load-test verification at 500 students / 50 exams:** Constant query count is verified at 25+ added attempts in `dashboard/tests.py`; full 500-student `seed_load_test` timing runs in Phase 3.
- **Browser API behavior over plain HTTP:** `getUserMedia` only works on `localhost` / `127.0.0.1` or HTTPS (as documented in Section 12.5).

---

## 10. Learning Notes

- **Pillow Upload Validation (`save_snapshot`):** `attempts/services.py` opens the uploaded file with `Image.open()`, verifies bytes with `img.verify()`, and calls `uploaded_file.seek(0)` before Django writes it to `ImageField`.
- **SQL Grouping with `F()` Expressions:** `dashboard/services.py` uses `Count("id", filter=Q(marks_awarded=F("question__marks")))` so per-question stats run in a single SQL `GROUP BY` query instead of looping over every student's answers.
- **Safe JSON Injection (`json_script`):** `templates/dashboard/exam_stats.html` passes chart arrays via `{{ chart_payload|json_script:"stats-chart-data" }}` to prevent XSS while feeding `static/js/charts.js`.

---

## 11. Ready for Phase 3

Phase 3 can now add admin management views (`/manage/users/`, `/manage/branches/`, `/manage/exams/`, `/manage/reports/` + CSV export), `seed_load_test` for 500 students / 50 exams, a final security pass across all views/endpoints, and `docs/PROJECT_REPORT.md`.
