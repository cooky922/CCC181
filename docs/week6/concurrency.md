# Week 6: Concurrency & Transaction Safety

## Two-Terminal `psql` Test

I locked ticket `#9` in Terminal 1 using `FOR UPDATE`. Terminal 2 waited for the same row while Terminal 1 held the lock. After I committed in Terminal 1, Terminal 2 continued and returned ticket `#9`.

![FOR UPDATE test](screenshots/concurrency-for-update.png)

I repeated the test with `FOR UPDATE SKIP LOCKED`. Terminal 1 locked ticket `#9` again, and Terminal 2 immediately returned the next waiting ticket, `#10`, while Terminal 1 still held its lock.

![SKIP LOCKED test](screenshots/concurrency-skip-locked.png)

## Race Condition in PaprintCo
Two staff members can click Print next or select an individual ticket for the same service at the same time. PaprintCo locks the service first, checks whether a request is printing, then locks its oldest waiting ticket with `FOR UPDATE SKIP LOCKED` and updates it in the same transaction. The `uq_tickets_one_printing` partial unique index enforces one printing request per service.