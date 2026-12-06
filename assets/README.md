# Optional Local Assets

No copyrighted game artwork, character portraits, or attribute icons are bundled in this repository.

To enable optional icons in `card_render.py`, place them locally under the paths below (automatically ignored by `.gitignore`):

1. **Chibi Avatars** → `assets/avatars/`
   - Filenames prefixed with the two-digit character ID: `01_name.png` – `26_name.png` (`.png` / `.webp` / `.jpg`)
   - If absent, the header omits the avatar cleanly and shifts the title block left.

2. **Attribute Icons** → `assets/attributes/`
   - Case-insensitive filenames: `Cool.webp`, `Cute.webp`, `Happy.webp`, `Mysterious.webp`, `Pure.webp` (`.png` / `.jpg` also supported)
   - If absent, the attribute badge falls back to a solid tinted pill.
