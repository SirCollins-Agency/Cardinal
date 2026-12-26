# Cardinal Brand & Identity Package

Cardinal's visual identity is built around a distinctive 3D-styled cardinal-bird emblem fused with a large flowing **C**-shaped body. It is delivered as three independent source systems so product, docs and marketing can use it consistently.

## Palette

| Token | Hex | Use |
|---|---|---|
| Cardinal Red | `#FF5260 → #ED263E → #A80D2A` | Crest and red accent |
| Feather Purple | `#5944FF → #4822D9 → #190B65` | Rear feathers |
| Feather Violet | `#7548FF → #3210A5` | Lower feather |
| Turquoise / Cyan | `#36F4E8 → #00C9CE → #087D88 → #06434D` | Flowing C body |
| Beak Gold → Teal | `#F1D99B → #77CDAA → #008F88` | Beak |
| Ink | `#070A12` / `#0A0F1D` | Dark fields |
| Cloud | `#F4F7FB` | Light wordmark on dark |

## Deliverables (`Cardinal%20Brand%20Kit/`)

| File | Purpose |
|---|---|
| `cardinal-emblem.svg` | Perfected full-colour emblem-only symbol (gradients, highlights, white eye) |
| `cardinal-symbol-small.svg` | Small-size simplification for favicons, widgets and launcher foregrounds |
| `cardinal-emblem-mono-white.svg` | Single-colour white emblem with eye cut-out (allowed on dark/coloured fields) |
| `cardinal-emblem-mono-purple.svg` | Single-colour purple emblem with eye cut-out |
| `cardinal-wordmark.svg` | Custom geometric `CARDINAL` lettering, drawn as strokes (no font dependency) |
| `cardinal-lockup-vertical.svg` | Emblem above wordmark above `UNIVERSAL • AGENTIC • TRUSTWORTHY` |
| `cardinal-lockup-vertical-no-tagline.svg` | Emblem + wordmark |
| `cardinal-lockup-horizontal.svg` | Horizontal emblem + wordmark + tagline |
| `cardinal-lockup-horizontal-no-tagline.svg` | Horizontal emblem + wordmark (README header) |
| `png/*` | Rendered previews, dark app icon (`cardinal-app-icon-512.png`, 192), wordmark-on-dark |

Android launcher assets are generated from the emblem into adaptive-icon foreground/monochrome density buckets (`for Android/kotlin_app/src/main/res/mipmap-*/ic_launcher_{foreground,monochrome}.png`) over the `ic_launcher_background.xml` ink gradient. The foreground keeps the emblem inside the adaptive safe zone.

## Usage rules

- Keep clear space around the emblem of at least 12% of its width.
- Use the full-colour emblem on dark/neutral fields. On single-colour surfaces use the monochrome white or purple cut-out.
- Use the small-size symbol at 48 px or below; do not shrink the full-highlight artwork below 96 px.
- Do not stretch, rotate, recolour outside the palette, add outlines/shadows, or place the wordmark inside the emblem.
- The tagline is always uppercase with bullet separators: `UNIVERSAL • AGENTIC • TRUSTWORTHY`.
- Files are original Cardinal assets released under Apache-2.0 with the project.

This identity is an original vector interpretation of the Cardinal brief, not a claim of exact reproduction of any reference image.
