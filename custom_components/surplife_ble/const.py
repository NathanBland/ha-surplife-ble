"""Constants for the Surplife BLE integration."""

from datetime import timedelta

DOMAIN = "surplife_ble"
# The media_player, image and number platforms add entities only for curtains.
PLATFORMS = ["event", "image", "light", "media_player", "number"]

# Fired on the bus when a light changes without Home Assistant asking: its
# button, a remote or the Surplife app. Data: device_id and type (EXTERNAL_TYPES).
EVENT_EXTERNAL_CHANGE = f"{DOMAIN}_external_change"
EXTERNAL_TURNED_ON = "turned_on"
EXTERNAL_TURNED_OFF = "turned_off"
EXTERNAL_CHANGED = "changed"
EXTERNAL_TYPES = (EXTERNAL_TURNED_ON, EXTERNAL_TURNED_OFF, EXTERNAL_CHANGED)
UPDATE_INTERVAL = timedelta(seconds=15)

CONF_DISCONNECT_DELAY = "disconnect_delay"
DEFAULT_DISCONNECT_DELAY = 30
MIN_DISCONNECT_DELAY = 0
MAX_DISCONNECT_DELAY = 3600

# In on-demand mode, connect this often (minutes) to read the lamp's state even
# when nobody sends a command. 0 turns the idle poll off.
CONF_IDLE_POLL_INTERVAL = "idle_poll_interval"
DEFAULT_IDLE_POLL_INTERVAL = 5
MIN_IDLE_POLL_INTERVAL = 0
MAX_IDLE_POLL_INTERVAL = 1440

# Option of the config entry: the light's channel swap, for lights wired GRB (or with
# green/blue or red/blue swapped) whose controller assumes RGB. See core/protocol.py.
CONF_COLOR_SWAP = "color_swap"
DEFAULT_COLOR_SWAP = "none"

# Options of the config entry: color calibration for curtains (see core/calibration.py).
# The defaults are the identity.
CONF_RED_GAIN = "red_gain"
CONF_GREEN_GAIN = "green_gain"
CONF_BLUE_GAIN = "blue_gain"
CONF_GAMMA = "gamma"
CALIBRATION_OPTIONS = (CONF_RED_GAIN, CONF_GREEN_GAIN, CONF_BLUE_GAIN, CONF_GAMMA)

# Options of the config entry: how a curtain is hung. The controller box can be on the
# left or the right of the picture, and the curtain may hang upside down. Used as the
# default for every image upload.
CONF_CONTROLLER_SIDE = "controller_side"
CONF_FLIP = "flip"
ORIENTATION_OPTIONS = (CONF_CONTROLLER_SIDE, CONF_FLIP)
