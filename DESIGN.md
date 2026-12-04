---
# Front matter and pegao.css carry the same values: tests/test_design_tokens.py parses both and fails when they drift.
# When they differ, the stylesheet wins and this file is corrected.
# Unprefixed colors are the dark theme (the default); a `light-` key is the light theme's value, and a token with no
# `light-` key has the same value in both themes.
name: Pegao
description: Dark-first, Spanish-first clipping app. Warm graphite shell, inset panel, hairlines, one mango primary per state, a barcode of chat speed.
style: the family, dark brand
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
    fontFamily: Inter
    fontSize: 13px
    fontWeight: 500
    lineHeight: 1.2
  mono:
    fontFamily: Geist Mono
    fontSize: 11px
    fontWeight: 400
    letterSpacing: 0.14em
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
  panel:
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
    height: 36px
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
- **Entity hues.** Hues tint entity icons, pills and series, never panels. Each has a darker light-theme value that reads as text on
  both light surfaces.

  | Hue | Dark | Light | Entity |
  |---|---|---|---|
  | `hue-1` | `#FF8A1F` | `#A14600` | clips (Create clips, My clips) |
  | `hue-2` | `#FF5A4E` | `#B42318` | live (Live nav dot, live chip, clip-cut bars) |
  | `hue-3` | `#FFC857` | `#7A5700` | YouTube videos |
  | `hue-4` | `#3DD68C` | `#157347` | creators, and a ready clip marker |
  | `hue-5` | `#7AA2FF` | `#2F55C8` | campaigns, and layout previews |
  | `hue-6` | `#B48CFF` | `#6B3FD0` | system (storage and update bars) |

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
| UI | Inter 400, 500, 600 | all interface text; body 14px, reading text never below 13px |
| Titles and figures | Roboto Serif 500 | page titles, modal titles, the brand name, the campaign payout figure (tabular numbers) |
| Labels | Geist Mono 400, 500 | sidebar group labels (11px, uppercase, tracked), key hints, the live clock, IDs |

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
and starts empty after a reload; the card says "desde que abriste esta pestaña". It reads the same wall-clock buckets the server's
spike detector uses, so what the card shows is what the detector sees.

## Components

- **Primary button.** One filled `primary` per state, ink `on-primary`, 40px, radius 10px. Secondary buttons are outlined; text buttons
  are underlined. Every interactive part has hover, active, focus (a 2px `focus` ring with offset), disabled and loading states.
- **Status pill.** A dot plus a word, a tinted fill and a 1px tinted border, 22px high, radius 6px.
- **Segmented control.** Buttons with `aria-pressed`; the open one sits on `panel` with a ring.
- **Navigation.** 36px items with a hue-coloured icon and a mono group label; the active item lifts onto `panel` with a hairline.
- **Menu and toast.** `panel` with a hairline and the stronger shadow.
- **Errors.** An icon, the text and, when there is detail, a disclosure; never colour alone.

## Content

Spanish is the default and `<html lang>` follows the language (`localStorage` `pegao-lang`). Source copy in the code is English and
`i18n-es.js` carries the Spanish, in Dominican vocabulary: "Crear clips", "En vivo", "Mis clips", "Reanudar lote", "gancho" for hook,
"pico del chat" for a chat spike. Sentence case, verbs on buttons, one name per action across the flow, and errors that say what
failed and how to fix it. User content (titles, captions, transcripts) is never translated.

## Deviations, with their reasons

- **Dark ink on the brand fill.** The family puts white on the accent. White on `#FF8A1F` is 2.4:1 and on `#E06A00` 3.37:1, so the
  primary button takes `on-primary` `#1A1208`: 7.85:1 in dark and 5.50:1 in light.
- **`media` is dark in both themes.** Every video well, the preview canvas, caption-style tiles and the clip player sit on `#0E0C0B`
  in the light theme too, because footage and burned captions must be judged on a dark ground. Text on it uses `text-on-media`
  `#B9B0A5` (8.7:1).
- **Dark first.** The family opens light; Pegao is a dark brand and opens dark, with the light theme as an option.
- **Brand as fill and as text.** `primary` is for fills only. The light theme's `primary` `#E06A00` is not a text colour, so text uses
  `primary-bright`.
- **A tool, not a dashboard.** There is no row of KPI cards and no desktop top bar; the work surface is the composer and the live
  card. The serif figure appears for the campaign payout only.
- **Narrower shell.** The sidebar is 232px and the panel radius 18px, where the family uses 264px and 20px.
- **Mono beyond labels.** Geist Mono also sets the live clock, step numbers and error detail, which are codes in this product.
- **Caption-style tiles** keep their own display faces (see Type).
