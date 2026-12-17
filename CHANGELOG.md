# Changelog

## 0.15.0

- New calendar setting **Month order**: this month on top (as before), or this month at the bottom with the later months above it, so the current month sits just above the to-do box.

## 0.14.4

- Removed the **Text on yellow** setting; text in yellow bubbles is always black.

## 0.14.3

- Yellow is now a brighter gold (255, 220, 0), picked from a test sheet on a real panel, with black text.
- Page margins: 12 px at the sides and bottom, and back to 28 px at the top.

## 0.14.2

- New calendar setting **Text on yellow**: black (default) or white text inside filled yellow bubbles.

## 0.14.1

- The calendar page now runs almost to the edge of the screen (6 px instead of 28 px), since the panel's white frame already acts as a border. The months get a little more room.
- **Letter spacing** now goes in half-pixel steps (-0.5 takes a pixel out of every other gap). When tightening, letters never touch (each keeps at least one pixel of white) and the spaces between words stay full, so -1 fits more text without letters running together.

## 0.14.0

- New calendar text: **Ubuntu Bold**, drawn solid (no grey edges) so letters stay crisp on the panel. Picked from side-by-side tests on a real panel.
- New calendar settings: **Font** (Ubuntu Bold, Ubuntu or DejaVu Sans Bold), **Text size** (12 to 22 px, 17 by default) and **Letter spacing** (-2 to +3 px). Day numbers, bubbles and the to-do box grow or shrink with the text size.
- Bundles the Ubuntu fonts (Ubuntu Font Licence) and DejaVu Sans Bold (Bitstream Vera licence) in place of Fira Sans.

## 0.13.2

- The calendar Preview is now drawn directly in the panel's real ink colours, with smooth text and solid yellow, instead of imitating the panel's dot pattern (which made text and yellow look speckled). What goes to the panel is unchanged.

## 0.13.1

- To-do lists: pick up to two lists (**To-do list** and **Second to-do list**); each is headed with the list's own name. The task box shrinks to fit when the lists are short, giving the months more room. An empty list shows "All done".

## 0.13.0

- **To-do lists on the calendar page:** pick any to-do lists (Google Tasks, Local to-do, Shopping list…). Open items go in a box at the bottom, one section per list, in the same size text as the events. Items with a due date also show on their day as an outlined bubble with a tick box, first on the day; overdue ones show on today and are marked "!" in the box. Completed items drop off.

## 0.12.3

- The calendar Preview now matches the panel: colours that aren't inks (the golden yellow, soft text edges) are mixed from ink dots the way the panel does it, and each ink is shown in the colour measured from a photo of a real panel. What goes to the panel is unchanged.

## 0.12.2

- Text is drawn the normal, smooth way again (the solid-ink text looked blocky on the panel).
- The preview shows yellow the same as before.

## 0.12.1

- Letters and numbers have their true shapes again (no more blocky, goofy glyphs): text is drawn smooth at 4x size, then cut to solid ink, so it stays crisp on the panel.
- Yellow is the warmer golden yellow again (the panel mixes it), and month titles are black.

## 0.12.0

- **Crisper on the panel:** the calendar is drawn in the panel's six inks exactly, with sharp (unsmoothed) text and whole-pixel lines, so the panel no longer dithers it into speckles. Purple and orange are a fine checkerboard of two inks. The Preview now shows the panel's real, duller colours, so it matches what you see.
- Day numbers are smaller, in a row the height of a bubble, so more events fit. Quiet weeks shrink more, and multi-day bars share a row with holidays when they don't overlap, so fewer "+2 more".
- Start times are back ("6p", "5:30p").
- Removed the "Colour the day number" option (dots are better). Dot calendars show as a dot in the legend.

## 0.11.0

- Calendar page: day numbers are black (no more red weekends or holidays), each month has a full outside border, and week lines are the same thickness as day lines.
- New calendar settings: **Colour the day number** (pick calendars and a colour each), **Dots beside the day number** (pick calendars and a colour each), and a small **7-day weather forecast** left of the day number.

## 0.10.0

- **Calendar is back inside Unsung**, as **Add calendar** under each panel on the integration page (one install, one link). Same screens as before: calendars, holiday calendar, view, how often, busy-only calendars, then a colour per calendar. Each calendar page gets its own device under the panel with Update calendar, Sent and Preview. The separate Unsung Calendar integration isn't needed.

## 0.9.0

- The old calendar page settings and the `emdx.show_calendar` action were removed.
- **Picture dropdown** on the device page: upload to Media → My media → Unsung, then pick a picture to show it.
- **More of the Samsung app's settings:** picture mode, brightness, contrast, gamma, colour, daily screen refresh time, panel name, button lock, USB lock, and a Redraw screen button.
- The content source is set to "mobile" automatically before sending, so its dropdown is hidden by default.
- **Bluetooth setup removed.** Add panels by IP address and PIN.
- Configure now opens straight to the connection settings.

## 0.8.4

- Back to the slanted end for shared events, now cut from the same bubble shape so it lines up exactly (no bump where the colours meet).

## 0.8.3

- Shared events now show a small dot in each other calendar's colour instead of a slanted end.

## 0.8.2

- An event on several calendars (the same name on the same day) is drawn once, in its first calendar's colour with a slanted end in each other calendar's colour.

## 0.8.1

- Holidays sit at the top of their day, above trips and events.
- The colour legend is centred.
- No times in front of event names (the Show calendar action can still add them with `show_times`).

## 0.8.0

- Pick each calendar's colour, and the holidays' colour, in the calendar page settings (a second page after picking calendars). Blue, green, red, yellow, black, purple or orange, each filled or outlined.
- The Show calendar action takes the same `colors` and `holiday_color`.

## 0.7.0

- New light look for the calendar page: every event is a bubble in its calendar's colour, one line each, with smaller text so most names fit.
- Legend at the top shows which colour is whose (and holidays).
- Multi-day events take their calendar's colour and stack when they overlap; the same trip on two calendars is drawn once.
- Busier months get more of the page. Today is a blue circle.

## 0.6.0

- Titles are shown exactly as named in your calendar. The automatic tidying and the private words setting are gone, so you control the names.
- Long names wrap onto extra lines instead of being cut off, and busy weeks get more room than quiet ones.
- Timed events that run over several days (a weekend away) are drawn as bands too.

## 0.5.0

- **Calendar page in the panel's settings** (Configure → Calendar page): pick calendars, private calendars, a holiday calendar, the view and how often to update. No automation needed, and it rolls over to the new year or month by itself.
- Works for anyone's calendars: titles are tidied up generically, private calendars show only "<name> busy", and titles with private words (doctor, dentist, therapy…) show as "Appt".
- A legend shows whose colour is whose when several calendars are combined.
- New **Update calendar** button.

## 0.4.0

- New action **Show calendar**: draws events from your Home Assistant calendars as a whole year or three months (with times) and sends it to the panel. Combine calendars, mark holidays, show trips as bands, and rename or hide private events.
- Run it from an automation (for example every 6 hours); an unchanged page doesn't make the panel redraw.
- Bundles the Fira Sans font (SIL Open Font License).

## 0.3.2

- Sending an image now uses one shared path for the Show image action, and images picked or uploaded through Home Assistant's media picker are covered by tests.

## 0.3.1

- New icon: the original flat panel, now portrait with a thin white bezel and no stand.
- Releases are now published automatically, so HACS shows version numbers instead of commit hashes.

## 0.3.0

- Integration icon and logos, shown by Home Assistant 2026.3 and newer.
- The panel's IP address is followed automatically when it changes (DHCP, matched by MAC address).
- AI disclosure in the README.

## 0.2.0

- Set up a new or factory-reset panel over Bluetooth from Home Assistant: Wi-Fi, PIN, name and content source, with no Samsung app.
- Samsung's terms and conditions are only accepted when you agree to them.

## 0.1.0

- First version: add a panel by IP address and PIN, send images (media, URL, camera or image entity, file), change settings, wake and sleep, and see a preview of the screen.
