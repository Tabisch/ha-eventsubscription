"""Example integration using DataUpdateCoordinator."""

import asyncio
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
)

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN, NOTIFY_DOMAIN, PERSONNOTIFY_DOMAIN

_LOGGER = logging.getLogger(__name__)


class EventSubscriptionCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant):
        """Initialize coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=None,
            always_update=True,
        )

        self._storage = Store(hass, version=1, key=DOMAIN)
        self.data = None
        self._lock = asyncio.Lock()

        _LOGGER.debug("EventSubscriptionCoordinator created")

    async def changeState(
        self, eventdata, sendMessage: bool = True, customMessage: bool = False
    ):
        _LOGGER.debug("EventSubscriptionCoordinator change setting")

        event_entries = self.hass.config_entries.async_entries(domain=DOMAIN)
        deleteAfterCompletion = False

        entrydata = None

        for event_entry in event_entries:
            if (
                event_entry.domain == DOMAIN
                and event_entry.data["eventname"] == eventdata["eventName"]
            ):
                entrydata = event_entry.data
                break

        if entrydata == None:
            _LOGGER.debug("Eventsubscribtion entry not found")
            return

        deleteAfterCompletion = entrydata["deleteaftercompletion"]

        message = ""

        if customMessage:
            message = eventdata["message"]
        else:
            if eventdata["action"] != "reset":
                message = entrydata[f"{eventdata['action']}message"]

        # Read, change and save the list under a lock, so that two calls at
        # the same time can't overwrite each other's change. Messages are
        # sent afterwards, so a slow or failing notify can't lose the change.
        recipients = []

        async with self._lock:
            setdata = set(self.data.get(eventdata["eventName"], []))

            if eventdata["action"] == "complete":
                _LOGGER.debug(
                    f"EventSubscriptionCoordinator complete {eventdata['eventName']}"
                )
                recipients = list(setdata)

                if deleteAfterCompletion:
                    setdata.clear()

            if eventdata["action"] == "reset":
                _LOGGER.debug(
                    f"EventSubscriptionCoordinator reset {eventdata['eventName']}"
                )
                setdata.clear()

            if eventdata["action"] == "subscribe":
                _LOGGER.debug(
                    f"EventSubscriptionCoordinator subscribe {eventdata['eventName']}"
                )
                setdata.add(eventdata["userid"])
                recipients = [eventdata["userid"]]

            if eventdata["action"] == "unsubscribe":
                _LOGGER.debug(
                    f"EventSubscriptionCoordinator unsubscribe {eventdata['eventName']}"
                )
                setdata.discard(eventdata["userid"])
                recipients = [eventdata["userid"]]

            self.data[eventdata["eventName"]] = list(setdata)

            await self._storage.async_save(self.data)

        self.async_update_listeners()

        if sendMessage and recipients:
            await self.sendMessage(userids=recipients, message=message)

    async def _async_update_data(self):
        _LOGGER.debug("EventSubscriptionCoordinator updating")

        return self.data

    async def sendMessage(self, userids, message):
        """Send a message to the ha-person-notify entity of each user."""
        ent_reg = er.async_get(self.hass)

        for userid in userids:
            entity_id = ent_reg.async_get_entity_id(
                NOTIFY_DOMAIN, PERSONNOTIFY_DOMAIN, userid
            )
            if entity_id is None:
                _LOGGER.warning(f"No ha-person-notify entity for user_id {userid}")
                continue

            _LOGGER.debug(f"Notify user with user_id {userid}")

            await self.hass.services.async_call(
                domain=NOTIFY_DOMAIN,
                service="send_message",
                target={"entity_id": entity_id},
                service_data={"title": "", "message": message},
            )
