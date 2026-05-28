import * as vscode from "vscode";
import * as fs from "node:fs";
import * as path from "node:path";

// ── types ──────────────────────────────────────────────────────────────────

interface GraphNode {
  id: string;
  type: string;
  name: string;
  file: string;
}

interface GraphLink {
  source: string;
  target: string;
  type: string;
}

interface GraphData {
  nodes: GraphNode[];
  links: GraphLink[];
}

interface Decision {
  title: string;
  context: string;
  choice: string;
  reason: string;
  tradeoff: string;
  alternatives: string;
  affected_nodes?: string[];
}

interface Binding {
  decision_title: string;
  files: string[];
  commit_id: string;
  affected_nodes: string[];
}

// ── state ──────────────────────────────────────────────────────────────────

let graph: GraphData | null = null;
let decisions: Decision[] = [];
let bindings: Binding[] = [];
let nodeById: Map<string, GraphNode> = new Map();
let nodeToDecisions: Map<string, Decision[]> = new Map();

// ── activation ─────────────────────────────────────────────────────────────

export function activate(context: vscode.ExtensionContext) {
  console.log("RepoLens: activated");

  // Load data
  reloadData();

  // Watch config changes
  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("repolens.dataPath")) {
        reloadData();
      }
    })
  );

  // Register hover provider for all languages
  const selector: vscode.DocumentSelector = [
    "python",
    "javascript",
    "typescript",
    "typescriptreact",
    "go",
    "rust",
    "c",
    "cpp",
  ];
  context.subscriptions.push(
    vscode.languages.registerHoverProvider(selector, new RepoLensHoverProvider())
  );

  // Command: reload data
  context.subscriptions.push(
    vscode.commands.registerCommand("repolens.reload", () => {
      reloadData();
      vscode.window.showInformationMessage(
        `RepoLens: ${graph ? graph.nodes.length : 0} nodes, ${decisions.length} decisions loaded`
      );
    })
  );
}

export function deactivate() {}

// ── data loading ──────────────────────────────────────────────────────────

function reloadData() {
  const config = vscode.workspace.getConfiguration("repolens");
  const dataPath = config.get<string>("dataPath", "outputs/full");
  const workspaceRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || ".";

  nodeById.clear();
  nodeToDecisions.clear();
  graph = null;
  decisions = [];
  bindings = [];

  // Load graph
  const graphPaths = [
    path.join(workspaceRoot, dataPath, "code", "graph.json"),
    path.join(workspaceRoot, dataPath, "graph.json"),
  ];
  for (const p of graphPaths) {
    if (fs.existsSync(p)) {
      try {
        const data = JSON.parse(fs.readFileSync(p, "utf-8")) as GraphData;
        graph = data;
        for (const node of data.nodes) {
          nodeById.set(node.id, node);
        }
        console.log(`RepoLens: loaded ${graph.nodes.length} nodes, ${graph.links.length} edges`);
        break;
      } catch (e) {
        console.error(`RepoLens: failed to parse ${p}`, e);
      }
    }
  }

  // Load bindings
  const bindingPaths = [
    path.join(workspaceRoot, dataPath, "decisions", "bindings.json"),
    path.join(workspaceRoot, dataPath, "bindings.json"),
  ];
  for (const p of bindingPaths) {
    if (fs.existsSync(p)) {
      try {
        bindings = JSON.parse(fs.readFileSync(p, "utf-8"));
        console.log(`RepoLens: loaded ${bindings.length} bindings`);
        break;
      } catch (e) {
        console.error(`RepoLens: failed to parse ${p}`, e);
      }
    }
  }

  // Load decisions
  const decisionPaths = [
    path.join(workspaceRoot, dataPath, "decisions", "decisions.md"),
    path.join(workspaceRoot, dataPath, "decisions.md"),
  ];
  for (const p of decisionPaths) {
    if (fs.existsSync(p)) {
      try {
        decisions = parseDecisions(fs.readFileSync(p, "utf-8"));
        console.log(`RepoLens: loaded ${decisions.length} decisions`);
        break;
      } catch (e) {
        console.error(`RepoLens: failed to parse ${p}`, e);
      }
    }
  }

  // Build cross-layer index
  for (const b of bindings) {
    const d = decisions.find((x) => x.title === b.decision_title);
    if (d) {
      for (const nid of b.affected_nodes || []) {
        const arr = nodeToDecisions.get(nid) || [];
        arr.push(d);
        nodeToDecisions.set(nid, arr);
      }
    }
  }

  if (!graph) {
    console.log("RepoLens: no data found. Run 'repolens-brain all' first.");
  }
}

// ── decision parsing ──────────────────────────────────────────────────────

function parseDecisions(md: string): Decision[] {
  const result: Decision[] = [];
  const blocks = md.split(/^## Decision \d+: /m);
  for (let i = 1; i < blocks.length; i++) {
    const block = blocks[i];
    const lines = block.split("\n");
    const title = lines[0].trim();
    const d: Decision = { title, context: "", choice: "", reason: "", tradeoff: "", alternatives: "" };
    for (const line of lines) {
      if (line.startsWith("**Context**:")) d.context = line.split(":", 2)[1]?.trim() || "";
      if (line.startsWith("- **Choice**:")) d.choice = line.split(":", 2)[1]?.trim() || "";
      if (line.startsWith("- **Reason**:")) d.reason = line.split(":", 2)[1]?.trim() || "";
      if (line.startsWith("- **Tradeoff**:")) d.tradeoff = line.split(":", 2)[1]?.trim() || "";
      if (line.startsWith("- **Alternatives")) d.alternatives = line.split(":", 2)[1]?.trim() || "";
    }
    result.push(d);
  }
  return result;
}

// ── hover provider ────────────────────────────────────────────────────────

class RepoLensHoverProvider implements vscode.HoverProvider {
  provideHover(
    document: vscode.TextDocument,
    position: vscode.Position,
    _token: vscode.CancellationToken
  ): vscode.ProviderResult<vscode.Hover> {
    if (!graph) return null;

    // Get word at position
    const wordRange = document.getWordRangeAtPosition(position);
    if (!wordRange) return null;
    const word = document.getText(wordRange);

    // Find matching nodes
    const matches = findNodes(word, document.fileName);

    // Also try the current file's module path
    const allMatches = matches.length > 0 ? matches : findNodesByFile(document.fileName);

    if (allMatches.length === 0) {
      // Try partial matches
      const partial = findNodesPartial(word);
      if (partial.length === 0) return null;
      return formatHover(partial, word);
    }

    return formatHover(allMatches, word);
  }
}

// ── node lookup ───────────────────────────────────────────────────────────

function findNodes(word: string, filePath: string): GraphNode[] {
  if (!graph) return [];
  const results: GraphNode[] = [];

  // Exact by name, prefer nodes from this file
  for (const node of graph.nodes) {
    if (node.name === word) {
      results.push(node);
    }
  }

  // Sort: nodes from current file first
  const fileName = path.basename(filePath);
  results.sort((a, b) => {
    const aHere = a.file?.includes(fileName) ? 1 : 0;
    const bHere = b.file?.includes(fileName) ? 1 : 0;
    return bHere - aHere;
  });

  return results.slice(0, 10);
}

function findNodesByFile(filePath: string): GraphNode[] {
  if (!graph) return [];
  const fileName = path.basename(filePath);
  return graph.nodes.filter((n) => n.file?.includes(fileName)).slice(0, 10);
}

function findNodesPartial(word: string): GraphNode[] {
  if (!graph) return [];
  const lower = word.toLowerCase();
  return graph.nodes
    .filter((n) => n.name.toLowerCase().includes(lower) || n.id.toLowerCase().includes(lower))
    .slice(0, 5);
}

// ── hover formatting ──────────────────────────────────────────────────────

function formatHover(nodes: GraphNode[], _word: string): vscode.Hover {
  const config = vscode.workspace.getConfiguration("repolens");
  const maxCallers = config.get<number>("maxCallers", 5);
  const maxDecisions = config.get<number>("maxDecisions", 3);

  const lines: string[] = [];
  const g = graph; // local for type narrowing
  if (!g) return new vscode.Hover("No memory loaded. Run `repolens-brain all` first.");

  for (const node of nodes.slice(0, 5)) {
    const icon: string =
      { function: "ƒ", class: "◇", file: "📄" }[node.type] || "•";

    lines.push(`**${icon} ${node.name}**  \`${node.type}\``);
    lines.push(`*${node.file || "unknown"}*`);
    lines.push("");

    // Callers
    const callers = g.links
      .filter((l) => l.type === "CALLS" && l.target === node.id)
      .slice(0, maxCallers);
    if (callers.length > 0) {
      lines.push(`— called by: ${callers.map((c) => `\`${nodeLabel(c.source)}\``).join(", ")}`);
    }

    const callees = g.links
      .filter((l) => l.type === "CALLS" && l.source === node.id)
      .slice(0, maxCallers);
    if (callees.length > 0) {
      lines.push(`— calls: ${callees.map((c) => `\`${nodeLabel(c.target)}\``).join(", ")}`);
    }

    // Linked decisions
    const nodeDecisions = nodeToDecisions.get(node.id) || [];
    if (nodeDecisions.length > 0) {
      lines.push("");
      lines.push("---");
      lines.push("**Decisions:**");
      for (const d of nodeDecisions.slice(0, maxDecisions)) {
        lines.push(`> **${d.title}**`);
        if (d.reason) lines.push(`> *Why:* ${d.reason}`);
        if (d.tradeoff) lines.push(`> *Trade-off:* ${d.tradeoff}`);
        lines.push(">");
      }
    }

    if (nodes.length > 1) {
      lines.push("");
      lines.push("---");
      lines.push("");
    }
  }

  // Footer
  lines.push(
    `*RepoLens — ${g.nodes.length} nodes indexed · [Reload](command:repolens.reload)*`
  );

  const markdown = new vscode.MarkdownString(lines.join("\n"));
  markdown.isTrusted = true;
  markdown.supportHtml = true;

  return new vscode.Hover(markdown);
}

function nodeLabel(id: string): string {
  const node = nodeById.get(id);
  if (node) return node.name;
  // Shorten external: and long paths
  return id.replace("external:", "").split(".").pop() || id;
}
