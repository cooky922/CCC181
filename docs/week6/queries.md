# Week 6 Queries

## Part 2: Joins: the staff dashboard in one query
* Number of `SELECT` statements before: 11
* Number of `SELECT` statements after: 4
* Number of rows: 6 (it also matches the 6 rows displayed on `/staff` page)

```sql
SELECT t.id,
       t.user_id,
       t.service_id,
       t.file_name,
       t.stored_name,
       t.color_mode,
       t.copies,
       t.paper_type,
       t.paper_size,
       t.notes,
       t.status,
       t.created_at,
       t.printing_at,
       t.ready_at,
       t.finished_at,
       u.first_name AS requester_first_name,
       u.last_name  AS requester_last_name,
       s.name       AS service_name
FROM tickets AS t
JOIN users AS u
    ON u.id = t.user_id
JOIN services AS s
    ON s.id = t.service_id
WHERE (CAST(:status AS VARCHAR(20)) IS NULL OR t.status = :status)
    AND (CAST(:service_id AS INTEGER) IS NULL OR t.service_id = :service_id)
ORDER BY t.created_at, t.id;
```

## Part 3: Window function: position in line
```sql
WITH line AS (
    SELECT id,
           ROW_NUMBER() OVER (
                PARTITION BY service_id
                ORDER BY created_at, id
           ) AS position,
           COUNT(*) OVER (
                PARTITION BY service_id
           ) AS in_line
    FROM tickets
    WHERE status = 'waiting'
)
SELECT position, in_line
FROM line
WHERE id = :ticket_id
```