"""Constants for the ER307UWB integration (shared with the bridge agent)."""

DOMAIN = "er307uwb"

# --- connection to the bridge agent ------------------------------------------
CONF_TOKEN = "token"
CONF_BRIDGE_ID = "bridge_id"
DEFAULT_PORT = 8765
ZEROCONF_TYPE = "_er307bridge._tcp.local."
WS_PATH = "/ws"
BRIDGE_PROTOCOL_VERSION = 1

# --- measurement detection (applied by the bridge's ER307Core) ---------------
CONF_AUTO_STABLE = "auto_stable"
CONF_STABLE_SECONDS = "stable_seconds"
CONF_MIN_LENGTH = "min_length_cm"
CONF_MIN_CHANGE = "min_change_cm"

DEFAULT_AUTO_STABLE = False  # only the Confirm button on the tape records
DEFAULT_STABLE_SECONDS = 3.0
DEFAULT_MIN_LENGTH = 5.0
DEFAULT_MIN_CHANGE = 0.5

# --- guided body-part session -------------------------------------------------
CONF_PARTS = "parts"
CONF_SESSION_TIMEOUT = "session_timeout_min"
DEFAULT_SESSION_TIMEOUT = 3  # minutes without activity before the session ends

BODY_PARTS = [
    "neck",
    "shoulders",
    "chest",
    "waist",
    "hips",
    "left_upper_arm",
    "left_forearm",
    "right_upper_arm",
    "right_forearm",
    "left_thigh",
    "left_calf",
    "right_thigh",
    "right_calf",
]
DEFAULT_PARTS = list(BODY_PARTS)

EVENT_MEASUREMENT = f"{DOMAIN}_measurement"
