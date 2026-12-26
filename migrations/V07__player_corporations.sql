-- The original production DB already has this column. Old games can have
-- unknown corporations. The /score handler requires one for each new result.
ALTER TABLE rating.game_scores ADD COLUMN IF NOT EXISTS nation TEXT;
