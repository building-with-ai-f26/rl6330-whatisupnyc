# Like, Going, and rating only what you went to, per list

2026-11-30. Short design, approved by the builder in conversation.

## Why
"Rate what you went to" shows every event that was ever on any of the reader's lists once it has happened
(up to 12), so a reader who went to nothing faces a wall of events to rate. It is also the same on every list:
a reader who made a second list sees the first list's events there. And tapping a rating feels slow.

## What the reader sees (builder's decisions)
- Each event card has two matching toggle buttons, yellow when on:
  - **♥ Like** replaces "Save for later" (same job, new name, heart icon). The "Saved for later" section becomes
    "Liked".
  - **✓ Going**: the reader plans to attend. Shown only on events that haven't happened yet.
- Liked and Going events both guide that list's future picks (builder: "both guided future list").
- **Rate what you went to** shows only that list's Going events that have happened, newest first, each with 1–5
  and **Didn't go**. Didn't go removes the event from the section without a rating and stops it guiding picks.
  A rated event stays in the section with its rating shown, so it can be changed.
- **Each list is separate:** Likes, Going and the Rate section belong to the list being viewed. A new list starts
  empty. A rating belongs to the event (rating once counts on every list), because the reader either went or not.
- **Rename:** a list can already be renamed on its Preferences page ("Name of this list"). Add a "Rename" link next
  to the list's tab on the list page that goes there.

## Moving what exists
- Each reader's current "saved for later" events become Likes on their first list.
- Existing ratings stay. Events rated but not marked Going leave the Rate section; their ratings still guide picks.

## Constraints
- Database change approved by the builder (2026-11-30). One new table, added alongside the old ones, so the
  running code keeps working during the deploy; `saved_for_later` stays, unused, until a later cleanup.
- Row Level Security like the other reader tables: readers read and remove their own rows; only the server adds
  or changes them, after checking the event was on that reader's lists (Going: not over; Rate/Didn't go: over).
- Readers never see scores. No new AI calls.
- The email version is unchanged (no Like/Going there; it links to the website).

## Approaches considered
1. **One new table `list_marks` (list, event, liked, going, didn't go), per list (chosen).** One row per event per
   list, so the dashboard reads Likes, Going and the Rate section in the same single lookup it does now.
2. Add `list_id` to `saved_for_later` and a separate `going` table. Changes a key the running code writes, so the
   site would have to stop during the deploy, and splits one card's state across two tables.
3. Keep Likes per account and only Going per list. Rejected: the builder wants lists separate.

## Slow rating
Measure one rating tap on the server first (the reader lookup, the list check, the event lookup and the write
are separate round trips to a database about 0.27 s away). Fix what the time goes to, most likely by checking and
writing in one statement.

## Left to the builder
- Exact icons and button look (match the existing toggle style).
- How many events the Rate section shows (keep 12).
