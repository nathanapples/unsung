"""'Add calendar' under a panel: which calendars and how, then a colour for each."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigSubentryFlow, SubentryFlowResult
from homeassistant.core import HomeAssistant
from homeassistant.helpers import selector

from .calendar_render import (
    COLORS,
    DEFAULT_FONT,
    DEFAULT_LETTER_SPACING,
    DEFAULT_STYLES,
    DEFAULT_TEXT_SIZE,
    DEFAULT_YELLOW_TEXT,
    FONTS,
    STYLES,
)
from .calendar_view import VIEWS, calendar_name
from .const import (
    CONF_CALENDARS,
    CONF_COLORS,
    CONF_DOT_CALENDARS,
    CONF_DOT_COLORS,
    CONF_FONT,
    CONF_HOLIDAY_CALENDAR,
    CONF_HOLIDAY_COLOR,
    CONF_HOURS,
    CONF_LETTER_SPACING,
    CONF_PRIVATE_CALENDARS,
    CONF_TEXT_SIZE,
    CONF_YELLOW_TEXT,
    CONF_TODO_LISTS,
    CONF_VIEW,
    CONF_WEATHER,
    DEFAULT_HOLIDAY_COLOR,
    DEFAULT_HOURS,
    DEFAULT_VIEW,
)


def _main_schema(current: dict[str, Any]) -> vol.Schema:
    cals = selector.EntitySelector(selector.EntitySelectorConfig(domain="calendar", multiple=True))
    return vol.Schema(
        {
            vol.Required(CONF_CALENDARS, default=current.get(CONF_CALENDARS, [])): cals,
            vol.Optional(
                CONF_HOLIDAY_CALENDAR, description={"suggested_value": current.get(CONF_HOLIDAY_CALENDAR) or None}
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="calendar")),
            vol.Required(CONF_VIEW, default=current.get(CONF_VIEW, DEFAULT_VIEW)): selector.SelectSelector(
                selector.SelectSelectorConfig(options=VIEWS, translation_key="calendar_view")
            ),
            vol.Required(CONF_HOURS, default=current.get(CONF_HOURS, DEFAULT_HOURS)): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=24, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="h"
                )
            ),
            vol.Optional(
                CONF_PRIVATE_CALENDARS, description={"suggested_value": current.get(CONF_PRIVATE_CALENDARS, [])}
            ): cals,
            vol.Optional(
                CONF_DOT_CALENDARS, description={"suggested_value": current.get(CONF_DOT_CALENDARS, [])}
            ): cals,
            vol.Optional(CONF_WEATHER, description={"suggested_value": current.get(CONF_WEATHER) or None}):
                selector.EntitySelector(selector.EntitySelectorConfig(domain="weather")),
            vol.Optional("todo_list_1", description={"suggested_value": (current.get(CONF_TODO_LISTS) or [None])[0]}):
                selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
            vol.Optional("todo_list_2", description={"suggested_value": (list(current.get(CONF_TODO_LISTS) or []) + [None, None])[1]}):
                selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
            vol.Required(CONF_FONT, default=current.get(CONF_FONT, DEFAULT_FONT)): selector.SelectSelector(
                selector.SelectSelectorConfig(options=list(FONTS), translation_key="calendar_font")
            ),
            vol.Required(CONF_TEXT_SIZE, default=current.get(CONF_TEXT_SIZE, DEFAULT_TEXT_SIZE)):
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=12, max=22, step=1, mode=selector.NumberSelectorMode.SLIDER, unit_of_measurement="px"
                )),
            vol.Required(CONF_LETTER_SPACING, default=current.get(CONF_LETTER_SPACING, DEFAULT_LETTER_SPACING)):
                selector.NumberSelector(selector.NumberSelectorConfig(
                    min=-2, max=3, step=0.5, mode=selector.NumberSelectorMode.SLIDER, unit_of_measurement="px"
                )),
            vol.Required(CONF_YELLOW_TEXT, default=current.get(CONF_YELLOW_TEXT, DEFAULT_YELLOW_TEXT)):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=["black", "white"], translation_key="yellow_text"
                )),
        }
    )


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    out = dict(user_input)
    out[CONF_HOLIDAY_CALENDAR] = out.get(CONF_HOLIDAY_CALENDAR) or ""
    out[CONF_PRIVATE_CALENDARS] = [c for c in out.get(CONF_PRIVATE_CALENDARS) or [] if c in out[CONF_CALENDARS]]
    out[CONF_HOURS] = int(out.get(CONF_HOURS) or DEFAULT_HOURS)
    out[CONF_DOT_CALENDARS] = list(out.get(CONF_DOT_CALENDARS) or [])
    out[CONF_WEATHER] = out.get(CONF_WEATHER) or ""
    lists = [out.pop("todo_list_1", None), out.pop("todo_list_2", None)]
    out[CONF_TODO_LISTS] = list(dict.fromkeys(x for x in lists if x))
    out[CONF_TEXT_SIZE] = int(out.get(CONF_TEXT_SIZE, DEFAULT_TEXT_SIZE))
    out[CONF_LETTER_SPACING] = float(out.get(CONF_LETTER_SPACING, DEFAULT_LETTER_SPACING))
    return out


def _colors_schema(hass: HomeAssistant, current: dict[str, Any]) -> vol.Schema:
    """One colour picker per calendar (labelled with its name), plus the holidays."""
    pick = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=STYLES, translation_key="calendar_color", mode=selector.SelectSelectorMode.DROPDOWN
        )
    )
    saved = current.get(CONF_COLORS) or {}
    fields: dict[Any, Any] = {}
    for i, cal in enumerate(current[CONF_CALENDARS]):
        default = saved.get(cal) or DEFAULT_STYLES[i % len(DEFAULT_STYLES)]
        fields[vol.Required(calendar_name(hass, cal), default=default)] = pick
    if current.get(CONF_HOLIDAY_CALENDAR):
        fields[vol.Required(CONF_HOLIDAY_COLOR, default=current.get(CONF_HOLIDAY_COLOR, DEFAULT_HOLIDAY_COLOR))] = pick
    # Dot calendars: plain colours (no outline).
    plain = selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(COLORS), translation_key="calendar_color", mode=selector.SelectSelectorMode.DROPDOWN
        )
    )
    for key, colors_key, suffix in ((CONF_DOT_CALENDARS, CONF_DOT_COLORS, DOT_SUFFIX),):
        saved_extra = current.get(colors_key) or {}
        for i, cal in enumerate(current.get(key) or []):
            default = saved_extra.get(cal) or DEFAULT_STYLES[i % len(DEFAULT_STYLES)]
            fields[vol.Required(f"{calendar_name(hass, cal)}{suffix}", default=default)] = plain
    return vol.Schema(fields)


DOT_SUFFIX = " · dots"


def _read_colors(hass: HomeAssistant, current: dict[str, Any], user_input: dict[str, Any]) -> dict[str, Any]:
    by_name = {calendar_name(hass, c): c for c in current[CONF_CALENDARS]}
    dots = {f"{calendar_name(hass, c)}{DOT_SUFFIX}": c for c in current.get(CONF_DOT_CALENDARS) or []}
    return {
        **current,
        CONF_COLORS: {by_name[k]: v for k, v in user_input.items() if k in by_name},
        CONF_DOT_COLORS: {dots[k]: v for k, v in user_input.items() if k in dots},
        CONF_HOLIDAY_COLOR: user_input.get(CONF_HOLIDAY_COLOR, current.get(CONF_HOLIDAY_COLOR, DEFAULT_HOLIDAY_COLOR)),
    }


def _title(settings: dict[str, Any]) -> str:
    return "Calendar (year)" if settings.get(CONF_VIEW) == "year" else "Calendar (3 months)"


class CalendarSubentryFlow(ConfigSubentryFlow):
    """Add a calendar page, or change one with its gear button."""

    def __init__(self) -> None:
        self._settings: dict[str, Any] = {}
        self._editing = False

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._main(user_input, {})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        self._editing = True
        return await self._main(user_input, dict(self._get_reconfigure_subentry().data))

    async def _main(self, user_input: dict[str, Any] | None, current: dict[str, Any]) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_CALENDARS):
                errors[CONF_CALENDARS] = "no_calendars"
            else:
                self._settings = {**current, **_clean(user_input)}
                return await self.async_step_colors()
        return self.async_show_form(
            step_id="reconfigure" if self._editing else "user",
            data_schema=_main_schema(user_input or current),
            errors=errors,
        )

    async def async_step_colors(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            settings = _read_colors(self.hass, self._settings, user_input)
            if self._editing:
                return self.async_update_and_abort(
                    self._get_entry(), self._get_reconfigure_subentry(), data=settings
                )
            return self.async_create_entry(title=_title(settings), data=settings)
        return self.async_show_form(step_id="colors", data_schema=_colors_schema(self.hass, self._settings))
