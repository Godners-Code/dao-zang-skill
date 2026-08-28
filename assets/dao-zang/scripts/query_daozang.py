# -*- coding: utf-8 -*-
"""
道藏 ChromaDB 知识库 — 离线检索脚本 (无需任何嵌入模型/网络)
=============================================================
用法:
    python query_daozang.py "你的问题" [topN] [--source 文件名关键词]
                       [--engine auto|text|semantic] [--original] [--workspace 目录]

示例:
    python query_daozang.py "太上老君说常清静妙经 天地悉皆归"
    python query_daozang.py "什么是内丹修炼中的周天火候？" 5
    python query_daozang.py "三官大帝" 3 --source 太上
    python query_daozang.py "周天火候" 3 --original          # 检索后从原文提取
    python query_daozang.py "周天火候" 3 --engine semantic   # 用本地 bge-m3 语义检索

引擎 (--engine):
    text      (默认, 零依赖): ChromaDB 内置全文过滤 (where_document $contains),
              按词频+逆文档频率排序。完全离线, 首次查询约数秒暖机。
    semantic              : 本地 bge-m3 ONNX 模型 (models/bge-m3, 用
              setup_local_model.py 下载) 嵌入查询词 -> 向量检索, 与建库向量
              同模型同维度 (1024, cosine), 质量与在线 API 版一致, 完全离线。
    auto                  : 模型可用则 semantic, 否则 text。

--workspace: 指定道藏工作区目录 (含 ChromaDB/ 与 Markdowns/); 默认自动定位
              (显式参数 > 环境变量 DAOZANG_WORKSPACE > 从当前目录或本脚本目录
              向上找含 ChromaDB/ 的目录), 任意目录下直接运行即可。
             注意: chroma 1.5.9 在 Windows 下必须用相对路径打开, 脚本会
             先 chdir 到工作区。
"""
import os
import re
import sys
import math
import argparse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from extract_original import (replay_clean, locate_chunk, extract_window,
                              render_window, line_no, match_source_files)


def _looks_like_ws(d):
    """工作区判定: 必须同时含 ChromaDB/ 与 Markdowns/ (至少 1 个 .md),
    避免把只有空 ChromaDB 目录的文件夹误判为工作区。"""
    if not os.path.isdir(os.path.join(d, "ChromaDB")):
        return False
    md = os.path.join(d, "Markdowns")
    if not os.path.isdir(md):
        return False
    return any(f.lower().endswith(".md") for f in os.listdir(md))


def find_workspace(explicit=None):
    """自动定位道藏工作区 (含 ChromaDB/ 与 Markdowns/)。
    优先级: 显式参数 > 环境变量 DAOZANG_WORKSPACE > 从当前目录向上找 >
    从本脚本所在目录向上找。找不到返回 None。
    注: 显式参数/环境变量只校验 ChromaDB/ (宽松); 自动向上查找需两目录齐全。"""
    cands = [explicit, os.environ.get("DAOZANG_WORKSPACE")]
    for d in (os.getcwd(), os.path.dirname(os.path.abspath(__file__))):
        while True:
            if _looks_like_ws(d):
                cands.append(d)
                break
            parent = os.path.dirname(d)
            if parent == d:      # 已到盘符根
                break
            d = parent
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "ChromaDB")):
            return os.path.abspath(c)
    return None


def resolve_workspace(args):
    ws = find_workspace(args.workspace)
    if ws is None:
        print("❌ 未找到含 ChromaDB/ 的道藏工作区; 请用 --workspace 指定, "
              "或设置环境变量 DAOZANG_WORKSPACE")
        sys.exit(1)
    os.chdir(ws)  # chroma 在 Windows 下需相对路径
    return ws


def open_collection():
    import chromadb
    from chromadb.config import Settings
    client = chromadb.PersistentClient(
        path="ChromaDB", settings=Settings(anonymized_telemetry=False))
    return client.get_collection("DaoZang")


# ---------------------------------------------------------------- 全文引擎
def text_search(col, question, topN, source_files, per_term_limit=2000):
    """where_document $contains 全文检索 + 词频/IDF 排序, 完全离线"""
    terms = [t for t in re.split(r"[\s,，。;；、:：]+", question) if t]
    if not terms:
        return [], "text"
    hits = {}          # id -> [doc, meta, score]
    dfs = []
    for t in terms:
        kw = {"where_document": {"$contains": t},
              "limit": per_term_limit,
              "include": ["documents", "metadatas"]}
        if source_files:
            kw["where"] = {"source": {"$in": source_files}}
        r = col.get(**kw)
        dfs.append(len(r["ids"]))
        for i, doc_id in enumerate(r["ids"]):
            doc = r["documents"][i]
            if doc_id not in hits:
                hits[doc_id] = [doc, r["metadatas"][i], 0.0]
            hits[doc_id][2] += doc.count(t)
    total = max(1, sum(dfs))
    results = []
    for doc_id, (doc, meta, cnt) in hits.items():
        if cnt <= 0:
            continue
        # 逆文档频率加权 + 长度归一 (近似 BM25)
        idf = sum(math.log(1.0 + total / (1.0 + d)) for d in dfs if d > 0) / max(1, len(dfs))
        score = cnt * idf / (1.0 + math.log(1.0 + len(doc) / 300.0))
        results.append((score, doc, meta))
    results.sort(key=lambda x: -x[0])
    return results[:topN], "text"


# ---------------------------------------------------------------- 语义引擎
def semantic_search(col, question, topN, source_files):
    try:
        from local_embed import LocalBgeM3
        model = LocalBgeM3()
    except Exception as e:
        print(f"⚠️ 本地模型不可用 ({e}); 已回退到全文检索。"
              f"可运行 setup_local_model.py 下载模型后用 --engine semantic。")
        return None, "text"

    vec = model.encode(question)[0]
    kw = {"query_embeddings": [vec], "n_results": topN,
          "include": ["documents", "metadatas", "distances"]}
    if source_files:
        kw["where"] = {"source": {"$in": source_files}}
    r = col.query(**kw)
    out = []
    for i in range(len(r["ids"][0])):
        dist = r["distances"][0][i]
        out.append((1.0 - dist, r["documents"][0][i], r["metadatas"][0][i]))
    return out, "semantic"


def main():
    ap = argparse.ArgumentParser(description="道藏 ChromaDB 离线检索")
    ap.add_argument("question", help="查询问题/关键词")
    ap.add_argument("topN", nargs="?", type=int, default=5, help="返回条数, 默认 5")
    ap.add_argument("--source", default=None, help="按文件名关键词过滤 (如: 清静经)")
    ap.add_argument("--engine", choices=["auto", "text", "semantic"], default="auto")
    ap.add_argument("--original", action="store_true", help="同时从 Markdowns 原文提取命中段落")
    ap.add_argument("--context", type=int, default=300, help="原文窗口每侧扩展字符数")
    ap.add_argument("--workspace", default=None, help="道藏工作区目录 (默认当前目录)")
    args = ap.parse_args()

    ws = resolve_workspace(args)
    md_dir = os.path.join(ws, "Markdowns")
    col = open_collection()

    source_files = None
    if args.source:
        source_files = match_source_files(args.source, md_dir)
        if not source_files:
            print(f"❌ Markdowns 下没有文件名包含 '{args.source}' 的文件")
            sys.exit(1)

    engine = args.engine
    if engine == "auto":
        engine = "semantic"
        try:
            from local_embed import LocalBgeM3
            LocalBgeM3()
        except Exception:
            engine = "text"

    if engine == "semantic":
        results, used = semantic_search(col, args.question, args.topN, source_files)
        if results is None:
            results, used = text_search(col, args.question, args.topN, source_files)
    else:
        results, used = text_search(col, args.question, args.topN, source_files)

    print("collection : DaoZang")
    print(f"总块数     : {col.count():,}")
    md_files = [f for f in os.listdir(md_dir) if f.lower().endswith(".md")]
    print(f"文件数     : {len(md_files):,}")
    print(f"引擎       : {used}")
    if not results:
        print("\n未找到匹配内容。")
        return

    label = "相似度" if used == "semantic" else "相关度"
    print(f"\n问: {args.question}\n")
    for score, doc, meta in results:
        src = meta.get("source", "?")
        ci = meta.get("chunk_index", "?")
        print(f"[{label} {score:.4f}] {src} (第{ci}块)")
        print(f"  {doc[:160].replace(chr(10), ' ')}...\n")
        if args.original:
            path = os.path.join(md_dir, src)
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="replace") as f:
                    raw = f.read()
                cleaned, origin = replay_clean(raw)
                loc = locate_chunk(cleaned, origin, doc)
                if loc:
                    rs, re_ = loc
                    ws_, we = extract_window(raw, rs, re_, args.context)
                    print(f"  ── 原文 [{src} 第 {line_no(raw, rs)}~{line_no(raw, re_)} 行] "
                          f"(窗口 {line_no(raw, ws_)}~{line_no(raw, we)} 行) ──")
                    print(render_window(raw, ws_, we, rs, re_))
                    print()
                else:
                    print("  ── 未能定位原文 (清洗重放不一致) ──\n")
            else:
                print(f"  ── 原文文件不存在: {path} ──\n")


if __name__ == "__main__":
    main()
