# Week 6 Part 6 — Queue query performance using indexes and explain analyze

The benchmark database had **200,007 tickets**. The query returned **4,033 waiting tickets** for service 2 in arrival order. Both measurements used PostgreSQL 17.11 and the same query and service ID.

```sql
EXPLAIN ANALYZE
SELECT id
FROM tickets
WHERE service_id = 2 AND status = 'waiting'
ORDER BY created_at, id;
```

## Before the index
![Baseline query plan captured with EXPLAIN ANALYZE](screenshots/performance-before-index.png)

## After the indexes
![Query plan using a bitmap index scan on ix_tickets_waiting](screenshots/performance-after-index.png)

## Comparison

| | Before | After |
| --- | --- | --- |
| Scan on `tickets` | Parallel Seq Scan | Bitmap Index Scan on `ix_tickets_waiting`, followed by a Bitmap Heap Scan |
| Execution time | 101.630 ms | 464.181 ms |

PostgreSQL used `ix_tickets_waiting` and returned the same 4,033 tickets. The after run may have been slower because the matching tickets were spread across 2,600 table blocks, which the bitmap heap scan had to visit. The before run also used two parallel workers to share the scan. With one run per plan, differences in cache state could also have affected the timings.
