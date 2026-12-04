# Quality scale plan: reaching Platinum

Branch `quality-scale`. Every `todo` in `custom_components/surplife_ble/quality_scale.yaml` is
resolved here, in tier order. Each rule lands as its own small commit with tests.

## Ground rules

- An exemption stays only if the rule page's Exceptions section covers it. The yaml comment
  quotes that sentence word for word. If no sentence fits, the rule is implemented.
- Two test suites:
  - `tests/` (fake Home Assistant, Python 3.12) stays as it is.
  - `tests_ha/` is new. It runs on real Home Assistant through
    `pytest-homeassistant-custom-component`, in `.venv-ha` on Python 3.13. It covers the
    config flow, setup, diagnostics, repairs and reconfigure.
- Coverage is measured across both suites together, and every module must reach at least
  95%. Order: `__init__`, `diagnostics`, `core/scanner`, `config_flow`, then the rest.
- Local gates before every push:
  - `ruff`
  - `pytest tests`
  - `pytest tests_ha`
  - `mypy --strict`
  - `hassfest`, run from a shallow clone of home-assistant/core at the tag matching `.venv-ha`
  - `pylint`, with core's `pylint/plugins`
- CI copies the layout used in ha-bougerv-mppt:
  - `tests.yml` runs both suites, coverage and mypy.
  - `validate.yml` runs hassfest and the HACS action.
- Nothing is pushed, tagged or released without the user's approval.

## Bronze

| Rule | Change |
|---|---|
| action-setup | Move the nine light actions from `light.async_setup_entry` to `async_setup` in `__init__.py`, using `service.async_register_platform_entity_service`. |
| common-modules | Add `entity.py` with a `SurplifeEntity(CoordinatorEntity)` base that owns `has_entity_name`, `DeviceInfo` and the unique ID prefix. Every platform inherits from it. |
| config-flow-test-coverage | `tests_ha/test_config_flow.py` covers user, manual, bluetooth, reconfigure and options. It includes the aborts (already configured, unique ID mismatch) and each error, each with recovery to CREATE_ENTRY. |
| docs-removal-instructions | Add a README "Removing the integration" section: delete the entry, then optionally remove it from HACS. Saved effects are deleted with the entry. |
| test-before-configure | A discovered light is connected to with `_validate_device` before the entry is created, the same as manual entry. |
| test-before-setup | `async_setup_entry` raises `ConfigEntryNotReady` when there is no connectable route to the light. It also opens a repair issue (see Gold). |
| runtime-data (typed) | Add `type SurplifeConfigEntry = ConfigEntry[SurplifeRuntimeData]` and use it everywhere. `requires-python` becomes `>=3.12` (Home Assistant itself needs 3.13). |

## Silver

| Rule | Change |
|---|---|
| action-exceptions | Raise `ServiceValidationError` for bad input: the light can't do that, an unknown effect, a missing saved effect, a bad file. Raise `HomeAssistantError` only for device and communication failures. |
| docs-installation-parameters | Document the Address and Name fields in the README Setup section. |
| parallel-updates | `PARALLEL_UPDATES = 1` on light, number and media_player, because every command goes over one BLE link. `PARALLEL_UPDATES = 0` on image, which is read-only and served by the coordinator. |
| test-coverage | Done. Combined suites at 95% or more per module (98.6% overall), enforced in CI by `scripts/check_coverage.py 95`. |

## Gold

| Rule | Change |
|---|---|
| diagnostics (hardening) | Run `async_redact_data` over the address, title and unique ID. The tests assert the MAC never appears. |
| discovery-update-info | Implement it. The exception covers only devices that "can't be discovered", and these lights can be. If the bluetooth step finds a configured entry, it hands the new `BLEDevice` to the coordinator, reloads an entry stuck in setup retry, and then aborts `already_configured`. |
| dynamic-devices | Mark done. Segment light entities are added at runtime once the lamp reports segment support, and the curtain entities are added once the codec resolves. |
| entity-category | Animation speed becomes `EntityCategory.CONFIG`. Screen preview becomes `EntityCategory.DIAGNOSTIC`. |
| entity-device-class | Mark done with a reason per entity. Light and image have no device classes. No `NumberDeviceClass` fits a unitless 1–100 speed. No `MediaPlayerDeviceClass` (tv, speaker, receiver) fits an LED curtain. No `EventDeviceClass` (button, doorbell, motion) fits the External change event. |
| entity-disabled-by-default | Done, as the user decided: segment lights start disabled on new lights (effects and scenes don't need them). Existing installs keep their registry setting. The README says how to enable them. |
| docs-triggers, docs-conditions | Implemented rather than exempted, at the user's request. `device_trigger.py`: `effect_changed` (optional target effect) and `external_turned_on`, `external_turned_off`, `external_changed` for changes made at the light, by a remote or by the app. `device_condition.py`: `effect_is`. An `event` entity, External change, records the same changes. Pushed state fires all three external types; a poll that finds the power flipped fires on/off. HA's built-in light and media_player triggers aren't duplicated. README section "Automation triggers and conditions". |
| entity-translations | Screen, Screen preview and Animation speed get `translation_key`s in `strings.json`. |
| exception-translations | Every raise uses `translation_domain=DOMAIN, translation_key=…`, with an `exceptions` section in `strings.json`. |
| icon-translations | Add `icons.json` for the services, segment lights, Screen, Screen preview and Animation speed. |
| reconfiguration-flow | Add `async_step_reconfigure` to change the address of a replaced lamp, and the name. The new address must not belong to another entry, otherwise it aborts `already_configured`. Entity unique IDs and the device identifier are migrated to the new address, so entity IDs and history survive. Connection mode and idle settings stay in the options flow. |
| repair-issues | Implement it. Every issue is non-fixable, carries a docs link and clears itself once the cause goes away:<ul><li>`no_connectable_route`: the light is heard, but only by a passive scanner.</li><li>`no_connectable_scanner`: Home Assistant has no connectable adapter or proxy at all.</li><li>`out_of_connection_slots`: `BleakOutOfConnectionSlotsError` while connecting.</li><li>`unsupported_product`: the advertisement gives a product ID or firmware that `products.py` doesn't know.</li></ul> |
| stale-devices | Implement `async_remove_config_entry_device`. It returns True for any device of the entry that doesn't carry the current address, such as one left behind by an older address or version. It refuses the light's own device. |

## Platinum

| Rule | Change |
|---|---|
| async-dependency | Already done (bleak and bleak-retry-connector, asyncio throughout). |
| inject-websession | Already done. The URL fetch in `animation.py` uses `async_get_clientsession(hass)`. A test asserts that the session comes from HA. |
| strict-typing | Done. Fixed the 52 `mypy --strict` errors; `[tool.mypy]` in `pyproject.toml` is strict with `warn_unreachable`, plus an override allowing Home Assistant's implicit re-exports so imports come from the component root (pylint `hass-component-root-import`). CI runs mypy. |

## Exemptions that stay

| Rule | Quoted exception |
|---|---|
| reauthentication-flow | "If the integration doesn't require any form of authentication, this rule doesn't apply." |

Every other exemption in the first assessment was dropped and is implemented above.
