# dao-zang-skill

面向 [DeepSeek Harness (DSH)](https://github.com/deepseek-ai/deepseek-harness)
的道藏知识库离线检索与原文提取 skill。

在道藏工作区（含 `ChromaDB/` 与 `Markdowns/`）中按关键词或语义检索
《中华道藏》《正统道藏》28.5 万段经文，并从原始 Markdown 精确提取原文
（带行号与命中标记）。**检索完全离线**：不调用任何嵌入 API、不需要网络。

## 兼容性

- **v2.2.0**：适配 DSH `^0.4.0-rc.1`（已在本机 DSH 0.4.0-rc.1 验证），依赖
  Cordis `^4.3.0` 与 `@deepseek-ai/dsh-skill` `^0.4.0-rc.1`，并在
  `package.json` 中更新兼容范围，插件市场可据此判断兼容性。
- 仍在使用 DSH 0.3.x 的用户请继续使用 v2.1.0。
- **v2.1.0**：适配 DSH `^0.3.0-rc.5`。移除 DSH
  已废弃的 `@deepseek-ai/dsh-invariants` 依赖与 `./invariant` 入口，并在
  `package.json` 的 `engines.dsh` 中声明兼容范围，插件市场可据此判断兼容性。
- 仍在使用 DSH 0.1.x 的用户请继续使用 v2.0.0。

## 安装

```sh
dsh plugin --profile web add dao-zang-skill
```

或从源码安装：`dsh plugin --profile web add https://github.com/Godners-Code/dao-zang-skill`

## 功能

- **text 引擎**（默认，零依赖）：ChromaDB 内置全文过滤 + 词频/IDF 排序
- **semantic 引擎**（可选）：本地 bge-m3 ONNX 模型，与库中向量同模型同维度（1024, cosine）
- **原文提取**（`--original`）：从原始 `.md` 定位命中段落，`⟦...⟧` 标出范围并附行号
- **按文件过滤**（`--source`）：只检索文件名含关键词的经文
- **一键数据准备**：从 [Godners/DaoZang](https://huggingface.co/datasets/Godners/DaoZang)
  数据集拉取（3,152 篇原文 + 6 个 parquet 分片，含 bge-m3 向量）并在本地离线重建向量库

## 数据

工作区需包含 `ChromaDB/`（285,117 块）与 `Markdowns/`（3,152 篇）。一键准备：

```sh
python assets/dao-zang/scripts/setup_workspace.py --dir <工作区>
```

详见 [USAGE.md](assets/dao-zang/references/USAGE.md)。

## 许可

MIT
