"""Constants for the Surplife BLE integration."""

from datetime import timedelta

DOMAIN = "surplife_ble"
PLATFORMS = ["light"]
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
