import json
from html.parser import HTMLParser

from scripts.action_lookup import DOCS, render


class LookupParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.families = []
        self.operations = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        assert "src" not in attrs
        if tag == "article":
            self.families.append(attrs["data-family"])
        if tag == "details" and attrs.get("class") == "op":
            self.operations += 1


def test_lookup_is_local_and_preserves_index():
    data = json.loads((DOCS / "action_controller_index.json").read_text(encoding="utf8"))
    page = render(data)
    assert page == (DOCS / "ACTION_LOOKUP.html").read_text(encoding="utf8")
    parser = LookupParser()
    parser.feed(page)
    assert parser.families == [f["capability_id"] for f in data["families"]]
    assert parser.operations == data["summary"]["operation_count"]
    assert "place_commission" in page and "row 92 " in page
    assert "Start Watch" in page and "Stop Watch" in page
    assert "press Take action to confirm it" in page and "choose Approve action or Decline" in page
    data["families"][0]["purpose"] = "<script>invalid()</script>"
    assert "&lt;script&gt;invalid()&lt;/script&gt;" in render(data)


def test_lookup_excludes_developer_trace_and_hidden_values():
    data = json.loads((DOCS / "action_controller_index.json").read_text(encoding="utf8"))
    family = data["families"][0]
    operation = family["operations"][0]
    sentinel = "private-evidence-should-not-appear"
    family["executor"] = {"source": sentinel, "symbol": sentinel}
    family["declared_write_domains"] = [sentinel]
    family["consent_and_authority"] = sentinel
    operation["trace"]["visible_target"] = sentinel
    operation["trace"]["test_receipts"] = [sentinel]
    operation["trace"]["time_terms"] = {"basis": sentinel}
    operation["controller_stages"]["autonomous_operator"]["execute"] = sentinel
    operation["source_evidence"] = {"route": {"router": {"path": sentinel}}}
    operation["open_evidence"] = {"trace_fields": [sentinel]}
    data["controllers"]["local_desktop"]["source"] = sentinel
    page = render(data)
    assert sentinel not in page
    assert "ACTION_CONTROLLER_INDEX.md" not in page
    assert "action_controller_index.json" not in page
    assert "Declared writes" not in page and "Handler" not in page
