from __future__ import annotations
import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}

FAMGATEWAY_API_KEY = os.getenv("FAMGATEWAY_API_KEY", "")
FAMGATEWAY_BASE_URL = os.getenv("FAMGATEWAY_BASE_URL", "https://famgateway.in").rstrip("/")

MIN_AMOUNT = int(os.getenv("MIN_AMOUNT", "1"))
MAX_AMOUNT = int(os.getenv("MAX_AMOUNT", "9999"))

PRESETS = [50, 100, 200, 500, 1000, 2000, 5000, 9999]
ORDER_TTL = 5 * 60 + 30     # FamGateway orders expire in 5 minutes; small buffer
POLL_INTERVAL = 4           # docs: poll every 3-5 seconds, never faster than 3
DB_PATH = os.getenv("DB_PATH", "wallet.db")
