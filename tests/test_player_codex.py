from world_engine.player_codex import ARTICLES, SECTIONS, SYSTEMS, LIFE, WORLD, ADVENTURE, find, note


def test_every_row_has_a_unique_article_and_menu():
    ids = [i for group in SECTIONS.values() for i in group]
    assert ids == list(range(1,159))
    assert len(LIFE)+len(WORLD)+len(ADVENTURE) == len(ARTICLES) == len(ids)
    assert set(ids) == set(ARTICLES)
    assert {start for _, starts in SYSTEMS.values() for start in starts} == {group[0] for group in SECTIONS.values()}
    for key, (title, text, aliases) in ARTICLES.items():
        assert title and text and aliases and key in find(title)
        assert find(f"{key:03}") == [key]


def test_lookup():
    assert 130 == find("WAR")[0]
    assert 113 in find("cult")
    assert find("inn") and find("build house")
    assert not find("zzzzqqqq")
    assert "unconfirmed" in note(95)
    assert "Limited" in note(17)


def test_window_navigation_without_save():
    import tkinter as tk
    from tkinter import ttk
    from player_guide import Guide
    import pytest
    try:
        root = tk.Tk()
    except tk.TclError as error:
        pytest.skip(str(error))
    root.withdraw()
    try:
        tab = ttk.Frame(root)
        guide = Guide(tab)
        for group in SYSTEMS:
            guide.show(group)
        for name in SECTIONS:
            guide.show(name)
        for key in ARTICLES:
            guide.show(key)
            assert ARTICLES[key][0] in guide.page.get("1.0","end")
        guide.query.set("cult")
        guide.open_first()
        root.update()
        assert guide.current == 113
        guide.show(114)
        guide.previous()
        assert guide.current == 113
        guide.query.set("zzzzqqqq")
        assert guide.current is None
        guide.home()
        assert len(guide.tree.get_children()) == 8
    finally:
        root.destroy()

