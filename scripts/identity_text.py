"""Strict parsing shared by rule setup and runtime identity verification."""
import re


LABELLED_ID = re.compile(r"(?:门店|店铺|商家)\s*(?:ID|编号)\s*[:：]?\s*([A-Za-z0-9_-]{1,128})", re.IGNORECASE)


def store_id_text(value, mode='plain'):
    value = (value or '').strip()
    if mode == 'plain':
        return value if value and len(value) <= 128 else None
    if mode == 'labelled_id':
        match = LABELLED_ID.fullmatch(value)
        return match.group(1) if match else None
    return None


def selection_mode(value, expected):
    if not expected or len(expected) > 128:
        raise ValueError('平台门店 ID 无效')
    for mode in ('plain', 'labelled_id'):
        if store_id_text(value, mode) == expected:
            return mode
    raise ValueError('选中的内容不等于平台门店 ID；请选择当前门店 ID 本身或“门店 ID：…”这一行。')
