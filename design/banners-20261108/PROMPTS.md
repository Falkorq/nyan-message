# Built-in image_gen usage

Rejected legacy compositing workflow. Current complete-image prompts:
FULL_IMAGEGEN_PROMPTS.md and REFERRALS_REVISION.md. Do not use this old recipe
to replace the final imagegen PNG files.

The character RGB is never generated or used from the edited result.

Background: STYLE REFERENCE ONLY; near-black deep plum #160f1e, crisp lavender
ribbons #d5b2fb, broad diagonal strokes, left 58% negative space, flat editorial
graphic backdrop. No characters, people, faces, silhouettes, text, logos,
watermarks, glow, 3D, frames or badges. Landscape 16:9 matching the supplied banner.

Matte (one call per original art): BACKGROUND REMOVAL ONLY. Preserve exact square
framing, subject position, scale, cropping, expression, proportions, line work,
colors, clothing, hands, hair and ears. No centering, padding, extension,
reconstruction, retouch or redraw. True alpha; remove backdrop pockets.
Use ONLY the resulting alpha matte over the untouched original JPEG.

Final composition: scripts/compose_bot_banners.js. Original JPEG and existing
SVG wordmark are embedded as immutable image/vector layers. Background and
alpha mattes were produced with the built-in image_gen tool; no CLI/API fallback.
