"""HTML code-graph visualizer — generates an interactive D3.js force graph."""

import json
import logging
from html import escape
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── HTML template ───────────────────────────────────────────────────────────

_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>repolens-brain — {title}</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{background:#0d1117;color:#c9d1d9;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;overflow:hidden}}
#toolbar{{position:fixed;top:0;left:0;right:0;z-index:10;display:flex;align-items:center;gap:12px;padding:10px 16px;background:#161b22;border-bottom:1px solid #30363d}}
#search{{flex:1;max-width:360px;padding:6px 12px;border:1px solid #30363d;border-radius:6px;background:#0d1117;color:#c9d1d9;font-size:14px;outline:none}}
#search:focus{{border-color:#58a6ff}}
#info{{font-size:13px;color:#8b949e}}
#legend{{display:flex;gap:16px;font-size:12px;color:#8b949e}}
.leg{{display:flex;align-items:center;gap:4px}}
.leg-dot{{width:10px;height:10px;border-radius:50%}}
svg{{width:100vw;height:100vh}}
.node{{cursor:pointer}}
.node text{{font-size:10px;fill:#c9d1d9;text-shadow:0 0 3px #0d1117;pointer-events:none}}
.node.highlighted circle{{stroke:#58a6ff;stroke-width:2}}
.edge{{stroke-opacity:0.15}}
.edge.highlighted{{stroke-opacity:0.8;stroke:#58a6ff;stroke-width:1.5}}
.tooltip{{position:fixed;display:none;padding:8px 12px;background:#1c2128;border:1px solid #30363d;border-radius:8px;font-size:12px;pointer-events:none;z-index:100;max-width:360px;box-shadow:0 8px 24px rgba(0,0,0,.5)}}
.tooltip .tt-title{{font-weight:600;color:#58a6ff;margin-bottom:4px}}
.tooltip .tt-row{{display:flex;gap:8px;color:#8b949e}}
.tooltip .tt-label{{color:#6e7681;min-width:36px}}
.tooltip .tt-val{{color:#c9d1d9;word-break:break-all}}
</style>
</head>
<body>
<div id="toolbar">
  <input id="search" placeholder="Search nodes…" type="text">
  <span id="info"></span>
  <div id="legend">
    <span class="leg"><span class="leg-dot" style="background:#3fb950"></span> file</span>
    <span class="leg"><span class="leg-dot" style="background:#d29922"></span> class</span>
    <span class="leg"><span class="leg-dot" style="background:#58a6ff"></span> function</span>
    <span class="leg"><span class="leg-dot" style="background:#8b949e"></span> external</span>
  </div>
</div>
<svg id="graph"></svg>
<div class="tooltip" id="tooltip"></div>

<script src="https://cdn.bootcdn.net/ajax/libs/d3/7.9.0/d3.min.js"></script>
<script>window.d3||document.write('<script src="https://lib.baomitu.com/d3/7.9.0/d3.min.js"><'+'/script>')</script>
<script>
// ══ embedded data ═══════════════════════════════════════════════════════════
const DATA = {graph_data};

// ══ color scheme ════════════════════════════════════════════════════════════
const COLORS = {{
  file:      "#3fb950",
  class:     "#d29922",
  function:  "#58a6ff",
  unknown:   "#8b949e",
}};

const EDGE_COLORS = {{
  CALLS:   "#c9d1d9",
  IMPORTS: "#3fb950",
}};

// ══ prep ════════════════════════════════════════════════════════════════════
const nodes = DATA.nodes.map(n => ({{...n}}));
const links = DATA.links.map(l => ({{source: l.source, target: l.target, type: l.type}}));

// build lookup
const nodeById = new Map();
nodes.forEach(n => nodeById.set(n.id, n));

// resolve link source/target refs
links.forEach(l => {{
  l.source = nodeById.get(l.source) || l.source;
  l.target = nodeById.get(l.target) || l.target;
}});

// ══ SVG setup ═══════════════════════════════════════════════════════════════
const svg = d3.select("#graph");
const W = window.innerWidth, H = window.innerHeight;
svg.attr("viewBox", [0, 0, W, H]);

const g = svg.append("g");
const zoom = d3.zoom().scaleExtent([0.1, 4]).on("zoom", e => g.attr("transform", e.transform));
svg.call(zoom);

// ══ simulation ══════════════════════════════════════════════════════════════
const sim = d3.forceSimulation(nodes)
  .force("link", d3.forceLink(links).id(d => d.id).distance(80))
  .force("charge", d3.forceManyBody().strength(-200))
  .force("center", d3.forceCenter(W / 2, H / 2))
  .force("collide", d3.forceCollide(20));

// ══ edges ═══════════════════════════════════════════════════════════════════
const edge = g.append("g").selectAll("line")
  .data(links).join("line")
  .attr("class", d => "edge type-" + d.type)
  .attr("stroke", d => EDGE_COLORS[d.type] || "#c9d1d9")
  .attr("stroke-dasharray", d => d.type === "IMPORTS" ? "4,3" : null);

// ══ nodes ═══════════════════════════════════════════════════════════════════
const node = g.append("g").selectAll("g")
  .data(nodes).join("g")
  .attr("class", "node")
  .call(d3.drag()
    .on("start", (e, d) => {{ if (!e.active) sim.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; }})
    .on("drag", (e, d) => {{ d.fx = e.x; d.fy = e.y; }})
    .on("end", (e, d) => {{ if (!e.active) sim.alphaTarget(0); d.fx = null; d.fy = null; }})
  );

node.append("circle")
  .attr("r", d => d.type === "file" ? 7 : d.type === "class" ? 6 : 4)
  .attr("fill", d => COLORS[d.type] || COLORS.unknown)
  .attr("stroke", "#0d1117")
  .attr("stroke-width", 1);

node.append("text")
  .attr("dx", 10).attr("dy", ".35em")
  .text(d => d.name || d.id);

// ══ tooltip ═════════════════════════════════════════════════════════════════
const tip = d3.select("#tooltip");
node.on("mouseenter", (e, d) => {{
  tip.style("display", "block").text("");
  tip.append("div").attr("class", "tt-title").text(d.name || d.id);
  for (const key of ["type", "id", "file"]) {{
    if (!d[key]) continue;
    const row = tip.append("div").attr("class", "tt-row");
    row.append("span").attr("class", "tt-label").text(key);
    row.append("span").attr("class", "tt-val").text(d[key]);
  }}
}});
node.on("mousemove", e => tip.style("left", (e.pageX + 14) + "px").style("top", (e.pageY - 14) + "px"));
node.on("mouseleave", () => tip.style("display", "none"));

// ══ click = highlight neighbourhood ══════════════════════════════════════════
let activeNode = null;
node.on("click", (e, d) => {{
  e.stopPropagation();
  if (activeNode === d) {{ activeNode = null; resetHighlight(); return; }}
  activeNode = d;
  const connected = new Set([d.id]);
  links.forEach(l => {{
    const sid = typeof l.source === "object" ? l.source.id : l.source;
    const tid = typeof l.target === "object" ? l.target.id : l.target;
    if (sid === d.id) connected.add(tid);
    if (tid === d.id) connected.add(sid);
  }});
  node.classed("highlighted", n => connected.has(n.id));
  edge.classed("highlighted", l => {{
    const sid = typeof l.source === "object" ? l.source.id : l.source;
    return sid === d.id || (typeof l.target === "object" && l.target.id === d.id);
  }});
  d3.select("#info").text(`${{d.name || d.id}}  —  ${{connected.size - 1}} connection(s)`);
}});
svg.on("click", () => {{ activeNode = null; resetHighlight(); }});

function resetHighlight() {{
  node.classed("highlighted", false);
  edge.classed("highlighted", false);
  d3.select("#info").text(`${{nodes.length}} nodes, ${{links.length}} edges`);
}}
resetHighlight();

// ══ search ══════════════════════════════════════════════════════════════════
d3.select("#search").on("input", function() {{
  const q = this.value.toLowerCase().trim();
  if (!q) {{ node.style("opacity", 1); edge.style("opacity", null); return; }}
  const matched = new Set();
  nodes.forEach(n => {{ if (n.id.toLowerCase().includes(q) || (n.name && n.name.toLowerCase().includes(q))) matched.add(n.id); }});
  node.style("opacity", n => matched.has(n.id) ? 1 : 0.08);
  edge.style("opacity", l => {{
    const sid = typeof l.source === "object" ? l.source.id : l.source;
    const tid = typeof l.target === "object" ? l.target.id : l.target;
    return (matched.has(sid) || matched.has(tid)) ? 1 : 0.03;
  }});
}});

// ══ tick ════════════════════════════════════════════════════════════════════
sim.on("tick", () => {{
  edge.attr("x1", d => d.source.x).attr("y1", d => d.source.y)
      .attr("x2", d => d.target.x).attr("y2", d => d.target.y);
  node.attr("transform", d => `translate(${{d.x}},${{d.y}})`);
}});
</script>
</body>
</html>"""


# ── public API ──────────────────────────────────────────────────────────────


def generate_html(
    graph_json_path: Path,
    output_path: Path,
    title: Optional[str] = None,
) -> Path:
    """Generate a self-contained HTML visualization from a graph.json file.

    Args:
        graph_json_path: Path to ``graph.json`` produced by a scan.
        output_path: Where to write the ``.html`` file.
        title: Optional title (defaults to the repo name).

    Returns:
        The output path.
    """
    if not graph_json_path.exists():
        raise FileNotFoundError(f"graph.json not found: {graph_json_path}")

    graph = json.loads(graph_json_path.read_text(encoding="utf-8"))
    # HTML parses script end tags before JavaScript parses string literals.
    data = json.dumps(graph, ensure_ascii=True).replace("<", "\\u003c")
    html = _HTML.format(title=escape(title or graph_json_path.parent.name), graph_data=data)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    logger.info("Visualization → %s", output_path)
    return output_path
