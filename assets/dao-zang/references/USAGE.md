# dao-zang — 道藏知识库离线检索与原文提取

本 skill 在"道藏工作区"(含 `ChromaDB/` 与 `Markdowns/`)中检索经文段落,
并从原始 Markdown 精确提取原文。**检索完全离线**:不调用任何嵌入 API、不需要网络
(仅"数据准备"与"模型下载"两步需要联网,均支持断点续传)。

## 环境要求

| 依赖 | 说明 |
|---|---|
| Python ≥ 3.10 | 已装 3.13 即可 |
| `chromadb` (1.5.x) | 打开 ChromaDB 数据库 |
| (可选) `onnxruntime` + `tokenizers` | 语义引擎(本地 bge-m3);已装 1.28.0 / 0.23.1 |
| (仅数据准备) `huggingface_hub` + `pyarrow` | 从数据集下载并重建向量库 |
| 道藏工作区 | 含 `ChromaDB/`(285,117 块)与 `Markdowns/`(3,152 个原文文件) |

## 两种检索引擎

| 引擎 | 命令 | 特点 |
|---|---|---|
| **text**(默认,零依赖) | `--engine text` 或省略 | ChromaDB 内置全文过滤 + 词频/IDF 排序;首次查询数秒暖机,之后约 1 秒 |
| **semantic**(可选) | `--engine semantic` | 本地 bge-m3 ONNX 模型嵌入查询,与库中向量同模型同维度(1024, cosine),质量与在线版一致 |
| auto(默认值) | `--engine auto` | 模型可用则 semantic,否则 text |

安装本地模型(默认官方 BAAI/bge-m3 onnx 导出,约 2.2GB;断点续传):

```powershell
python scripts\setup_local_model.py --dir <工作区>\models\bge-m3
# 国内镜像: --base-url https://hf-mirror.com (或设环境变量 HF_ENDPOINT)
# 小体积 int8 量化版 (~543MB, 更快): 加 --quantized
# 也可用环境变量 DAOZANG_EMBED_MODEL 指向已有模型目录
```

模型来源:官方仓库 https://huggingface.co/BAAI/bge-m3/ 的 `onnx/` 导出
(model.onnx + model.onnx_data + tokenizer.json, FP32);`--quantized` 改用
Xenova/bge-m3 的 int8 量化版。

## 数据准备 (数据集 Godners/DaoZang)

数据源: https://huggingface.co/datasets/Godners/DaoZang
(markdowns/ 原文 3,152 篇 + data/*.parquet 六个标准分片, 285,117 块含 bge-m3 向量)。
向量库在本地由 parquet 离线重建,与官方向量库逐块一致(id 与 `(source, chunk_index)`
精确对应,向量直接复用数据集内嵌向量,不调用任何嵌入 API)。

一键准备(下载 + 重建,断点续传):

```powershell
python scripts\setup_workspace.py --dir <工作区>
# 国内镜像: --endpoint https://hf-mirror.com
# 数据已就绪只重建库: --skip-download
# 已有库只补数据: --skip-build
```

完整安装(含数据与模型)请使用安装包根目录的 `install.ps1`:

```powershell
.\install.ps1 -DataDir <目标目录>
# 从 Godners/DaoZang 拉取 markdowns/ + train.parquet 并在本地重建 ChromaDB,
# 再从 BAAI/bge-m3 拉取模型; -SkipData / -SkipModel / -QuantizedModel 可分别跳过,
# -Mirror https://hf-mirror.com 可走国内镜像
```

数据也可以手工下载:

```powershell
# 1) 原文 markdowns/ (3,152 篇, ~80MB) → Markdowns/
python -c "from huggingface_hub import snapshot_download; snapshot_download('Godners/DaoZang', repo_type='dataset', allow_patterns=['markdowns/*'], local_dir='.')"
Move-Item .\markdowns .\Markdowns

# 2) 向量数据 data/*.parquet (6 分片, 共 ~1.3GB, 285,117 块含 bge-m3 向量) → data/
python -c "from huggingface_hub import snapshot_download; snapshot_download('Godners/DaoZang', repo_type='dataset', allow_patterns=['data/*.parquet'], local_dir='.')"

# 3) 离线重建向量库 (无需重新下载)
python scripts\setup_workspace.py --dir . --skip-download
```

## 快速上手

```powershell
# 1) 关键词检索 (零依赖)
python scripts\query_daozang.py "周天火候" 5 --workspace D:\Manuals\中华道藏

# 2) 限定文件范围 (按文件名关键词)
python scripts\query_daozang.py "天地悉皆归" 3 --source 清静妙经 --workspace D:\Manuals\中华道藏

# 3) 检索并提取原文 (带行号 + ⟦命中⟧ 标记)
python scripts\query_daozang.py "内丹修炼 周天火候" 3 --original --workspace D:\Manuals\中华道藏

# 4) 语义检索 (需先下载本地模型)
python scripts\query_daozang.py "什么是内丹修炼中的周天火候？" 3 --engine semantic --workspace D:\Manuals\中华道藏

# 5) 按文件名+块序号直接提取原文
python scripts\extract_original.py 清静经 --list --workspace D:\Manuals\中华道藏
python scripts\extract_original.py 太上老君说常清静妙经 0 --context 300 --workspace D:\Manuals\中华道藏
```

`--workspace` 可省略(默认当前目录);脚本会先 chdir 到工作区(规避 chroma 1.5.9
在 Windows 下绝对路径的 bug),因此请勿在别的目录下直接运行。

## 输出解读

```
[相关度 1.2291] 正统道藏-None-藏外道书-古书隐楼藏书.md (第1035块)
  得药"。还复默运周天火候，是谓四候封固。……
  ── 原文 [….md 第 40~42 行] (窗口 38~45 行) ──
  ……⟦……周天火候……⟧……
```

- `source` = Markdowns/ 下的原文件名(可溯源);
- `--original` 输出的窗口保留原文格式(标题、`>` 引用、全角缩进等),`⟦...⟧`
  标出与检索块的精确对应范围,`--context N` 控制窗口大小(默认 300,自动对齐段落)。

## 已知限制与注意

1. text 引擎是关键词/短语匹配:自然语言问句建议先抽取专名或原句短语;要语义
   匹配请安装本地模型用 `--engine semantic`。
2. chroma 的 metadata `where` 不支持 `$contains`(静默返回 0),`--source` 因此
   采用"文件系统匹配文件名 + `$in`"实现,只匹配文件名。
3. `extract_original.py` 的定位依赖"清洗重放"与建库脚本逐字符一致;用
   `setup_workspace.py` 重建的库与数据集逐块对应,可直接配合使用。
4. 在 DSH 中运行脚本会因 `import chromadb`(读取 site-packages)先被沙箱拒绝
   一次,属预期;用完整文件访问(danger-full-access)重试同一命令即可。

## 文件清单

```
dao-zang/
├── SKILL.md                  # skill 定义 (frontmatter: name/description/whenToUse)
├── scripts/
│   ├── query_daozang.py      # 主检索脚本 (text/semantic/auto 三引擎 + --original)
│   ├── extract_original.py   # 原文定位提取 (清洗重放 + 偏移映射 + 窗口)
│   ├── local_embed.py        # 本地 bge-m3 ONNX 推理适配器
│   ├── setup_local_model.py  # 本地模型下载器 (断点续传)
│   └── setup_workspace.py    # 数据准备: 从 DaoZang 数据集下载 + 离线重建向量库
└── references/
    └── USAGE.md              # 本文件
```
