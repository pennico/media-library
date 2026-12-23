"""The console page's click map (web/index.html, D107): one entry per button.

A click finds its entry by the button's id (CLICK_ID) or by the data attribute it carries (CLICK_DATA). These tests read
the page's source: no button may carry two keys (the first would win silently), every entry needs a button, and every
button needs an entry or another listener named here. What the entries do is checked in the browser (tools/uicheck).
"""
import os
import re

PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "index.html")
with open(PAGE, encoding="utf-8") as fh:
    SRC = fh.read()

# buttons another listener handles: a form's own button, Edit all's, the search hits, the charts, the health badge, toasts
ELSEWHERE_ID = {"ea-close", "ea-cancel", "pick-db", "pick-x"}
ELSEWHERE_DATA = {"hit", "tv", "ctype", "tm"}
ELSEWHERE_CLASS = {"tact", "tx", "health-b"}


def entries(name):
    start = SRC.index("const {} = {{".format(name))
    block = SRC[start:SRC.index("\n};", start)]
    return [q or w for q, w in re.findall(r'^  (?:"([\w-]+)"|(\w+)): ', block, re.M)]


def tags(names):
    """(line, tag, attributes) of every opening tag in the markup and the templates; a ${...} may hold a '>'."""
    for m in re.finditer(r"<({})\b".format("|".join(names)), SRC):
        i, depth = m.end(), 0
        while i < len(SRC):
            if SRC.startswith("${", i):
                depth, i = depth + 1, i + 2
                continue
            if depth:
                depth += {"{": 1, "}": -1}.get(SRC[i], 0)
            elif SRC[i] == ">":
                break
            i += 1
        yield SRC.count("\n", 0, m.start()) + 1, m.group(1), SRC[m.end():i]


def ids_of(attrs):
    return set(re.findall(r'\bid="([\w-]+)"', attrs))


def data_of(attrs):
    return set(re.findall(r"\bdata-([a-z][\w-]*)", attrs))


BY_ID, BY_DATA = entries("CLICK_ID"), entries("CLICK_DATA")


def test_the_map_is_read_whole():
    assert len(BY_ID) > 50 and len(BY_DATA) > 50


def test_no_entry_is_written_twice():
    for name in ("CLICK_ID", "CLICK_DATA", "BULK"):
        got = entries(name)
        assert sorted(set(got)) == sorted(got), name


def test_a_button_carries_one_key_at_most():
    two = []
    for line, tag, attrs in tags(("button", "input", "tr", "td", "div", "span", "a", "li", "label")):
        keys = ["#" + x for x in ids_of(attrs) & set(BY_ID)] + sorted(data_of(attrs) & set(BY_DATA))
        if len(keys) > 1:
            two.append((line, tag, keys))
    assert two == []


def test_every_entry_has_a_button():
    dead = ["#" + x for x in BY_ID if 'id="{}"'.format(x) not in SRC]
    dead += [x for x in BY_DATA if not re.search(r"(?<!\[)\bdata-{}(?:=|>)".format(x), SRC)]
    assert dead == []


def test_every_selection_bar_button_has_an_entry():
    used = set()
    for value in re.findall(r'(?<!\[)\bdata-bulk="(\w+|\$\{[^}]*\})"', SRC):
        used |= set(re.findall(r'"(\w+)"', value)) if value.startswith("$") else {value}
    assert used == set(entries("BULK"))


def test_every_button_has_an_entry_or_another_listener():
    lost = []
    for line, _, attrs in tags(("button",)):
        if ids_of(attrs) & (set(BY_ID) | ELSEWHERE_ID) or data_of(attrs) & (set(BY_DATA) | ELSEWHERE_DATA):
            continue
        cls = re.search(r'\bclass="([\w-]+)', attrs)
        if 'type="submit"' in attrs or re.search(r"\bdisabled\b", attrs) or cls and cls.group(1) in ELSEWHERE_CLASS:
            continue
        if re.search(r"(?:^|\s)\$\{attr\}\s*$", attrs):         # a helper's button: its caller names the key
            continue
        lost.append((line, attrs.strip()[:80]))
    assert lost == []
