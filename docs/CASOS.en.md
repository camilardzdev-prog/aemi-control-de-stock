# Four solved problems

[Español](CASOS.md) · **English**

Problems found in this project during its review and testing, not in a running business. The examples
and measurements use fictitious data.

The public references show that these are well-known problems in the industry. The companies named have
no relation to this project.

| Case | Risk | Solution |
|---|---|---|
| [1. Retrying a sale](#1-retrying-a-sale-could-duplicate-it) | Charging twice | One key per operation, kept until the result is known |
| [2. Three operations at once](#2-three-operations-at-once-blocked-each-other) | Waits and cancelled operations | A single locking order |
| [3. Slow report](#3-a-one-day-report-scanned-the-whole-history) | A delay that grows over the years | Filter before grouping |
| [4. Incomplete backup](#4-an-incomplete-backup-was-accepted-as-good) | Finding out when restoring | Check the content and rehearse the restore |

## 1. Retrying a sale could duplicate it

**Problem.** Five sodas are sold, the network drops and the sale is confirmed again. The first sale was
already recorded, but the screen answers "out of stock".

**Cause.** After that error, the browser generated a new key. If the quantity was corrected and
confirmed again, the server received a different operation and recorded a second sale.

**Solution.** The key is kept until the result is known. If two identical requests cross, the second
one receives the sale already recorded. Just disabling the button was ruled out: it does not cover a
network failure. The cost is one more table, with periodic cleanup.

**How it was checked.** One test sends the same sale twice at once, with just enough stock and with
stock to spare. Another loses the response in a real browser and retries. There is always a single sale.

**Code:** [idempotencia.py](../app/services/idempotencia.py) ·
[intenciones.js](../app/static/js/core/intenciones.js).
**Tests:** [test_reintentos_db.py](../tests/mysql/test_reintentos_db.py) ·
[sistema.e2e.mjs](../tests/js/sistema.e2e.mjs).

> **Public reference.** [Stripe](https://stripe.com/blog/idempotency) explains the technique: if it is
> unknown whether an operation completed, a unique key allows retrying it without repeating its effect.
> As an example of what paying twice costs, at Christmas 2021 Santander UK duplicated about 75,000
> transfers, worth about 130 million pounds. It was not caused by a retry: the bank put it down to a
> payment scheduling fault
> ([RTÉ](https://www.rte.ie/news/business/2021/1230/1269219-santander-uks-christmas-mistake/)).

## 2. Three operations at once blocked each other

**Problem.** At the same time, one till sells on credit to a customer, another collects a payment from
them and a third cancels an earlier sale of theirs.

**Cause.** Each operation took the data in a different order. The sale held the product and waited for
the customer; the payment held the customer and waited for the sale; the cancellation held the sale and
waited for the product. MySQL broke the circle by cancelling one. The system retried it, so no data was
lost, but delays added up and it depended on the retry being enough.

**Solution.** All three follow the same order: products, customer, sales. The retry remains as a second
defence. `SERIALIZABLE` isolation was ruled out because it locks more than needed. The cost is keeping
that order in every new operation.

**How it was checked.** A test forces the three to cross and requires that none is cancelled because of
concurrency.

**Code:** [ventas.py](../app/services/ventas.py) · [cuentas.py](../app/services/cuentas.py).
**Test:** [test_politicas_db.py](../tests/mysql/test_politicas_db.py).

> **Public reference.** The
> [MySQL manual](https://dev.mysql.com/doc/refman/8.4/en/innodb-deadlocks-handling.html) recommends
> always operating in the same order, using short transactions and being ready to retry.

## 3. A one-day report scanned the whole history

**Problem.** Asking for today's sales took almost as long as asking for the month's. With 30 sales in
the day, MySQL read all 180,000 stored lines.

**Cause.** A subquery added up the lines of every sale and only then filtered by date. The date is in
another table, so MySQL could not apply that filter inside the subquery.

**Solution.** The period is also filtered inside, before grouping. The alternative, storing daily
totals, means keeping them in sync. The cost is repeating the date condition in the query.

**How it was checked.** The execution plan and time of both versions were compared with the same data:
60,000 fictitious sales, on MySQL 8.4.9 and a desktop computer (Ryzen 7 5700G, Windows 11). The
results were identical. Median of 15 runs, with the minimum and maximum in parentheses:

| Period | Before | After |
|---|---:|---:|
| 1 day | 195 ms (194 to 201) | 1.1 ms (1.1 to 1.3) |
| 30 days | 204 ms (203 to 208) | 14 ms (14 to 15) |

This is the time of the query, not of the whole screen. It can be repeated with
`python devtools/medir_informe.py`, which creates a temporary database, always loads the same data
and deletes it when done. Times will differ on another computer. The automated tests check the
amounts, not the time.

**Code:** [informes.py](../app/services/informes.py).
**Test:** [test_informes_db.py](../tests/mysql/test_informes_db.py).

> **Public reference.** The
> [MySQL manual](https://dev.mysql.com/doc/refman/8.4/en/derived-condition-pushdown-optimization.html)
> explains that an outer filter can be applied before grouping when it uses the subquery's grouping
> columns. Here the grouping was by sale and the filter by date.

## 4. An incomplete backup was accepted as good

**Problem.** The backup finishes without errors and is stored. Months later it is restored, one unit is
sold and the stock does not go down.

**Cause.** Stock is updated by database triggers. If the backup account lacks one permission,
`mysqldump` leaves them out without failing. The check only counted tables and looked for the last line.

**Solution.** Before storing the file, the system checks that all tables, all triggers and the schema
version are there. If anything is missing, it is rejected with an explanation. The cost is maintaining
the list of expected triggers. Checking the file does not replace restoring it, so that is rehearsed too.

**How it was checked.** There are tests with truncated files, without triggers or with one missing.
Another restores a backup into a temporary database, records a movement and checks the balance.

**Code:** [respaldo.py](../app/services/respaldo.py) · [esquema.py](../app/services/esquema.py).
**Tests:** [test_respaldo.py](../tests/unit/test_respaldo.py) ·
[test_restauracion_db.py](../tests/mysql/test_restauracion_db.py).

> **Public reference.** In 2017, GitLab deleted production data by mistake and only then discovered that
> its daily backups were not being generated: they used an incompatible version of the tool, and the
> email warnings were being rejected
> ([GitLab report](https://about.gitlab.com/blog/postmortem-of-database-outage-of-january-31/)).
> It is an analogy: there, the daily backup was not generated; here, an incomplete one was accepted.

---

The tests are in the repository and are not part of the package a business receives. The other technical
decisions are in the [presentation](PRESENTACION.md) (in Spanish).
