import os
from dotenv import load_dotenv
load_dotenv()

from app.services.garmin.client import GarminConnectClient
from app.services.garmin.extractor import GarminDataExtractor
from app.services.garmin.models import ExtractionConfig
from app.services.supabase_loader import load_to_supabase

gc = GarminConnectClient()
gc.connect(os.environ["GARMIN_EMAIL"], os.environ["GARMIN_PASSWORD"])

extractor = GarminDataExtractor(gc)
config = ExtractionConfig(activities_range=7, include_metrics=False)
data = extractor.extract_data(config)

print(f"Activities found: {len(data.recent_activities or [])}")

run_id = load_to_supabase(
    garmin_data=data,
    user_id="test_user",
    athlete_email=os.environ["GARMIN_EMAIL"],
    extraction_config=config,
    is_incremental=False,
)
print(f"Loaded run: {run_id}")
