"""Generated reports must keep repository text separate from HTML and script."""

import json
import re

from repolens_brain.core.visualizer import generate_html


def test_escaped_graph_and_title_round_trip(tmp_path):
    source = tmp_path / "graph.json"
    data = {
        "nodes": [{
            "id": "external:</ScRiPt><b>fixture</b>",
            "name": "<em>node</em>",
            "file": "dir/a&b\u2028\u2029.py",
            "type": "unknown",
        }],
        "links": [],
    }
    source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    path = generate_html(source, tmp_path / "graph.html", "a & </title> {graph_data}")
    html = path.read_text(encoding="utf-8")
    assert "a &amp; &lt;/title&gt; {graph_data}</title>" in html
    assert "<b>fixture" not in html and "<em>node" not in html
    payload = re.search(r"const DATA = (.*?);\n", html, re.DOTALL).group(1)
    assert "<" not in payload and "\u2028" not in payload and "\u2029" not in payload
    assert json.loads(payload) == data


def test_tooltip_uses_text_and_template_is_rendered(tmp_path):
    source = tmp_path / "graph.json"
    source.write_text('{"nodes": [], "links": []}', encoding="utf-8")
    html = generate_html(source, tmp_path / "graph.html").read_text(encoding="utf-8")
    assert ".html(" not in html
    assert "innerHTML" not in html
    assert 'const COLORS = {' in html and "const COLORS = {{" not in html
    assert "nodes.map(n => ({...n}))" in html
