# WaterMonitor

**Water Quality Monitoring & STP Performance Analytics System**

A Django web application for managing Sewage Treatment Plants (STPs), recording
water quality at each plant's inlet and outlet, and analysing how well each
plant treats its water.

This is an independent portfolio project. It contains no real plant data.

## Screenshots

All plants and numbers shown are made up (see [Demo data](#demo-data)).

![Dashboard with summary cards and charts](docs/screenshots/dashboard.png)

| Treatment efficiency | Water quality alerts |
|---|---|
| ![Treatment efficiency](docs/screenshots/efficiency.png) | ![Alerts](docs/screenshots/alerts.png) |

| Data availability | Daily report |
|---|---|
| ![Data availability](docs/screenshots/availability.png) | ![Daily report](docs/screenshots/report.png) |

Sensor health: this pH is within its limits, so no alert opened, but the sensor is stuck.

![A stuck pH sensor](docs/screenshots/sensor.png)

| Log in | Maintenance ticket |
|---|---|
| ![Log in page](docs/screenshots/login.png) | ![Ticket with its work history](docs/screenshots/ticket.png) |

<img src="docs/screenshots/mobile.png" alt="Dashboard on a phone" width="260">

## Modules

The project was built one module at a time. Each stage was tested before the next.

| Stage | Module | App | Status |
|---|---|---|---|
| 1 | Project setup, login, roles, user management | `accounts`, `core` | Done |
| 2 | States, STPs, monitoring sites, audit log | `stations`, `core` | Done |
| 3 | Parameters and water quality readings | `readings` | Done |
| 4 | CSV / Excel upload | `readings` | Done |
| 5 | Thresholds and alerts | `alerts` | Done |
| 6 | Treatment efficiency and data availability | `analytics` | Done |
| 7 | Dashboard with charts | `dashboard` | Done |
| 8 | Reports (Excel, CSV, PDF) | `reports` | Done |
| 9 | REST API and API documentation | `api` | Done |
| 10 | Demo data, screenshots, deployment checks | `core`, `config` | Done |
| 11 | Sensor checks and health score | `trust` | Done |
| 12 | Maintenance tickets and technicians | `tickets` | Done |
| 13 | Data quality report, sensor health on the dashboard | `reports`, `dashboard` | Done |

## Features

- Login, logout, password change, and automatic logout after 8 hours
- Five roles: Super Admin, Operator, Technician, Viewer and Customer
- Customers create their own account, and see only the STPs a Super Admin assigns
- User management for Super Admins: add, edit, search, filter, set password,
  activate and deactivate
- STP management with search and filters (state, capacity, category, status)
- One inlet and one outlet site per STP, enforced by the database
- Operators see only the STPs assigned to them
- Water quality readings: add, edit, search, and filter by STP, site, date and
  parameter, with validation and duplicate prevention
- CSV and Excel upload with templates, row-by-row checks, an upload history and
  a downloadable error report
- Configurable limits for each parameter, and alerts that can be acknowledged and
  resolved, with a full history
- Treatment efficiency for BOD, COD and TSS, with a documented matching method
- Data availability by site and by STP, with a reporting schedule for each site
- Sensor health: finds stuck, jumping and silent sensors, and gives each a score
  from 0 to 100
- Maintenance tickets that open by themselves for faulty sensors, are assigned to a
  technician, and keep a full work history
- Dashboard with eight summary cards, sensor health, seven charts and shared filters
- Nine reports with filters and export to Excel, CSV and PDF
- Read-only REST API with tokens, filters, paging and a documentation page
- Audit log of who changed what, and when
- Docker setup with demo data and a simulator that adds readings every 15 minutes
- Every page requires login unless it is deliberately made public
- Responsive layout for desktop, tablet and mobile

## Technology

Python 3.12+, Django 5.2, Bootstrap 5, JavaScript, Chart.js, Pandas, OpenPyXL,
ReportLab, Django REST Framework, drf-spectacular, and SQLite for development.
The automated tests pass on SQLite and on PostgreSQL 15.

## Installation

You need Python 3.12 or newer. The commands do the same job on both systems.

### Ubuntu

```bash
sudo apt install python3-venv
cd WaterMonitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Windows 11 (PowerShell)

```powershell
cd WaterMonitor
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell refuses to run `Activate.ps1`, run
`Set-ExecutionPolicy -Scope Process RemoteSigned` in that window and try again.

### Then, on both systems

1. Generate a secret key and paste it after `SECRET_KEY=` in `.env`:

   ```
   python -c "import secrets; print(secrets.token_urlsafe(50))"
   ```

2. Create the database tables: `python manage.py migrate`
3. Create your Super Admin account: `python manage.py createsuperuser`
4. Start the site: `python manage.py runserver 8010`
5. Open <http://localhost:8010>

### PyCharm

Open the `WaterMonitor` folder, then choose **Settings > Python > Interpreter >
Add Interpreter > Existing** and select `.venv/bin/python`
(`.venv\Scripts\python.exe` on Windows).

## Demo data

One command fills an empty database with 6 made-up plants, 60 days of readings,
example limits and alerts. Use a separate database, so nothing mixes with your own
data. The command refuses to run if the database already has plants.

Ubuntu:

```bash
export DB_NAME=demo.sqlite3
python manage.py migrate
python manage.py load_demo_data
python manage.py runserver 8010
```

Windows PowerShell:

```powershell
$env:DB_NAME = "demo.sqlite3"
python manage.py migrate
python manage.py load_demo_data
python manage.py runserver 8010
```

It creates `demo_admin`, `demo_operator`, `demo_viewer`, `demo_customer` and
`demo_technician`, and prints a random password for them once. `DB_NAME` applies to that terminal window only: open a new
one to return to your own data. Delete `demo.sqlite3` to remove the demo.

The limits it adds are examples, not a regulatory standard. Three sensors are faulty on
purpose, to show the Sensor health page: a stuck pH (`DEMO-02-OUT`), a silent
temperature (`DEMO-01-OUT`) and a jumping pH (`DEMO-03-IN`).

## Docker

Docker starts the website, a PostgreSQL database and a simulator with one command.
You do not need to install Python or the libraries. The first start creates 6
made-up plants with 7 days of readings, one every 15 minutes.

1. Copy `.env.example` to `.env`. Fill in `SECRET_KEY` and `DB_PASSWORD` with two
   different long random texts.
2. Start everything: `docker compose up --build`
3. Look for `Password for all of them` in the output, or run `docker compose logs web`.
4. Open <http://127.0.0.1:8020> and log in as `demo_admin` with that password.

| Container | What it does |
|---|---|
| `db` | PostgreSQL database |
| `web` | Runs `entrypoint.sh`: updates the tables, adds the demo data, starts the site |
| `simulator` | Adds a new made-up reading to each demo site every 15 minutes |
| `checker` | Looks for faulty sensors every 15 minutes and opens tickets |

| Command | What it does |
|---|---|
| `docker compose up -d --build` | Start in the background |
| `docker compose logs -f simulator` | Watch new readings arrive |
| `docker compose stop simulator` | Stop the new readings only |
| `docker compose exec web python manage.py changepassword demo_admin` | Set a new password |
| `docker compose down` | Stop everything and keep the data |
| `docker compose down -v` | Stop everything and **delete the data** |

- The Docker database is separate from `db.sqlite3`.
- The simulator writes only to the demo plants. One outlet, `DEMO-04-OUT`, stays
  silent on purpose, to show an offline site. No readings are added while Docker is
  stopped, so that time appears as missing data.
- For a start without demo plants, set `LOAD_DEMO_DATA` to `"False"` in
  `docker-compose.yml` before the first start.
- If port 8020 is in use, add `WEB_PORT=8030` to `.env`.
- This setup is for your own computer. It has no HTTPS (`HTTPS_ONLY` is `"False"`)
  and only this computer can open it. For a real server, see below.

Without Docker, the simulator also works on a database filled by `load_demo_data`:
`python manage.py simulate_readings --loop`

## Project structure

```
WaterMonitor/
├── manage.py            Runs every Django command
├── requirements.txt     Libraries to install
├── .env                 Your private settings (never uploaded)
├── .env.example         Template for .env
├── Dockerfile           How the Docker image is built
├── docker-compose.yml   Website, database and simulator together
├── entrypoint.sh        What the website container does when it starts
├── config/              Project settings and the main URL list
├── core/                Audit log, demo commands, helpers shared by all apps
├── accounts/            Users, roles, login, permission checks
├── stations/            States, STPs and monitoring sites
├── readings/            Parameters and water quality readings
├── alerts/              Limits, alerts and their history
├── analytics/           Efficiency and data availability calculations
├── trust/               Sensor checks and health scores
├── tickets/             Maintenance tickets and technicians
├── dashboard/           First page: summary cards and charts
├── reports/             Nine reports and their Excel, CSV and PDF export
├── api/                 REST API and its documentation page
├── sample_data/         Example upload file
├── docs/screenshots/    Pictures for this README
├── templates/           HTML pages
└── static/              CSS and JavaScript
```

How a page is made: the browser asks for a URL → `urls.py` picks a view →
`views.py` checks permission and gets data through `models.py` → a template
turns that data into HTML.

## Roles

| Action | Super Admin | Operator | Viewer | Customer | Technician |
|---|---|---|---|---|---|
| Log in, change own password | Yes | Yes | Yes | Yes | Yes |
| View the dashboard | All STPs | Assigned STPs | All STPs | Assigned STPs | Assigned STPs |
| View STPs and sites | All | Assigned only | All | Assigned only | Assigned only |
| Add and edit STPs and sites | Yes | No | No | No | No |
| Delete STPs that have no readings | Yes | No | No | No | No |
| View readings | All | Assigned STPs | All | Assigned STPs | Assigned STPs |
| Add and edit readings | All | Assigned STPs | No | No | No |
| Upload files | All sites | Assigned STPs | No | No | No |
| See upload history | All | Own uploads | No | No | No |
| Delete readings | Yes | No | No | No | No |
| View efficiency and data availability | All | Assigned STPs | All | Assigned STPs | Assigned STPs |
| View sensor health | All | Assigned STPs | All | Assigned STPs | Assigned STPs |
| Change the sensor checks | Yes | No | No | No | No |
| View and export reports | All | Assigned STPs | All | Assigned STPs | Assigned STPs |
| Read the API | All | Assigned STPs | All | Assigned STPs | Assigned STPs |
| View limits | All | General and assigned STPs | All | General and assigned STPs | General and assigned STPs |
| Add, edit and delete limits | Yes | No | No | No | No |
| View alerts | All | Assigned STPs | All | Assigned STPs | Assigned STPs |
| Acknowledge and resolve alerts | All | Assigned STPs | No | No | No |
| View tickets | All | Assigned STPs | All | No | Assigned STPs |
| Open, assign and reopen tickets | All | Assigned STPs | No | No | No |
| Work on and resolve tickets | All | Assigned STPs | No | No | Own tickets |
| See what each technician has done | Yes | No | No | No | No |
| Manage users, read the audit log, open `/admin/` | Yes | No | No | No | No |

### Customer accounts

1. A visitor opens **Create an account** on the login page. The new account always
   gets the Customer role and starts without any STP, so it shows no data.
2. The dashboard tells Super Admins how many customers are waiting.
3. A Super Admin opens **Users > Assign STPs** and ticks the STPs that customer may
   see. Unticking one removes access at once. The same page works for operators and technicians.

Email addresses are not verified, so check who somebody is before assigning STPs.

## Database design

| Table | Purpose |
|---|---|
| `accounts_user` | People who can log in, and their role |
| `stations_state` | Indian states and union territories, filled by a migration |
| `stations_stp` | Treatment plants |
| `stations_stp_operators` | Which operators are assigned to which STP |
| `stations_stp_customers` | Which customers can see which STP |
| `stations_stp_technicians` | Which technicians work at which STP |
| `stations_site` | Inlet and outlet monitoring points |
| `readings_parameter` | Display name and unit of each parameter, filled by a migration |
| `readings_reading` | One row per site and time, with a column per parameter |
| `readings_refusedduplicate` | Readings that were sent again and not saved, for counting |
| `readings_uploadhistory` | Result and errors of each uploaded file |
| `alerts_parameterthreshold` | Allowed range of a parameter, for all STPs or one |
| `alerts_alert` | A value outside its limit, with the limit that applied |
| `alerts_alertevent` | Each step in an alert's history |
| `trust_sensorrule` | When values of a parameter look suspicious, filled by a migration |
| `tickets_ticket` | A sensor or site that somebody has to look at |
| `tickets_ticketevent` | Each step in a ticket's work history |
| `authtoken_token` | API tokens, at most one for each user |
| `core_auditlog` | History of changes |

- A State has many STPs, and cannot be deleted while any STP uses it.
- An STP has at most one Inlet and one Outlet site. Deleting an STP also
  deletes its sites, but is refused once any of them has readings.
- A Site has many Readings, at most one for each date and time.
- A Reading has at most one Alert per Parameter. Deleting it deletes its alerts.

### Rules for readings

- Times are stored in UTC, to the minute, and shown in Indian Standard Time.
- A blank value means "not measured". It is never treated as zero.
- Only impossible values are refused (negative numbers, pH above 14,
  temperature above 100 °C, future times). Water quality limits are separate and
  configurable (see Limits and alerts).
- Units can be changed in `/admin/` under Parameters. This changes the label
  only and does not convert stored values.

The audit log covers changes made on the WaterMonitor pages. Changes made in
`/admin/` appear in Django's own history there instead.

## Dashboard

The filters apply to the cards and charts together:

- **State, STP, category and capacity** choose the plants, and affect everything.
- **Site type** affects sites, readings and alerts. Efficiency needs both an inlet
  and an outlet, so that chart is empty when one type is chosen.
- **Dates** affect total readings, alerts, efficiency and the comparison and daily
  charts. STP and site totals, online/offline and today's readings always describe
  the present.
- **Sensor health** always covers the last 7 days, and follows the other filters.

Inactive sites and sites without a reporting interval count as neither online nor
offline. Bar charts draw up to 10 rows, and **Show as table** lists all of them.
Chart.js and Bootstrap load from a CDN, so the pages need an internet connection.

## Limits and alerts

WaterMonitor has **no built-in limits**. The right values depend on the standard
or consent that applies to each plant, so a Super Admin enters them under
**Limits** and can note where each one comes from.

- A limit applies to one parameter at inlets or at outlets. It can cover all
  STPs or a single STP. A limit for a single STP replaces the general one.
- A value exactly on the limit is allowed.
- Readings are checked when they are added, edited or uploaded. Readings saved
  before a limit existed are checked with **Limits > Check saved readings**.
- An alert goes from Open to Acknowledged to Resolved, or straight to Resolved.
  Resolving needs a note.
- Each alert keeps the limit that applied when it opened, even if the limit
  changes later.
- Editing a reading updates its alerts: a value now within the limit resolves the
  alert, and a different value outside the limit opens it again.

## Treatment efficiency

`Efficiency (%) = (inlet - outlet) / inlet x 100`, for BOD, COD and TSS.

How inlet and outlet readings are matched:

1. Only readings of the same STP are compared.
2. Each outlet reading is matched with the inlet reading closest in time. If two
   are equally close, the earlier one is used.
3. The two must be no further apart than the **matching window** (1 hour unless
   changed on the page). Otherwise the outlet reading is left out.
4. Each parameter is matched separately. Missing values and inlet values of zero
   are left out.
5. The result for a period uses the average inlet and average outlet of the
   matched readings. A negative result means the outlet was worse than the inlet.

**Limitation:** water takes time to pass through a plant, so the matched samples
are close in time but are not the same water. Results over a longer period are
more meaningful than a single pair.

## Data availability

Each site has its own **expected reading interval**, set on its edit page. Sites
without one are listed but get no percentage.

- The chosen period is divided into slots of that length, from midnight Indian
  time. Availability is the share of finished slots with at least one reading, so
  extra readings cannot hide gaps.
- Counting starts on the installation date. Without one, it starts when the site
  was added or at its first reading, whichever is earlier.
- A site is offline when its newest reading is older than two intervals.
- Only active sites are included, and the current interval is used for the whole
  period.

## Sensor health

Limits and alerts ask "is the water good?". Sensor health asks "can this reading be
trusted?". A pH of 7.2 is a fine value, but not when it stays at exactly 7.2 all day.
A sensor here is one parameter at one site.

| Check | A value is suspicious when |
|---|---|
| Same value | It did not change for a number of hours, over at least 4 readings |
| Sudden change | It is far from the middle value (median) of up to 5 readings before it |
| Missing | An expected reading did not arrive |

`Score = slots with a normal-looking reading / expected slots x 100`

- Slots work as in Data availability. A site without an interval is judged only on the
  readings that arrived.
- 90 or more is **Healthy**, 70 to 89 is **Watch**, and less **Needs attention**. A
  sensor that is stuck or silent (no value for two intervals) at the end of the period
  always needs attention.
- A Super Admin sets the hours and the percentage for each parameter under **Sensor
  health > Check settings**. The project starts with 7 hours. These are starting
  values, not a standard. A parameter measured less often than the others, such as a
  daily laboratory test, can have its own interval.
- Flow may repeat zero, because a plant can be stopped. The totalizer is only checked
  for missing readings.
- A sensor is listed if it sent a value in the 30 days before its site's newest reading.
- Results are calculated when the page opens and are not stored, so changed settings
  apply to old readings too. One page covers up to 31 days.

**Limitation:** suspicious does not mean wrong. Very steady water can look stuck, and a
real pollution event can look like a sudden change. A person has to decide.

## Maintenance tickets

`python manage.py check_sensors` looks at the sensors of all **operational** STPs and
opens a ticket for every new fault:

| Problem | A ticket opens when |
|---|---|
| No data | The sensor is silent. If all sensors of a site are silent, the site gets one ticket |
| Same value | The sensor is stuck |
| Sudden changes | There were at least 3 in the last 24 hours |

**The check has to be started by something.** Docker runs it every 15 minutes
(`checker`). Without Docker, use one of these:

- a Super Admin presses **Tickets > Check sensors now**
- `python manage.py check_sensors --loop` in a second terminal
- a cron job on a server:
  `*/15 * * * * cd /path/to/WaterMonitor && .venv/bin/python manage.py check_sensors`

How a ticket is handled:

1. A Super Admin or operator chooses a technician. Only technicians assigned to that
   STP (**Users > Assign STPs**) are offered. People can also open tickets by hand.
2. The technician sets it to **In progress**, adds notes, and resolves it. Resolving
   needs a note about what was found and done.
3. Every step is kept with its time and author. **Tickets > Technicians** shows each
   person's open and finished work.

- A sensor has at most one unresolved ticket.
- After a ticket is resolved, only later readings count. A repaired sensor gets no new
  ticket for its old readings, but one that is still faulty does.
- Customers cannot see tickets, because these hold internal notes and names.

## Reports

| Report | Shows |
|---|---|
| Daily STP | Averages for each site and day |
| Monthly STP | Averages for each site and month |
| State-wise STP | STPs, capacity, readings and performance of each state |
| Inlet/Outlet | Average inlet and outlet values of each STP |
| Water Quality | Every reading |
| Treatment Efficiency | Percentage reduction of BOD, COD and TSS |
| Parameter Exceedance | Values outside the configured limits |
| Data Availability | Expected, received, missing and refused duplicate readings of each site |
| Data Quality | Health score, missing and suspicious readings of each sensor |

- All reports filter by date, state and STP. Site and parameter are offered only
  where they make sense. For example, efficiency always needs both sites.
- Every page and file states the project name, report title, dates, filters,
  generation time and summary numbers above the detailed table.
- The totalizer is a running counter, so its highest value is shown, not its
  average.
- The exceedance report uses the limit that applied when each alert opened, and
  leaves out readings that were corrected later.
- The data quality report uses the checks and the score described under Sensor health.
- A duplicate is a reading sent again, by form or file, for a site and time that already
  has one. It is refused and counted. Uploading the same file twice counts its rows again.
  Counting began with this version, so older repeats are not included.
- A report holds up to 366 days and 50,000 rows, and a PDF up to 2,000 rows. The data
  quality report holds up to 31 days, because it checks every single value.
- **PDF limitation:** the standard PDF fonts cover Latin letters only, so Hindi
  names appear as black boxes. Excel and CSV files show them correctly.

## REST API

The API gives other programs the same data as JSON. It is read-only, and follows
the same rules as the website: operators and
customers only receive their assigned STPs.

| Address | Returns |
|---|---|
| `/api/v1/stps/` and `/api/v1/stps/<id>/` | STPs; one STP with its sites |
| `/api/v1/sites/` | Monitoring sites |
| `/api/v1/readings/` and `/api/v1/readings/<id>/` | Readings |
| `/api/v1/alerts/` | Water quality alerts |
| `/api/v1/dashboard/` | Dashboard statistics and chart numbers |
| `/api/v1/efficiency/` | Treatment efficiency by STP |
| `/api/v1/token/` | Your token: `POST` to get it, `DELETE` to remove it |

**Documentation:** log in and open **your name > API documentation**, or
`/api/docs/`. It lists every filter, and **Try it out** runs a real request.

**Using it from a program:** send your username and password once to get a token,
then send the token with every request.

Ubuntu:

```bash
curl -X POST http://localhost:8010/api/v1/token/ -d "username=YOUR_NAME" --data-urlencode "password=YOUR_PASSWORD"
curl -H "Authorization: Token YOUR_TOKEN" "http://localhost:8010/api/v1/readings/?parameter=bod"
```

Windows PowerShell:

```powershell
$login = Get-Credential
$body = @{ username = $login.UserName; password = $login.GetNetworkCredential().Password }
$token = (Invoke-RestMethod -Method Post -Uri http://localhost:8010/api/v1/token/ -Body $body).token
Invoke-RestMethod -Uri "http://localhost:8010/api/v1/readings/?parameter=bod" -Headers @{ Authorization = "Token $token" }
```

- Lists come in pages of 50. Use `?page=2`, and `?page_size=` for up to 500.
- `?q=` searches names and codes. Wrong filters get a 400 answer that explains why.
- Times are in Indian Standard Time. `null` means "not measured".
- **Treat a token like a password.** It has no end date, but stops working when it
  is deleted, the password changes, or the account is deactivated.
- Token requests are limited to 10 per minute, to slow down password guessing.

## Uploading readings

Open **Uploads > Upload file** and download a template. Row 1 holds the headers.

| Column | Required | Format |
|---|---|---|
| `site_code` | Yes | Code of an active site |
| `date` | Yes | `2026-01-31`, `31-01-2026` or `31/01/2026` (day before month) |
| `time` | Yes | Indian Standard Time, for example `09:30` |
| `ph`, `bod`, `cod`, `tss`, `nh4n`, `no3n`, `temperature`, `flow`, `totalizer` | At least one | Number, or blank if not measured |

- **All or nothing:** if any row has a problem, no row is saved. The result page
  lists every problem and offers it as a CSV download.
- A row is a duplicate if its site, date and time are already saved or appear
  earlier in the same file.
- Blank, `-`, `NA`, `N/A` and `null` mean "not measured". Extra decimals are
  rounded.
- Limits: `.csv` or `.xlsx`, 5 MB, 10,000 rows. Only the first Excel sheet is
  read. Uploaded files are checked and not kept.

To try `sample_data/sample_readings.csv` (made-up values), first create an STP
with an inlet site coded `DEMO-IN` and an outlet site coded `DEMO-OUT`.

## Tests

```
python manage.py test
```

## Running on a real server

`runserver` is for development only. On an Ubuntu server:

1. Install the project as above, plus the two server packages:
   `pip install gunicorn "psycopg[binary]"`
2. In `.env`, set a **new** `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`,
   `CSRF_TRUSTED_ORIGINS`, and the `DB_...` values of your PostgreSQL database.
3. Run `python manage.py migrate`, `python manage.py collectstatic` and
   `python manage.py createsuperuser`.
4. Start it with `gunicorn config.wsgi`, behind a web server such as Nginx that
   handles HTTPS. Let it set the `X-Forwarded-Proto` header, and then set
   `BEHIND_HTTPS_PROXY=True` in `.env`.
5. Check the settings with `python manage.py check --deploy`. Two warnings about
   HSTS are expected: `SECURE_HSTS_INCLUDE_SUBDOMAINS` and `SECURE_HSTS_PRELOAD`
   affect your whole domain, so switch them on only if all of it uses HTTPS.
6. Back up the database regularly.

## Security

- Secrets are read from `.env`, which Git ignores.
- `DEBUG` is off unless `.env` turns it on. With it off, the site requires HTTPS.
- Users are deactivated rather than deleted, so their records keep an author.

## Licence

Released under the [MIT License](LICENSE).
