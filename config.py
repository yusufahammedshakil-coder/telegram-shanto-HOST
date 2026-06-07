# config.py — TachZone Hosting Pro v2

import os

BOT_TOKEN     = os.environ.get("BOT_TOKEN", "8369483375:AAE3pRU0Pc1XDbDImiH250uKfV_cQmVDp2c")
ADMIN_ID      = int(os.environ.get("ADMIN_ID", "1225329171"))

if not BOT_TOKEN:
    raise RuntimeError("❌ BOT_TOKEN environment variable সেট করো!")
if not ADMIN_ID:
    raise RuntimeError("❌ ADMIN_ID environment variable সেট করো!")

# Railway Volume mount path — /data ফোল্ডারে সব persistent data রাখো
DATA_DIR      = os.environ.get("DATA_DIR", "/data")
BASE_DIR      = os.path.join(DATA_DIR, "users")
DB_FILE       = os.path.join(DATA_DIR, "tzpro.db")

UPDATES_URL   = "https://t.me/yousufinternationaltricks"
CONTACT_URL   = "https://t.me/bdshantoips"

# bKash/Nagad Payment Info
BKASH_NUM     = os.environ.get("BKASH_NUM", "01311055525")
NAGAD_NUM     = os.environ.get("NAGAD_NUM", "01311055525")

# Referral bonus (দিন)
REFERRAL_DAYS = 3

# Auto-restart
MAX_CRASH     = 3

# Plans: key -> (name, max_bots, days, price_bdt)
PLANS = {
    "trial":   {"name": "🆓 Free Trial", "bots": 1,  "days": 3,  "price": 0},
    "basic":   {"name": "🥉 Basic",      "bots": 2,  "days": 30, "price": 150},
    "premium": {"name": "🥈 Premium",    "bots": 5,  "days": 30, "price": 300},
    "vip":     {"name": "🥇 VIP",        "bots": 10, "days": 30, "price": 500},
}
