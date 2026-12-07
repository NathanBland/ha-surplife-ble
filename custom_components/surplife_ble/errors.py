"""Errors raised to Home Assistant, with translations.

Bad input (an effect the light can't play, an unknown name, a bad file) is a
``ServiceValidationError``. A light that doesn't answer, or a Bluetooth link that
fails, is a ``HomeAssistantError``. The English message is kept as the error's
text for logs and tests; the frontend shows the translation.
"""

from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import DOMAIN


def invalid(key: str, message: str, **placeholders: object) -> ServiceValidationError:
    """A request this light can't carry out as asked."""
    return ServiceValidationError(
        message,
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders={name: str(value) for name, value in placeholders.items()},
    )


def failed(err: BaseException) -> HomeAssistantError:
    """The light or its Bluetooth link failed."""
    return HomeAssistantError(
        str(err),
        translation_domain=DOMAIN,
        translation_key="command_failed",
        translation_placeholders={"error": str(err)},
    )


def command_error(err: BaseException) -> HomeAssistantError:
    """Sort an error from the library: a ValueError is bad input, the rest a failure."""
    if isinstance(err, ValueError):
        return invalid("invalid_request", str(err), error=err)
    return failed(err)


def locked(err: BaseException) -> HomeAssistantError:
    """The light reported a state the integration doesn't recognize."""
    return HomeAssistantError(
        str(err),
        translation_domain=DOMAIN,
        translation_key="control_locked",
    )
