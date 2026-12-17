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

# Pictures to pick from on the device page live in this media folder.
PICTURE_FOLDER = "Unsung"
PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")

# Calendar pages (added with "Add calendar" on the integration's page)
SUBENTRY_CALENDAR = "calendar"
CONF_CALENDARS = "calendars"
CONF_HOLIDAY_CALENDAR = "holiday_calendar"
CONF_PRIVATE_CALENDARS = "private_calendars"
CONF_VIEW = "view"
CONF_HOURS = "hours"
CONF_COLORS = "colors"
CONF_HOLIDAY_COLOR = "holiday_color"
CONF_DOT_CALENDARS = "dot_calendars"
CONF_DOT_COLORS = "dot_colors"
CONF_WEATHER = "weather"
CONF_TODO_LISTS = "todo_lists"
CONF_FONT = "font"
CONF_TEXT_SIZE = "text_size"
CONF_LETTER_SPACING = "letter_spacing"
CONF_MONTH_ORDER = "month_order"
MONTH_ORDERS = ["this_month_first", "this_month_last"]
DEFAULT_HOURS = 6
DEFAULT_VIEW = "three_months"
DEFAULT_HOLIDAY_COLOR = "red_outline"
