# ExamGuard — Phase 1 Report

**Phase:** Phase 1 — Foundation and the Complete Exam Loop  
**Status:** Complete  

---

## 1. Summary

### Delivered in Phase 1
- Project foundation at `C:\Users\Admin\Desktop\ExamGuard` with `.venv`, `.env` / `.env.example`, environment-driven `settings.py` (`Asia/Kolkata` display timezone, `USE_TZ = True`, SQLite default / PostgreSQL-ready `DATABASE_URL`), custom `Theme` CSS (`static/css/theme.css`), `templates/base.html`, and `templates/base_exam.html`.
- Complete `accounts` app: `Branch` and custom email-based `User` model (`AUTH_USER_MODEL = 'accounts.User'`), registration (`is_approved=False`), login, `/pending/` waiting screen, admin approvals queue (`/manage/approvals/`) with Approve/Reject (deletes account), profile editing, logout, `role_required(*roles)` decorator, and idempotent `seed_demo_data` management command.
- Complete `exams` app: `Exam`, `Question`, `Option` models with cheating-rule fields, teacher exam builder supporting **MCQ (4 options, 1 correct)**, **Short Answer**, and **Code** questions, computed `total_marks`, publish validation, and edit/delete lock once attempts exist.
- Complete `attempts` app: `Attempt`, `Answer`, `Violation`, `Snapshot` models (with Section 4.8 constraints/indexes and nullable `Violation.details` / `Snapshot.analysis`), empty `analyze_snapshot(snapshot)` hook in `attempts/proctoring.py`, student instructions, server-authoritative exam screen, `exam_timer.js`, `autosave.js`, 5-second grace period, idempotent `finalize_attempt`, lazy `finalize_if_expired`, MCQ auto-grading, and `Provisional` result review.
- Read-only `dashboard` app: Student, Teacher, and Admin dashboards with SQL-aggregated card counts, paginated lists (25/page), and branch filtering on teacher lists.
- Automated test suite (`accounts`, `exams`, `attempts`, `dashboard`) including `CaptureQueriesContext` scalability checks.

### Deliberately Left Out (Deferred to Phases 2 & 3)
- **Phase 2:** `proctor.js` (tab switch, fullscreen exit, copy/paste, camera-off detection), `webcam.js`, warning modal, `/violation/` and `/snapshot/` endpoints, teacher attempt detail + snapshot gallery, teacher manual grading UI, Chart.js exam statistics, student records page, and class average comparison on result page.
- **Phase 3:** Admin users list, branch management UI, admin exam cancellation UI, branch/exam reports + CSV export, `seed_load_test` command (500 students / 50 exams), and full security audit.

---

## 2. File Map

| File | Job |
|---|---|
| `.gitignore`, `.env.example`, `.env`, `requirements.txt` | Git exclusions, local env template/values, and pinned Python packages |
| `examguard/settings.py`, `examguard/urls.py` | Environment settings, `AUTH_USER_MODEL`, `Asia/Kolkata`, routing, DEBUG-only media serving |
| `accounts/models.py`, `accounts/migrations/0001_initial.py` | `Branch` and custom email-based `User` with `role` index and `is_approved` flag |
| `accounts/decorators.py`, `accounts/services.py` | `role_required(*roles)` decorator and registration/approval/profile business logic |
| `accounts/forms.py`, `accounts/views.py`, `accounts/urls.py`, `accounts/admin.py` | Auth/profile/approval forms, thin views, URLs, and backup Django Admin setup |
| `accounts/management/commands/seed_demo_data.py` | Idempotent seeding of 4 branches, demo users, and an active sample exam |
| `exams/models.py`, `exams/migrations/0001_initial.py` | `Exam`, `ExamQuerySet`, `Question`, `Option` with indexed schedule fields and rules |
| `exams/services.py`, `exams/forms.py`, `exams/views.py`, `exams/urls.py`, `exams/admin.py` | Exam builder rules, publish validation, edit locks, forms, and teacher views |
| `attempts/models.py`, `attempts/migrations/0001_initial.py` | `Attempt`, `Answer`, `Violation`, `Snapshot` with unique constraints and AI extension fields |
| `attempts/proctoring.py`, `attempts/services.py` | Empty `analyze_snapshot` hook, attempt start, autosave grace period, lazy/idempotent grading |
| `attempts/views.py`, `attempts/urls.py`, `attempts/admin.py` | Student instructions/start/take/result views and JSON endpoints (`autosave`, `submit`, `time`) |
| `dashboard/services.py`, `dashboard/views.py`, `dashboard/urls.py` | SQL-aggregated card counts, 25/page pagination, and Student/Teacher/Admin dashboards |
| `static/css/theme.css` | Pastel CSS variables (`#F7F5FB`, `#E8E2F5`, etc.), `8px` corners, responsive shell |
| `static/js/exam_timer.js`, `static/js/autosave.js` | Server-synced display timer and debounced JSON autosave + submit handlers |
| `templates/base.html`, `templates/base_exam.html`, `templates/{accounts,exams,attempts,dashboard}/*.html` | Server-rendered Bootstrap 5 templates with no hard-coded data |
| `accounts/tests.py`, `exams/tests.py`, `attempts/tests.py`, `dashboard/tests.py` | Unit, integration, permission, and query-count tests across all 4 apps |
| `README.md`, `docs/ARCHITECTURE.md`, `docs/PHASE_1_REPORT.md` | Setup guide, architecture diagrams, and Phase 1 engineering report |

---

## 3. How It Connects (End-to-End Request Chains)

### A. Registration & Admin Approval
1. **Template:** `templates/accounts/register.html` posts form fields (`email`, `full_name`, `role`, `branch`, `enrollment_no`, `semester`, `password`).
2. **URL:** `/register/` routes to `accounts.views.register_view`.
3. **View:** Validates `RegisterForm`, then calls `accounts.services.register_user(...)`.
4. **Service & Model:** `register_user` verifies role is `teacher` or `student` and calls `User.objects.create_user(..., is_approved=False)`.
5. **Approval:** Admin submits POST on `/manage/approvals/<id>/approve/` (`templates/accounts/approvals.html` -> `admin_approve_user_view` -> `accounts.services.approve_user`) setting `is_approved=True`.

### B. Teacher Creates & Publishes Exam
1. **Template:** `templates/exams/exam_form.html` posts exam schedule and cheating rules.
2. **URL:** `/teacher/exams/create/` routes to `exams.views.exam_create_view` (`@role_required('teacher')`).
3. **Service & Model:** `exams.services.create_exam` validates timestamps and creates `Exam(is_published=False)`.
4. **Builder & Publish:** `templates/exams/exam_detail.html` posts questions to `exam_detail_view` -> `add_question_to_exam` (creates `Question` + 4 `Option` rows for MCQ), and **Publish Exam** posts to `/teacher/exams/<id>/publish/` -> `exams.services.publish_exam` (checks >= 1 question, valid window/duration, `passing_marks <= total_marks`).

### C. Student Autosaves Answer
1. **JS:** `static/js/autosave.js` debounces radio/textarea input and sends `fetch` POST with `X-CSRFToken` to `/attempt/<id>/autosave/`.
2. **URL:** `attempts/urls.py` routes to `attempts.views.autosave_answer_view`.
3. **View:** `@role_required('student')` + `_get_owned_attempt_or_403` verifies ownership and parses JSON.
4. **Service & Model:** `attempts.services.save_answer` checks `attempt.is_finished` and `timezone.now() <= attempt.deadline + 5s`; if expired it calls `finalize_if_expired`, otherwise calls `Answer.objects.update_or_create(...)`.
5. **Response:** Returns `{ok: true}` (shows green `Saved` badge) or `{ok: false, reason: 'deadline', redirect: ...}` (redirects to result page).

### D. Submission & Auto-Grading
1. **JS/View:** Manual click or `exam_timer.js` zero-countdown sends POST `/attempt/<id>/submit/` -> `submit_attempt_view`.
2. **Service & Model:** `attempts.services.finalize_attempt` opens `transaction.atomic()` + `select_for_update()`, skips if not `in_progress`, grades MCQs (`question.marks` or `0`), creates `0`-mark `Answer` rows for unanswered MCQs, leaves short/code `marks_awarded=None`, saves `Attempt.score` and `submitted_at`, and redirects to `/attempt/<id>/result/`.

---

## 4. Data Model Changes

- `accounts.Branch` (`accounts/0001_initial`): `name`, `code` (`unique=True`) to partition students and exams by department.
- `accounts.User` (`accounts/0001_initial`): `AbstractUser` with `username=None`, `email` (`unique=True`, `USERNAME_FIELD`), `role` (`db_index=True`), `is_approved` (`default=False`), `branch` (`PROTECT` FK), `enrollment_no`, `semester`, `created_at`.
- `exams.Exam`, `exams.Question`, `exams.Option` (`exams/0001_initial`): `Exam.start_time` and `Exam.end_time` have `db_index=True` for fast lifecycle queries; cheating-rule fields live on `Exam` so future AI rules fit the same pattern.
- `attempts.Attempt`, `attempts.Answer`, `attempts.Violation`, `attempts.Snapshot` (`attempts/0001_initial`):
  - `UniqueConstraint(fields=['exam', 'student'])` on `Attempt` guarantees one attempt per exam per student at DB level.
  - `UniqueConstraint(fields=['attempt', 'question'])` on `Answer` enables safe upserts.
  - `Violation.timestamp` has `db_index=True` for debounce lookups; `Violation.details` and `Snapshot.analysis` are nullable `JSONField`s reserved for future AI proctoring.

---

## 5. Key Business Rules & Enforcement Locations

| Rule | Enforced In |
|---|---|
| Unapproved users cannot access role dashboards | `accounts/decorators.py` (`role_required`), `accounts/views.py` (`login_view`) |
| Role isolation & object-level ownership | `accounts/decorators.py` (`role_required`), `exams/views.py` (`_get_owned_exam_or_403`), `attempts/views.py` (`_get_student_exam_or_403`, `_get_owned_attempt_or_403`) |
| Rejecting a pending user deletes the account | `accounts/services.py` (`reject_user`) |
| `total_marks` computed from questions; publish rules | `exams/models.py` (`Exam.total_marks`), `exams/services.py` (`publish_exam`) |
| Published exam locked once attempts exist | `exams/services.py` (`can_edit_exam`, `update_exam`, `add_question_to_exam`, `delete_exam`) |
| One attempt per student per exam & ACTIVE window only | `attempts/models.py` (`UniqueConstraint`), `attempts/services.py` (`start_attempt`) |
| Server deadline + 5s grace period & timer immutability | `attempts/models.py` (`Attempt.deadline`), `attempts/services.py` (`save_answer`, `get_remaining_seconds`) |
| Idempotent finalization & lazy expiration | `attempts/services.py` (`finalize_attempt`, `finalize_if_expired`) |

---

## 6. Technology Decisions

No extra packages were added beyond the baseline stack:
- `Django==5.2.20` — baseline web framework and ORM (installed in `.venv`).
- `Pillow==13.0.0` — pre-approved image library for `Snapshot.image`.
- `python-dotenv==1.2.4` — pre-approved `.env` configuration loader.
- Bootstrap 5.3.3 via CDN and plain ES6 JavaScript (`exam_timer.js`, `autosave.js`).

---

## 7. Assumptions & Deviations

- **Project location:** Created as a clean project at `C:\Users\Admin\Desktop\ExamGuard\` per explicit owner instruction, separate from the earlier `ExamEase` workspace backup.
- **Unanswered MCQs on finalization:** `finalize_attempt` inserts `Answer(marks_awarded=0)` rows for unanswered MCQs so Phase 2 per-question statistics and result review can read `Answer` rows uniformly.
- **Profile URL for unapproved users:** `/profile/` uses `@role_required('admin', 'teacher', 'student')`, so unapproved users remain gated at `/pending/` until approved while `/logout/` uses `@login_required` so they can still sign out cleanly.
- **Database URL parsing:** `_parse_database_url` in `examguard/settings.py` parses `sqlite:///` and `postgres://`/`postgresql://` using Python's built-in `urllib.parse`, avoiding an extra `dj-database-url` package in Phase 1.

---

## 8. How to Run and Test

### Commands
```powershell
cd C:\Users\Admin\Desktop\ExamGuard
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo_data
.\.venv\Scripts\python.exe manage.py test -v 2
.\.venv\Scripts\python.exe manage.py runserver
```

### Acceptance Checklist
| Acceptance Criterion | Status | Evidence |
|---|---|---|
| New user cannot log in to dashboard until approved; each role sees only its own pages | **PASS** | `accounts.tests.AccountsWorkflowTests` (`test_unapproved_user_login_redirects_to_pending_and_blocks_dashboards`, `test_role_isolation_blocks_other_role_urls`) |
| Teacher builds and publishes an exam; only that branch's students see it, only in active window | **PASS** | `exams.tests.ExamBuilderTests`, `attempts.tests.AttemptLoopTests.test_branch_isolation_and_second_attempt_blocked`, `dashboard.tests` |
| Student submits and sees a correct score; a second attempt is blocked | **PASS** | `attempts.tests.AttemptLoopTests` (`test_finalize_is_idempotent_grades_mcq_and_marks_result_provisional`, `test_branch_isolation_and_second_attempt_blocked`) |
| Reloading never resets the timer; a late answer is rejected | **PASS** | `attempts.tests.AttemptLoopTests` (`test_reload_preserves_timer_and_seeded_option_order`, `test_autosave_grace_period_and_deadline_rejection`) |
| Every card number matches the database; no hard-coded values | **PASS** | `dashboard.tests.DashboardCountsAndScalabilityTests` (`test_dashboard_card_counts_match_database`, `test_dashboard_query_counts_do_not_grow_with_more_students`) |

---

## 9. Known Gaps & Risks (Phase 1)

- **Anti-cheating enforcement not active yet:** `proctor.js`, `webcam.js`, and server `/violation/` + `/snapshot/` endpoints are Phase 2 deliverables; instructions currently display the configured rules without browser event capture yet.
- **No manual grading UI yet:** Written/code answers show `Provisional` on the student result page, awaiting Phase 2's `/teacher/review/` grading views.
- **SQLite write concurrency & `select_for_update`:** SQLite ignores row-level `SELECT FOR UPDATE` locks and serializes writes at the file level; switching `DATABASE_URL` to PostgreSQL later enables full row locking.
- **Bootstrap CDN availability:** `base.html` and `base_exam.html` load Bootstrap 5 CSS/JS from jsDelivr CDN, assuming internet access when rendering locally.

---

## 10. Learning Notes (Where to Inspect Django Concepts)

- **Custom User Model (`AbstractUser` + `BaseUserManager`):** `accounts/models.py` (`UserManager`, `User` with `USERNAME_FIELD = "email"`).
- **Custom Decorator (`role_required`):** `accounts/decorators.py`.
- **Custom QuerySet & SQL Aggregation:** `exams/models.py` (`ExamQuerySet.with_total_marks`, `by_lifecycle_status`) and `dashboard/services.py` (`Count(..., filter=Q(...))`).
- **Database Constraints & Indexes:** `attempts/models.py` (`UniqueConstraint` on `Attempt` and `Answer`, `db_index=True` on `Violation.timestamp`).
- **Transactions & Idempotency:** `attempts/services.py` (`@transaction.atomic`, `select_for_update()` inside `finalize_attempt`).
- **Query-Count Testing:** `dashboard/tests.py` (`CaptureQueriesContext(connection)`).

---

## 11. Ready for Phase 2

Phase 2 can build directly on Phase 1's foundation without schema migrations:
- `Violation` and `Snapshot` models (plus `Attempt.deadline` and `Exam` cheating-rule fields) are already migrated.
- `attempts/proctoring.py` (`analyze_snapshot`) is in place for snapshot uploads to invoke.
- `Answer.marks_awarded` (`null=True`) and `Answer.teacher_comment` are ready for `/teacher/review/` grading to recompute `Attempt.score`.
