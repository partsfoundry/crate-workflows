- `helpers/counted_claims.py` reads counted-claim marker names that contain underscores, such as
  `system_calls`, so the gate checks their numbers instead of skipping them (#524).
