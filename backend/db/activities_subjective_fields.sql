-- Add subjective, user-entered activity context fields (feel + perceived effort).
-- These are intended for running-family activities only (enforced at API level).
--
-- feel: 1..5  (1=very weak, 5=very strong)
-- perceived_effort: 1..10  (1=none, 10=max)
-- subjective_source: 'user' | 'garmin'  (Garmin is source-of-truth if present)
-- subjective_updated_at: last update timestamp

ALTER TABLE public.activities
  ADD COLUMN IF NOT EXISTS feel INTEGER,
  ADD COLUMN IF NOT EXISTS perceived_effort INTEGER,
  ADD COLUMN IF NOT EXISTS subjective_source TEXT,
  ADD COLUMN IF NOT EXISTS subjective_updated_at TIMESTAMPTZ;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'activities_feel_range'
  ) THEN
    ALTER TABLE public.activities
      ADD CONSTRAINT activities_feel_range
      CHECK (feel IS NULL OR (feel >= 1 AND feel <= 5));
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'activities_perceived_effort_range'
  ) THEN
    ALTER TABLE public.activities
      ADD CONSTRAINT activities_perceived_effort_range
      CHECK (perceived_effort IS NULL OR (perceived_effort >= 1 AND perceived_effort <= 10));
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'activities_subjective_source_allowed'
  ) THEN
    ALTER TABLE public.activities
      ADD CONSTRAINT activities_subjective_source_allowed
      CHECK (
        subjective_source IS NULL OR subjective_source IN ('user', 'garmin')
      );
  END IF;
END $$;

