# repolens-brain

**Engineering Memory Graph System** — 给代码仓库构建结构化记忆。

不是代码分析工具。是"软件记忆系统"——让代码仓库能回答：**代码长什么样、怎么变的、为什么这样变**。

## 三层记忆

```
┌──────────────────────────────────────────────────────┐
│  Space Memory (Code Layer)    空间记忆        [done] │
│  AST → Code Graph → architecture.md                  │
│  回答: "代码怎么组织的？"                              │
├──────────────────────────────────────────────────────┤
│  Time Memory (Evolution Layer)  时间记忆      [done] │
│  git log → commit clustering → evolution.md          │
│  回答: "代码怎么演化来的？"                            │
├──────────────────────────────────────────────────────┤
│  Meaning Memory (Decision Layer) 因果记忆     [done] │
│  commit diff → LLM → decision extraction             │
│  回答: "为什么要这样改？"                              │
└──────────────────────────────────────────────────────┘
```

Killer feature: **三层绑定**——`function parse_file → modified in commit 3da9b74 → because: "skip empty files to avoid parse errors"`

## 快速开始

```bash
# 安装
pip install -e .

# 设置 LLM API Key（Phase 3 决策提取需要）
export DEEPSEEK_API_KEY="sk-your-key"

# 一键运行全部三层分析
repolens-brain all /path/to/repo --output outputs/full-analysis
```

## CLI 命令

### 构建命令 (Build)

| 命令 | 说明 | 需要 |
|------|------|------|
| `repolens-brain scan <repo>` | AST 解析 + Code Graph → architecture.md + graph.json | Python 代码 |
| `repolens-brain evolution <repo>` | git log 解析 + commit 聚类 → evolution.md | git 仓库 |
| `repolens-brain decisions <repo>` | commit diff → LLM 决策提取 → decisions.md | git + API key |
| `repolens-brain all <repo>` | 三层全跑 | 以上全部 |

### 查询命令 (Query)

| 命令 | 说明 | 示例 |
|------|------|------|
| `repolens-brain ask <query>` | 搜索代码图，追踪调用链 | `brain ask "parser"` |
| `repolens-brain module <name>` | 展示模块演化时间线 | `brain module "parser"` |
| `repolens-brain why <question>` | 搜索工程决策，找到"为什么" | `brain why "skip empty files"` |

## 运行测试

```bash
pytest tests/ -v     # 73 tests
```

## 项目结构

```
repolens-brain/
├── repolens_brain/
│   ├── storage/models.py           # Node, Edge, ChangeEvent, Decision
│   ├── core/
│   │   ├── parser.py               # tree-sitter AST 解析器
│   │   ├── graph_builder.py        # NetworkX 图构建 + JSON 导出
│   │   ├── markdown_writer.py      # architecture.md 生成
│   │   ├── git_log.py              # git log 解析 + commit 聚类
│   │   ├── evolution_writer.py     # evolution.md 生成
│   │   ├── llm_client.py           # LLM 客户端 (DeepSeek/OpenAI)
│   │   ├── decision_extractor.py   # 决策提取引擎
│   │   └── decision_writer.py      # decisions.md 生成
│   ├── pipelines/
│   │   ├── scan_pipeline.py        # 空间记忆管道
│   │   ├── build_evolution.py      # 时间记忆管道
│   │   └── build_decisions.py      # 因果记忆管道
│   └── cli/main.py                 # CLI (typer: scan/evolution/decisions/all)
├── tests/                          # 64 tests
└── outputs/                        # 生成产物
```

## 路线图

| Phase | 内容 | 状态 |
|-------|------|------|
| 1 | AST 解析 + Code Graph + architecture.md | 已完成 |
| 2 | git log 解析 + commit 聚类 + evolution.md | 已完成 |
| 3 | LLM 决策提取 + decision graph + 三层绑定 | 已完成 |
| 4 | CLI 查询系统 (ask/module/why) | 已完成 |
