# Week 6 Plan: Queries and API

*NOTE:* Statuses used below: `waiting`, `printing`, `ready`, `done`, `cancelled`. Times are stored in UTC and grouped by Philippine date and hour (`Asia/Manila`). The reports count **requests**, **copies**, **pages**, and **sheets**.

## 1a. The questions my app asks

| # | Question | Who asks | Requirement | Kind of query |
| --- | --- | --- | --- | --- |
| Q1 | Who is waiting, with their name, service and print settings, in the order they arrived? | Staff (Renebel) | FR-06 | JOIN of three tables (`tickets`, `users`, `services`) |
| Q2 | What number am I, out of how many waiting? | Requester (Pia) | FR-03, FR-04 | Window function (`ROW_NUMBER` / `COUNT OVER`) |
| Q3 | How many requests joined, were done, or were cancelled each day for the last 7 days? | Staff (Renebel) | FR-22 | Aggregate with `FILTER`, in a CTE |
| Q4 | Which services had requests today, including services with none? | Staff (Renebel) | FR-22 | LEFT JOIN with `GROUP BY` |
| Q5 | Who has waited longer than the average waiting time? | Staff (Renebel) | FR-25 | Scalar subquery |
| Q6 | **Staff report:** what is the average waiting time (joining to printing) daily, so I can see when people wait the longest? | Staff (Renebel) | FR-24 | `GROUP BY` on the day, `AVG` of an interval |
| Q7 | **Staff report:** what is the average print time (printing to ready), and do requests with more copies slow the queue? | Staff (Renebel) | FR-24 | `AVG` of an interval, `GROUP BY` a copies group |
| Q8 | **Staff report:** how many printed sheets were used for each paper type and paper size each week, so I know when to restock paper? | Staff (Renebel) | FR-23 | `SUM(copies)` and `COUNT(*)` with `GROUP BY` |
| Q9 | **Staff report:** how many requests are colored and how many are grayscale, so I can plan for ink? | Staff (Renebel) | FR-23 | Aggregate with `FILTER` |
| Q10 | Who is next to print for a service, and can two officers never get the same request? | Staff (Renebel) | FR-07, FR-17 | Transaction with a row lock (`FOR UPDATE SKIP LOCKED`) |
| Q11 | Which requests have a given status (waiting, printing, ready, done, cancelled)? | Staff (Renebel) | FR-08 | Filtered query with an index |

## 1b. My API endpoints

| Method and path | Purpose | Success | Errors | Requirement |
| --- | --- | --- | --- | --- |
| `GET /api/v1/services` | List active services | 200 | | FR-01 |
| `GET /api/v1/tickets?status=waiting&service_id=1&limit=20&offset=0` | List tickets, filtered and paged | 200 | 400 | FR-06, FR-08 |
| `POST /api/v1/tickets` | Join the queue | 201 | 400, 422 | FR-01, FR-02 |
| `GET /api/v1/tickets/{id}` | One ticket with its position in line | 200 | 404 | FR-03, FR-04 |
| `PATCH /api/v1/tickets/{id}` | Change status (start printing, ready, done, cancel) | 200 | 404, 409, 422 | FR-05, FR-09, FR-10 |
| `DELETE /api/v1/tickets/{id}` | Permanently remove a request | 204 | 404 | FR-13 |
| `POST /api/v1/services/{id}/call-next` | Start printing the oldest waiting request for a service | 200 | 404, 409 | FR-07, FR-17 |
| `GET /api/v1/services/all` | List every service, including inactive ones, with a ticket count (staff view) | 200 | | FR-14 |
| `POST /api/v1/services` | Add a service | 201 | 400, 409, 422 | FR-14 |
| `PATCH /api/v1/services/{id}` | Rename a service or turn it on or off | 200 | 404, 409, 422 | FR-14 |
| `DELETE /api/v1/services/{id}` | Delete a service that has no tickets | 204 | 404, 409 | FR-14 |
| `GET /api/v1/reports/requests-by-day` | Joined, done, cancelled and done percentage for each of the last 7 days, and requests per service today | 200 | | FR-22 |
| `GET /api/v1/reports/copies-by-paper` | Number of copies for each paper type and size each week, and colored versus grayscale requests | 200 | | FR-23 |
| `GET /api/v1/reports/waiting-times` | Average waiting time for the day, the day with the longest wait, and the overall average wait | 200 | | FR-24, FR-25 |
| `GET /api/v1/reports/printing-times` | Average print time, overall and by number of requests, copies, actual number of printed pages, and estimated amount of sheets used | 200 | | FR-24 |

Rules for the status changes (`PATCH /tickets/{id}`):

| From | Allowed to |
| --- | --- |
| `waiting` | `printing`, `cancelled` |
| `printing` | `ready` |
| `ready` | `done` |
| `done`, `cancelled` | nothing (409) |