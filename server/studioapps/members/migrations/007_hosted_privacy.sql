-- 0.14: members who've been deleted. Their payments stay, for the books, without their details.
ALTER TABLE members ADD COLUMN deleted_at TEXT;
