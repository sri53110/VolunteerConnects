# VolunteerConnect – Live Shift Planner: Final Report (SRS 10, v2.0)

> Fill the bracketed fields with your own details. Replace screenshot placeholders with real images.

## 1. Project registration
- Title: VolunteerConnect – Live Shift Planner (mentor-assigned, unchanged)
- Student ID / batch / department: [ ]  · Team ID: [ ]  · Mentor: [ ]
- Framework: Django, because of built-in auth, CSRF, ORM constraints, transactions and migrations.
- SRS version 2.0 · Review dates: [ ] · Mentor signature: [ ]

## 2. Problem, personas, objectives
**Problem.** Community organisations need an easy way for volunteers to join activities across events while keeping shift capacity and live headcounts accurate.

**Personas.** Volunteer (finds and instantly joins shifts), Zone lead (manages assignments and attendance for one zone), Organizer (publishes shifts and sets capacity), Administrator (full control).

**Measurable objectives.** (1) Volunteers can join multiple events, including overlapping shifts. (2) Zero seats above capacity from simultaneous requests. (3) Other browsers see changes within 5 seconds. (4) Every action logged with actor, time, old/new state and result.

**Assumptions.** Synthetic data only; one organisation; single timezone (Asia/Kolkata).
**Scope.** One complete workflow. **Excluded:** payments, external accounts, restricted/personal data.

## 3. SRS summary
Functional requirements FR-01…FR-08 are mapped below.

| FR | Implementation |
|---|---|
| FR-01 role-based entry, validated CRUD | login/register, role-aware dashboard, `ShiftForm` |
| FR-02 normalized DB | models Zone, Volunteer, Event, Shift, Signup, Attendance, Announcement, AuditLog with constraints |
| FR-03 shared records, authorised changes | `services.py` role checks |
| FR-04 live update | polling `/live/shifts/`, last-update badge, disconnected state |
| FR-05 instant multi-event signup | immediate confirmation, row locks, unique active-signup constraint, duplicate = no-op; overlapping shifts are allowed |
| FR-06 server filters, clear states | `q`/`zone` filters, empty state, 403 page, stale badge |
| FR-07 audit history | `AuditLog` (actor, time, old/new, result) |
| FR-08 reproducible | tests, `seed_demo`, README |

Non-functional: server-side authorisation, validated inputs, secure sessions, PBKDF2 hashing, CSRF, no committed credentials, DB constraints plus transactions, safe error pages, logging without secrets.

**Role-permission matrix:** see README section 3.

**Acceptance criteria:** see README section 4.

## 4. System design
```mermaid
erDiagram
  ZONE ||--o{ SHIFT : hosts
  EVENT ||--o{ SHIFT : contains
  ZONE ||--o{ VOLUNTEER : "lead/member of"
  VOLUNTEER ||--o{ SIGNUP : makes
  SHIFT ||--o{ SIGNUP : receives
  SIGNUP ||--o| ATTENDANCE : has
  SHIFT ||--o{ ANNOUNCEMENT : has
  VOLUNTEER ||--o{ AUDITLOG : acts
```
**Architecture:** Browser → Django views (thin) → `services.py` (rules, locks, audit) → ORM → SQLite/PostgreSQL. Live region: browser polls `/live/shifts/?since=<version>`.

**Page/API map:** `/` dashboard · `/live/shifts/` JSON · `/shifts/<id>/` detail · `/shifts/new/` · POST actions (signup, withdraw, assign, capacity, status, attendance, announce) · `/audit/`.

**State transitions:** Shift: draft → published → cancelled. New signups are approved immediately; approved → withdrawn. Pending/rejected statuses remain for historical records.

## 5. Implementation
Dependencies: Django ≥ 5.1. Migrations via `makemigrations`/`migrate`. Validations: DB check constraints (end after start, capacity ≥ 1), unique active signup, form validation, service-level rules. Real-time method: polling every 4 s (justified in README). Setup: README section 1.

## 6. Evidence
[Insert two-browser screenshots] · T1 [time] instant signup visible · T2 [time] overlapping event signup visible · T3 [time] capacity change visible · [Concurrency/rollback test output] · [Disconnected-state screenshot].

## 7. Testing results
| Area | Tests | Result |
|---|---|---|
| Business rules | 01–14 | [paste pass/fail] |
| Web, security, live | 15–22 | [paste pass/fail] |
| Concurrency (PostgreSQL) | 1 | [paste] |

Failures and fixes: [list any bug you hit, the cause and the fix]. Mentor unseen challenge: [describe what was asked and your solution].

## 8. Risks, security, conclusion, originality
- **Risks:** polling delay up to ~4 s; SQLite has no true row locks (use PostgreSQL in production).
- **Security/privacy:** server-side authorisation, CSRF, hashed passwords, synthetic data, no sensitive personal data.
- **Conclusion:** [your own words].
- **Originality declaration:** I disclose that AI assistance was used to generate a starting codebase. I have reviewed, can modify and can explain every part of it. Signed: [ ] Date: [ ]
