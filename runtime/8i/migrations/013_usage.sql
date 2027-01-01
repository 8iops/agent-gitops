-- The last subscription usage that a hosted agent reported about itself: percentages,
-- reset times and an opaque account group. NULL means that it never reported any.
-- The runtime's existing grants on hive_presence cover the column.
BEGIN;
ALTER TABLE eighti.hive_presence ADD COLUMN IF NOT EXISTS usage jsonb
  CHECK (jsonb_typeof(usage)='object');
COMMIT;
