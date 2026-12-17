-- 0.14: How the member area looks to each member (light or dark, background, colour), chosen on
-- their Account page. Packed as portal/looks.py keeps it; '' until they choose.
ALTER TABLE members ADD COLUMN look TEXT NOT NULL DEFAULT '';
