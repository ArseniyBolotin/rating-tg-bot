-- Apply after V04 in a single transaction with the bot stopped. Resolve any
-- conflicting ratings first. Primary keys must abort the migration on a clash.
-- Renaming a player must not change the original update times or increments.
DO $migration$
BEGIN
    ALTER TABLE rating.game_scores DISABLE TRIGGER game_scores_on_update_trigger;
    ALTER TABLE rating.ratings DISABLE TRIGGER ratings_on_update_trigger;
    ALTER TABLE rating.season_results DISABLE TRIGGER season_results_on_update_trigger;
    ALTER TABLE rating.poll_answers DISABLE TRIGGER poll_answers_on_update_trigger;

    UPDATE rating.game_scores SET user_id = ltrim(user_id, '@') WHERE user_id LIKE '@%';
    UPDATE rating.ratings SET user_id = ltrim(user_id, '@') WHERE user_id LIKE '@%';
    UPDATE rating.ratings_changelog SET user_id = ltrim(user_id, '@') WHERE user_id LIKE '@%';
    UPDATE rating.season_results SET user_id = ltrim(user_id, '@') WHERE user_id LIKE '@%';
    UPDATE rating.poll_answers SET username = ltrim(username, '@') WHERE username LIKE '@%';

    ALTER TABLE rating.game_scores ENABLE TRIGGER game_scores_on_update_trigger;
    ALTER TABLE rating.ratings ENABLE TRIGGER ratings_on_update_trigger;
    ALTER TABLE rating.season_results ENABLE TRIGGER season_results_on_update_trigger;
    ALTER TABLE rating.poll_answers ENABLE TRIGGER poll_answers_on_update_trigger;

    ALTER TABLE rating.game_scores ADD CHECK (user_id <> '' AND user_id NOT LIKE '@%');
    ALTER TABLE rating.ratings ADD CHECK (user_id <> '' AND user_id NOT LIKE '@%');
    ALTER TABLE rating.ratings_changelog ADD CHECK (user_id <> '' AND user_id NOT LIKE '@%');
    ALTER TABLE rating.season_results ADD CHECK (user_id <> '' AND user_id NOT LIKE '@%');
    -- The Telegram account ID is numeric. Only the optional username is a nickname.
    ALTER TABLE rating.poll_answers ADD CHECK (username <> '' AND username NOT LIKE '@%');
END
$migration$;
