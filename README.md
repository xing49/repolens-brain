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
│  Meaning Memory (Decision Layer) 因果记忆  [Phase 3] │
│  PR/commit diff → LLM → decision graph               │
│  回答: "为什么要这样改？"                              │
└──────────────────────────────────────────────────────┘
```

Killer feature: **三层绑定**——`function create_order → modified in PR#182 → because: high load bottleneck`

## 快速开始

```bash
# 安装
pip install -e .

# 扫描代码结构（空间记忆）
repolens-brain scan /path/to/python/repo --output outputs/my-scan

# 提取演化历史（时间记忆）
repolens-brain evolution /path/to/git/repo --output outputs/my-evolution

# 一键运行全部
repolens-brain all /path/to/repo --output outputs/full-analysis
```

## CLI 命令

| 命令 | 说明 |
|------|------|
| `repolens-brain scan <repo>` | AST 解析 + Code Graph → architecture.md + graph.json |
| `repolens-brain evolution <repo>` | git log 解析 + commit 聚类 → evolution.md |
| `repolens-brain all <repo>` | 同时运行 scan + evolution |
| `repolens-brain version` | 打印版本号 |

## 运行测试

```bash
pytest tests/ -v     # 54 tests
```

## 项目结构

```
repolens-brain/
├── repolens_brain/              # Python 包
│   ├── storage/models.py        # Node, Edge, ChangeEvent, Decision
│   ├── core/
│   │   ├── parser.py            # tree-sitter AST 解析器
│   │   ├── graph_builder.py     # NetworkX 图构建 + JSON 导出
│   │   ├── markdown_writer.py   # architecture.md 生成
│   │   ├── git_log.py           # git log 解析 + commit 聚类
│   │   └── evolution_writer.py  # evolution.md 生成
│   ├── pipelines/
│   │   ├── scan_pipeline.py     # 空间记忆管道
│   │   └── build_evolution.py   # 时间记忆管道
│   └── cli/main.py              # CLI (typer: scan/evolution/all/version)
├── tests/                       # 54 tests
│   └── fixtures/                # 测试用的小型 Python 项目
└── outputs/                     # 生成产物
```

## 路线图

| Phase | 内容 | 状态 |
|-------|------|------|
| 1 | AST 解析 + Code Graph + architecture.md | 已完成 |
| 2 | git log 解析 + commit 聚类 + evolution.md | 已完成 |
| 3 | LLM 决策提取 + decision graph | 计划中 |
| 4 | CLI 查询系统 + markdown 站点生成器 | 计划中 |
