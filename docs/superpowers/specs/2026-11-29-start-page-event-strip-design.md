# Start page: a moving strip of top events you can add to your list

2026-11-29. Short design. Preview: a copy of the live start page with the strip, made from the frozen eval events.

## Why
A new visitor faces a blank "What kind of events do you like?" box. Testers asked for clearer starting points
("more specific event categories to choose from to give an idea of what they need to put"). A strip of real,
well-known upcoming events shows what whatisupnyc finds, and tapping one is an easier first answer than typing.

## What the visitor sees (builder's choices, approved in the preview)
- The start page's first screen holds everything without scrolling: logo, progress, the short intro, the
  question, a two-line text box, all quick picks (smaller, wrapping), Continue, and at the bottom a strip of
  event cards sliding slowly right to left. No label above the strip; it has an accessible name for screen readers.
- Each card: the event's picture, its date (or "Until …" for events with an end date) in taxi yellow, name, venue.
- Hover or keyboard focus pauses the strip. With reduced motion turned on, it's a still row you can swipe.
- Tapping a card adds it: the card turns yellow and says "Added to your list". Tapping again removes it.
- Without JavaScript the strip isn't shown (the steps also need JavaScript).
- The "Saw an event on social media? Add it" box is removed from the start page.

## What a tap does (builder's decision: spot + taste)
- Every tapped event is guaranteed a spot at the top of the new reader's first list.
- The AI also treats tapped events as taste, like "More like these" does, so tapping the Knicks brings more games.
- A visitor can continue from step 1 with typed interests, or with at least one tapped event, or both.

## Which events the strip shows
Up to 20 upcoming checked events, no NYU campus (Engage) listings, one per show (no repeat nights):
- **Pop-ups (builder's request: "NYC people love that"):** up to 6 events whose category or name says pop-up,
  spread through the strip (one after every two other events), not bunched at the end. They all have the same
  points, so famous brands and ones with pictures go first. A pop-up without a picture uses the same drawn
  picture card the list page already uses.
- **The rest:** events with a picture, highest points first, at most 2 per category.
Readers never see points.

## Goals / non-goals / anti-goals
- Goal: more visitors get past step 1, with a list that starts from something they chose.
- Non-goal: browsing all events, search, or event pages from the strip.
- Anti-goal: the strip covering the form, or a tapped event missing from the first list.

## Constraints
- Only events from the strip may be added: the server accepts at most 20 ids, each an event the site still
  recommends; anything else is ignored.
- Readers never see scores. No new paid AI calls: the first list is still one AI call.
- The `/paste` route, the morning check of pasted posts and their code stay; only the start-page box goes.

## Approaches considered
1. **Store taps as "saved for later" at sign-up; the first list puts the reader's saved events on top and
   sends them to the AI as taste (chosen).** No database change: saved events already feed the AI's taste, and
   the reader also finds them under Saved. The first list is the only list that pins saved events.
2. A new column on the reader's profile for "starter events". Cleaner meaning, but a migration for a small feature.
3. Taps only steer the AI. Rejected by the builder: a tapped event might not appear.

## Left to the builder
- Exact sizes per screen width; checked at 1280×760 and 390×844 (phone).
- The "Afternoon at the MET" false brand match should be fixed first or alongside, or it leads the strip.
- Animation speed (about 140 seconds per loop for 20 cards in the preview).
- Open: the lowest-ranked slots fall to small listings (a cafe special, a film talk); filling them from Muse's
  holiday events and markets, or sample sales, is a proposal waiting on the builder.
