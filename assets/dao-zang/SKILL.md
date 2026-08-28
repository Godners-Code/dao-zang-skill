---
name: dao-zang
description: 道藏 DaoZang 知识库离线检索与原文提取。在道藏工作区（含 ChromaDB/ 与 Markdowns/）中按关键词或语义检索 28.5 万段经文，并从原始 Markdown 精确提取原文（带行号与命中标记）。完全离线：不调用任何嵌入 API；可选本地 bge-m3 模型启用语义检索。
whenToUse: 用户需要查道藏/正统道藏经文原文、考证某段经文的出处、为问答或 RAG 提供可溯源的原文依据，或任务涉及 DaoZang 向量库检索时。
user-invocable: true
---

# 道藏知识库离线检索与原文提取 (daozang-search)

在"中华道藏"工作区中检索经文并提取原文。知识库为嵌入式 ChromaDB（collection `DaoZang`，
285,117 块，由 Markdowns/ 下 3,152 个文件切分嵌入而来，bge-m3 1024 维 cosine）。

## 运行前提

- 道藏工作区：含 `ChromaDB/`（数据库）与 `Markdowns/`（原文）。
- 工作区**自动定位**（三个脚本均支持，无需指定 `--workspace`）：
  `--workspace` 参数 > 环境变量 `DAOZANG_WORKSPACE` > 从当前目录向上找 > 从本
  skill 的 `scripts/` 目录向上找。自动查找要求候选目录**同时含 `ChromaDB/` 与
  `Markdowns/`（≥1 个 .md）**，避免把残留空库误判为工作区；显式指定则只校验
  `ChromaDB/`。任意目录直接运行。
- 三个引擎，均不联网、不调用嵌入 API：
  - `text`（默认/零依赖）：ChromaDB 内置全文过滤 + 词频/IDF 排序。首次查询需
    数秒暖机（进程内构建倒排索引），之后每次约 1 秒。
  - `semantic`：本地 bge-m3 ONNX 模型嵌入查询（`models/bge-m3`，见下），与库中
    向量同模型同维度，质量与在线版一致。
  - `auto`：本地模型可用则 semantic，否则 text。
- 运行 `--original`（原文提取）或 `--engine semantic` 时需要读取 Markdowns/ 或
  模型文件；所有结果都会给出 `source`（= Markdowns/ 下的原文件名）便于溯源。
- 全新工作区可用 `scripts/setup_workspace.py --dir <工作区>` 一键搭建：从
  Hugging Face 数据集 `Godners/DaoZang` 拉取 parquet 分片（含 bge-m3 向量，
  完全离线重建 ChromaDB，不调用嵌入 API）。`--local-markdowns <目录>` 可指定
  本地 markdowns 源；`--cache <目录>` 可复用本地已有数据（SHA-256 校验）。
  安装包形态见各版本 README（v1 全量直接复制 / v2 HF 下载 / v3 GitHub 克隆）。

## 使用步骤

1. **一键启动器（推荐）**：`scripts\daozang.cmd` 自动定位 Python
   （`DAOZANG_PYTHON` > `py -3` > `python`）与工作区，任意目录直接调用：

   ```powershell
   <skill>\scripts\daozang.cmd check [--selftest]   # 便携自检（--selftest 加真实冒烟查询）
   <skill>\scripts\daozang.cmd query "周天火候" 5
   <skill>\scripts\daozang.cmd query "清静经 天地悉皆归" 3 --source 清静妙经
   <skill>\scripts\daozang.cmd query "内丹修炼" 3 --original
   <skill>\scripts\daozang.cmd extract 清静经 --list
   <skill>\scripts\daozang.cmd extract 太上老君说常清静妙经 0 --context 300
   <skill>\scripts\daozang.cmd help
   ```

2. **直接调用 Python 脚本**（等价，可带 `--workspace` 或 `DAOZANG_WORKSPACE`）：

   ```powershell
   python <skill>/scripts/query_daozang.py "周天火候" 5
   python <skill>/scripts/query_daozang.py "清静经 天地悉皆归" 3 --source 清静妙经
   python <skill>/scripts/query_daozang.py "内丹修炼" 3 --original
   python <skill>/scripts/query_daozang.py "周天火候" 3 --engine semantic
   python <skill>/scripts/query_daozang.py "周天火候" 3 --engine text
   ```

3. **便携自检**（新环境/报错时先跑这个）：

   ```powershell
   python <skill>/scripts/check_env.py          # 静态检查（零第三方依赖）
   python <skill>/scripts/check_env.py --selftest   # 额外真实检索冒烟测试
   python <skill>/scripts/check_env.py --json       # 机器可读输出
   ```

4. 按块序号提取某段原文（不进向量检索，纯按文件名+块号）：
   `python <skill>/scripts/extract_original.py 清静经 --list`

5. 语义引擎的本地模型（可选）：若 `models/bge-m3` 下没有模型文件，先执行
   `python <skill>/scripts/setup_local_model.py --dir <WS>\models\bge-m3`
   （从 hf-mirror.com 下载约 543MB 量化版，支持断点续传；海外可加 `--base-url https://huggingface.co`）。
   也可用环境变量 `DAOZANG_EMBED_MODEL` 指向已有模型目录。

## 沙箱提示

运行这些脚本会 `import chromadb`（读取 Python site-packages，位于工作区之外），
DSH 沙箱会先拒绝一次（`Program 'python.exe' failed to run: Access is denied`）。
此时用 `sandbox_permissions: danger-full-access` 重试同一条命令，justification
说明"导入 chromadb 并打开 PersistentClient 需要完整文件访问"。这是预期流程，
不是脚本错误；不要改用其他绕过方式。

## 输出说明

- 每个命中：`[相关度/相似度 x.xxxx] 源文件名 (第N块)` + 文本摘要。
- `--original`：从原始 `.md` 中定位命中段落，输出保留原文格式（标题、引用记号等）
  的窗口，`⟦...⟧` 标出精确命中范围，并给出原文行号；`--context` 控制窗口大小
  （默认每侧 300 字符，自动对齐段落边界）。
- 检索不到时：检查 `--source` 关键词是否存在于文件名；换更短的词；或明确加
  `--engine text`（auto 模式在模型目录半成品时会回退并提示）。

## 已知限制

- `text` 引擎为关键词/短语匹配（非语义）：自然语言问句建议先抽取其中专名或
  原句短语再检索，或安装本地模型后使用 `--engine semantic`。
- chroma 的 metadata where 不支持 `$contains`（静默返回 0），脚本已改为
  "文件系统匹配文件名 + `$in` 查询"，故 `--source` 只匹配文件名。
- 结果中的文本块是建库时清洗过的正文；要引用原文，请用 `--original` 提取。
