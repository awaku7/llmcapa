"""Tests for growing the Hugging Face tag master table on save."""

from __future__ import annotations

import _scrape_huggingface
import pytest

from llmcapa import _masters as masters
from llmcapa._masters import encode_huggingface_tags

MASTERS_SOURCE = (
    "HUGGINGFACE_TAGS: tuple[str, ...] = (\n"
    '    "pytorch",\n'
    '    "tf",\n'
    ")\n"
    "\n"
    "_HUGGINGFACE_TAG_IDS: dict[str, int] = {\n"
    "    tag: index for index, tag in enumerate(HUGGINGFACE_TAGS)\n"
    "}\n"
)


def test_append_master_tags(tmp_path) -> None:
    masters_file = tmp_path / "_masters.py"
    masters_file.write_text(MASTERS_SOURCE, encoding="utf-8")
    _scrape_huggingface.append_master_tags(["new-tag", "日本語"], masters_file)
    text = masters_file.read_text(encoding="utf-8")
    assert '    "pytorch",\n    "tf",\n    "new-tag",\n    "日本語",\n)\n' in text


def test_append_master_tags_missing_terminator(tmp_path) -> None:
    masters_file = tmp_path / "_masters.py"
    masters_file.write_text("SOMETHING_ELSE = ()\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="terminator not found"):
        _scrape_huggingface.append_master_tags(["new-tag"], masters_file)


def test_register_new_tags_appends_sorted_and_enables_encoding(tmp_path) -> None:
    masters_file = tmp_path / "_masters.py"
    masters_file.write_text(MASTERS_SOURCE, encoding="utf-8")
    known_tag = masters.HUGGINGFACE_TAGS[0]
    new_tag = "tag-from-test-register-new-tags"
    other_new_tag = "aaa-tag-from-test-register-new-tags"
    record = {"extra": {"huggingface_tags": [known_tag, new_tag, other_new_tag, 7]}}
    saved_tags = masters.HUGGINGFACE_TAGS
    saved_ids = dict(masters._HUGGINGFACE_TAG_IDS)
    try:
        added = _scrape_huggingface.register_new_tags([record], masters_file)
        # New tags come back sorted, ready to append after the known range.
        assert added == [other_new_tag, new_tag]
        text = masters_file.read_text(encoding="utf-8")
        assert f'    "{other_new_tag}",\n    "{new_tag}",\n)\n' in text
        encoded = encode_huggingface_tags(record)
        assert encoded["extra"]["huggingface_tags"] == [
            0,
            len(saved_tags) + 1,
            len(saved_tags),
            7,
        ]
    finally:
        masters.HUGGINGFACE_TAGS = saved_tags
        masters._HUGGINGFACE_TAG_IDS.clear()
        masters._HUGGINGFACE_TAG_IDS.update(saved_ids)


def test_register_new_tags_without_unknown_tags_touches_nothing(tmp_path) -> None:
    masters_file = tmp_path / "_masters.py"  # never created
    known_tag = masters.HUGGINGFACE_TAGS[0]
    record = {"extra": {"huggingface_tags": [known_tag, 3]}}
    assert _scrape_huggingface.register_new_tags([record], masters_file) == []
    assert not masters_file.exists()
