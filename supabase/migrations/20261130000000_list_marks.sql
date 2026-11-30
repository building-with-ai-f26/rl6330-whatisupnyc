-- What a reader marked on one of their lists: liked it, going, or didn't go after all. One row per list
-- and event. Liked and Going events guide that list's picks; a Going event that has happened can be rated
-- (ratings stay in event_ratings, one per reader and event). saved_for_later stays, unused, until a cleanup.
create table list_marks (
    list_id bigint not null references reader_lists (id) on delete cascade,
    user_id uuid not null references profiles (user_id) on delete cascade,
    event_id bigint not null references events (id) on delete cascade,
    liked_at timestamptz,
    going_at timestamptz,
    skipped_at timestamptz,
    primary key (list_id, event_id)
);
create index list_marks_user on list_marks (user_id);

-- Each reader may read and remove only their own rows. Only the server adds or changes them, after
-- checking the event was on that reader's lists (Going: not yet happened; Didn't go: happened and Going).
alter table list_marks enable row level security;
revoke all on list_marks from anon, authenticated;
grant select, delete on list_marks to authenticated;
create policy "Readers see their own marks" on list_marks
    for select to authenticated using (user_id = (select auth.uid()));
create policy "Readers remove their own marks" on list_marks
    for delete to authenticated using (user_id = (select auth.uid()));

-- Move saved events: each reader's saved-for-later events become Likes on their first list.
insert into list_marks (list_id, user_id, event_id, liked_at)
select (select min(l.id) from reader_lists l where l.user_id = s.user_id), s.user_id, s.event_id, s.saved_at
from saved_for_later s
where exists (select 1 from reader_lists l where l.user_id = s.user_id)
on conflict (list_id, event_id) do nothing;
