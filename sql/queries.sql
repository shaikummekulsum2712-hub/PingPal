-- FILE: sql/queries.sql
-- WHAT: The main things the app asks the database, written in plain SQL.
-- WHY:  SQLAlchemy writes SQL for you, but interviews ask you for SQL.
-- HOW:  Run them in Supabase's SQL Editor or with psql and compare with app/stats.py.

-- All monitors of a user with their 24h uptime (JOIN + GROUP BY)
SELECT m.id, m.name,
       COUNT(c.id) AS checks,
       ROUND(100.0 * SUM(CASE WHEN c.ok THEN 1 ELSE 0 END) / NULLIF(COUNT(c.id), 0), 2) AS uptime
FROM monitors m
LEFT JOIN checks c ON c.monitor_id = m.id AND c.checked_at >= now() - interval '24 hours'
JOIN users u ON u.id = m.user_id
WHERE u.username = 'umme'
GROUP BY m.id
ORDER BY m.id;

-- Slowest monitors on average
SELECT m.name, ROUND(AVG(c.response_ms)) AS average_ms
FROM checks c
JOIN monitors m ON m.id = c.monitor_id
GROUP BY m.name
ORDER BY average_ms DESC NULLS LAST
LIMIT 5;

-- See whether the index is used (try it after you have many rows)
EXPLAIN ANALYZE
SELECT * FROM checks WHERE monitor_id = 1 ORDER BY checked_at DESC LIMIT 50;
