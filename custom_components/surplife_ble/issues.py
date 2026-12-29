"""Repair issues for problems the user fixes outside this integration.

None of them has a fix flow: each one names the cause, points to the README,
and is deleted as soon as the cause is gone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

TROUBLESHOOTING_URL = "https://github.com/NathanBland/ha-surplife-ble#troubleshooting"

# Home Assistant has no adapter or proxy that can connect.
NO_CONNECTABLE_SCANNER = "no_connectable_scanner"
# The light is heard, but only by passive scanners.
NO_CONNECTABLE_ROUTE = "no_connectable_route"
# Every adapter or proxy in reach has all its connection slots in use.
OUT_OF_CONNECTION_SLOTS = "out_of_connection_slots"
# The light advertises a product ID the app's catalog doesn't have.
UNSUPPORTED_PRODUCT = "unsupported_product"
# A Matrix panel's firmware stopped answering after repeated connection attempts.
MATRIX_RECONNECT_STOPPED = "matrix_reconnect_stopped"

ISSUES = (
    NO_CONNECTABLE_SCANNER,
    NO_CONNECTABLE_ROUTE,
    OUT_OF_CONNECTION_SLOTS,
    UNSUPPORTED_PRODUCT,
    MATRIX_RECONNECT_STOPPED,
)
_ROUTE_ISSUES = (NO_CONNECTABLE_SCANNER, NO_CONNECTABLE_ROUTE)


def issue_id(key: str, entry: ConfigEntry) -> str:
    """One issue of each kind per light."""
    return f"{key}_{entry.entry_id}"


def async_set_issue(
    hass: HomeAssistant, entry: ConfigEntry, key: str, active: bool, **placeholders: str
) -> None:
    """Raise the issue while ``active``, and delete it otherwise."""
    if not active:
        ir.async_delete_issue(hass, DOMAIN, issue_id(key, entry))
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id(key, entry),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        learn_more_url=TROUBLESHOOTING_URL,
        translation_key=key,
        translation_placeholders={"name": entry.title, **placeholders},
    )


def async_set_route_issue(hass: HomeAssistant, entry: ConfigEntry, key: str | None) -> None:
    """Show the route problem ``key``, or none, and clear the other one."""
    for route_issue in _ROUTE_ISSUES:
        async_set_issue(hass, entry, route_issue, route_issue == key)


def async_delete_issues(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete every issue of a light that was removed."""
    for key in ISSUES:
        ir.async_delete_issue(hass, DOMAIN, issue_id(key, entry))
