# Sponsor Memo: whatisupnyc

**Product:** [whatisupnyc.com](https://whatisupnyc.com), a short, personalized list of NYC events for people new to the city
**Builder:** Ryan · December 14, 2026

## Decision: Continue, with almost no new features

The product works end to end. Every morning it collects events from eight kinds of sources (Ticketmaster, NYC Parks, NYU Engage, museum calendars and more), checks each one in plain code, has Claude pick each reader's list only from checked events, and emails it at the hour they choose. What it lacks is readers. My classmates signed up, but almost nobody came back. So the next three months go to two learning projects about reaching people where they already are: SEO (search engine optimization), to get visitors from Google instead of from my friends, and an MCP connection, so a reader's own AI assistant can recommend events in the daily briefing or to-do list it already makes for them.

**Evidence:** From Nov 23 to Dec 13, PostHog counted 66 unique visitors to whatisupnyc.com. 8 accounts were made, by 6 people, since two signed up twice. Half confirmed their email, only one signed in again after the first day, and two still get the daily email. Quality isn't the problem: in the Build 4 eval, Claude Sonnet 5.5 handled 5 of 5 vague or hostile test readers, returned 10 of 10 lists, and made each in 2 to 7 seconds. The problem is reach and habit. Friends saw it once, because I asked them to.

## What I realistically need

Not more AI. The AI is one call per list, and the eval says it's good enough. What I need:

1. **Search traffic.** Every checked event already has its own public page. They now carry search-engine data (titles, descriptions, schema.org Event markup and a sitemap; PR #58), so each one can show up in Google's event results. Next comes Search Console, pages people actually search for ("free things to do in NYC this weekend"), and measuring which pages bring visitors who sign up.
2. **An MCP server for personal agents.** MCP (Model Context Protocol) is the standard way assistants like Claude and ChatGPT call outside tools. The target is people who already get a daily briefing or to-do list from their agent: it would ask whatisupnyc "what's on this evening near me, that I'd like?" and get only checked events. The same rule holds: no invented events, because the tool returns only events from the checked list. What I need to learn: reader sign-in for agents (OAuth), rate limits per agent, and which questions agents actually ask.
3. **Time, not money.** I'll do both myself as learning projects.

## Fixed costs (3 months)

| Item | Cost | Notes |
| :--- | :--- | :--- |
| Server (VPS) | $0 | Runs on a server I already have, with spare capacity |
| Domain whatisupnyc.com | $0 | Paid for another year; a standard domain renews for about $10–20 a year |
| Claude Max | $0 extra ($100/month) | I keep it anyway for daily work; it covers building |
| Supabase, Resend, PostHog, event APIs | $0 | Free plans. Supabase's free plan pauses idle projects and has no backups, so I back up by hand |
| **Total** | **$0 extra** | **$300 if Claude Max is counted in full** |

## Variable costs (per reader)

- **One list is one Claude Sonnet 5.5 call:** about 9,000 tokens in (the 150 events the AI sees) and a short answer, so **about $0.03 a list**. Measured: $0.33 for the 10-reader eval.
- A reader gets at most one new list a day, so **a daily reader costs about $0.90 a month**.
- Collecting events is free: free API tiers and plain code.
- Email (Resend) is free up to 3,000 a month, about 100 daily readers; after that it's $20 a month.
- **Agent requests cost almost nothing:** through MCP, the reader's own assistant does the choosing, so each request is a database lookup on my server, not an AI call. More readers through agents barely move my costs.
- **Ceiling:** the app allows at most 50 AI calls a day, so AI can't cost more than about $1.65 a day ($50 a month). At 100 daily readers I'd raise the cap, and AI would cost about $90 a month.

## Domain expertise and meetings

Neither, for now. SEO and MCP are the skills I want to learn by doing. I'll ask for help if the experiment works and the next step is partnerships, like permission from event sites that ban automated collection.
