-- Historical games keep their original timestamps and have no known generation count.
ALTER TABLE rating.games
    ADD COLUMN played_on DATE,
    ADD COLUMN is_rated BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN generations INTEGER CHECK (generations > 0);
