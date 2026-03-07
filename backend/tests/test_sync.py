import os
from dotenv import load_dotenv
load_dotenv()

from app.services.sync_service import run_sync

# First sync (should be full)
result = run_sync("test_user", force_full=True)
print(f"First sync: {result}")

# Second sync (should be incremental)
result2 = run_sync("test_user", force_full=False)
print(f"Second sync: {result2}")
assert result2["is_incremental"] == True
print("Incremental sync working!")
