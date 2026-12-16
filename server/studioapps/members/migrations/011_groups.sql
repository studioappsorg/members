-- 0.13: Groups. A lesson can have its own thread in the course's group, and the one-time
-- "Your course has a group" card on the member's home remembers who has hidden it.
ALTER TABLE lessons ADD COLUMN group_post_url TEXT NOT NULL DEFAULT '';
CREATE TABLE group_cards (
    member_id    TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    programme_id TEXT NOT NULL REFERENCES programmes (id) ON DELETE CASCADE,
    PRIMARY KEY (member_id, programme_id)
);
