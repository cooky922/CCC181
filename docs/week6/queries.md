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
       t.page_count,
       t.page_range,
       t.paper_type,
       t.paper_size,
       t.side_mode,
       t.notes,
       t.status,
       t.created_at,
       t.printing_at,
       t.ready_at,
       t.finished_at,
       t.status = 'waiting' AND COALESCE(
           now() - t.created_at > (
               SELECT AVG(ready_at - created_at)
               FROM tickets
               WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
           ),
           false
       ) AS waiting_long,
       u.name       AS requester_name,
       s.name       AS service_name
FROM tickets AS t
JOIN users AS u
  ON u.id = t.user_id
JOIN services AS s
  ON s.id = t.service_id
WHERE (CAST(:status AS VARCHAR(20)) IS NULL OR t.status = :status)
  AND (CAST(:service_id AS INTEGER) IS NULL OR t.service_id = :service_id)
ORDER BY t.created_at, t.id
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
SELECT id, position, in_line
FROM line
WHERE id IN :ticket_ids
```

## Part 4: Staff reports

### 4a. Daily Request Summary
```sql
WITH daily AS (
    SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS day,
           COUNT(*) AS joined,
           COUNT(*) FILTER (WHERE status = 'done') AS done,
           COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled
    FROM tickets
    GROUP BY 1
)
SELECT day, joined, done, cancelled,
       ROUND(100.0 * done / joined, 1) AS done_pct
FROM daily
WHERE day <= (now() AT TIME ZONE 'Asia/Manila')::date
ORDER BY day DESC
LIMIT 7
```

### 4b. Today's Requests by Service

```sql
SELECT s.name,
       COUNT(t.id) AS requests,
       AVG(t.ready_at - t.created_at) AS avg_wait
FROM services AS s
LEFT JOIN tickets AS t
  ON t.service_id = s.id
 AND (t.created_at AT TIME ZONE 'Asia/Manila')::date
     = (now() AT TIME ZONE 'Asia/Manila')::date
GROUP BY s.name
ORDER BY requests DESC, s.name
```

### 4c. Waiting Longer Than Average
```sql
t.status = 'waiting' AND COALESCE(
    now() - t.created_at > (
        SELECT AVG(ready_at - created_at)
        FROM tickets
        WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
    ),
    false
) AS waiting_long
```

### 4d.1. Paper Consumption Records
```sql
WITH printed AS (
    SELECT paper_type, paper_size, color_mode, copies, page_count, page_range, side_mode,
           (ready_at AT TIME ZONE 'Asia/Manila')::date AS day
    FROM tickets
    WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
      AND service_id = COALESCE(:service_id, service_id)
      AND paper_size = COALESCE(:paper_size, paper_size)
      AND paper_type = COALESCE(:paper_type, paper_type)
      AND color_mode = COALESCE(:color_mode, color_mode)
)
SELECT paper_type, paper_size, color_mode, copies, page_count, page_range, side_mode
FROM printed
WHERE day IN (
    SELECT DISTINCT day
    FROM printed
    WHERE day <= (now() AT TIME ZONE 'Asia/Manila')::date
    ORDER BY day DESC
    LIMIT 7
)
ORDER BY paper_type, paper_size, color_mode
```

### 4d.2. Average Waiting and Printing Times

```sql
WITH completed AS (
    SELECT (created_at AT TIME ZONE 'Asia/Manila')::date AS request_day,
           (ready_at AT TIME ZONE 'Asia/Manila')::date AS ready_day,
           ready_at - created_at AS waiting_time,
           CASE WHEN ready_at >= printing_at
                THEN ready_at - printing_at END AS printing_time
    FROM tickets
    WHERE status IN ('ready', 'done') AND ready_at IS NOT NULL
)
SELECT (now() AT TIME ZONE 'Asia/Manila')::date AS today,
       AVG(waiting_time) AS waiting_overall,
       AVG(printing_time) AS printing_overall,
       AVG(waiting_time) FILTER (
           WHERE request_day = (now() AT TIME ZONE 'Asia/Manila')::date
       ) AS waiting_today,
       AVG(printing_time) FILTER (
           WHERE ready_day = (now() AT TIME ZONE 'Asia/Manila')::date
       ) AS printing_today
FROM completed
```

### 4e. Expected vs. Actual Hand-Count Check

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | joined 5, done 2, cancelled 1, 40.0% | joined 5, done 2, cancelled 1, 40.0% | Yes |
| Today by service | Printing 4, Rush Printing 1 | Printing 4, Rush Printing 1 | Yes |
| Today by service, including a service with no tickets | Printing 4, Rush Printing 1, Deferred Printing 0 | Printing 4, Rush Printing 1, Deferred Printing 0 | Yes |
| Paper Usage, filtered to Printing, Bond Paper, A4, and Grayscale | 2 requests, 3 copies, 8 printed pages, 6 sheets | 2 requests, 3 copies, 8 printed pages, 6 sheets | Yes |

For Paper Usage, the first completed ticket had a three-page PDF with two double-sided copies. It used six printed pages and four sheets because each copy needed two sheets. The second completed ticket had one single-sided copy of a two-page PDF and used two printed pages and two sheets.
