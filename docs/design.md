# Design decisions

Each one with what it costs.

## Tenancy: one database, a `company` column

Every company-owned row has a `company` foreign key. A request names its company in the
`X-Company-ID` header, which is only accepted if the user has an active membership there.
Querysets are filtered in one base viewset, and `CompanyRelatedField` applies the same filter to
ids sent in request bodies, which is where multi-tenant leaks usually happen.

**Cost:** one forgotten filter in new code leaks data. A schema per company isolates better but
makes migrations and reporting harder. PostgreSQL row-level security would be a good second layer.

## Django and DRF rather than FastAPI

Most of this system is relational business logic: roles, money, migrations, admin. The slow AI
calls run in Celery, so async request handling would not buy much.

**Cost:** heavier than needed if the product were mostly a thin, streaming AI endpoint.

## The AI is untrusted input

- The extractor returns data matching a Pydantic schema, or it is rejected. An LLM gets one chance
  to repair invalid output.
- It never sees or sets prices. SKUs it returns are looked up, never assumed to exist.
- Deterministic checks compare the result with the transcript.
- The transcript is data. The model has no tools, so an instruction hidden in a note can at worst
  change a report that a person then reviews.
- If the provider is down, the task retries with backoff, then falls back to rules and says so.

The `apps/voice/ai` package imports no Django, so it can be tested alone or moved to a separate
service.

**Cost:** review takes a person's time. Auto-approving clean reports would need much better
measured accuracy than exists today.

## Background work

The task is queued with `transaction.on_commit`, so a worker never looks for a row that is not
committed. It is safe to run twice (one report per note, enforced by the database). `acks_late`
means a crashed worker's job is redelivered. Network calls happen outside database transactions.

**Cost:** a task can be redelivered and pay for the same model call twice.

## Money

- `Decimal` everywhere, rounded half up per line.
- Tax rate, currency and prices are copied onto the invoice when it is issued.
- The invoice number comes from a counter row updated in the same transaction, so a rollback
  returns the number.
- A partial unique index allows one non-void invoice per report, even if application code is wrong.

**Cost:** the counter serialises invoice creation within one company. That is fine at this volume.

Only currencies with zero or two decimal places are handled.

## Payments

The webhook is verified with HMAC over the raw body and a timestamp, to stop forgery and replay.
The event id is stored in the same transaction as its effect, so a duplicate is ignored and a
failed one is retried. An amount that does not match the invoice is held for review instead of
marking the invoice paid. The provider call uses an idempotency key.

## Lock order

Synced records take a per-company counter lock when saved. Code that also locks a record takes
the company lock first (`Company.lock`), so two requests cannot deadlock each other.

**Cost:** writes within one company are serialised.
