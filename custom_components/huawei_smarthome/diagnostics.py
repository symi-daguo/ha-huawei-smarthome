"""Diagnostics support for the Huawei SmartHome integration.

Purpose: let a user export exactly which remote devices are covered, which are
not, and why. That report is the input for adding new product adapters, so it
must stay small, stable and free of anything sensitive.

Never exported: account name, passwords, service/oauth/HMS tokens, ``pushtmid``,
raw device or home identifiers, raw Product Profiles.
"""

from __future__ import annotations

from collections import Counter
import hashlib
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_ACCOUNT, DOMAIN

MAX_DEVICES = 2000


def _digest(value: Any, length: int = 12) -> str | None:
    """Return a short stable digest so rows can be correlated without leaking."""

    if not isinstance(value, str) or not value:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def _entities(context: Any) -> list[str]:
    """Return the entity keys one device currently exposes."""

    if context is None:
        return []
    try:
        specs = context.entity_specs
    except Exception:  # noqa: BLE001 - an adapter bug must not break diagnostics
        return ["<adapter-error>"]
    return sorted(f"{spec.platform}.{spec.key}" for spec in specs)


def _device_row(client: Any, key: tuple[str, str], descriptor: Any) -> dict[str, Any]:
    """Describe one remote device and its local coverage."""

    context = client.protocol_devices.get(key)
    adapter = getattr(context, "adapter", None) if context is not None else None
    prod_id = descriptor.prod_id if isinstance(descriptor.prod_id, str) else None
    profile_key = prod_id.strip().casefold() if prod_id else None
    return {
        "device_id": _digest(descriptor.dev_id),
        "home_id": _digest(descriptor.home_id, 8),
        "name": descriptor.name,
        "prod_id": prod_id,
        "device_type_id": descriptor.device_type_id,
        "node_type": descriptor.node_type,
        "model": descriptor.model,
        "manufacturer": descriptor.manufacturer,
        "firmware_version": descriptor.firmware_version,
        "online": descriptor.online,
        "service_ids": sorted(descriptor.service_states),
        "adapter": "matched" if adapter is not None else "missing",
        "profile_cached": bool(
            profile_key and profile_key in client.profiles
        ),
        "entities": _entities(context),
    }


def _coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize how much of this account is actually supported."""

    matched = [row for row in rows if row["adapter"] == "matched"]
    missing = [row for row in rows if row["adapter"] == "missing"]
    entity_count = sum(len(row["entities"]) for row in matched)
    missing_without_profile = [
        row for row in missing if not row["profile_cached"]
    ]
    return {
        "devices_total": len(rows),
        "devices_matched": len(matched),
        "devices_missing_adapter": len(missing),
        "entities_created": entity_count,
        "missing_without_cached_profile": len(missing_without_profile),
        "missing_by_prod_id": dict(
            Counter(
                row["prod_id"]
                for row in missing
                if isinstance(row["prod_id"], str)
            ).most_common()
        ),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> dict[str, Any]:
    """Return a coverage report for every device of this account."""

    del hass
    client = getattr(entry, "runtime_data", None)
    if client is None:
        return {
            "domain": DOMAIN,
            "status": "not_loaded",
            "hint": "集成尚未加载，请先完成配置或查看日志",
        }

    descriptors = client.devices
    keys = sorted(descriptors)
    truncated = len(keys) > MAX_DEVICES
    rows = [
        _device_row(client, key, descriptors[key])
        for key in keys[:MAX_DEVICES]
    ]

    state = client.state
    return {
        "domain": DOMAIN,
        "entry": {
            "version": entry.version,
            "account": _digest(entry.data.get(CONF_ACCOUNT), 8),
            "selected_homes": len(client.selected_home_ids or ()),
        },
        "connection": {
            "state": str(state.connection),
            "revision": state.revision,
            "last_success_at": (
                state.last_success_at.isoformat()
                if state.last_success_at
                else None
            ),
            "last_snapshot_at": (
                state.last_snapshot_at.isoformat()
                if state.last_snapshot_at
                else None
            ),
            "last_error": state.last_error,
        },
        "homes": [
            {"home_id": _digest(home.home_id, 8), "name": home.name}
            for home in client.homes.values()
        ],
        "coverage": _coverage(rows),
        "profiles_cached": sorted(client.profiles),
        "excluded_devices": len(client.excluded_device_ids),
        "devices_truncated": truncated,
        "devices": rows,
    }
