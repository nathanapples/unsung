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

1. Wake the panel (press its button).
2. **Settings → Devices & services → Add integration → Unsung: Samsung E-Paper**, or accept the discovered panel.
3. Enter its IP address and its 6-digit PIN.

The panel locks PIN entry after 5 wrong attempts, and the integration tries exactly once per submit.

A brand-new or factory-reset panel needs to be put on Wi-Fi once first, with Samsung's app or
[emdx-controller](https://github.com/a-elkaim/emdx-controller).

## Show a picture

1. Upload pictures to **Media → My media → Unsung** (the folder is made for you; the upload button works from your phone).
2. On the panel's device page, pick one from the **Picture** dropdown. It's sent to the panel.

New uploads show up in the dropdown within a minute.

## Send images from automations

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

Show your Home Assistant calendars on the panel: **Settings → Devices & services → Unsung → Add calendar** (under your panel).

1. **Calendars:** any calendars in Home Assistant (Google Calendar, CalDAV, Local Calendar…). To include someone else's, add it to Home Assistant first.
2. **Holiday calendar** (optional): holidays sit at the top of their day.
3. **View:** this month and the next two, or the whole year. It moves on by itself.
4. **Send a new page every:** default 6 hours. It's only sent when something changed.
5. **Show as busy only** (optional): calendars whose events show as "Sam busy" instead of their titles.
6. **Dots beside the day number** (optional): days with an event in these calendars get a small coloured dot right of the number.
7. **Weather forecast** (optional): the next 7 days, small, left of the day number.
8. **To-do list** and **Second to-do list** (optional): any to-do lists in Home Assistant (Google Tasks, Local to-do, Shopping list…). Open items go in a box at the bottom, each under the list's own name, side by side (six items down a column, up to three columns). The box is only as tall as the longest list needs. Items with a due date also show on their day as an outlined bubble with a tick box; overdue ones show on today and are marked "!" in the box.
9. **Month order:** this month on top, or at the bottom with later months above it.
10. **Font**, **Text size** and **Letter spacing:** Ubuntu Bold (default), Ubuntu or DejaVu Sans Bold; the event text size in pixels (17 by default, the whole-year view scales it down); and letter spacing in half-pixel steps (below 0 fits more of each name; letters never touch and word gaps stay full).
11. **Colours:** one per calendar and for holidays: blue, green, red, yellow, black, purple or orange, filled or outlined. Purple and orange aren't panel inks, so the panel mixes them.

A page goes out right after you save. Change it with the calendar's ⚙ button on the integration page. Each calendar page gets its own device, linked under the panel, with an **Update calendar** button, a **Sent** time and a **Preview** of the page.

Titles are shown exactly as named in your calendars, with short start times ("6p", "5:30p"), one per line in a coloured bubble. Lines and fills use the panel's inks exactly so they come out solid; the Preview shows the panel's real, duller colours. Events lasting several days are bars across the days. An event on two calendars is drawn once with a slanted end in the other calendar's colour. A legend at the top shows whose colour is whose. Text is drawn solid, with no grey edges, which keeps it crisp on e-paper.

## Entities

- **Picture:** pick a picture from Media → My media → Unsung to show it
- **Sensors:** battery, power source, last image delivered
- **Binary sensors:** awake, charging
- **Settings, as in Samsung's app:** orientation, sleep after, background colour, picture mode (vivid / text / custom), brightness, contrast, gamma, colour (used by the custom picture mode), daily screen refresh time, panel name, button lock, USB lock, network standby (needed for remote wake), sleep right after new content
- **Buttons:** wake, sleep now, resend last image, redraw screen (a full redraw that clears ghosting), refresh screen preview
- **Images:** last image sent; screen preview (the panel's own capture of what it shows)

The panel's content source is switched to "mobile" automatically whenever Home Assistant sends a picture (pictures from Home Assistant only show in that mode). Its dropdown is hidden by default.

## Keeping the panel's address

The integration remembers the panel's IP address. If your router gives the panel a new one,
Home Assistant notices from its DHCP traffic (matched by the panel's MAC address) and updates
it automatically. A DHCP reservation in your router is still the most reliable setup.

## How it works

The panel is controlled with Samsung's Secure MDC protocol (TLS on TCP 1515, PIN auth).
To change the picture, HA serves a small JSON manifest and the PNG from its own web server
(at `/api/emdx/<random token>/…`; the panel cannot send credentials) and sends the panel
MDC command `C7 53` with the manifest URL. The panel downloads both and redraws in about 20 s.
A sleeping panel is woken with Wake-on-LAN, which requires network standby to be on.

Status checks never wake a sleeping panel. While it sleeps, the last known values stay visible,
and **Awake** shows off.

## Credits

The MDC and content protocol was worked out by decompiling the Samsung E-Paper Android app, and cross-checked against:
[a-elkaim/emdx-controller](https://github.com/a-elkaim/emdx-controller) (ISC),
[Here-Be-Dragons/samsung-epaper-calendar](https://github.com/Here-Be-Dragons/samsung-epaper-calendar) (MIT),
[lexdoudkin/frontpage](https://github.com/lexdoudkin/frontpage) (MIT),
[fayep/Joyous](https://github.com/fayep/Joyous) and
[vgavro/samsung-mdc](https://github.com/vgavro/samsung-mdc).
## License

MIT
