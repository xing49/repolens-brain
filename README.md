# repolens-brain

**Engineering Memory Graph System** — 给代码仓库构建结构化记忆。

不是代码分析工具。是"软件记忆系统"——让代码仓库能回答：**代码长什么样、怎么变的、为什么这样变**。

## 三层记忆

```
┌──────────────────────────────────────────────────────┐
│  Space Memory (Code Layer)    空间记忆               │
│  AST → Code Graph → architecture.md                  │
│  回答: "代码怎么组织的？"                              │
├──────────────────────────────────────────────────────┤
│  Time Memory (Evolution Layer)  时间记忆   [Phase 2] │
│  git log → commit clustering → evolution graph       │
│  回答: "代码怎么演化来的？"                            │
├──────────────────────────────────────────────────────┤
│  Meaning Memory (Decision Layer) 因果记忆  [Phase 3] │
│  PR/commit diff → LLM → decision graph               │
│  回答: "为什么要这样改？"                              │
└──────────────────────────────────────────────────────┘
```

Killer feature: **三层绑定**——`function create_order → modified in PR#182 → because: high load bottleneck`

## Phase 1 现状

已完成空间记忆层：

- **AST 解析器**: 基于 tree-sitter 的 Python 源码解析
- **Code Graph**: NetworkX 有向图，节点（函数/类/文件）+ 边（调用/导入）
- **输出**: `architecture.md` + `graph.json`

## 快速开始

```bash
# 安装
pip install -e .

# 扫描一个 Python 仓库
repolens-brain scan /path/to/python/repo --output outputs/my-scan

# 查看结果
cat outputs/my-scan/architecture.md
cat outputs/my-scan/graph.json
```

## 自扫描

```bash
repolens-brain scan repolens_brain --output outputs/self-scan
```

## 运行测试

```bash
pytest tests/ -v
```

## 项目结构

```
repolens-brain/
├── repolens_brain/          # Python 包
│   ├── storage/models.py    # 核心数据结构 (Node, Edge, ChangeEvent, Decision)
│   ├── core/
│   │   ├── parser.py        # tree-sitter AST 解析器
│   │   ├── graph_builder.py # NetworkX 图构建 + JSON 导出
│   │   └── markdown_writer.py # architecture.md 生成
│   ├── pipelines/
│   │   └── scan_pipeline.py # 管道：串联 parse → build → output
│   └── cli/main.py          # CLI 入口 (typer)
├── tests/                   # 32 tests
│   └── fixtures/            # 测试用的小型 Python 项目
└── outputs/                 # 生成产物
```

## 路线图

| Phase | 内容 | 状态 |
|-------|------|------|
| 1 | AST 解析 + Code Graph + architecture.md | 已完成 |
| 2 | git log 解析 + commit 聚类 + evolution.md | 计划中 |
| 3 | LLM 决策提取 + decision graph | 计划中 |
| 4 | CLI 查询系统 + markdown 站点生成器 | 计划中 |
