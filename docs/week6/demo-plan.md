# Week 6 Demo Plan: PaprintCo

**Initial presentation:** Wednesday, December 2.

**Final demonstration:** Wednesday, December 16.

## 7-minute plan

| Time | Part | What I will show |
| --- | --- | --- |
| 1 min | **Problem** | I built PaprintCo for the free printing service at the Student Scholars Organization office. Pia is a thesis student who needs to know when her prints are ready. Renebel tracks PDF requests in Messenger and can miss their arrival order. With PaprintCo, Pia can send a PDF and track it while Renebel handles requests in arrival order. |
| 2 min | **User flow** | On a phone-width browser, I open `/join`, enter a name, choose my prepared active service, and upload a small synthetic PDF. I select print settings and a page range, point out the estimate, and submit. On My Place (`/queue/{id}`), I show the ticket number, position, and status. In `/staff`, I use **Print next** on the oldest waiting ticket, mark it **Ready**, then **Done** after the demo pickup. I return to My Place to show its automatic update. |
| 1 min | **Data** | I show the current [ERD](screenshots/erd.png) and how `tickets.user_id` and `tickets.service_id` reference the two parent tables. In `psql`, I run `SELECT id, user_id, service_id, status FROM tickets ORDER BY id DESC LIMIT 5;` and point out the new ticket. Then I show the daily summary, today's requests by service, Paper Usage, and Average Time at `/staff/reports`. |
| 2 min | **API** | I run the PaprintCo collection in Postman with one iteration. The verified CLI run covered 50 requests and passed 113 assertions. Then I send `POST /api/v1/tickets` with `{"name":"","service_id":0,"copies":0}`. I show the HTTP `422` and the JSON `title`, `status`, and field-level `errors`. |
| 1 min | **Code** | I show `print_next()` in [queries.py](../../queries.py). It locks the selected service, checks that its printing slot is free, picks the oldest request by `created_at, id`, and uses `FOR UPDATE SKIP LOCKED` on that ticket alone. It sets the status and printing timestamp and commits. I point out the partial unique index that enforces one printing ticket per service. |

For the December 16 demonstration, I will add two to three minutes for the upcoming Flutter app and any fixes from initial feedback.

## Failure plan

- **Before my turn,** I activate `.\.venv\Scripts\Activate.ps1`, run `docker compose up -d`, and check `docker compose ps` for a healthy database. I run `flask --app app db upgrade`, seed with `flask --app app seed` if the default services are missing, and start Flask with `flask --app app run --debug`.
- **Before I request printing,** I prepare a small synthetic PDF and an active demo service with an empty waiting queue and a free printing slot. I open Join, Staff, Reports, Postman, and `psql`, and keep My Place open once I have a ticket.
- **If a service is already printing,** I use my prepared free service or finish the current demo print before pressing **Print next**. If it has earlier waiting tickets, I show that the oldest one goes first.
- **If Docker, Postman, or the network fails,** I keep the ERD, Reports, and [saved Runner evidence](screenshots/postman-runner.png) ready, and the concurrency and index screenshots. I explain the failed request from [docs/api.md](../api.md).

## Questions I am likely to get

**Data: Why these tables and keys? What happens on delete?**
Each ticket belongs to one user and one service, and both can have many tickets. The foreign keys use `ON DELETE RESTRICT`. I store a single `users.name` and reuse case-insensitive matches after normalizing whitespace. Cancelling keeps the ticket for reports, and deleting it removes the row and its PDF. Staff can deactivate a service that has tickets to preserve its history.

**Queries: Walk me through this join. Where is your index used?**
The staff ticket-list query joins tickets to users and services for their names and uses a scalar subquery to flag tickets waiting longer than average. My Place ranks waiting tickets per service by `created_at, id`. Both benchmark plans returned 4,033 tickets. The parallel sequential scan took 101.630 ms. The bitmap index and heap scans using `ix_tickets_waiting` took 464.181 ms. The matching tickets were spread across heap blocks, the baseline had parallel workers, and cache conditions may have differed.

**Concurrency: What if two users do this at the same moment?**  
In the recorded SQL test, `FOR UPDATE` made Terminal 2 wait for ticket #9, and `SKIP LOCKED` allowed it to read #10. In the application I lock the service first, then try to lock only its oldest waiting ticket. A locked head blocks the start, so the next request keeps its place. The partial index `uq_tickets_one_printing` backs up the one-printing-ticket rule. Other services can start independently.

**API design: Why this status code? Why PATCH and not PUT?**  
I use `200` for reads and updates, `201` for creation with a ticket `Location` header, and `204` for deletion with an empty body. A bad request or query gives `400`, a missing resource `404`, an unsupported method `405`, a state conflict `409`, an oversized upload `413`, and field validation errors `422`. In PaprintCo, PATCH can change only the ticket status or only a service's active flag or name. PUT generally replaces the resource representation.

**Validation: What stops bad data if someone skips your form?**  
The browser checks form inputs, and Flask validates requests again, including readable PDFs, upload size, detected page counts, page ranges, 1–100 copies, supported paper and side choices, and duplex restrictions. PostgreSQL enforces allowed statuses, foreign keys, name uniqueness, and one printing ticket per service. Python reads the PDF to validate its contents.

**Process: Show the issue, branch and pull request for this feature.**  
I will show [issue #6](https://github.com/cooky922/CCC181/issues/6), the incremental commits on `feature/week6-api`, and the Week 6 PR into `main` once it is open. The PR will include `Closes #6`, the Reports screenshot, and the Postman evidence. After it is merged, I will tag the merged commit `week6`.
