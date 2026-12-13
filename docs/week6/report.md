# Week 6 Report

## 1. Title details

| | |
| --- | --- |
| **App name** | PaprintCo |
| **Setting** | A free student-organization printing service with a first come, first served print queue |
| **Full name** | Desmond Gold G. Bongcawel |
| **Student ID** | 2024-0083 |
| **Section** | CS3B |
| **Date** | December 10, 2026 |
| **Pull request** | https://github.com/cooky922/CCC181/pull/7 |

## 2. Plan

I planned to make the staff queue easier to read, give Pia a live queue position, and let Renebel start the next job safely. Renebel's reports show daily counts and completion rates, today's activity by service, paper usage totals and breakdown, and waiting and printing averages (FR-22 to FR-24). See the [full plan](plan.md) and [API documentation](../api.md).

I implemented 14 endpoints for tickets, services, Print next, and reports. I simplified requester records to one `name` field, accepted PDFs as Base64 in JSON, and reused the same print estimates in the web app and API.

## 3. Queries

### 1. Join: the staff dashboard

I join tickets to users and services using their foreign keys. A single ticket-list query returns requester and service names, print settings, and the long-wait flag. I filter by status and service and sort by the time each ticket was requested, then by ticket ID (FR-06, FR-08, FR-25).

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

My recorded Week 6 check went from 11 `SELECT` statements to 4 for the dashboard request. The joined list returned 6 rows, matching the 6 in `/staff`. That run executed four SELECT statements and displayed all six tickets.

![Current PostgreSQL row-count check](screenshots/select-matching.png)

### 2. Window function: position in line

I use `ROW_NUMBER()` to rank waiting tickets and `COUNT(*) OVER` to count the waiting line for each service. Both windows partition by service ID. The rank orders by `created_at, id`, and the outer query selects ticket IDs after the rank is calculated (FR-03, FR-04).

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

![My Place showing the ticket number and queue position](screenshots/my-place.png)

### 3. Report: Daily Request Summary

I group tickets by request date in a CTE. `FILTER` counts how many are currently Done or Cancelled. I divide using `100.0` for a numeric completion percentage and display up to seven recent dates with requests (FR-22).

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

![Daily Request Summary](screenshots/reports-daily-summary.png)

### 4. Report: Today's Requests by Service

I put the date condition in the `LEFT JOIN` so that a service with zero requests still appears. I count every ticket requested today and calculate average wait from the request time to the recorded ready time (FR-22).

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

![Today's Requests by Service](screenshots/reports-today-requests.png)

### 5. Scalar subquery: Waiting Longer Than Average

For each waiting ticket, I compare the time since it was requested with the average wait from request to ready for Ready and Done tickets. I use the result to show the Waiting long badge on the staff dashboard (FR-25).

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

![Waiting Long badge on the staff dashboard](screenshots/staff-waiting.png)

### 6. My persona's report: Paper Usage

I select Ready and Done tickets by ready date and apply the filters before choosing the seven recent matching dates. I use the shared Python estimate to count selected pages and copies, rounding double-sided sheets up for each copy. Historical tickets without page counts keep their paper estimates unknown (FR-23, FR-15, FR-26, FR-27).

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

![Paper Usage Totals](screenshots/paper-usage-totals.png)

![Paper Usage Breakdown](screenshots/paper-usage-breakdown.png)

### 7. Report: Average Waiting and Printing Times

I measure waiting time from request to ready and printing time from print start to ready. I calculate averages across services. Today's waiting average uses the request date, and today's printing average uses the ready date (FR-24).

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

![Average Waiting and Printing Times](screenshots/reports-average-times.png)

## 4. Correctness

I compared the reports with the [hand-count checks](queries.md#4e-expected-vs-actual-hand-count-check).

| Query | Expected (by hand) | Actual | Match? |
| --- | --- | --- | --- |
| Daily summary, today | joined 5, done 2, cancelled 1, 40.0% | joined 5, done 2, cancelled 1, 40.0% | Yes |
| Today by service | Printing 4, Rush Printing 1 | Printing 4, Rush Printing 1 | Yes |
| Today by service, including a service with no tickets | Printing 4, Rush Printing 1, Deferred Printing 0 | Printing 4, Rush Printing 1, Deferred Printing 0 | Yes |
| Paper Usage, filtered to Printing, Bond Paper, A4, and Grayscale | 2 requests, 3 copies, 8 printed pages, 6 sheets | 2 requests, 3 copies, 8 printed pages, 6 sheets | Yes |

![Staff Reports for December 3 showing daily counts, requests by service, and paper usage totals](screenshots/staff-reports.png)

The full report shows Paper Usage with all filters set to **All**. The [filtered Paper Usage screenshot](screenshots/paper-usage-totals.png) confirms the same totals for Printing, Bond Paper, A4, and Grayscale.

The first completed ticket was three pages with two double-sided copies, so it used six printed pages and four sheets. The second was two pages with one single-sided copy, so it used two printed pages and two sheets.

## 5. Concurrency

**Test 1 ? `FOR UPDATE`.** Terminal 1 locked ticket #9. Terminal 2 waited for the commit and then returned #9.

![FOR UPDATE test](screenshots/concurrency-for-update.png)

**Test 2 ? `FOR UPDATE SKIP LOCKED`.** With ticket #9 still locked, the second terminal immediately returned #10.

![SKIP LOCKED test](screenshots/concurrency-skip-locked.png)

In PaprintCo, two staff clicks for one service could try to start work together. I lock the service row before checking the printing slot and use `SKIP LOCKED` on the oldest waiting ticket only. The status and timestamp update commit together. If the head is locked, the start returns a retry message so later tickets keep their order. The partial unique `uq_tickets_one_printing` index also enforces one printing ticket per service. See [concurrency.md](concurrency.md).

## 6. Performance

I benchmarked service 2 on PostgreSQL 17.11 with 200,007 tickets. Both runs returned the same 4,033 waiting tickets.

```sql
EXPLAIN ANALYZE
SELECT id
FROM tickets
WHERE service_id = 2 AND status = 'waiting'
ORDER BY created_at, id;
```

**Before the indexes.** The plan used a parallel sequential scan and took 101.630 ms.

![Before adding indexes](screenshots/performance-before-index.png)

**After the indexes.** The migration added `ix_tickets_user_id` on the requester foreign key, `ix_tickets_waiting` on `(service_id, created_at)` for waiting tickets, and `ix_tickets_created_at` on request time. The plan used a bitmap index scan on `ix_tickets_waiting` and a bitmap heap scan. It took 464.181 ms.

![After adding indexes](screenshots/performance-after-index.png)

**What changed.** The index was used and the measured run took longer. PostgreSQL visited about 2,600 heap blocks for the matches. The baseline used parallel workers, and cache conditions may have differed. I recorded one execution per plan. See [performance.md](performance.md).

## 7. API

| Method and path | Purpose | Success | Errors |
| --- | --- | --- | --- |
| `GET /api/v1/services` | List active services in name order with `id`, `name`, and `active` | 200 | |
| `GET /api/v1/tickets?status=waiting&service_id=1&limit=20&offset=0` | List tickets with the requester's full `name` and queue position. Defaults to `waiting`, `limit=20`, and `offset=0`. `service_id` is optional and the maximum limit is 100. | 200 | 400 |
| `POST /api/v1/tickets` | Submit the requester's full `name`, print settings, `file_name`, and a Base64 PDF as `file_base64` in JSON. The server detects page count and allows up to 16 MB decoded. Returns the waiting ticket with a `Location` header. | 201 | 400, 413, 422 |
| `GET /api/v1/tickets/{id}` | One ticket with the requester's full `name`, queue position when waiting, and printing estimate when available | 200 | 404 |
| `PATCH /api/v1/tickets/{id}` | Change status (start printing, ready, done, cancel). After marking a ticket done or cancelled, remove its PDF. | 200 | 404, 409, 422 |
| `DELETE /api/v1/tickets/{id}` | Permanently remove a request and its associated PDF. | 204 | 404 |
| `POST /api/v1/services/{id}/print-next` | Print next starts the oldest waiting request in one transaction. Return 409 for an inactive or busy service, an empty queue, or a locked queue head. | 200 | 404, 409 |
| `GET /api/v1/services/all` | List every service, including inactive ones, with a ticket count (staff view) | 200 | |
| `POST /api/v1/services` | Add a service by `name` with optional Boolean `active` (defaults to true). | 201 | 400, 409, 422 |
| `PATCH /api/v1/services/{id}` | Update `name`, `active`, or both without changing existing tickets. | 200 | 404, 409, 422 |
| `DELETE /api/v1/services/{id}` | Delete a service that has no tickets | 204 | 404, 409 |
| `GET /api/v1/reports/daily-requests` | Daily counts and numeric completion rates for up to seven dates with requests, overall totals for those dates, and today's counts and average wait in seconds by service | 200 | |
| `GET /api/v1/reports/paper-usage` | Totals and breakdown for ready or done requests on up to seven recent matching completion dates. Optional filters are `service_id`, `paper_type`, `paper_size` and `color_mode`. | 200 | 400 |
| `GET /api/v1/reports/average-times` | Average waiting and printing times in seconds across all services, overall and today | 200 | |

In Postman, `GET /api/v1/services` returned `200 OK` and a JSON list of active services. The screenshot shows Deferred Printing (ID 3) and Printing (ID 1).

![Postman showing the 200 OK response and active service list](screenshots/postman-success.png)

In Postman, `DELETE /api/v1/services/1` returned `409 Conflict` because Printing already had tickets. The response advises deactivating the service.

![Postman showing the 409 Conflict response for deleting a service with tickets](screenshots/postman-error.png)

See [docs/api.md](../api.md) for request fields and JSON examples.

## 8. Tests

My [Postman collection](Paprintco%20API.postman_collection.json) runs from service setup and ticket creation through the printing lifecycle, reports, and cleanup. The updated collection includes failure cases for both service lists and covers success and failure for each of the 14 endpoints.

![Postman Collection Runner results](screenshots/postman-runner.png)

## 9. Reflection

The hardest part was making sure I was using SQL correctly. For concurrency, I had to check what happens when two staff members click Print next at the same time and make sure a locked ticket at the front of the queue keeps its place. The more complex staff reports in Part 4 were also difficult because I had to check which dates, statuses, and filters applied to each count or average. I also had to make several migrations so the reports had enough data. My additional Paper Usage report was the clearest example. To calculate printed pages and sheets accurately, I needed ticket fields for the PDF page count, the selected page range, and whether the job was single- or double-sided. I only started thinking about what data the reports would need when the report page became a requirement in Week 6. By then, the `tickets` table had grown to handle many more fields, and updating the ERD was harder than it had been in Week 4. I should have worked out what each report needed from the database earlier and updated the ERD as I made each schema change. 

Postman testing was also tedious because the requests had to run in order. I had to create the service and tickets first, then use their IDs and change each ticket's status in the right sequence.

Before my Flutter app uses the API, I would change how `POST /api/v1/tickets` accepts PDFs. It currently requires the file as Base64 inside JSON, so a 16 MiB PDF becomes about 21.3 MiB before the other fields are added. That means a larger upload for someone requesting printing over mobile data. I would let Flutter send the PDF as a `multipart/form-data` file and send the print settings as fields in the same request.

When I build the staff reports screen in Flutter, I will use the JSON endpoints under `/api/v1/reports` for the daily request counts, today's requests by service, paper usage, and average wait and print times. Flask's `/staff/reports` page currently calls the report functions in `queries.py` directly and renders HTML. The reports API calls those same functions, so Flutter can display the same results without recalculating them on the phone.

## 10. Declaration

I used Claude to help me understand the assignment instructions and organize my workflow. I used ChatGPT and Codex mainly for implementation and testing, including SQL queries, migrations, API validation, debugging, and Postman tests. I wrote my report and reflection in my own words and used AI to help edit the wording and check technical details.
