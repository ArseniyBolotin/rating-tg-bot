SELECT game_id, is_rated, created_at
FROM rating.games
WHERE group_id = %s
ORDER BY created_at DESC, increment DESC
LIMIT 1
