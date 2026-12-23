"""User-contributed protocol for Huawei product 203I (鸿雁智能插座 IHC8301C).

设备类型: 智能插座 (Socket), 鸿雁 HONYAR IHC8301C
核心服务:
   switch.on       bool RW (1=开, 0=关)   继电器开关
   backlight.on    bool RW                指示灯
   switchLock.on   bool RW                童锁
   protect.status  enum RW                开关记忆: 0=默认关闭, 1=保持断电前状态
   delay           倒计时 (复杂对象, 暂不处理)

说明:
   协议里【没有 power / consumption 功率、电量计量服务】，无法统计用电。

本适配器暴露:
   1. switch 开关
   2. switch 指示灯
   3. switch 童锁
   4. select 开关记忆（断电记忆）
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

_PROTECT_OPTIONS = ["默认关闭", "保持断电前状态"]
_PROTECT_TO_VAL = {name: i for i, name in enumerate(_PROTECT_OPTIONS)}


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value.casefold() in {"1", "true", "on"}:
            return True
        if value.casefold() in {"0", "false", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return None


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, str):
        try:
            return int(round(float(value.strip())))
        except (TypeError, ValueError):
            return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


async def _turn_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


async def _backlight_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("backlight", {"on": 1})


async def _backlight_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("backlight", {"on": 0})


async def _lock_on(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switchLock", {"on": 1})


async def _lock_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switchLock", {"on": 0})


async def _set_protect(context: DeviceContext, data: Mapping[str, Any]) -> None:
    val = _PROTECT_TO_VAL.get(str(data.get("option")))
    if val is None:
        raise ValueError(f"unsupported option: {data.get('option')}")
    await context.async_send_service("protect", {"status": val})


class Product203IAdapter:
    """203I 鸿雁智能插座适配器：开关 + 指示灯 + 童锁 + 开关记忆。"""

    prod_id = "203I"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None or not context.has_service("switch"):
            return ()

        def switch_state(device: DeviceContext) -> Mapping[str, Any]:
            return {"is_on": _as_bool(device.value("switch", "on"))}

        def backlight_state(device: DeviceContext) -> Mapping[str, Any]:
            return {"is_on": _as_bool(device.value("backlight", "on"))}

        def lock_state(device: DeviceContext) -> Mapping[str, Any]:
            return {"is_on": _as_bool(device.value("switchLock", "on"))}

        def protect_state(device: DeviceContext) -> Mapping[str, Any]:
            status = _as_int(device.value("protect", "status"))
            return {
                "current_option": _PROTECT_OPTIONS[status]
                if status is not None and 0 <= status < len(_PROTECT_OPTIONS)
                else _PROTECT_OPTIONS[0]
            }

        specs: list[EntitySpec] = [
            EntitySpec(
                platform="switch",
                key="switch",
                name=None,
                state=switch_state,
                actions={"turn_on": _turn_on, "turn_off": _turn_off},
            )
        ]

        if context.has_service("backlight"):
            specs.append(
                EntitySpec(
                    platform="switch",
                    key="backlight",
                    name="指示灯",
                    state=backlight_state,
                    actions={"turn_on": _backlight_on, "turn_off": _backlight_off},
                )
            )

        if context.has_service("switchLock"):
            specs.append(
                EntitySpec(
                    platform="switch",
                    key="switch_lock",
                    name="童锁",
                    state=lock_state,
                    actions={"turn_on": _lock_on, "turn_off": _lock_off},
                )
            )

        if context.has_service("protect"):
            specs.append(
                EntitySpec(
                    platform="select",
                    key="protect",
                    name="开关记忆",
                    state=protect_state,
                    metadata={"options": _PROTECT_OPTIONS},
                    actions={"select_option": _set_protect},
                )
            )

        return tuple(specs)


ADAPTER = Product203IAdapter()
