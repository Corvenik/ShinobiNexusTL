"""Text in pictures (OCR), shown as an overlay on the game window.

Approach adapted from DanteTL (Apache-2.0, https://github.com/nhmelo/danteTL): MeikiOCR (Apache-2.0,
https://github.com/rtr46/meikiocr) on the CPU, capture of the game window only, and a click-through
overlay that places the translation over the Japanese.

The text hook translates everything the game draws through its text components, and the news pages
are translated inside the game's own browser. OCR handles what neither can reach: text drawn into
pictures (buttons, banners, titles). Every line OCR finds is compared with the text the hook and the
news pages have shown, so nothing is translated twice.
"""
