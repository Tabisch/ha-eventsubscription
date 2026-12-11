"""The eventsubscription integration."""

from __future__ import annotations
import logging

from hawhodid import WhoDid

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall
import homeassistant.helpers.config_validation as cv
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .coordinator import EventSubscriptionCoordinator

_PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]

from .const import (
    ATTR_ACTION,
    ATTR_CUSTOMMESSAGE,
    ATTR_SUPPRESSMESSAGE,
    ATTR_TARGETEVENT,
    ATTR_TARGETPERSON,
    ATTR_EVENTNAME,
    DOMAIN,
    PERSONNOTIFY_DOMAIN,
)

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

RESET_SCHEMA = vol.Schema({vol.Required(ATTR_TARGETEVENT): cv.entity_id})
COMPLETE_SCHEMA = RESET_SCHEMA.extend(
    {vol.Optional(ATTR_CUSTOMMESSAGE): cv.string}
)
USER_DYNAMIC_SCHEMA = COMPLETE_SCHEMA.extend(
    {
        vol.Required(ATTR_ACTION): vol.In(["subscribe", "unsubscribe"]),
        vol.Optional(ATTR_SUPPRESSMESSAGE, default=False): cv.boolean,
    }
)
USER_SPECIFIC_SCHEMA = USER_DYNAMIC_SCHEMA.extend(
    {vol.Required(ATTR_TARGETPERSON): cv.entity_ids}
)

_LOGGER = logging.getLogger(__name__)

storage = None
coordinatorEntity = None


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up eventsubscription from a config entry."""
    # ha-person-notify is listed in the manifest's dependencies, so Home
    # Assistant sets it up before this integration.
    if not hass.config_entries.async_entries(PERSONNOTIFY_DOMAIN):
        _LOGGER.warning(
            "ha-person-notify has no config entry yet - add the Person notify "
            "integration, otherwise no messages can be sent"
        )

    WhoDid(hass=hass)

    global coordinatorEntity
    coordinatorEntity = EventSubscriptionCoordinator(hass=hass)

    if coordinatorEntity.data is None:
        coordinatorEntity.data = await coordinatorEntity._storage.async_load()

        if coordinatorEntity.data is None:
            coordinatorEntity.data = {}

    def event_name(call: ServiceCall) -> str:
        """Return the configured event name of the targetEvent sensor.

        The entity_id can't be used for this: it is a slug of the name
        ("Dish washer" becomes sensor.dish_washer) and can be renamed.
        """
        entity_id = call.data[ATTR_TARGETEVENT]
        entity = er.async_get(hass).async_get(entity_id)
        entry = (
            hass.config_entries.async_get_entry(entity.config_entry_id)
            if entity is not None and entity.config_entry_id is not None
            else None
        )
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(
                f"{entity_id} is not an eventsubscription event"
            )
        return entry.data[ATTR_EVENTNAME]

    async def handle_specific(call: ServiceCall):
        event = event_name(call)
        message = call.data.get(ATTR_CUSTOMMESSAGE, "")

        for person_entity_id in call.data[ATTR_TARGETPERSON]:
            person = hass.states.get(person_entity_id)
            userid = person.attributes.get("user_id") if person is not None else None
            if userid is None:
                _LOGGER.warning(
                    f"{person_entity_id} is not linked to a user, skipping it"
                )
                continue

            _LOGGER.debug(f"Subscribing {userid} to {event}")
            await coordinatorEntity.changeState(
                eventdata={
                    "eventName": event,
                    "action": call.data[ATTR_ACTION],
                    "userid": userid,
                    "message": message,
                },
                sendMessage=not call.data[ATTR_SUPPRESSMESSAGE],
                customMessage=(ATTR_CUSTOMMESSAGE in call.data),
            )

    async def handle_dynamic(call: ServiceCall):
        event = event_name(call)
        whodidInstance = WhoDid(hass=call.hass)

        userid = await whodidInstance.getUserId(context=call.context)

        if userid is None:
            return

        _LOGGER.debug(f"Subscribing {userid} to {event}")
        await coordinatorEntity.changeState(
            eventdata={
                "eventName": event,
                "action": call.data[ATTR_ACTION],
                "userid": userid,
                "message": call.data.get(ATTR_CUSTOMMESSAGE, ""),
            },
            sendMessage=not call.data[ATTR_SUPPRESSMESSAGE],
            customMessage=(ATTR_CUSTOMMESSAGE in call.data),
        )

    async def handle_reset(call: ServiceCall):
        event = event_name(call)
        _LOGGER.debug(f"Resetting {event}")
        await coordinatorEntity.changeState(
            eventdata={
                "eventName": event,
                "action": "reset",
                "userid": "",
                "message": "",
            }
        )

    async def handle_complete(call: ServiceCall):
        event = event_name(call)
        _LOGGER.debug(f"Completing {event}")

        await coordinatorEntity.changeState(
            eventdata={
                "eventName": event,
                "action": "complete",
                "userid": "",
                "message": call.data.get(ATTR_CUSTOMMESSAGE, ""),
            },
            customMessage=(ATTR_CUSTOMMESSAGE in call.data),
        )

    hass.services.async_register(
        DOMAIN, "user_specific", handle_specific, schema=USER_SPECIFIC_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, "user_dynamic", handle_dynamic, schema=USER_DYNAMIC_SCHEMA
    )
    hass.services.async_register(DOMAIN, "reset", handle_reset, schema=RESET_SCHEMA)
    hass.services.async_register(
        DOMAIN, "complete", handle_complete, schema=COMPLETE_SCHEMA
    )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up eventsubscription from a config entry."""

    entry.runtime_data = coordinatorEntity

    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)

    return True


# TODO Update entry annotation
async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
