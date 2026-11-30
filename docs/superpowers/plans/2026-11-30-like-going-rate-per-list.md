# Like, Going, and Rating per List Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace "Save for later" with Like, add Going, and make "Rate what you went to" show only that list's Going events that have happened, with Didn't go; all per list, and a rating tap that answers fast.

**Architecture:** One new table `list_marks` (one row per list and event: `liked_at`, `going_at`, `skipped_at`) beside the old tables. Each mark or rating is one SQL statement that checks and writes together, so a tap is one round trip after the reader lookup. The dashboard's single lookup (`db.dashboard_data`) reads the list's marks instead of `saved_for_later` and list history.

**Tech Stack:** Python 3.12, FastAPI, Jinja, psycopg, Supabase Postgres, pytest with local Postgres.

**Spec:** `docs/superpowers/specs/2026-11-30-like-going-rate-per-list-design.md`

## Global Constraints

- Readers never see scores. No new AI calls. The email version is unchanged.
- Row Level Security on `list_marks`: readers `select` and `delete` their own rows; only the server role inserts or updates, after checks.
- The migration only adds: `saved_for_later` stays, and the old code keeps running between `db push` and the restart.
- Copy: buttons "♥ Like" and "✓ Going" (yellow when on, `aria-pressed`); section "Liked"; jump link "Liked (N)"; rate buttons 1–5 plus "Didn't go"; link "Rename" next to the list's tab.
- Watch each new test fail before writing the code that makes it pass (AGENTS.md rule 8).

## Review Focus

1. An old dashboard still open in a browser posts to `/events/{id}/save` and `/unsave`: they must keep working, as Like and Unlike on the first list.
2. A reader on their second list (`?list=ID`) taps Like or Going: the mark lands on that list, never the first.
3. Going on an event that has happened, or 1–5 / Didn't go on one that hasn't or isn't Going on that list: refused (400 or 404), nothing written.
4. Didn't go on an event, then the next list is made: the event no longer guides picks, and leaves the Rate section.
5. A list's tab URL deleted while its page is open (`list_gone`): marks are refused, like other changes.

---

### Task 1: The `list_marks` table and its database functions

**Files:**
- Create: `supabase/migrations/20261130000000_list_marks.sql`
- Modify: `app/db.py` (add to the table list near line 24; new functions after `ratings`)
- Test: `tests/test_db.py`

**Interfaces:**
- Produces:
  - `MARKS = ("liked", "going", "skipped")`
  - `set_mark(conn, user_id: str, list_id: int | None, event_id: int, mark: str, on: bool, now: datetime) -> bool` — one statement. `list_id=None` means the reader's first list (`_EXACT_LIST`). Writes only if the event was on one of the reader's lists (shown picks in `newsletter_issues`) and: `going` on → not over; `skipped` on → over and Going on that list. `skipped` on also clears `going_at`; `going` on clears `skipped_at`. Returns False when nothing was written.
  - `rate_went(conn, user_id: str, list_id: int | None, event_id: int, rating: int, now: datetime) -> bool` — one statement; writes `event_ratings` only if the event is Going on that list and over (`coalesce(ends_at, start) <= now`).
  - `like_all(conn, user_id: str, list_id: int, event_ids: list[int], now: datetime) -> None` — sign-up taps, no history check (the route already checked them).
  - `marked_ids(conn, user_id: str, list_id: int | None, mark: str) -> list[int]` — newest first.

- [ ] **Step 1: Write the failing tests** in `tests/test_db.py`:
  - `test_marks_belong_to_one_list`: like event A on list 1; `marked_ids(..., list_2, "liked") == []`, `marked_ids(..., list_1, "liked") == [A]`.
  - `test_a_mark_needs_the_event_on_the_readers_lists`: `set_mark` on an event never in `newsletter_issues` returns False and writes nothing.
  - `test_going_only_before_and_didnt_go_only_after`: Going on an over event → False; `skipped` on a future event → False; `skipped` on an over Going event → True and `marked_ids(..., "going") == []`.
  - `test_rate_went_needs_going_and_over`: `rate_went` on an over, not-Going event → False; after Going (set while not over, then clock moved) → True and `ratings(...) == {A: 4}`.
  - `test_existing_saved_events_become_likes_on_the_first_list`: run the migration's backfill statement against a `saved_for_later` row; it appears in `marked_ids(first_list, "liked")`.
- [ ] **Step 2: Run** `uv run pytest tests/test_db.py -k "mark or rate_went or become_likes" -v` — expect FAIL (no `set_mark` / no table).
- [ ] **Step 3: Write the migration**: `list_marks(list_id bigint references reader_lists on delete cascade, user_id uuid references profiles on delete cascade, event_id bigint references events on delete cascade, liked_at, going_at, skipped_at timestamptz, primary key (list_id, event_id))`; index on `(user_id)`; RLS and grants copied from the `saved_for_later` pattern in `20261124000000_dashboard.sql`; backfill `insert into list_marks (list_id, user_id, event_id, liked_at) select (min list id of the user), user_id, event_id, saved_at from saved_for_later`. Add `list_marks` to the tables `tests/conftest.py` empties (via the list in `app/db.py`).
- [ ] **Step 4: Implement** the four functions in `app/db.py`.
- [ ] **Step 5: Run** the same tests, then `uv run pytest` — expect all PASS.
- [ ] **Step 6: Commit** "list_marks: likes, going and didn't go, per list".

### Task 2: Routes for Like, Going, Didn't go and a fast rating

**Files:**
- Modify: `app/main.py:444-517` (`event_on_readers_lists`, save/unsave/rate routes)
- Test: `tests/test_dashboard.py`

**Interfaces:**
- Consumes: `db.set_mark`, `db.rate_went`.
- Produces routes, each taking `?list=ID` (via `chosen_list`) and answering `{"on": bool}` JSON to the page script or a 303 to `/newsletter{list_query}#event-{id}`:
  `POST /events/{id}/like`, `/unlike`, `/going`, `/notgoing`, `/didntgo`; `/save` and `/unsave` stay as Like/Unlike. `POST /events/{id}/rate` answers `{"rating": n}` as now.
- Refusals: `set_mark`/`rate_went` False → 404 "That event isn't on your lists." for like; 400 with a reason for Going on a past event ("Going is for events that haven't happened yet.") and for rate/didn't go ("Ratings are for events you said you're going to, once they've happened."). `list_gone` → `list_deleted`.

- [ ] **Step 1: Write the failing tests:** replace `test_save_for_later_and_unsave` with `test_like_and_unlike_on_the_list_being_viewed` (Like on `?list=2` lands on list 2 only); `test_old_save_buttons_still_like`; `test_going_then_rate_then_change_the_rating`; `test_rating_needs_going` (rate a past shown event not marked Going → 400, `ratings == {}`); `test_didnt_go_removes_it_from_rate`; update `test_only_events_on_the_readers_lists_can_be_saved_or_rated` and `test_a_running_event_is_not_rated_until_it_ends` to mark Going first.
- [ ] **Step 2: Run** `uv run pytest tests/test_dashboard.py -v` — expect the new tests FAIL.
- [ ] **Step 3: Implement** the routes as one helper `mark_route(request, event_id, mark, on)`; the rate route calls `db.rate_went` only (no `history_event_ids`, no `events_by_ids`).
- [ ] **Step 4: Run** `uv run pytest` — PASS.
- [ ] **Step 5: Measure** one rating tap before and after against the dev project, from the server region if possible, else locally: time `POST /events/{id}/rate` with `curl -w '%{time_total}'` on the old and new code (5 taps each); record both in the commit message.
- [ ] **Step 6: Commit** "Like, Going, Didn't go routes; a rating is one checked write".

### Task 3: Per-list dashboard data, taste and first-list pins

**Files:**
- Modify: `app/db.py` (`dashboard_data`), `app/main.py` (`dashboard()`, sign-up's `save_all_for_later` call at line 314), `app/saved_lists.py` (`_pinned`, `taste_for`)
- Test: `tests/test_dashboard.py`, `tests/test_saved_lists.py`, `tests/test_signup_steps.py`

**Interfaces:**
- Consumes: `db.marked_ids`, `db.like_all`.
- Produces: `dashboard_data(conn, user_id: str, list_id: int | None) -> tuple[list[int], list[int], dict[int, int], set[int]]` returning (liked newest first, going newest first, ratings, skipped) in one statement. `Taste.saved` now holds that list's Liked + Going (not skipped) names.

- [ ] **Step 1: Write the failing tests:** `test_rate_section_shows_only_going_events_that_happened` (a shown past event not Going is absent; a Going past one is present with its rating pressed); `test_a_new_list_starts_with_nothing_liked_or_to_rate`; `test_liked_and_going_guide_that_lists_picks` (in `test_saved_lists.py`: `taste_for` on list 2 has only list 2's names; a skipped event is absent); `test_sign_up_taps_become_likes_on_the_first_list` (in `test_signup_steps.py`).
- [ ] **Step 2: Run** them — FAIL.
- [ ] **Step 3: Implement.** `dashboard()`: `to_rate` = Going events that are over, newest first, max 12, excluding skipped; `saved` cards = Liked, eligible, not over. `_pinned` reads `marked_ids(reader.list_id, "liked")`. Sign-up calls `db.like_all` with the new reader's first list id.
- [ ] **Step 4: Run** `uv run pytest` — PASS.
- [ ] **Step 5: Commit** "Liked, Going and the Rate section are per list".

### Task 4: The page — Like and Going buttons, Liked, Didn't go, Rename

**Files:**
- Modify: `app/templates/dashboard.html`, `app/templates/partials/saved_card.html`
- Test: `tests/test_dashboard.py`

**Interfaces:**
- Consumes: Task 2 routes and JSON; Task 3 context (`saved`, `going_ids`, `to_rate`, `ratings`).

- [ ] **Step 1: Write the failing tests** on the rendered page: `test_cards_have_like_and_going` (`♥ Like` and `✓ Going` buttons, `aria-pressed` reflecting state, Going absent on an event that has started-and-ended); `test_buttons_post_to_the_list_being_viewed` (on `?list=2`, form actions end in `?list=2`); `test_rate_rows_have_didnt_go`; `test_rename_link_goes_to_preferences` (`href="/preferences{list_query}#title"`, text "Rename"); section heading "Liked" and jump link "Liked (N)".
- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.** Generalise the page script's `setToggle` to any `form[data-toggle]` (swap `like`↔`unlike`, `going`↔`notgoing` in the action, keep the query string); Didn't go removes its row and says "Removed from your ratings." Buttons share the existing `.plain.toggle` style; add `#title` id target already present on Preferences.
- [ ] **Step 4: Run** `uv run pytest`, then render the page (as in `scratchpad/render_dash.py`) and look at a screenshot at 1280 and 390 wide.
- [ ] **Step 5: Commit** "List page: Like and Going buttons, Liked section, Didn't go, Rename link".

### Task 5: Docs

- [ ] Update `AGENTS.md` (`saved_lists.py` line: likes, going and ratings per list via `list_marks`) and add the Product Page build log line after deploy. Commit "Docs: Like, Going and per-list ratings".

## Ship (each step needs the builder's OK)
Dev: `supabase db push --db-url "$DATABASE_URL"`, click through Like/Going/Rate on the dev site → push and PR → merge → deploy (backup, `supabase db push --db-url "$PROD_DATABASE_URL"` — additive, no stop needed — then pull and restart) → check a rating tap's time on whatisupnyc.com.
