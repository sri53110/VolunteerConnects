# VolunteerConnect – Live Shift Planner (Django · SRS 10)

Multi-role volunteer roster with live vacancy updates, instant signups, per-shift capacity protection and a full audit trail.

## 1. Setup (clean machine)

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # Windows: copy .env.example .env
# edit .env: set DJANGO_SECRET_KEY to a long random value (keep DJANGO_DEBUG=1 for local work)

python manage.py makemigrations shifts   # generates shifts/migrations/0001_initial.py (commit it)
python manage.py migrate
python manage.py seed_demo               # synthetic users/zones/shifts; prints a one-time password
python manage.py createsuperuser         # optional: Django admin / administrator role
python manage.py runserver
```

Open http://127.0.0.1:8000/ . Demo users: `organizer1`, `admin1`, `lead_north`, `lead_south`, `volunteer1`…`volunteer6`.

## 2. Run tests

```bash
python manage.py test shifts -v 2
```

22 tests run on SQLite. One extra true-parallel last-seat test runs only on PostgreSQL
(set `POSTGRES_*` in `.env`, then run the same command).

## 3. Role–permission matrix

| Action | Volunteer | Zone lead | Organizer | Admin |
|---|:--:|:--:|:--:|:--:|
| View published shifts | ✔ | ✔ | ✔ | ✔ |
| View drafts / full roster | – | ✔ | ✔ | ✔ |
| Join / withdraw own shifts (instant confirmation) | ✔ | – | – | – |
| Assign / attendance / announce | – | own zone | ✔ | ✔ |
| Create, publish, cancel shift, change capacity | – | – | ✔ | ✔ |
| Read audit history | – | – | ✔ | ✔ |

Every rule is enforced in `shifts/services.py` on the server. Hiding a button never replaces a check.

## 4. Three verifiable acceptance criteria

1. **Flexible participation:** a volunteer can join multiple events, including overlapping shifts; duplicate signups for the same shift are prevented (tests 02, 04, 09).
2. **No overbooking:** simultaneous requests for the last seat produce exactly one winner; the rest are rejected and logged (tests 03, concurrency test).
3. **Live and accountable:** a change by user A appears in user B's browser within about 4 seconds, with a visible last-update time, and every accepted or rejected action is in the audit log (tests 01, 20; demo below).

## 5. Two-browser demo (CP-4 evidence)

1. Browser A (normal window): log in as `volunteer1`. Browser B (private window): log in as `volunteer2`.
2. In A, join "Morning litter pick". Signup is confirmed immediately. At **T1**, B's live board shows the updated seat count within ~4 s.
3. In B, join another shift, including one at the same time. Both signups are confirmed independently, subject to each shift's capacity.
4. In `organizer1`'s session open a shift and change capacity from 3 to 1. At **T2**, both dashboards show the new seat count; the shift shows "Over capacity" if needed.
5. Stop the server. Within ~8 s both pages show "Disconnected – showing last data" with the last update time. Restart and it returns to "Live".
6. Open `/audit/` as organizer and screenshot the timestamped entries.

## 6. Multi-event participation

Volunteers may join several shifts, even when their times overlap. Each shift still enforces its own capacity, and duplicate signups on a single shift remain blocked. Capacity changes keep existing signups and record old/new values in the audit log (tests 08 and 09).

## 7. Viva answers

- **Why Django?** Built-in auth with PBKDF2 hashing, CSRF protection, ORM with constraints and transactions, migrations, admin and a test runner, so effort goes into business rules.
- **Simultaneous update?** `select_for_update()` locks the shift row inside `transaction.atomic()`. The second request waits, then sees the seat taken and is rejected. A partial unique constraint blocks duplicate active signups even if code is bypassed. (SQLite serialises writers; PostgreSQL gives true row locks.)
- **Who can change a record?** Only roles in the matrix, checked in services. A direct POST by a volunteer gets 403 and a `rejected` audit row (test 17).
- **Client disconnects?** Polling fails twice → the badge turns red with the last good time. Data on the server is unaffected. Reconnecting refetches by version.
- **Why polling, not WebSockets?** One user flow, small audience, no extra infrastructure. The `/live/shifts/` endpoint returns only a version number when nothing changed. Server-Sent Events or Channels could replace it later.

## 8. Submission checklist mapping

| Item | Where |
|---|---|
| Code, dependencies | whole repo, `requirements.txt` |
| `.env.example` (no secrets) | `.env.example` |
| Migrations + seed data | `shifts/migrations/`, `seed_demo` |
| Tests | `shifts/tests.py` |
| Report | `docs/REPORT.md` |
| Ethics | disclose AI assistance in the report; be ready to modify and explain every file |

## 9. Production notes

`DJANGO_DEBUG=0`, a real `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, HTTPS, PostgreSQL, `collectstatic` and a static-file server (for example WhiteNoise) or web server.
