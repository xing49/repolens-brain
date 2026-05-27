# Implementation Plan — repolens-brain

## 项目定位

不是 code analysis tool。是 **Engineering Memory Graph System**——给代码仓库加上记忆结构。

本项目的独特价值在于三层记忆的绑定：

```
function create_order
   ↓
was modified in PR #182
   ↓
because: high load bottleneck
```

## 总体架构

```
repolens-brain/
│
├── core/
│   ├── parser/          # AST 解析 (tree-sitter)
│   ├── graph/           # Code Graph (NetworkX)
│   ├── git/             # Time Engine (git log)         [Phase 2]
│   ├── meaning/         # Decision Engine (LLM)         [Phase 3]
│   └── llm/             # 提炼层                         [Phase 3]
│
├── pipelines/
│   ├── build_graph.py   # 空间记忆管道
│   ├── build_evolution.py # 时间记忆管道                [Phase 2]
│   └── build_decisions.py # 因果记忆管道                [Phase 3]
│
├── storage/
│   └── models.py        # 核心数据结构
│
├── cli/
│   └── main.py          # CLI 入口
│
└── outputs/             # 生成产物
    ├── architecture.md
    ├── evolution.md                                    [Phase 2]
    └── decisions.md                                    [Phase 3]
```

## 核心数据结构

### Code Node (空间记忆)
```python
Node:
  id: str          # 全限定路径: "pkg.module.ClassName"
  type: str        # function | class | file
  name: str        # 短名称
  file: str        # 相对文件路径
```

### Edge (关系)
```python
Edge:
  from_node: str   # 源节点 ID
  to_node: str     # 目标节点 ID
  type: str        # CALLS | IMPORTS | WRITES | READS
```

### Change Event (时间记忆) — Phase 2
```python
ChangeEvent:
  commit_id: str
  timestamp: datetime
  files_changed: list[str]
  diff_summary: str
  type: str        # refactor | feature | fix
```

### Decision (因果记忆) — Phase 3
```python
Decision:
  title: str
  context: str     # PR / commit / issue
  alternatives: list[str]
  choice: str
  reason: str
  tradeoff: str
```

## Phase 1: 空间记忆 (已完成)

### 三条核心 Pipeline

#### 1. Code Pipeline
```
repo → tree-sitter → AST → Node/Edge 列表 → NetworkX DiGraph → architecture.md + graph.json
```
纯 deterministic，不需要 LLM。

#### 2. Time Pipeline (Phase 2)
```
git log → commit clustering (按 file + time window) → module evolution → timeline graph → evolution.md
```
关键算法：按 file + 7-day 时间窗聚类 commit。

#### 3. Meaning Pipeline (Phase 3)
```
PR / commit diff → LLM → decision extraction → decision graph → decisions.md
```
Prompt 的核心不是"总结"，而是"提取工程决策结构"。

## Phase 1 技术选型

| 决策 | 选择 | 理由 |
|------|------|------|
| AST 引擎 | tree-sitter | 多语言支持，统一接口 |
| 图引擎 | NetworkX | 成熟，标准格式导出 |
| CLI 框架 | Typer | 类型提示驱动，少样板代码 |
| 构建系统 | hatchling | 现代化，零配置 |
| 调用解析 | 尽力解析 + external: 占位 | 诚实记录，不静默丢弃 |

## Phase 1 验证

1. **自扫描**: `repolens-brain scan repolens_brain` — 吃掉自己的狗粮
2. **单元测试**: 32 个测试覆盖解析器/图构建/输出/CLI
3. **金标准测试**: 3 个固定 fixture 验证解析结果确定性
4. **外部扫描**: 可对任意 Python 仓库运行

## 路线图

### Phase 2: 时间记忆 (已完成)
- git log 解析 (GitPython)
- commit 聚类算法 (Union-Find, 文件重叠 + 时间窗)
- 模块演化追踪 (file churn ranking)
- `evolution.md` 输出 (timeline + clusters + churn + type breakdown)

### Phase 3: 因果记忆 (已完成)
- LLM 客户端 (OpenAI SDK, 兼容 DeepSeek/OpenAI)
- 决策提取引擎: commit diff → LLM → Decision 结构化对象
- 三层绑定: Decision → files → code nodes (function/class)
- 自动跳过非代码提交和过小 diff
- `decisions.md` 输出 (每决策: title, context, alternatives, choice, reason, tradeoff + 绑定节点)

### Phase 4: 产品化
- CLI 查询系统 (`brain ask`, `brain evolution`, `brain why`)
- markdown 站点生成器
- Before/After 对比图
- Evolution Replay（时间滑块）
