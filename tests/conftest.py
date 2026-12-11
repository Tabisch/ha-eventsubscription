"""Fixtures for eventsubscription tests."""

import pytest
from hawhodid import SingletonMeta, WhoDid
from pytest_homeassistant_custom_component.common import MockModule, mock_integration


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ in every test."""
    yield


@pytest.fixture(autouse=True)
def stub_personnotify(hass):
    """ha-person-notify is a manifest dependency; stand in for it."""
    mock_integration(hass, MockModule("personnotify"))


@pytest.fixture(autouse=True)
def reset_whodid():
    """WhoDid is a process-wide singleton; give each test's hass its own."""
    SingletonMeta._instances.pop(WhoDid, None)
    yield
    SingletonMeta._instances.pop(WhoDid, None)
