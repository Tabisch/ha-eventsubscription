"""Tests for the eventsubscription integration."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.eventsubscription.const import DOMAIN

EVENT_DATA = {
    "eventname": "Dish washer",
    "subscribemessage": "You will be told when the dishes are done",
    "completemessage": "The dishes are done",
    "unsubscribemessage": "You will not be told",
    "deleteaftercompletion": True,
}


@pytest.fixture
async def setup(hass: HomeAssistant):
    """Set up one event, two people and their ha-person-notify entities."""
    ent_reg = er.async_get(hass)
    for user_id, name in (("user-alice", "alice"), ("user-bob", "bob")):
        ent_reg.async_get_or_create(
            "notify", "personnotify", user_id, suggested_object_id=name
        )
        hass.states.async_set(
            f"person.{name}", "home", {"id": name, "user_id": user_id}
        )
    # A person that isn't linked to a Home Assistant user.
    hass.states.async_set("person.guest", "home", {"id": "guest"})

    sent = async_mock_service(hass, "notify", "send_message")

    entry = MockConfigEntry(domain=DOMAIN, data=EVENT_DATA, title="Dish washer")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    sensor = ent_reg.async_get_entity_id("sensor", DOMAIN, "Dish washer")
    # The entity_id is a slug of the name, which is what used to break services.
    assert sensor == "sensor.dish_washer"
    return sensor, sent


def subscribers(hass: HomeAssistant, sensor: str) -> int:
    return int(hass.states.get(sensor).state)


async def test_subscribe_and_complete(hass: HomeAssistant, setup) -> None:
    sensor, sent = setup

    await hass.services.async_call(
        DOMAIN,
        "user_specific",
        {
            "targetPerson": ["person.alice", "person.bob"],
            "targetEvent": sensor,
            "action": "subscribe",
        },
        blocking=True,
    )
    await hass.async_block_till_done()
    assert subscribers(hass, sensor) == 2
    assert [c.data["message"] for c in sent] == [EVENT_DATA["subscribemessage"]] * 2
    assert {c.data["entity_id"] for c in sent} == {"notify.alice", "notify.bob"}

    sent.clear()
    await hass.services.async_call(
        DOMAIN, "complete", {"targetEvent": sensor}, blocking=True
    )
    await hass.async_block_till_done()
    assert {c.data["entity_id"] for c in sent} == {"notify.alice", "notify.bob"}
    assert {c.data["message"] for c in sent} == {EVENT_DATA["completemessage"]}
    # deleteaftercompletion
    assert subscribers(hass, sensor) == 0


async def test_suppress_message_is_optional(hass: HomeAssistant, setup) -> None:
    sensor, sent = setup

    await hass.services.async_call(
        DOMAIN,
        "user_specific",
        {
            "targetPerson": "person.alice",
            "targetEvent": sensor,
            "action": "subscribe",
            "suppressMessage": True,
        },
        blocking=True,
    )
    await hass.async_block_till_done()
    assert subscribers(hass, sensor) == 1
    assert sent == []


async def test_person_without_user_is_skipped(hass: HomeAssistant, setup) -> None:
    sensor, sent = setup

    await hass.services.async_call(
        DOMAIN,
        "user_specific",
        {
            "targetPerson": ["person.guest", "person.alice"],
            "targetEvent": sensor,
            "action": "subscribe",
        },
        blocking=True,
    )
    assert subscribers(hass, sensor) == 1


async def test_renamed_sensor_still_works(hass: HomeAssistant, setup) -> None:
    sensor, _ = setup
    er.async_get(hass).async_update_entity(sensor, new_entity_id="sensor.kitchen")
    await hass.async_block_till_done()

    await hass.services.async_call(
        DOMAIN,
        "user_specific",
        {
            "targetPerson": "person.alice",
            "targetEvent": "sensor.kitchen",
            "action": "subscribe",
        },
        blocking=True,
    )
    assert subscribers(hass, "sensor.kitchen") == 1


async def test_unknown_event_raises(hass: HomeAssistant, setup) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "reset", {"targetEvent": "sensor.nope"}, blocking=True
        )


async def test_invalid_action_rejected(hass: HomeAssistant, setup) -> None:
    sensor, _ = setup
    with pytest.raises(Exception):
        await hass.services.async_call(
            DOMAIN,
            "user_specific",
            {"targetPerson": "person.alice", "targetEvent": sensor, "action": "x"},
            blocking=True,
        )


async def test_concurrent_subscribes_are_kept(hass: HomeAssistant, setup) -> None:
    """A slow notify must not let two subscriptions overwrite each other."""
    sensor, _ = setup
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    real_send = coordinator.sendMessage

    async def slow_send(**kwargs):
        await asyncio.sleep(0.05)
        await real_send(**kwargs)

    with patch.object(coordinator, "sendMessage", slow_send):
        await asyncio.gather(
            *(
                hass.services.async_call(
                    DOMAIN,
                    "user_specific",
                    {
                        "targetPerson": person,
                        "targetEvent": sensor,
                        "action": "subscribe",
                    },
                    blocking=True,
                )
                for person in ("person.alice", "person.bob")
            )
        )
    await hass.async_block_till_done()
    assert subscribers(hass, sensor) == 2


async def test_config_flow_rejects_duplicate_name(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], EVENT_DATA
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], EVENT_DATA
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
