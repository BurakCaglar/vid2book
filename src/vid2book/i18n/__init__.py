"""Interface strings of the generated documents.

One YAML file per language. A language without a file, or a key missing from its
file, falls back to English, so adding a language never needs a code change.
"""

from __future__ import annotations

from functools import cache
from importlib import resources

import yaml

from vid2book.schemas.base import base_language

RTL_LANGUAGES = frozenset({"ar", "he", "fa", "ur"})

# English names for the languages named in prompts; other codes are passed as codes.
_LANGUAGE_NAMES = {
    "ar": "Arabic",
    "de": "German",
    "en": "English",
    "es": "Spanish",
    "fa": "Persian",
    "fr": "French",
    "he": "Hebrew",
    "hi": "Hindi",
    "id": "Indonesian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "nl": "Dutch",
    "pl": "Polish",
    "pt": "Portuguese",
    "ru": "Russian",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
    "zh": "Chinese",
}


def _read(language: str) -> dict[str, str]:
    resource = resources.files(__package__).joinpath(f"{language}.yaml")
    if not resource.is_file():
        return {}
    data = yaml.safe_load(resource.read_text(encoding="utf-8")) or {}
    return {str(key): str(value) for key, value in data.items()}


@cache
def load_strings(language: str) -> dict[str, str]:
    """Strings for ``language``: exact tag, then its base language, then English."""
    strings = _read("en")
    for candidate in dict.fromkeys((base_language(language), language)):
        if candidate != "en":
            strings.update(_read(candidate))
    return strings


def text_direction(language: str) -> str:
    return "rtl" if base_language(language) in RTL_LANGUAGES else "ltr"


def language_name(language: str) -> str:
    """How a prompt refers to a language: 'Turkish (tr)', or the bare tag if unknown."""
    name = _LANGUAGE_NAMES.get(base_language(language))
    return f"{name} ({language})" if name else f"the language with the code '{language}'"
