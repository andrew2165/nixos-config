"""Load the account at runtime so Docker image metadata contains no password."""

import os
from pathlib import Path

from anki.syncserver import run_sync_server

password = Path("/run/secrets/anki-password").read_text().rstrip("\r\n")
if len(password) < 20 or "\n" in password or "\r" in password:
    raise SystemExit("Expected one Anki password of at least 20 characters")

# Anki selects the existing collection directory by username.
os.environ["SYNC_USER1"] = f"admin:{password}"
run_sync_server()
