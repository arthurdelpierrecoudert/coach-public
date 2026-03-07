import os
from datetime import date, timedelta
from dotenv import load_dotenv
load_dotenv()

from app.services.garmin.client import GarminConnectClient
from app.services.garmin.extractor import GarminDataExtractor
from app.services.garmin.models import ExtractionConfig

gc = GarminConnectClient()
gc.connect(os.environ["GARMIN_EMAIL"], os.environ["GARMIN_PASSWORD"])

extractor = GarminDataExtractor(gc)
config = ExtractionConfig(activities_range=7, include_metrics=False)
data = extractor.extract_data(config)

print(f"User profile: {data.user_profile}")
print(f"Daily stats: {data.daily_stats}")
print(f"Activities found: {len(data.recent_activities or [])}")
if data.recent_activities:
    a = data.recent_activities[0]
    print(f"  First activity: {a.activity_name} ({a.activity_type})")
    print(f"  Distance: {a.summary.distance if a.summary else 'N/A'}m")
    print(f"  Duration: {a.summary.duration if a.summary else 'N/A'}s")
    print(f"  Laps: {len(a.laps or [])} laps")
