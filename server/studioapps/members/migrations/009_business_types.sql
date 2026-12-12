-- 0.6: what the business sells. Products remember the template they were made from
-- ("class_pack", "course"…; empty for older products and blank ones), so later versions can
-- give each kind what it needs (credits for class packs, say).

ALTER TABLE products ADD COLUMN template TEXT NOT NULL DEFAULT '';
