# Offline sync

For a mobile client that keeps a local copy of customers, price items and jobs.

## Pull

```
GET /api/sync/changes/?since=0&limit=200
```

```json
{
  "customers": [],
  "price_items": [],
  "jobs": [],
  "removed": {"customers": [], "price_items": [], "jobs": []},
  "next_since": 42,
  "has_more": false
}
```

Store `next_since` and send it next time. Repeat while `has_more` is true. Delete local records
listed in `removed`: they were deleted, or a job was reassigned to someone else.

All tables share one counter per company, so a single number resumes all of them. The counter row
stays locked until the writing transaction commits, so versions become visible in order. Each pull
first reads the current counter and ignores anything newer, so a write that lands between two of
its queries is picked up next time instead of being skipped.

## Push

```
POST /api/sync/push/
```

```json
{
  "operations": [
    {
      "op_id": "6f1f4b0e-8a8e-4c4a-9a36-2f0d0a1c9b11",
      "entity": "job",
      "action": "update",
      "id": "b3c0f7a2-51c3-4a53-8a2d-0f4f2f7a9d10",
      "base_version": 41,
      "data": {"status": "completed"}
    }
  ]
}
```

| Result | Meaning | Client should |
|---|---|---|
| `applied` | Written | Replace the local copy with `record` |
| `conflict` | The record changed since `base_version` | Show both and let the person choose |
| `rejected` | Not allowed or invalid | Show `errors` and drop the operation |

- Generate `op_id` once, when the person makes the change. Resending it returns the stored result
  and writes nothing, so it is always safe to retry.
- Generate `id` on the device for new records.
- Operations run in order, each in its own transaction.

Voice notes upload through `POST /api/voice-notes/`. Send your own `id` there for the same
retry safety.

## Live updates

`POST /api/realtime/ticket/`, then connect to `/ws/events/?ticket=...` within a minute. Events
carry ids only; fetch the data over REST. Events are not replayed, so pull changes after
reconnecting.
