"""Sensors of the last grind."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfMass, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MahlkoenigConfigEntry, MahlkoenigCoordinator, MahlkoenigData

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MahlkoenigSensorDescription(SensorEntityDescription):
    """Describes a Mahlkönig sensor."""

    value_fn: Callable[[MahlkoenigData], StateType | datetime]
    attributes_fn: Callable[[MahlkoenigData], dict[str, Any] | None] = lambda _: None


def _last_grind_attributes(data: MahlkoenigData) -> dict[str, Any] | None:
    grind = data.last_grind
    if grind is None:
        return None
    return {
        "event_uuid": grind.event_uuid,
        "device_id": grind.device_id,
        "target_dose_g": grind.target_dose_g,
        "grind_size_um": grind.grind_size_um,
        "recipe_mode": grind.recipe_mode,
        "successful": grind.successful,
    }


SENSORS: tuple[MahlkoenigSensorDescription, ...] = (
    MahlkoenigSensorDescription(
        key="last_grind",
        translation_key="last_grind",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.last_grind.ground_at if data.last_grind else None,
        attributes_fn=_last_grind_attributes,
    ),
    MahlkoenigSensorDescription(
        key="last_dose",
        translation_key="last_dose",
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfMass.GRAMS,
        suggested_display_precision=1,
        value_fn=lambda data: data.last_grind.dose_g if data.last_grind else None,
    ),
    MahlkoenigSensorDescription(
        key="last_grind_duration",
        translation_key="last_grind_duration",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=1,
        value_fn=lambda data: data.last_grind.duration_s if data.last_grind else None,
    ),
    MahlkoenigSensorDescription(
        key="grinds_today",
        translation_key="grinds_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.grinds_today,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MahlkoenigConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of an entry."""
    async_add_entities(MahlkoenigSensor(entry.runtime_data, description) for description in SENSORS)


class MahlkoenigSensor(CoordinatorEntity[MahlkoenigCoordinator], SensorEntity):
    """A value of the last grind."""

    _attr_has_entity_name = True
    entity_description: MahlkoenigSensorDescription

    def __init__(self, coordinator: MahlkoenigCoordinator, description: MahlkoenigSensorDescription) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Mahlkönig",
            manufacturer="Mahlkönig",
            model="Sync Cloud",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return details of the last grind."""
        return self.entity_description.attributes_fn(self.coordinator.data)
