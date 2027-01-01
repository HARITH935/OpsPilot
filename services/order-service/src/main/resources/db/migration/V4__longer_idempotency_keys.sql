-- Idempotency-Key, part 3: up to 128 characters (100 before), as the shop's contract says.
-- A longer VARCHAR is only a new number in Postgres' catalogue: no row is rewritten, and the previous release of the
-- service goes on working with it. So this is safe while old and new pods run side by side, and after a rollback.
ALTER TABLE orders ALTER COLUMN idempotency_key TYPE VARCHAR(128);
