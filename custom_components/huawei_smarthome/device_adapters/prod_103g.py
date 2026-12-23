"""User-contributed protocol for Huawei product 103G (生迪 Wi-Fi 智能球泡灯 W11-C21).

设备类型: 智能照明 (Lamp), 生迪 Sengled W11-C21
设备名: 生迪Wi-Fi智能球泡灯W11-C21 / Sengled Wi-Fi Smart LED Bulb
核心服务:
   switch.on              bool RW (1=开, 0=关)      电源开关
   brightness.brightness  int  RW  0-10             亮度(10 档)

本适配器暴露一个 Home Assistant ``light`` 实体, 支持 开关 / 亮度.
亮度按设备 0-10 档 <-> HA 0-255 换算.

说明:
   - 本设备协议中【没有 cct(色温) 服务】，故不支持色温调节；
     也没有 colourMode/colourset，不支持彩色。
   - 只有一个 light 实体。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .api import EntitySpec
from .context import DeviceContext

# 设备亮度是 0-10 档；HA 用 0-255
_BRIGHTNESS_DIV = 10
_BRIGHTNESS_MAX = 255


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


def _dev_to_ha_brightness(value: int | None) -> int | None:
    if value is None:
        return None
    return max(0, min(_BRIGHTNESS_MAX, round(value / _BRIGHTNESS_DIV * _BRIGHTNESS_MAX)))


def _ha_to_dev_brightness(value: Any) -> int:
    raw = max(0.0, min(float(value), _BRIGHTNESS_MAX))
    # 设备最低 1 档，避免把"最亮之外的最暗"发成 0（0 在设备侧语义不明确）
    return max(1, round(raw / _BRIGHTNESS_MAX * _BRIGHTNESS_DIV))


async def _turn_on(context: DeviceContext, data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 1})
    brightness = data.get("brightness")
    if brightness is not None:
        await context.async_send_service(
            "brightness", {"brightness": _ha_to_dev_brightness(brightness)}
        )


async def _turn_off(context: DeviceContext, _data: Mapping[str, Any]) -> None:
    await context.async_send_service("switch", {"on": 0})


class Product103GAdapter:
    """103G 生迪球泡灯适配器：一个 light 实体 (开关/亮度)。"""

    prod_id = "103G"

    def entities(self, context: DeviceContext) -> tuple[EntitySpec, ...]:
        if context.profile is None or not context.has_service("switch"):
            return ()

        def light_state(device: DeviceContext) -> Mapping[str, Any]:
            brightness = _dev_to_ha_brightness(
                _as_int(device.value("brightness", "brightness"))
            )
            return {
                "is_on": _as_bool(device.value("switch", "on")),
                "brightness": brightness,
                "color_mode": "brightness" if brightness is not None else "onoff",
            }

        return (
            EntitySpec(
                platform="light",
                key="light",
                name=None,
                state=light_state,
                metadata={
                    # 本设备无色温/彩色能力，仅亮度
                    "supported_color_modes": ["brightness"],
                },
                actions={
                    "turn_on": _turn_on,
                    "turn_off": _turn_off,
                },
            ),
        )


ADAPTER = Product103GAdapter()
