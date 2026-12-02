"""Constants for the Samsung E-Paper (EMDX) integration."""
from __future__ import annotations

DOMAIN = "emdx"
MANUFACTURER = "Samsung"

CONF_PIN = "pin"
CONF_MAC = "mac"
CONF_SERIAL = "serial"
CONF_TOKEN = "token"
CONF_BASE_URL = "base_url"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_AUTO_WAKE = "auto_wake"

DEFAULT_SCAN_INTERVAL = 10  # minutes
DEFAULT_AUTO_WAKE = True

# Panel resolution (landscape). Portrait is the transpose.
PANEL_LONG = 2560
PANEL_SHORT = 1440

# Constant used by every working client in the manifest; meaning unknown.
MANIFEST_DURATION = 91326
EPD_FILE_PATH = "/home/owner/content/Downloads/vxtplayer/epaper/mobile/contents/"
PROGRAM_ID = "com.samsung.ios.ePaper"

# How many pushed images to keep on disk (the panel can fetch late after a long sleep).
KEEP_IMAGES = 3

SLEEP_OPTIONS = {"never": 0, "5_min": 5, "10_min": 10, "20_min": 20, "30_min": 30, "60_min": 60,
                 "2_hours": 120, "4_hours": 240, "8_hours": 480}

FIT_MODES = ["contain", "cover", "stretch"]
COLOR_MODES = ["panel", "grayscale", "six_color"]

# Built-in calendar page (panel options)
CONF_CAL_ENABLED = "calendar_enabled"
CONF_CALENDARS = "calendars"
CONF_PRIVATE_CALENDARS = "private_calendars"
CONF_HOLIDAY_CALENDAR = "holiday_calendar"
CONF_VIEW = "view"
CONF_CAL_HOURS = "calendar_hours"
CONF_PRIVATE_WORDS = "private_words"
DEFAULT_CAL_HOURS = 6
# Titles containing these words show as "Appt" (editable in the panel's options).
DEFAULT_PRIVATE_WORDS = (
    "doctor, dr., doc, dentist, orthodontist, dermatology, therapy, therapist, counseling, clinic, "
    "hospital, medical, surgery, checkup, physical, eye exam, appointment, appt, vet"
)
