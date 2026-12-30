# Aemi Control de Stock

[Español](README.md) · **English**

I built Aemi for the kind of small shops I see in my area. I wanted a sale to answer three questions in one place. What left the shelf? Who recorded it? How much does the customer still owe?

The app runs on the shop's computer with Flask and MySQL. Staff can use it from a phone on the same local network. The interface is in Spanish.

[Project walkthrough](https://camilardzdev-prog.github.io/aemi-control-de-stock/) · [Case studies](docs/CASOS.en.md) · [Installation](#installation)

> This portfolio project uses fictional data. It hasn't been deployed in a real shop. You may read, install and run it for evaluation. Other uses require [permission](LICENSE).

![A sale step by step: the product's stock, the search, the cart with the total, the confirmation and the updated stock](docs/capturas/venta.gif)

## What happens at checkout

The server calculates prices from the customer's price list, quantity and pack size. If the total has changed since the cashier filled the cart, the app asks for confirmation. If the connection drops after the sale is saved, retrying with the same key returns the original sale.

Stock movements are permanent. If someone sells an item during a physical count, the app asks for a recount before adjusting that item's balance.

Wholesale orders support stock reservations and customer credit limits. Roles determine who can see costs and margins. The [walkthrough](docs/PRESENTACION.md) covers each role in Spanish.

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

## Speeding up the daily report

The report grouped the entire sales history even when I only needed a single day. Filtering by date first brought the median query time from 195 ms to 1.1 ms across 15 runs with 60,000 simulated sales on MySQL 8.4.

The [case studies](docs/CASOS.en.md) include the benchmark, how I handled lock ordering for concurrent sales and cancellations, and how to check a backup by restoring it.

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

mypy checks the sales, stock and filter modules. npm is only used for ESLint.

## Limits

- It does not issue electronic invoices or process payments: it records the payment method.
- One installation serves one business, without multiple warehouses.
- The server runs in a single process, because part of the attempt limit is kept in memory.
- Outside the local network it needs a proxy with HTTPS.

To report a vulnerability: [SECURITY](SECURITY.md).

## License

All rights reserved. You may read, install and run it to evaluate it. See [LICENSE](LICENSE).

## Roadmap

- Interface in Spanish and English, with a language selector. Today it is only in Spanish.
- Browser tests and coverage measurement in GitHub Actions.
