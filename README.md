# Unsung

<img src="custom_components/emdx/brand/icon@2x.png" alt="Unsung icon" width="128" align="right">

**Samsung Color E-Paper (EMDX) for Home Assistant.** Local control of Samsung's EM32DX / EM13DX colour e-paper panels: set them up, send them images, and change their settings, with no Samsung app, account or cloud.

## AI DISCLOSURE

THIS IS VIBE CODED. Although this is publicly listed, this is for my personal use. Given that this is vibe coded and it's for my personal use, I make no promises things will be fixed. It is tested against simulated panels; testing on my own panel is ongoing.

## Install

Requires Home Assistant 2026.3 or newer for the integration's icon to show (older versions work, without the icon).

**HACS (recommended):** HACS → ⋮ → Custom repositories → add `https://github.com/nathanapples/unsung` as type *Integration* → download **Unsung** → restart Home Assistant.

**Manual:** copy `custom_components/emdx` into your Home Assistant `config/custom_components/` folder and restart.

## Add the panel

### A new or factory-reset panel: set it up over Bluetooth

No phone app needed. Home Assistant puts the panel on your Wi-Fi.

1. Turn the panel on so it shows its setup screen (QR code and a 6-digit PIN).
2. Keep it near Home Assistant, or near an ESPHome Bluetooth proxy with `active: true`.
3. Home Assistant discovers it automatically. Or go to **Add integration → Unsung → Set up a new panel over Bluetooth**.
4. Enter the 6 digits from the screen, your Wi-Fi name and password, and optionally a name and a new PIN.
5. Wait up to 2 minutes while it joins Wi-Fi. If Samsung's terms and conditions haven't been
   accepted on this panel, you'll see the link and decide. Nothing is accepted for you.

Newer firmware pairs with "Just Works", which Home Assistant supports. Older firmware asks the
phone for a Bluetooth passkey, which Home Assistant can't enter. For those, set the panel up
once with [emdx-controller](https://github.com/a-elkaim/emdx-controller) or Samsung's app,
then add it by IP address.

### A panel already on Wi-Fi

1. Wake the panel (press its button).
2. **Settings → Devices & services → Add integration → Unsung: Samsung E-Paper → Add a panel that is already on Wi-Fi**, or accept the discovered panel.
3. Enter its IP address and its 6-digit PIN.

The panel locks PIN entry after 5 wrong attempts, and the integration tries exactly once per submit.

## Send images

Action `emdx.show_image`, with exactly one source:

| Source | Example |
|---|---|
| `media` | pick from the media browser |
| `url` | a Puppet dashboard screenshot: `http://homeassistant.local:10000/lovelace/0?viewport=2560x1440` |
| `entity_id` | `camera.back_door` (e.g. a Frigate snapshot) or any `image.*` entity |
| `file` | `/media/photos/garden.jpg` (the folder must be in `allowlist_external_dirs`) |

Options: `fit` (contain / cover / stretch), `rotate`, `background`, `color_mode`
(`panel` lets the panel dither, `grayscale` is best for text, `six_color` dithers in HA),
`brightness`, `contrast`, `saturation`, `sharpen`, `force`, and `wait` (seconds to wait for the panel's download).

Images are resized to 2560×1440, or 1440×2560 when the panel is in portrait.
Sending an identical image twice is skipped by the panel unless `force: true`.

```yaml
action: emdx.show_image
data:
  device_id: <your panel>
  url: "http://homeassistant.local:10000/lovelace/eink?viewport=2560x1440"
  fit: cover
  saturation: 130
```

## Calendar page

Turn any panel into a live family calendar: **Settings → Devices & services → Unsung →
Configure → Calendar page**.

- **Calendars:** pick any calendar entities (Google Calendar, CalDAV, Local Calendar…). To add
  someone else's calendar, add their account to Home Assistant's Google Calendar integration,
  or share their calendar with yours in Google, then pick it here. On the next page you pick
  each calendar's colour (blue, green, red, yellow, black, purple or orange, filled or outlined),
  shown in a legend at the top. Purple and orange aren't panel inks, so the panel mixes them.
- **Private calendars:** events show only as "Sam busy" (the calendar's name), without titles.
- **Holiday calendar:** public holidays, in the colour you pick (red outline by default).
- **View:** a whole year, or this month and the next two (bigger). It moves on to the
  new year or month by itself.
- **Update every:** default 6 hours. An unchanged page doesn't make the panel redraw.
  The **Update calendar** button redraws it now.

Titles are shown exactly as you named them in your calendar, one event per line in a coloured
bubble like a phone calendar (very long names end in "…"). Events lasting several days (all-day
or timed, like a weekend away) are drawn as bars across the days, stacked when they overlap.
An event on two people's calendars is drawn once, with a slanted end in the other calendar's colour. Busy weeks and months get more room.

The same page can be drawn on demand with the action `emdx.show_calendar`, which takes the same
settings plus optional `labels` rules (text to look for → label; an empty label hides the event).

## Entities

- **Sensors:** battery, power source, last image delivered
- **Binary sensors:** awake, charging
- **Selects:** orientation, sleep after, background colour, content source (must be *Mobile* for images from HA)
- **Switches:** network standby (needed for remote wake), sleep right after new content
- **Buttons:** wake, sleep now, resend last image, refresh screen preview
- **Images:** last image sent; screen preview (the panel's own capture of what it shows)

## Keeping the panel's address

The integration remembers the panel's IP address. If your router gives the panel a new one,
Home Assistant notices from its DHCP traffic (matched by the panel's MAC address) and updates
it automatically. A DHCP reservation in your router is still the most reliable setup.

## How it works

The panel is controlled with Samsung's Secure MDC protocol (TLS on TCP 1515, PIN auth).
To change the picture, HA serves a small JSON manifest and the PNG from its own web server
(at `/api/emdx/<random token>/…`; the panel cannot send credentials) and sends the panel
MDC command `C7 53` with the manifest URL. The panel downloads both and redraws in about 20 s.
First-time setup uses the panel's Bluetooth LE setup service: a bcrypt challenge on the
setup PIN, then Wi-Fi and DHCP settings, then MDC over Wi-Fi for the clock, PIN, content
source and "setup complete" flag.

A sleeping panel is woken with Wake-on-LAN, which requires network standby to be on.

Status checks never wake a sleeping panel. While it sleeps, the last known values stay visible,
and **Awake** shows off.

## Credits

The Bluetooth setup protocol is ported from
[a-elkaim/emdx-controller](https://github.com/a-elkaim/emdx-controller) (ISC licence), whose author
reverse engineered it; `ble_proto.py` is verified against its test vectors, including a capture
from a real EM32DX. The MDC and content protocol was worked out by decompiling the Samsung E-Paper Android app, and cross-checked against:
[a-elkaim/emdx-controller](https://github.com/a-elkaim/emdx-controller) (ISC),
[Here-Be-Dragons/samsung-epaper-calendar](https://github.com/Here-Be-Dragons/samsung-epaper-calendar) (MIT),
[lexdoudkin/frontpage](https://github.com/lexdoudkin/frontpage) (MIT),
[fayep/Joyous](https://github.com/fayep/Joyous) and
[vgavro/samsung-mdc](https://github.com/vgavro/samsung-mdc).
## License

MIT
