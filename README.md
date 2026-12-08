# Aircraft Maintenance API

FastAPI backend for tracking aircraft and their maintenance issues, using Python
3.14.10, Pydantic validation, and persistent SQLite storage.

## Setup and run

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```sh
uv sync --locked
uv run uvicorn app.main:app --reload
```

uv installs the pinned Python version when needed. The server listens at
`http://127.0.0.1:8000` by default.

Set `AIRCRAFT_DATABASE_PATH` to choose a database file; the default is
`./data/aircraft.db`, relative to the working directory. Startup creates its
parent directory and the aircraft table if missing, and adds missing metadata
columns to existing tables without changing their records. Existing aircraft
have `null` metadata unless values were already stored. Startup also creates the issues table and its aircraft index. Data survives restarts.
No database is opened when importing the application.

## Aircraft API

Aircraft have a caller-supplied `tail_number` primary key, a `model_number`, and
a server-generated UTC `created_at` timestamp. There is no separate UUID or
integer ID. Tail numbers are trimmed and uppercased and must contain 1–20 ASCII
letters, digits, or hyphens. Model numbers are trimmed and must contain 1–10
characters. Different aircraft may share a model number.

Optional metadata is accepted on creation and always included in responses:

- `manufacturer`: a trimmed string of 1–100 characters, or `null`.
- `flight_hours`: a finite, nonnegative JSON number representing accumulated
  hours, including fractional hours (for example, `1234.5`), or `null`.

Omitting either field stores and returns `null`. Numeric strings and booleans
are not accepted for flight hours. There is no metadata update route yet.

| Method | Endpoint | Result |
| --- | --- | --- |
| POST | `/aircraft` | 201 with the created aircraft |
| GET | `/aircraft` | 200 with an array ordered by tail number; `[]` when empty |
| DELETE | `/aircraft/{tail_number}` | 204 with no response body |
| POST | `/aircraft/{tail_id}/issue` | 201 with the created issue |
| GET | `/aircraft/{tail_id}/issue` | 200 with that aircraft’s issues ordered by UUID |
| PATCH | `/aircraft/{tail_id}/issue/{issue_id}/schedule` | 200 with the scheduled issue |
| PATCH | `/aircraft/{tail_id}/issue/{issue_id}/complete` | 200 with the completed issue |
| GET | `/health` | 200 with `{"status":"ok"}` |

Example creation:

```sh
curl -X POST http://127.0.0.1:8000/aircraft \
  -H 'Content-Type: application/json' \
  -d '{"tail_number":"N123AB","model_number":"B737","manufacturer":"Boeing","flight_hours":1234.5}'
```

```json
{"tail_number":"N123AB","model_number":"B737","manufacturer":"Boeing","flight_hours":1234.5,"created_at":"2026-12-07T12:00:00Z"}
```

Creation requires `tail_number` and `model_number` and accepts optional
`manufacturer` and `flight_hours`. Other fields are rejected. Invalid requests return
422. Duplicate normalized tail numbers return 409; deleting a missing aircraft
returns 404. Unexpected repository failures return a generic 500 response and
are logged server-side. Deletion permanently removes the aircraft and all its
issues through a cascading foreign key. Tail numbers are immutable in
this iteration; registration changes need a future identity/update design.
Enumeration currently returns all aircraft without pagination.

- Swagger UI: <http://127.0.0.1:8000/docs>
- ReDoc: <http://127.0.0.1:8000/redoc>
- OpenAPI schema: <http://127.0.0.1:8000/openapi.json>

The healthcheck reports process health without querying external services.

## Create an issue

`POST /aircraft/{tail_id}/issue` creates an issue for an existing aircraft.
`tail_id` is the aircraft tail number and uses the same normalization rules.

```sh
curl -X POST http://127.0.0.1:8000/aircraft/N123AB/issue \
  -H 'Content-Type: application/json' \
  -d '{"title":"Hydraulic leak","description":"Inspect left landing gear actuator.","estimated_cost":1250.5,"estimated_manhours":3.5,"severity":"high"}'
```

All five body fields are required and cannot be null. Titles are trimmed and
must contain 1–200 characters; descriptions are trimmed and must contain
1–5,000 characters. Estimates must be finite, nonnegative JSON numbers;
fractional values and zero are allowed. Numeric strings and booleans are rejected.
Cost uses floating point precision with no currency field. `severity` must be
exactly `low`, `medium`, or `high`; it is required on creation. Startup adds
severity to legacy issue tables, assigning existing issues `medium` without
changing their other fields. Repeated startup preserves stored severity values.

The 201 response includes `id` (a generated UUIDv4 string), `tail_number`,
`title`, `description`, `estimated_cost`, `estimated_manhours`, `severity`,
`scheduled`, and `completed`. New issues have null lifecycle timestamps. IDs are
generated immediately before insertion; clients cannot supply an ID or aircraft
identifier in the body. Missing aircraft return 404, invalid requests return
422, and unexpected repository errors return a sanitized 500 response.

SQLite foreign keys are enabled on every connection before transactions begin.
Deleting an aircraft also deletes its issues. General issue editing and
cancellation are deferred.

## Retrieve aircraft issues

`GET /aircraft/{tail_id}/issue` returns an array of issues for an aircraft,
ordered by UUID. Each item has the same fields as the creation response.

```sh
curl http://127.0.0.1:8000/aircraft/N123AB/issue
```

Tail identifiers use the same trimming, uppercase normalization, and validation
as issue creation. Existing aircraft with no issues return HTTP 200 with `[]`;
missing aircraft return 404. Invalid identifiers return 422, and unexpected
repository failures return a sanitized 500 response. All matching issues are
returned; pagination is not included.

## Schedule and complete issues

Both endpoints require the aircraft tail number and issue UUID in the path:

```sh
curl -X PATCH http://127.0.0.1:8000/aircraft/N123AB/issue/ISSUE_UUID/schedule \
  -H 'Content-Type: application/json' \
  -d '{"scheduled":"2026-12-08T10:00:00Z"}'

curl -X PATCH http://127.0.0.1:8000/aircraft/N123AB/issue/ISSUE_UUID/complete \
  -H 'Content-Type: application/json' \
  -d '{"completed":"2026-12-08T15:30:00Z"}'
```

Replace `ISSUE_UUID` with the generated issue ID. Each request requires its
named timestamp; null, missing fields, and extra fields are rejected. Supply
a timestamp with a timezone; timestamps are normalized to UTC. Both PATCH
endpoints return HTTP 200 with the full updated issue.

An unscheduled issue cannot be completed. A scheduled issue may be rescheduled.
Once completed, an issue cannot be scheduled or completed again. Invalid state
transitions return 409 and leave stored values unchanged. These rules are
checked atomically during the database update. No timestamp ordering or
past/future restriction is imposed.

Missing issues, including UUIDs belonging to another aircraft, return 404.
Malformed identifiers or timestamps return 422; persistence failures return a
generic 500. POST and GET issue responses include nullable `scheduled` and
`completed` timestamps. Startup adds these nullable `TIMESTAMP` columns to
existing databases while preserving records and previously stored timestamps.

## Architecture

Controllers validate HTTP input and delegate to `AircraftService`, whose
constructor takes an abstract `AircraftRepository`. `SQLiteAircraftRepository`
implements creation, enumeration, and deletion with parameterized SQL and
transactional writes. FastAPI providers inject the repository and its
request-scoped SQLite connection. The service generates timestamps, reports
missing aircraft, and propagates repository exceptions to API error handlers.
`IssueService` similarly takes an abstract `IssueRepository`;
`SQLiteIssueRepository` generates UUIDs and inserts issues transactionally.
Both feature services use the same connection provider and API error handlers.

## Tests

```sh
uv sync --locked
uv run pytest
```

pytest and HTTPX are development dependencies. Route tests override database
connections with temporary SQLite databases and exercise the real service and
repository. Failure tests override the repository. Persistence checks reuse a
temporary database across application lifespans. Metadata tests cover validation,
round trips, and migrations of populated legacy databases. Tests never use the default
application database. Issue tests also cover UUID generation, foreign-key
enforcement, cascades, SQLite failures, and upgrading existing aircraft databases.

## Future metadata

Further useful fields include manufacturer serial number, manufacture date,
operator, and flight cycles. Serial numbers would
help preserve aircraft identity when registrations change. These fields,
maintenance issue workflows, authentication, and a general migration framework
are deferred.
