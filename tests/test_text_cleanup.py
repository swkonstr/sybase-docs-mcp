from lib.text_cleanup import cleanup_text


def test_cleanup_text_normalizes_mojibake_and_newlines() -> None:
    raw = 'A тАЬBтАЭ\r\n\r\n\r\nC\u00a0D'
    assert cleanup_text(raw) == 'A "B"\n\nC D'
