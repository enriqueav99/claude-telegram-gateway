from pathlib import Path

from handlers import claude as ch
from modules import session_store as ss


def test_to_tg_markdown_converts_bold_outside_code() -> None:
    assert ch._to_tg_markdown("before **bold** after") == "before *bold* after"


def test_to_tg_markdown_leaves_code_span_untouched() -> None:
    text = "text `**not bold**` more"
    assert ch._to_tg_markdown(text) == text


def test_to_tg_markdown_leaves_code_block_untouched() -> None:
    text = "before ```code **not bold** here``` after"
    assert "```code **not bold** here```" in ch._to_tg_markdown(text)


def test_split_short_text_single_page() -> None:
    assert ch._split("hola") == ["hola"]


def test_split_long_text_multiple_pages() -> None:
    text = "a" * (ch.MAX_MSG * 2 + 5)
    pages = ch._split(text)
    assert len(pages) == 3
    assert "".join(pages) == text
    assert all(len(p) <= ch.MAX_MSG for p in pages)


def test_auto_name_finds_first_free_slot(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ss, "SESSIONS_FILE", tmp_path / "sessions.json")
    store = ss.SessionStore()
    store.create("chat1", "sesion-1")
    store.create("chat1", "sesion-2")
    assert ch._auto_name(store, "chat1") == "sesion-3"


def test_auto_name_empty_store(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ss, "SESSIONS_FILE", tmp_path / "sessions.json")
    store = ss.SessionStore()
    assert ch._auto_name(store, "chat1") == "sesion-1"
