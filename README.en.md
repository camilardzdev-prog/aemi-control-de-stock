# Aemi Control de Stock

[Español](README.md) · **English**

Web system for stock, sales and customer credit, made for small and medium shops. It is installed
on the shop's own computer, with its own database.

> **Portfolio project.** The data and screenshots are fictitious, and no real business uses it yet.
> You may read, install and try it to evaluate it; any other use requires permission
> ([LICENSE](LICENSE)). The interface and the rest of the documentation are in Spanish.

![A sale step by step: the product's stock, the search, the cart with the total, the confirmation and the updated stock](docs/capturas/venta.gif)

## The problem

When stock lives in a spreadsheet, the number does not match the shelf, nobody knows who changed it,
and credit sales are written down somewhere else. Here:

- Every unit comes in or goes out through a movement that cannot be edited or deleted.
- A physical count adjusts the stock to what is on the shelf. If something was sold in the meantime, it
  asks to count it again.
- It handles retail and wholesale: price lists by quantity, packs, orders with reserved stock, and
  customer accounts with a credit limit.
- Each role sees only what it needs. Costs and margins require permission.
- Reports show what sells, how much it earns and what to restock.

The [presentation](docs/PRESENTACION.md) (in Spanish) covers the tasks, the roles and the technical
decisions.

## My role

Where I live, many businesses need a secure management system. That is where the idea came from: a
shop or a wholesaler should be able to manage stock, sales, orders and customer accounts in one place.

I defined what it had to do and what came first. What mattered most to me was that a sale was never
charged twice, that the stock always added up and that the backups really worked. Then I focused on
making it comfortable to use, especially for selling from a phone.

While trying it out I found a bug the tests did not catch: if the connection dropped, the "Retry"
button brought back the chart, but the rest of the dashboard still showed an error. Now a single retry
recovers everything.

I am looking for a junior full stack developer job, and this project shows how I work and how I solve
problems. If you are short on time, start with the [solved cases](docs/CASOS.en.md) and then look at
the Sales screen.

## Technologies

| Part | Technology | Why |
|---|---|---|
| Server | Python 3.12, Flask, SQLAlchemy | Short routes that call services holding the rules and transactions |
| Data | MySQL 8, Alembic | Triggers and constraints protect the stock even if the application fails |
| Screens | HTML, CSS and JavaScript without a framework | Nothing to compile at install time, and a strict content policy |
| Security | Argon2, CSRF, role permissions | Three MySQL accounts, each with the minimum it needs |
| Quality | pytest, Playwright, Ruff, mypy, ESLint | Tests against a real MySQL server and a real browser |

[ARQUITECTURA](docs/ARQUITECTURA.md) describes the layers, the folders and a sample file for each
technology. The endpoints are in [API](docs/API.md). Both are in Spanish.

## Four solved problems

1. **A sale repeated after a network failure.** Each operation carries a key: retrying returns the
   original sale.
2. **Selling, collecting and cancelling at the same time blocked each other.** All three now take the
   data in the same order.
3. **A one-day report scanned the whole history.** Filtering before grouping took it from 195 to
   1 ms, with 60,000 test sales.
4. **An incomplete backup was accepted as good.** Its content is now checked and the restore is
   rehearsed.

[CASES](docs/CASOS.en.md) explains the cause, the cost of each solution and how it was checked.

## Installation

To try it on Windows you need Python 3.12 and MySQL 8.4 on the same computer. From the project folder,
in PowerShell:

```powershell
# 1. Environment and dependencies
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock

# 2. Local settings, with random passwords
powershell -ExecutionPolicy Bypass -File devtools\crear_env_local.ps1

# 3. MySQL accounts, tables and permissions (asks for the MySQL root password)
powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso usuarios
.\.venv\Scripts\flask.exe stock migrar
powershell -ExecutionPolicy Bypass -File devtools\crear_usuarios_mysql.ps1 -Paso grants_app

# 4. Business and first administrator
.\.venv\Scripts\flask.exe stock instalar

# 5. Open the system at http://127.0.0.1:8000
.\.venv\Scripts\python.exe wsgi.py
```

The check in step 3 warns that the installation and the first backup are missing: that is expected. The
[full guide](docs/INSTALACION.md) (in Spanish) covers Linux and setting up a real shop.

There is also a [Windows installer](docs/INSTALADOR.md) (guide in Spanish), opened with a double click.
It has been tested in isolated folders, not yet on a clean computer.

The [pilot guide](docs/PILOTO.md) (in Spanish) explains how to try it in a shop alongside its current
method. No pilot has been run yet.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m pytest
```

- `tests/unit` and `tests/integration` do not need a database.
- `tests/mysql` creates temporary databases and deletes them at the end, using an account limited to
  them. It also covers simultaneous sales, permissions and restoring backups.
- `tests/js` walks through the system in Edge. It is enabled with `PLAYWRIGHT_CORE`, the path to
  `playwright-core`.

Without MySQL or a browser, those tests are reported as skipped.

The style and type checks are the same ones that run in GitHub Actions:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy
npm ci --ignore-scripts
npm run lint
```

For now mypy checks the sales and stock modules. npm is only used for ESLint.

## Limits

- It does not issue electronic invoices or process payments: it records the payment method.
- One installation serves one business, without multiple warehouses.
- The server runs in a single process, because part of the attempt limit is kept in memory.
- Outside the local network it needs a proxy with HTTPS.

To report a vulnerability: [SECURITY](SECURITY.md).

## License

All rights reserved. You may read, install and run it to evaluate it. See [LICENSE](LICENSE).

## Roadmap

Not done yet:

- Interface in Spanish and English, with a language selector. Today it is only in Spanish.
- Browser tests and coverage measurement in GitHub Actions.
