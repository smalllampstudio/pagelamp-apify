from src.site import build_llms_txt, canonical, in_scope, scope_of


def test_scope_from_start_url():
    assert scope_of("https://x.com/docs/intro") == ("x.com", "/docs/")
    assert scope_of("https://x.com/docs/") == ("x.com", "/docs/")
    assert scope_of("https://x.com") == ("x.com", "/")


def test_in_scope():
    s = ("x.com", "/docs/")
    assert in_scope("https://x.com/docs/a", s)
    assert in_scope("https://x.com/docs", s)
    assert not in_scope("https://x.com/blog/a", s)
    assert not in_scope("https://y.com/docs/a", s)
    assert not in_scope("https://x.com/docs/file.pdf", s)


def test_canonical():
    assert canonical("https://X.com/docs/a/#top") == "https://x.com/docs/a"
    assert canonical("https://x.com") == "https://x.com/"


def test_llms_txt():
    out = build_llms_txt("Docs", "https://x.com/docs", [{"url": "https://x.com/docs/a", "title": "A [beta]"}])
    assert out.startswith("# Docs\n") and "- [A (beta)](https://x.com/docs/a)" in out
