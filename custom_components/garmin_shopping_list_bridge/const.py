"""Constants for the Garmin shopping list bridge."""

DOMAIN = "garmin_shopping_list_bridge"
NAME = "garmin-shopping-list-bridge"
API_PREFIX = f"/api/{DOMAIN}/v1"
MIN_HA_VERSION = "2025.1.0"
CREDENTIAL_LIFETIME = 365 * 24 * 60 * 60
MAX_RECEIPTS = 2000
MAX_BODY_BYTES = 2048
MAX_RESPONSE_BYTES = 20000
MAX_ITEMS = 100
MAX_UID = 128
MAX_SUMMARY = 256
MAX_OPERATION_ID = 128
