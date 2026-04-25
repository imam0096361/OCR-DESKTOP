from __future__ import annotations

from ocr_workstation.text_utils import clean_newspaper_layout_text, reorder_marked_cloud_text


def test_newspaper_layout_cleaner_drops_page_marker() -> None:
    raw = """[PAGE 1]
Interview

Teaching the Philosophy behind the Art

FAYZA HAQ

Giving up a promising career as a photographer.
"""
    cleaned = clean_newspaper_layout_text(raw)
    assert "[PAGE 1]" not in cleaned
    assert "Interview" in cleaned
    assert "Teaching the Philosophy behind the Art" in cleaned


def test_marked_cloud_text_moves_headline_and_left_column_first() -> None:
    raw = """sive containers of news but sensitive to user participation and feedback if you do not like the way a particular story is written you can instantly write your own account or analysis.

[Caption]: For teenagers, going on-line is a way of life.

[Headline]: Newspapers will always have one major advantage over their online counterparts: analysis.

age teenager would dwarf the best diplomat in the United Nations intimidating simply because despite all my efforts to stay in the groove.
Besides, online videos, blogs and websites are not pas-
"""
    cleaned = reorder_marked_cloud_text(raw)
    assert cleaned.startswith("Newspapers will always have one major advantage")
    assert cleaned.index("age teenager") < cleaned.index("sive containers")


def test_marked_cloud_text_recovers_section_byline_and_footer() -> None:
    raw = """The Mystery Of Pan Am Flight 103

[Caption]: YED ZAIN AL-MAHMOOD

International The Scottish government says it freed "Lockerbie Bomber" Abdul Basit Al-Megrahi on compassionate grounds since he is dying of cancer. Al-Megrahi may be entirely innocent. She was named Maid of the Seas. A proud Boeing 747 of the Pan American fleet began her final fateful journey homeward. The clothes were traced to a Malta shopThe Star 28
"""
    cleaned = reorder_marked_cloud_text(raw)
    assert cleaned.startswith("International\n\nThe Mystery Of Pan Am Flight 103")
    assert "[Caption]: YED ZAIN AL-MAHMOOD" not in cleaned
    assert "YED ZAIN AL-MAHMOOD" in cleaned
    assert "International The Scottish" not in cleaned
    assert "The Star 28" not in cleaned


def test_marked_cloud_text_moves_caption_after_special_feature_body() -> None:
    raw = """[Caption]: A North Korean naval unit at Nampo City.

Special Feature Bangladesh needs to take Myanmar's recent military ambition seriously. The country's relationship with its eastern neighbour remains unstable. Myanmar under the leadership of the ruling Generals is a prison for small ethnic minorities. The Myanmarese junta's growing fondness of the North Korean regime spells disaster for the region. The Star 16
"""
    cleaned = reorder_marked_cloud_text(raw)
    assert cleaned.startswith("Special Feature\n\nBangladesh needs to take Myanmar")
    assert cleaned.index("Bangladesh needs") < cleaned.index("[Caption]: A North Korean naval unit")
    assert "Special Feature Bangladesh" not in cleaned
    assert "The Star 16" not in cleaned
