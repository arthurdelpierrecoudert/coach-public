import os
from dotenv import load_dotenv
load_dotenv()

from app.services.garmin.client import GarminConnectClient

client = GarminConnectClient()
client.connect(os.environ["GARMIN_EMAIL"], os.environ["GARMIN_PASSWORD"])
name = client.client.get_full_name()
print(f"Connected as: {name}")
