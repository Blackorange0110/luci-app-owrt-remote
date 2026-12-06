# BlackorangeHUB Brand Core

Reference: approved BlackorangeHUB Design v1.0, saved as `BlackorangeHUB-design-v1.0.png`. Source PNG SHA-256 `b12ba4bd88819f0425d359256fd1ac233319c75f663333f7e464a35f99e4eef6`. The network mark was drawn as vector geometry. The wordmark uses Inter glyph outlines.

[Brand assets preview](./preview.png)

## Asset workflow

- [Shared palette and typography](./tokens.json) drives the Hub and LuCI stylesheet and Android color resources.
- `vps/static/` contains the wordmark, compact and monochrome mark, PNG/ICO/SVG favicons and Apple Touch Icon.
- Android uses a vector launcher icon, an adaptive foreground on the shared dark background, a pre-Android-12 launch drawable and native Android 12+ splash resources.
- The Hub and router CGI embed the web fonts, so loaded pages can render without a font CDN. Font sources and licenses are in [Android bundled fonts](../android/app/src/main/assets/fonts/SOURCE.txt).
- The existing lightweight preset uses the same palette and disables the brand wave and glow. Orange primary controls use the background token for text.

To regenerate with Python, install the pinned dependencies, then run:

~~~sh
python -m pip install -r branding/requirements.txt
python scripts/build-hub-branding.py --preview .test-output/brand-core-preview
python scripts/embed-dashboard-design.py
python scripts/router-update-manifest.py
~~~

Generator dependency versions are pinned in [`requirements.txt`](./requirements.txt) (Pillow 13.0.0, fonttools 4.69.1, Brotli 1.2.1). They reproduce the committed assets exactly; a fontTools or Brotli bump can silently change the woff2 output, so verify with `--check` after any change.

`--check` on both branding scripts verifies the exported and embedded assets. During release preparation, the router inventory must be signed after all changes to its files are complete. Brand Core does not rotate or regenerate signing keys.
