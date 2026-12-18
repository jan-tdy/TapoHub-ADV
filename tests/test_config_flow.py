# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Tapo Hub config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType
from kasa import AuthenticationError, KasaException

from custom_components.tapo_hub.const import CONF_CONNECTION_PARAMETERS, DOMAIN

from .kasa_fakes import make_hub_with_child


async def test_user_flow_success(hass):
    """Entering a host + valid credentials creates a config entry."""
    hub = make_hub_with_child()

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(return_value=hub),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: hub.host,
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "hunter2",
            },
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == hub.alias
    assert result["data"][CONF_HOST] == hub.host
    assert result["data"][CONF_CONNECTION_PARAMETERS]
    hub.disconnect.assert_awaited_once()
    await hass.async_block_till_done()


async def test_user_flow_invalid_auth(hass):
    """An AuthenticationError from discovery surfaces as invalid_auth."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(side_effect=AuthenticationError("bad credentials")),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.50",
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "wrong",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_user_flow_cannot_connect(hass):
    """A KasaException from discovery surfaces as cannot_connect."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(side_effect=KasaException("unreachable")),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "192.168.1.50",
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "hunter2",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_rejects_non_hub_device(hass):
    """Connecting successfully to a non-hub device is rejected."""
    from kasa import DeviceType  # noqa: PLC0415

    hub = make_hub_with_child()
    hub.device_type = DeviceType.Plug

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(return_value=hub),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: hub.host,
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "hunter2",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "not_a_hub"}
    hub.disconnect.assert_awaited_once()


async def test_pick_device_missing_after_scan(hass):
    """A device disappearing before selection aborts cleanly."""
    hub = make_hub_with_child()
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover",
        AsyncMock(return_value={hub.host: hub}),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "",
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "hunter2",
            },
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pick_device"
    hub.disconnect.assert_awaited_once()

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: hub.host}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_pick_device_rejects_reassigned_non_hub(hass):
    """A host reassigned to a non-hub cannot be saved as a hub."""
    from kasa import DeviceType  # noqa: PLC0415

    scanned_hub = make_hub_with_child()
    reassigned_device = make_hub_with_child()
    reassigned_device.device_type = DeviceType.Plug
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover",
        AsyncMock(return_value={scanned_hub.host: scanned_hub}),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_HOST: "",
                CONF_USERNAME: "user@example.com",
                CONF_PASSWORD: "hunter2",
            },
        )

    assert result["type"] is FlowResultType.FORM
    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(return_value=reassigned_device),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: scanned_hub.host}
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_a_hub"
    reassigned_device.disconnect.assert_awaited_once()


def _dhcp_info(ip: str, mac: str = "aabbcc000001"):
    from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo  # noqa: PLC0415

    return DhcpServiceInfo(ip=ip, hostname="h100", macaddress=mac)


async def _add_entry_with_device(hass, host: str):
    """Add a loaded-looking entry plus its hub in the device registry."""
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
    from pytest_homeassistant_custom_component.common import (  # noqa: PLC0415
        MockConfigEntry,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="hub-device-id",
        data={
            CONF_HOST: host,
            CONF_USERNAME: "user@example.com",
            CONF_PASSWORD: "hunter2",
        },
    )
    entry.add_to_hass(hass)
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "hub-device-id")},
        connections={(dr.CONNECTION_NETWORK_MAC, "aa:bb:cc:00:00:01")},
    )
    return entry


async def test_dhcp_updates_host_of_known_hub(hass):
    """A DHCP sighting of a known hub MAC with a new IP updates the entry host."""
    entry = await _add_entry_with_device(hass, "10.0.0.5")

    with patch.object(
        hass.config_entries, "async_reload", AsyncMock()
    ) as reload_mock:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_DHCP},
            data=_dhcp_info("10.0.0.99"),
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "10.0.0.99"
    reload_mock.assert_awaited_once_with(entry.entry_id)


async def test_dhcp_same_host_does_not_reload(hass):
    """An unchanged IP leaves the entry alone."""
    entry = await _add_entry_with_device(hass, "10.0.0.5")

    with patch.object(
        hass.config_entries, "async_reload", AsyncMock()
    ) as reload_mock:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_DHCP},
            data=_dhcp_info("10.0.0.5"),
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == "10.0.0.5"
    reload_mock.assert_not_awaited()


async def test_dhcp_new_hub_offers_credentials_form(hass):
    """An unknown hub gets a credentials-only confirmation and is created."""
    hub = make_hub_with_child()

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_DHCP},
        data=_dhcp_info(hub.host, mac="aabbcc0000ff"),
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "dhcp_confirm"

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(return_value=hub),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "user@example.com", CONF_PASSWORD: "hunter2"},
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == hub.host
    hub.disconnect.assert_awaited_once()
    await hass.async_block_till_done()


async def test_dhcp_new_hub_invalid_auth(hass):
    """Bad credentials on the DHCP confirmation form show an error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_DHCP},
        data=_dhcp_info("10.0.0.77", mac="aabbcc0000ff"),
    )

    with patch(
        "custom_components.tapo_hub.config_flow.Discover.discover_single",
        AsyncMock(side_effect=AuthenticationError("bad credentials")),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "user@example.com", CONF_PASSWORD: "wrong"},
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
