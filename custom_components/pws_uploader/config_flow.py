"""Config flow for PWS Uploader."""

from collections.abc import Mapping
from typing import Any, override

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntityFilterSelectorConfig,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_ABSOLUTE_PRESSURE,
    CONF_INTERVAL,
    CONF_MAX_AGE,
    CONF_UID,
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_MAX_AGE_MINUTES,
    DEFAULT_NAME,
    DOMAIN,
    MAX_INTERVAL_SECONDS,
    MIN_INTERVAL_SECONDS,
    SINK_WINDGURU,
)
from .readings import SOURCES, Source, SourceDescription
from .sinks import SinkConnectionError, SinkRejectedError, WindGuruSink
from .station import Station


def _whole_number(minimum: int, maximum: int, unit: str) -> vol.All:
    """Return a validator for a number box that stores an int."""
    return vol.All(
        NumberSelector(
            NumberSelectorConfig(
                min=minimum,
                max=maximum,
                step=1,
                unit_of_measurement=unit,
                mode=NumberSelectorMode.BOX,
            )
        ),
        vol.Coerce(int),
    )


def _sensor_selector(description: SourceDescription) -> EntitySelector:
    """Return a selector for the sensors that suit a source."""
    entity_filter = EntityFilterSelectorConfig(domain="sensor")
    if description.device_classes:
        entity_filter["device_class"] = list(description.device_classes)
    else:
        entity_filter["unit_of_measurement"] = description.unit
    return EntitySelector(EntitySelectorConfig(filter=entity_filter))


def _has_sensor(user_input: Mapping[str, Any]) -> bool:
    """Return True if at least one sensor was chosen."""
    return any(user_input.get(source) for source in Source)


STATION_SCHEMA = vol.Schema(
    {
        **{
            vol.Optional(source.value): _sensor_selector(description)
            for source, description in SOURCES.items()
        },
        vol.Required(CONF_ABSOLUTE_PRESSURE, default=False): BooleanSelector(),
        vol.Required(CONF_MAX_AGE, default=DEFAULT_MAX_AGE_MINUTES): _whole_number(
            1, 1440, "min"
        ),
    }
)

INTERVAL_FIELD = {
    vol.Required(CONF_INTERVAL, default=DEFAULT_INTERVAL_SECONDS): _whole_number(
        MIN_INTERVAL_SECONDS, MAX_INTERVAL_SECONDS, "s"
    )
}

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class PwsUploaderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a weather station."""

    VERSION = 1

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> PwsUploaderOptionsFlow:
        """Return the options flow."""
        return PwsUploaderOptionsFlow()

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the sinks that can be added to a station."""
        return {SINK_WINDGURU: WindGuruSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Name the station and choose its sensors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if _has_sensor(user_input):
                title = user_input.pop(CONF_NAME).strip() or DEFAULT_NAME
                return self.async_create_entry(title=title, data={}, options=user_input)
            errors["base"] = "no_sensors"

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_NAME, default=DEFAULT_NAME): TextSelector(),
                        **STATION_SCHEMA.schema,
                    }
                ),
                user_input,
            ),
            errors=errors,
            description_placeholders={"elevation": str(self.hass.config.elevation)},
        )


class PwsUploaderOptionsFlow(OptionsFlow):
    """Change the sensors of a weather station."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the sensors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if _has_sensor(user_input):
                return self.async_create_entry(data=user_input)
            errors["base"] = "no_sensors"

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                STATION_SCHEMA,
                self.config_entry.options if user_input is None else user_input,
            ),
            errors=errors,
            description_placeholders={"elevation": str(self.hass.config.elevation)},
        )


class WindGuruSubentryFlow(ConfigSubentryFlow):
    """Add or change a WindGuru sink."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a WindGuru sink."""
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            user_input[CONF_UID] = user_input[CONF_UID].strip()
            unique_id = _windguru_unique_id(user_input)
            if self._is_configured(unique_id):
                return self.async_abort(reason="already_configured")
            errors, placeholders = await self._async_test_upload(user_input)
            if not errors:
                return self.async_create_entry(
                    title=f"WindGuru {user_input[CONF_UID]}",
                    data=user_input,
                    unique_id=unique_id,
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_UID): TextSelector(),
                vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
                **INTERVAL_FIELD,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change the credentials or interval. A blank password is kept."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            data = {
                CONF_UID: user_input[CONF_UID].strip(),
                CONF_PASSWORD: user_input.get(CONF_PASSWORD)
                or subentry.data[CONF_PASSWORD],
                CONF_INTERVAL: user_input[CONF_INTERVAL],
            }
            unique_id = _windguru_unique_id(data)
            if self._is_configured(unique_id, ignore=subentry.subentry_id):
                return self.async_abort(reason="already_configured")
            if any(
                data[key] != subentry.data[key] for key in (CONF_UID, CONF_PASSWORD)
            ):
                errors, placeholders = await self._async_test_upload(data)
            if not errors:
                # The entry's update listener takes care of reloading.
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    data=data,
                    title=(
                        f"WindGuru {data[CONF_UID]}"
                        if data[CONF_UID] != subentry.data[CONF_UID]
                        else subentry.title
                    ),
                    unique_id=unique_id,
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_UID): TextSelector(),
                vol.Optional(CONF_PASSWORD): PASSWORD_SELECTOR,
                **INTERVAL_FIELD,
            }
        )
        suggested = user_input or {
            key: value for key, value in subentry.data.items() if key != CONF_PASSWORD
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
            description_placeholders=placeholders,
        )

    def _is_configured(self, unique_id: str, ignore: str | None = None) -> bool:
        """Return True if any weather station already uploads to this sink."""
        return any(
            subentry.unique_id == unique_id and subentry.subentry_id != ignore
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            for subentry in entry.subentries.values()
        )

    async def _async_test_upload(
        self, data: Mapping[str, Any]
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Upload the current readings, returning form errors and placeholders."""
        station = Station(self.hass, self._get_entry().options)
        readings = station.collect(data[CONF_INTERVAL])
        if not readings:
            # Nothing to test with. The status entities will report any problem.
            return {}, {"error": ""}
        sink = WindGuruSink(async_get_clientsession(self.hass), data)
        try:
            await sink.async_upload(readings)
        except SinkConnectionError as err:
            return {"base": "cannot_connect"}, {"error": str(err)}
        except SinkRejectedError as err:
            return {"base": "rejected"}, {"error": str(err)}
        return {}, {"error": ""}


def _windguru_unique_id(data: Mapping[str, Any]) -> str:
    """Return the unique ID of a WindGuru sink."""
    return f"{SINK_WINDGURU}_{data[CONF_UID]}"
