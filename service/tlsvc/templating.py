"""Number templates: "残り3回" and "残り12回" share one entry "残り{0}回".

Mirrors the logic in agent/hook.js (keep them identical). Text that already contains braces
is never templated, so .NET format strings from the game's tables are left alone.
"""
import re

DIGITS = re.compile(r"[0-9０-９]+(?:[.,][0-9０-９]+)*")
TAG = re.compile(r"<[^<>\n]{1,80}>")          # rich-text tags: their digits are attributes, not text
SLOT = re.compile(r"\{(\d+)\}")
FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")


def templatize(text: str):
    """Return (template, numbers) or None when the text has no numbers to template."""
    if "{" in text or "}" in text:
        return None
    nums = []

    def sub(m):
        nums.append(m.group(0))
        return "{%d}" % (len(nums) - 1)

    parts, pos = [], 0
    for m in TAG.finditer(text):
        parts.append(DIGITS.sub(sub, text[pos:m.start()]))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(DIGITS.sub(sub, text[pos:]))
    return ("".join(parts), nums) if nums else None


def fill(template_translation: str, nums) -> str:
    def sub(m):
        i = int(m.group(1))
        return nums[i].translate(FULLWIDTH) if i < len(nums) else m.group(0)

    return SLOT.sub(sub, template_translation)
