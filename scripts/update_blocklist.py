"""Download the latest adult-site list now (the service also does this weekly)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lcf import blocklist  # noqa: E402

print(f"Updated: {blocklist.update_from_url():,} domains")
