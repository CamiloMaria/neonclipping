---
# Front matter and the stylesheets (pegao.css, style.css, campaigns.css) carry the same values: tests/test_design_tokens.py parses both and fails when they drift.
# When they differ, the stylesheet wins and this file is corrected.
# Unprefixed colors are the dark theme (the default); a `light-` key is the light theme's value, and a token with no
# `light-` key has the same value in both themes.
name: Pegao
description: Dark-first, Spanish-first clipping app. Warm graphite shell, inset panel, hairlines, one mango primary per state, a barcode of chat speed.
style: dark brand, one primary action per state
colors:
  # brand slot: Mango
  primary: "#FF8A1F"
  light-primary: "#E06A00"
  primary-bright: "#FFB25C"
  light-primary-bright: "#A14600"
  on-primary: "#1A1208"
  accent: "#FFC857"
  light-accent: "#7A5700"
  # entity hues: 1 clips, 2 live, 3 YouTube, 4 creators, 5 campaigns, 6 system
  hue-1: "#FF8A1F"
  light-hue-1: "#A14600"
  hue-2: "#FF5A4E"
  light-hue-2: "#B42318"
  hue-3: "#FFC857"
  light-hue-3: "#7A5700"
  hue-4: "#3DD68C"
  light-hue-4: "#157347"
  hue-5: "#7AA2FF"
  light-hue-5: "#2F55C8"
  hue-6: "#B48CFF"
  light-hue-6: "#6B3FD0"
  # surfaces and text
  shell: "#141210"
  light-shell: "#F6F3EF"
  panel: "#1C1916"
  light-panel: "#FFFFFF"
  sunken: "#110F0D"
  light-sunken: "#EDE8E2"
  raised: "#25211C"
  light-raised: "#F6F3EF"
  media: "#0E0C0B"
  text-on-media: "#B9B0A5"
  hairline: "#2E2923"
  light-hairline: "#E4DED6"
  hairline-strong: "#443D34"
  light-hairline-strong: "#CFC7BC"
  text: "#F3EEE8"
  light-text: "#1D1915"
  text-secondary: "#CFC7BD"
  light-text-secondary: "#4A433B"
  text-muted: "#A39A8F"
  light-text-muted: "#655C53"
  focus: "#FF8A1F"
  light-focus: "#E06A00"
  # status text colours (each one also carries a dot or an icon and a word)
  success: "#3DD68C"
  light-success: "#157347"
  danger: "#FF8078"
  light-danger: "#B42318"
  warning: "#FFC857"
  light-warning: "#8F5400"
  info: "#7AA2FF"
  light-info: "#2447B8"
  live: "#FF8078"
  light-live: "#B42318"
  # the signature chart: normal bars, and the bar of a clip cut
  chart-on: "#FFB25C"
  light-chart-on: "#A14600"
  chart-cut: "#FF5A4E"
  light-chart-cut: "#B42318"
typography:
  # sans is the body rule, title the page titles, kpi the campaign payout figure (36px is the top of its clamp),
  # label the mono group label and field-label the form label (it keeps the body's Inter)
  sans:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.5
  title:
    fontFamily: Roboto Serif
    fontSize: 30px
    fontWeight: 500
    lineHeight: 1.15
  kpi:
    fontFamily: Roboto Serif
    fontSize: 36px
    fontWeight: 500
    lineHeight: 1
    letterSpacing: -0.04em
    fontFeature: tnum
  label:
    fontFamily: Geist Mono
    fontSize: 11px
    fontWeight: 400
    lineHeight: 1
    letterSpacing: 0.14em
  field-label:
    fontSize: 13px
rounded:
  xs: 6px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 18px
  pill: 999px
spacing:
  inset: 10px
  sidebar: 232px
  panel-padding: 28px 32px
components:
  # height is the min-height of the rule; work-panel is the inset `main`, not the `.panel` card
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    rounded: 10px
    height: 40px
    padding: 0 18px
  button-secondary:
    backgroundColor: transparent
    textColor: "{colors.text}"
    rounded: 10px
    height: 40px
    padding: 0 16px
  work-panel:
    backgroundColor: "{colors.panel}"
    rounded: "{rounded.xl}"
    padding: 28px 32px
  live-card:
    backgroundColor: "{colors.panel}"
    rounded: "{rounded.md}"
    padding: 14px 16px
  nav-item:
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.sm}"
    height: 36px
  nav-item-active:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    rounded: "{rounded.sm}"
  status-pill:
    textColor: "{colors.success}"
    rounded: "{rounded.xs}"
    height: 22px
---

# Pegao design system

Pegao ("eso está pegao": it is a hit) is a local app that cuts live streams and recorded videos into short clips for TikTok and
Facebook, made for Dominican creators. The look is a warm graphite shell with one inset work panel, hairlines, mango as the single
action colour and a barcode of chat speed as its signature. The interface is Spanish by default; English is one setting away.

The tokens live in `pegao.css` (brand slot, both themes, legacy aliases) and the rules that use them in `style.css`, `composer.css`,
`right-bar.css`, `editor.css`, `modes.css`, `campaigns.css` and `youtube-feed.css`. Fonts ship in `fonts/` with their OFL files and are
served by the app itself; nothing is requested from a third party.

## Brand slot

- **Palette: Mango.** `primary` is `#FF8A1F` in dark and `#E06A00` in light. It is a fill only: the one primary button per state, the
  brand mark, the active accent. Text that needs the brand hue uses `primary-bright` (`--brand-text`), which reaches 4.5:1 on the
  surfaces of its theme. The accent is maize, `#FFC857`.
- **Brand mark.** An inline SVG drawn for Pegao: a mango squircle with a play-notch cut out of it, like a clip (`.brand-mark` in
  `index.html`, `/phone-icon.svg` and the favicon from `shortcut.py`). It is never a library glyph. The product name is "Pegao" in
  every visible place: tab title, manifests, phone page, shortcut names and download names.
- **Entity hues.** Hues tint entity icons, pills and series, never panels. Each has a darker light-theme value that reaches 4.5:1 as text on
  the light surfaces (`#FFFFFF`, `#F6F3EF` and `#EDE8E2`).

  | Hue | Dark | Light | Entity and where it shows |
  |---|---|---|---|
  | `hue-1` | `#FF8A1F` | `#A14600` | clips: Create clips, My clips and Clip editor nav icons; the orange stop of the chat-speed meter; the camera box on the frame canvases |
  | `hue-2` | `#FF5A4E` | `#B42318` | live: Live nav icon, live chip dot, live panel border, the top bar live dot, clip-cut bars |
  | `hue-3` | `#FFC857` | `#7A5700` | YouTube videos: nav icon, source marker on the result map |
  | `hue-4` | `#3DD68C` | `#157347` | creators: nav icon; a ready clip marker; the green stop of the chat-speed meter |
  | `hue-5` | `#7AA2FF` | `#2F55C8` | campaigns: nav icon; layout previews; the set box on the frame canvases |
  | `hue-6` | `#B48CFF` | `#6B3FD0` | system: Settings nav icon and the storage bar |

  Live and danger share red, so live always carries its dot and its word, and an error carries its icon and its text. Colour is never
  the only signal.
- **Legacy names.** `--pink`, `--cyan`, `--lime`, `--white`, `--muted`, `--panel`, `--line` and `--bg` stay defined as aliases of the
  new tokens, so older rules and fallbacks such as `var(--pink,#ff4ba5)` render in the new palette.

## Themes

Dark is the default and light is complete. The theme is `data-theme="dark|light"` on `<html>`. A `?theme=light|dark` query overrides it
for that page load only, and the choice made in Settings, Appearance is stored in `localStorage` (`pegao-theme`). It never follows the
operating system setting. Both themes share one set of roles; surfaces are `shell` (page and sidebar), `panel` (the inset work area and
cards), `sunken` (inputs and tracks) and `raised` (hover and skeleton fills), separated by `hairline` and `hairline-strong`.

Text roles `text`, `text-secondary` and `text-muted` reach 4.5:1 on `#FFFFFF` and `#F6F3EF` in light and on the dark surfaces in dark.
`tests/test_pegao_assets.py` checks the light values by luminance, and the browser `contrast` check measures the rendered colours.

## Type

| Role | Face | Where |
|---|---|---|
| UI | Inter 400, 500, 600 | all interface text; body 14px, form labels (`field-label`) 13px, reading text never below 13px |
| Titles and figures | Roboto Serif 500 | page titles (30px), modal titles, the brand name, the campaign payout figure (`kpi`, tabular numbers) |
| Labels | Geist Mono 400, 500 | sidebar group labels (`label`: 11px, uppercase, tracked), key hints, the live clock, IDs |

Caption-style tiles keep their own display faces on purpose: they show what the burned subtitles will look like.

## Layout and shape

The shell is `shell` with a 232px sidebar. The work area is an inset panel 10px from the viewport edges, with a 1px `hairline` and a
radius of 18px (14px on a phone). Inside it the padding is 28 to 32px, so nested elements step down a fixed scale instead of
subtracting a gap: cards 12px, buttons and segmented controls 10px, inputs and selects 8px, pills 6px. At 760px or
less the sidebar becomes a drawer behind a top bar, touch targets are at least 44px, and only boards and tables scroll sideways,
inside their own boxes. Elevation is a hairline plus the shell and panel contrast; popovers take the stronger shadow.

## Signature chart: the barcode of chat speed

The live card shows chat speed as a barcode: one bar per 10-second bucket (`livechart.js`, `.live-bars` in `style.css`), the last
60 buckets, drawn in `chart-on`. A bar that marks a clip cut is `chart-cut` (`hue-2`) and always full height, while a normal bar
never passes 80%, so a cut is told by height and not by colour alone. The strip fills from the page's own polls of the live session
and starts empty after a reload; the card says "desde que abriste esta pestaña". It reads the same wall-clock buckets the server counts
chat in. The line above it says where the clips come from (the AI, a timer or the backup mode), not what the bars show.

## Components

- **Primary button.** One filled `primary` per state, ink `on-primary`, 40px, radius 10px. It is the screen's source action (Start live
  clipping, Make clips); the actions of the panes under it (Export clip, Apply to this clip, Split, Save) are secondary, and in the clip
  editor Export changes is the one filled button. Score bars, progress fills and the barcode are data, not buttons. Secondary buttons are
  outlined; text buttons are underlined. Every interactive part has hover, active, focus (a 2px `focus` ring with offset), disabled and loading states.
- **Status pill.** A dot plus a word, a tinted fill and a 1px tinted border, 22px high, radius 6px.
- **Segmented control.** Buttons with `aria-pressed`; the open one sits on `panel` with a ring.
- **Navigation.** 36px items with a hue-coloured icon and a mono group label; the active item lifts onto `panel` with a hairline. While Create clips shows the live source, En vivo is the active item; with a video, Crear clips is.
- **Menu and toast.** `panel` with a hairline and the stronger shadow.
- **Errors.** An icon, the text and, when there is detail, a disclosure; never colour alone.
- **Field message.** A problem with one input (an empty or invalid link) is a line of `text` with a `danger` icon directly under that input, tied to it with
  `aria-invalid` and `aria-describedby`, and it clears as soon as the value is valid. Text that is not a full link does not light the
  filled primary.
- **Right bar.** It exists on Create clips only (hidden on every other view). Its empty text names the current source (video or live),
  and during a live session it lists that session as a row. The one Make clips button is the composer's; the bar has none.
- **Rows that update while a job runs** (Activity, the queue) keep each row's node while its content is unchanged, so an opened error
  detail and the scroll position stay put; changed rows are built detached.
- **Warning note.** A condition that blocks editing (the clip's source video is gone) is a box in the `warning` tint (icon, cause and what the
  person can do), and the edit tools stay disabled; a library with no clips shows an empty state with Create clips instead of the editor.
- **Phone access** is a status row (off or on, the addresses, the PIN with its New PIN button), not a paragraph; the long explanation is
  behind a "How it works" disclosure.
- **My clips.** The clip grid comes first; the timeline studio and publish panels sit below it, and with no clips only the empty state shows.
- **First paint.** `index.html` carries the static shells and an inline gate that keeps the body hidden until the language and the
  ordered inits are done (2.5s fallback), so the page never shows English or moves after the first visible frame.

## Content

Spanish is the default and `<html lang>` follows the language (`localStorage` `pegao-lang`). Source copy in the code is English and
`i18n-es.js` carries the Spanish, in Dominican vocabulary: "Crear clips", "En vivo", "Mis clips", "Reanudar lote", "gancho" for hook,
"pico del chat" for a chat spike. Sentence case, verbs on buttons, one name per action across the flow, and errors that say what
failed and how to fix it. User content (titles, captions, transcripts) is never translated.

## Deviations, with their reasons

- **Dark ink on the brand fill.** A product UI usually puts white on its accent. White on `#FF8A1F` is 2.4:1 and on `#E06A00` 3.37:1, so the
  primary button takes `on-primary` `#1A1208`: 7.85:1 in dark and 5.50:1 in light.
- **`media` is dark in both themes.** Every video well, the preview canvas, caption-style tiles and the clip player sit on `#0E0C0B`
  in the light theme too, because footage and burned captions must be judged on a dark ground. Text on it uses `text-on-media`
  `#B9B0A5`: 9.12:1 on `#0E0C0B` and 8.74:1 on the dark shell `#141210`.
- **Dark first.** A product UI usually opens light; Pegao is a dark brand and opens dark, with the light theme as an option.
- **Brand as fill and as text.** `primary` is for fills only. The light theme's `primary` `#E06A00` is not a text colour, so text uses
  `primary-bright`.
- **A tool, not a dashboard.** There is no row of KPI cards and no desktop top bar; the work surface is the composer and the live
  card. The serif figure appears for the campaign payout only.
- **Narrower shell.** The sidebar is 232px and the inset panel radius 18px: the work area gets the width.
- **Radius scale.** `rounded` is a nested scale (6, 8, 12, 16, 18px and a pill) so an inner element is always smaller than its container.
  Buttons and segmented controls use a literal 10px, between `sm` and `md`; it is not a token.
- **Mono beyond labels.** Geist Mono also sets the live clock, step numbers and error detail, which are codes in this product.
- **Caption-style tiles** keep their own display faces (see Type).
