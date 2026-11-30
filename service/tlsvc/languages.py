"""Target languages: only those the game's own font (BO Kakumin Pro) can render.

Verified against the font's character map (all letters incl. accents present). Excluded because
the font lacks the script: Korean, Simplified Chinese, Vietnamese, Thai, Hindi, Bengali, Arabic.
`plamo` = the language is in PLaMo 3 Translate's supported output list.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    plamo: str = ""   # PLaMo output code, empty when PLaMo can't produce this language


LANGUAGES = [
    Language("en", "English", "en"),
    Language("fr", "French", "fr"),
    Language("de", "German", "de"),
    Language("es", "Spanish", "es"),
    Language("pt-BR", "Portuguese (Brazil)"),
    Language("pt-PT", "Portuguese (Portugal)"),
    Language("it", "Italian", "it"),
    Language("nl", "Dutch", "nl"),
    Language("id", "Indonesian", "id"),
    Language("ru", "Russian", "ru"),
    Language("zh-hant", "Traditional Chinese", "zh-hant"),
]
BY_CODE = {lang.code: lang for lang in LANGUAGES}


def get(code: str) -> Language:
    return BY_CODE.get(code, LANGUAGES[0])
