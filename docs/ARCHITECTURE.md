# ExamGuard Architecture

This document explains how ExamGuard's layers, Django apps, database models, and future AI extension points fit together.

---

## 1. High-Level Request Architecture

```text
+-------------------------------------------------------------------+
| BROWSER                                                           |
| Django HTML Templates (Bootstrap 5 + theme.css + Chart.js)        |
| Small ES6 JS modules:                                             |
|   exam_timer.js, autosave.js, proctor.js, webcam.js, charts.js    |
+----------------+-------------------------------+------------------+
                 | HTML form GET / POST          | fetch() JSON / multipart
                 |                               | + X-CSRFToken
                 v                               v
+-------------------------------------------------------------------+
| DJANGO APPLICATION                                                |
|                                                                   |
|  urls.py  -->  views.py (thin: @role_required, parse, respond)    |
|                   |                                               |
|                   v                                               |
|                services.py (fat: business rules, transactions)    |
|                   |                                               |
|                   v                                               |
|                models.py + QuerySets (schema, constraints, props) |
+--------------------------------+----------------------------------+
                                 |
                +----------------+----------------+
                v                                 v
      SQLite (db.sqlite3)              media/snapshots/<attempt_id>/
      (PostgreSQL-ready via            (via Django ImageField storage API)
       DATABASE_URL in .env)
```

---

## 2. Responsibility Layers

| Layer | Location | Owns | Must NOT Contain |
|---|---|---|---|
| **Presentation** | `templates/`, `static/css/`, `static/js/` | Display, form inputs, timer display, debounced autosave | Scoring logic, deadline authority, role checks |
| **Views** | `*/views.py` | `@role_required`, object ownership checks, parsing input, calling services | Multi-step business workflows or raw calculations |
| **Services** | `*/services.py` | All domain rules (`start_attempt`, `save_answer`, `finalize_attempt`, `publish_exam`, stats) | HTTP `request`/`response` objects |
| **Data** | `*/models.py` | Fields, constraints, DB indexes, simple properties (`Exam.status`, `Attempt.deadline`), QuerySets | Cross-model orchestration |
| **Infrastructure** | `examguard/settings.py`, `management/commands/` | Environment config, seeding, storage backend | Business logic |

---

## 3. App Dependency Direction

```text
accounts  <---  exams  <---  attempts  <---  dashboard
(Branch,        (Exam,       (Attempt,       (Read-only counts,
 User)           Question,    Answer,         cards, paginated lists;
                 Option)      Violation,      owns NO models)
                              Snapshot)
```

An app only imports from apps to its **left**, never to its right. This prevents circular imports and keeps domain boundaries clear.

---

## 4. Data Model Diagram

```text
Branch (1) --------< (N) User (email login, role, is_approved, branch)
  |                       |
  | (1:N)                 | (1:N created_by)
  v                       v
Exam (title, start/end, duration, passing_marks, is_published, is_cancelled, rules)
  |                       |
  | (1:N)                 | (1:N)
  v                       v
Question (mcq/short/code) Attempt [unique: (exam, student)]
  |                       |---< Answer [unique: (attempt, question)]
  | (1:N)                 |---< Violation (type, timestamp, details JSON)
  v                       |---< Snapshot (image ImageField, taken_at, analysis JSON)
Option (text, is_correct)
```

---

## 5. Server-Authoritative & Scalability Design

- **Deadlines:** `Attempt.deadline = min(started_at + duration_minutes, exam.end_time)`. `save_answer` rejects submissions past `deadline + 5s`.
- **Fullscreen & Violations:** When `Exam.require_fullscreen` is True, `proctor.js` covers questions with a blocking overlay whenever not in fullscreen and reports `fullscreen_exit` if still outside fullscreen after 10 seconds (subject to 2s client & server debounce). `attempts.services.record_violation` warns below `max_violations` and calls `finalize_attempt(..., AUTO_SUBMITTED)` at the limit.
- **Snapshots:** `Exam.snapshot_mode` (`off`, `on_violation`, `periodic`) and `max_snapshots_per_attempt` (default `20`) control capture independently of `require_camera`. `webcam.js` captures `480x360` JPEG (quality `0.5`); `save_snapshot` refuses uploads in `off` mode or at the cap, enforces `<= 300 KB` + Pillow verification, and invokes `analyze_snapshot(snapshot)`.
- **Result Visibility & Admin Read-Only Rule:** `build_result_review(..., for_student=True)` reveals correct answer text only when `exam.show_correct_answers` is `True` and `exam.status == COMPLETED`. Multiple admins share global read-only access (`/manage/attempts/`) while `grade_written_answers` and grading views enforce that admins cannot change marks.
- **Lazy Finalization:** `finalize_if_expired(attempt)` closes overdue `in_progress` attempts when touched by dashboards, `/take/`, `/time/`, or `/result/`, avoiding background job queues.
- **Idempotency:** `finalize_attempt` wraps grading in `transaction.atomic()` + `select_for_update()` and exits early if `status != 'in_progress'`.
- **Indexes & Constraints:** `db_index=True` on `User.role`, `Exam.start_time`, `Exam.end_time`, `Violation.timestamp`; unique constraints on `(exam, student)` and `(attempt, question)`.
- **No N+1 Queries:** Services use `select_related`, `prefetch_related`, `Count`/`Sum` SQL aggregates, and 25-row pagination.

---

## 6. AI Proctoring Extension Points (Deferred)

1. `attempts/proctoring.py` defines `analyze_snapshot(snapshot)` (currently a no-op, ready to call after every snapshot save).
2. `Snapshot.analysis` and `Violation.details` are nullable `JSONField`s reserved for detector metadata (face count, confidence).
3. `Violation.type` is a plain `TextChoices` field that can add `no_face` / `multiple_faces` without redesigning tables.
4. Detection rules live on `Exam` so teachers configure future AI thresholds alongside existing rules.
