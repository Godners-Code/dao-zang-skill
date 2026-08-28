# -*- coding: utf-8 -*-
r"""
setup_workspace.py — 从 Godners/DaoZang 数据集一键搭建道藏工作区
================================================================
数据源: https://huggingface.co/datasets/Godners/DaoZang
  - markdowns/           3,152 篇原文 Markdown            → <dir>/Markdowns
  - data/*.parquet       285,117 个文本块 + bge-m3 向量分片 → <dir>/data/

流程:
  1) 下载 markdowns/ 与 train.parquet (huggingface_hub 缓存, 断点续传);
  2) 用 parquet 中的向量重建 ChromaDB collection "DaoZang" (完全离线,
     不调用任何嵌入 API)。重建结果与官方向量库逐块一致:
     id = md5(source)[:16] + "_%06d" (chunk_index), 与数据集 (source, chunk_index)
     字段精确对应, text 与库内清洗后正文逐字一致。

用法:
  python setup_workspace.py --dir D:\daozang-workspace
  python setup_workspace.py --dir ... --endpoint https://hf-mirror.com   # 国内镜像
  python setup_workspace.py --dir ... --skip-download                    # 数据已就绪, 只重建库
  python setup_workspace.py --dir ... --skip-build                       # 已有 ChromaDB, 只补数据
  python setup_workspace.py --dir ... --force                            # 强制重建 (覆盖旧库)

本地复用 (免重复下载; 一律先做 SHA-256 校验, 依据 <仓库>/checksums/checksums.json):
  python setup_workspace.py --dir ... --local-markdowns <仓库>/markdowns # 用仓库自带原文
  python setup_workspace.py --dir ... --cache D:\Manuals\中华道藏        # 复用工作区副本
      --cache 目录中可含: Markdowns/ 或 markdowns/ (原文), data/*.parquet (分片),
      ChromaDB/ (已建向量库)。命中且校验通过则直接复制; 未命中或校验不一致
      自动回退在线下载 (或离线重建向量库)。

依赖: pip install huggingface_hub pyarrow chromadb numpy
"""
import argparse
import glob
import hashlib
import os
import shutil
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ID = "Godners/DaoZang"
EXPECTED_ROWS = 285_117
EMBED_DIM = 1024
BATCH_UPSERT = 1000
BATCH_READ = 20_000

# 校验清单位于仓库根: <仓库>/checksums/checksums.json (本脚本位于 <仓库>/dao-zang/scripts/)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_manifest(path=None):
    """载入校验清单 checksums/checksums.json → dict; 不存在/解析失败返回 None (不做哈希校验)"""
    p = path or os.path.join(REPO_ROOT, "checksums", "checksums.json")
    if not os.path.isfile(p):
        return None
    try:
        import json
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
        log(f"✅ 校验清单: {p} ({len(m.get('files', {}))} 个文件)")
        return m
    except Exception as e:
        log(f"⚠️  checksums.json 解析失败 ({e!r}), 将不做哈希校验")
        return None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_markdowns_dir(manifest, src_dir):
    """src_dir 内全部文件与清单中 markdowns/* 哈希一致 → True"""
    if manifest is None:
        return False
    fm = manifest.get("files") or {}
    names = sorted(n for n in os.listdir(src_dir) if os.path.isfile(os.path.join(src_dir, n)))
    for n in names:
        want = fm.get("markdowns/" + n)
        if not want or not want.startswith("sha256:") \
                or sha256_file(os.path.join(src_dir, n)) != want[7:]:
            log(f"⚠️  本地 markdowns 校验不一致: {n} → 弃用本地副本")
            return False
    return True


def copy_parquet_from_cache(manifest, cache, data_dir):
    """缓存 <cache>/data 的 6 个分片全部哈希一致 → 复制到 data_dir, 返回 True"""
    if manifest is None or not cache:
        return False
    src = os.path.join(cache, "data")
    keys = sorted(k for k in (manifest.get("files") or {})
                  if k.startswith("data/") and k.endswith(".parquet"))
    if not keys or not os.path.isdir(src):
        return False
    for k in keys:
        p = os.path.join(src, os.path.basename(k))
        want = (manifest.get("files") or {}).get(k, "")
        if not os.path.isfile(p) or not want.startswith("sha256:") \
                or sha256_file(p) != want[7:]:
            log(f"⚠️  本地 parquet 校验不一致: {os.path.basename(k)} → 弃用本地副本")
            return False
    t0 = time.time()
    log(f"⬇  复制本地 parquet 分片 ({len(keys)} 个, SHA-256 全部通过): {src} ...")
    total = 0
    for k in keys:
        p = os.path.join(src, os.path.basename(k))
        shutil.copy2(p, os.path.join(data_dir, os.path.basename(k)))
        total += os.path.getsize(p)
    log(f"✅ data/ 分片就绪: {len(keys)} 个文件, {total/1e9:.2f} GB (本地复制, {time.time()-t0:.0f}s)")
    return True


def chromadb_ok(db_dir):
    """现有 ChromaDB 是否可用: count==EXPECTED_ROWS 且 hnsw 索引已落盘"""
    parent = os.path.dirname(os.path.abspath(db_dir))
    name = os.path.basename(db_dir.rstrip("\\/"))
    old = os.getcwd()
    os.chdir(parent)  # chroma 1.5.9 Windows 对非 ASCII 绝对路径的 bug 规避
    try:
        import chromadb
        from chromadb.config import Settings
        client = chromadb.PersistentClient(path=name, settings=Settings(anonymized_telemetry=False))
        try:
            col = client.get_collection("DaoZang")
            return col.count() == EXPECTED_ROWS and _hnsw_ok(db_dir)
        finally:
            try:
                client.close()
            except Exception:
                pass
    except Exception:
        return False
    finally:
        os.chdir(old)


def _hnsw_ok(db_dir):
    """hnsw 图文件是否已落盘 (chroma 1.5.9 Windows 非 ASCII 绝对路径下会静默缺失)"""
    return bool(glob.glob(os.path.join(db_dir, "*", "data_level0.bin")))


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def need_deps():
    missing = []
    for mod in ("huggingface_hub", "pyarrow", "chromadb", "numpy"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print("❌ 缺少依赖: " + ", ".join(missing))
        print("   请先安装: pip install huggingface_hub pyarrow chromadb numpy")
        sys.exit(1)


def download_markdowns(ws, revision, endpoint, local_src=None, cache=None, manifest=None):
    """markdowns → <ws>/Markdowns。优先级: 已存在 > 仓库自带 (哈希校验) > 缓存副本 (哈希校验) > 在线下载"""
    dest = os.path.join(ws, "Markdowns")
    if os.path.isdir(dest) and os.listdir(dest):
        log(f"⏭  Markdowns 已存在 ({len(os.listdir(dest))} 个文件), 跳过")
        return
    os.makedirs(ws, exist_ok=True)

    # 1) 仓库自带 / 缓存副本: 哈希校验通过则直接复制
    candidates = []
    if local_src:
        candidates.append(local_src)
    if cache:
        candidates += [os.path.join(cache, "Markdowns"), os.path.join(cache, "markdowns")]
    for src in candidates:
        if not os.path.isdir(src) or not os.listdir(src):
            continue
        if verify_markdowns_dir(manifest, src):
            t0 = time.time()
            log(f"⬇  复制本地 markdowns/ (SHA-256 校验通过, {len(os.listdir(src))} 篇): {src} ...")
            shutil.copytree(src, dest)
            log(f"✅ Markdowns 就绪: {len(os.listdir(dest))} 篇 ({time.time()-t0:.0f}s, 本地复制)")
            return

    from huggingface_hub import snapshot_download

    log(f"⬇  下载 markdowns/ 3,152 篇原文 (来自 {endpoint}/{REPO_ID}) ...")
    t0 = time.time()
    try:
        snapshot_download(
            repo_id=REPO_ID, repo_type="dataset", revision=revision,
            allow_patterns=["markdowns/*"], local_dir=ws,
            local_dir_use_symlinks=False,  # huggingface_hub < 1.0
        )
    except TypeError:
        snapshot_download(
            repo_id=REPO_ID, repo_type="dataset", revision=revision,
            allow_patterns=["markdowns/*"], local_dir=ws,  # >= 1.0 直接复制
        )

    src = os.path.join(ws, "markdowns")
    if os.path.isdir(src) and not os.path.isdir(dest):
        os.rename(src, dest)
    if not os.path.isdir(dest):
        # 兜底: 从缓存目录拷贝
        p = snapshot_download(repo_id=REPO_ID, repo_type="dataset",
                              revision=revision, allow_patterns=["markdowns/*"])
        shutil.copytree(os.path.join(p, "markdowns"), dest)
    n = len(os.listdir(dest))
    log(f"✅ Markdowns 就绪: {n} 篇 ({time.time()-t0:.0f}s)")


def download_data_shards(ws, revision, endpoint, cache=None, manifest=None):
    """下载 data/ 下全部 parquet 分片 (285,117 块含 bge-m3 向量, ~1.3GB) → <ws>/data/
    优先级: 已存在 > 缓存副本 (哈希校验) > 在线下载"""
    data_dir = os.path.join(ws, "data")
    os.makedirs(data_dir, exist_ok=True)
    existing = [f for f in os.listdir(data_dir) if f.lower().endswith(".parquet")]
    if existing:
        total = sum(os.path.getsize(os.path.join(data_dir, f)) for f in existing)
        if total > 1_000_000_000:
            log(f"⏭  data/ 下已存在 {len(existing)} 个 parquet 分片 ({total/1e9:.2f} GB), 跳过下载")
            return

    # 1) 本地缓存副本 (如工作区 dao-zang-dataset/data): 6 个分片全部哈希一致才采用
    if copy_parquet_from_cache(manifest, cache, data_dir):
        return

    from huggingface_hub import snapshot_download

    log(f"⬇  下载 data/*.parquet 分片 (~1.3GB, 含 285,117 个 bge-m3 向量) ...")
    t0 = time.time()
    try:
        snapshot_download(
            repo_id=REPO_ID, repo_type="dataset", revision=revision,
            allow_patterns=["data/*.parquet"], local_dir=ws,
            local_dir_use_symlinks=False,  # huggingface_hub < 1.0
        )
    except TypeError:
        snapshot_download(
            repo_id=REPO_ID, repo_type="dataset", revision=revision,
            allow_patterns=["data/*.parquet"], local_dir=ws,  # >= 1.0 直接复制
        )
    files = sorted(f for f in os.listdir(data_dir) if f.lower().endswith(".parquet"))
    size = sum(os.path.getsize(os.path.join(data_dir, f)) for f in files) / 1e9
    log(f"✅ data/ 分片就绪: {len(files)} 个文件, {size:.2f} GB ({time.time()-t0:.0f}s)")


def build_chromadb(ws, force=False, cache=None):
    """用 data/ 下全部 parquet 分片重建 ChromaDB collection 'DaoZang' (离线)
    优先级: 工作区已有合法库 > 缓存副本 (校验) > 离线重建"""
    db_dir = os.path.join(ws, "ChromaDB")

    import chromadb
    from chromadb.config import Settings

    # chroma 1.5.9 Windows bug: hnsw 索引读写对"非 ASCII 绝对路径"静默失败
    # (只写 sqlite, 不写 hnsw 图文件); 与检索脚本一致, 用 chdir + 相对路径规避。
    os.chdir(ws)

    # 已有库: 计数一致且 hnsw 索引完整则跳过; 否则先移走再重建
    if os.path.isdir(db_dir) and not force:
        client = None
        try:
            client = chromadb.PersistentClient(path="ChromaDB", settings=Settings(anonymized_telemetry=False))
            col = client.get_collection("DaoZang")
            if col.count() == EXPECTED_ROWS and _hnsw_ok(db_dir):
                log(f"⏭  ChromaDB 已就绪 (count={col.count():,}), 跳过重建 (加 --force 强制)")
                return
            log("⚠️  ChromaDB 计数或 hnsw 索引不完整, 将重建")
        except Exception as e:
            log(f"⚠️  已有 ChromaDB 无法打开 ({e!r}), 将重建")
        finally:
            try:
                if client is not None:
                    client.close()
            except Exception:
                pass
            time.sleep(1)   # 等 chroma 释放目录句柄 (Windows)

    # 2) 本地缓存中已有合法 ChromaDB → 直接复制 (免重建, 也免去 parquet 下载)
    if cache:
        for cand in (os.path.join(cache, "ChromaDB"), os.path.join(cache, "chromadb")):
            if os.path.isdir(cand):
                if chromadb_ok(cand):
                    t0 = time.time()
                    log(f"⬇  复制本地 ChromaDB (校验通过, count={EXPECTED_ROWS:,}): {cand} ...")
                    shutil.copytree(cand, db_dir)
                    log(f"✅ ChromaDB 就绪: {db_dir} (本地复制, {time.time()-t0:.0f}s)")
                    return
                log(f"⚠️  缓存 ChromaDB 校验未通过, 忽略: {cand}")

    # 3) 重建需要 parquet 分片
    data_dir = os.path.join(ws, "data")
    parquet_files = sorted(f for f in os.listdir(data_dir)
                           if f.lower().endswith(".parquet")) if os.path.isdir(data_dir) else []
    if not parquet_files:
        print("❌ 未找到 data/*.parquet, 请先运行下载步骤 (或去掉 --skip-download)")
        sys.exit(1)

    def _move_away(src, dst):
        for attempt in range(3):
            try:
                os.rename(src, dst)
                return True
            except OSError:
                if attempt == 2:
                    return False
                time.sleep(2)

    if os.path.isdir(db_dir):
        bak = db_dir.rstrip("\\/") + f".bak-{time.strftime('%Y%m%d%H%M%S')}"
        if not _move_away(db_dir, bak):
            print(f"❌ 无法移除旧库 {db_dir} (可能被其他程序占用), 请手动处理或加 --force 重试")
            sys.exit(1)
        log(f"↩  旧库移至 {bak}")

    import numpy as np
    import pyarrow.parquet as pq

    client = chromadb.PersistentClient(path="ChromaDB", settings=Settings(anonymized_telemetry=False))
    col = client.get_or_create_collection(
        "DaoZang", metadata={"hnsw:space": "cosine"}, embedding_function=None)

    pf_list = [pq.ParquetFile(os.path.join(data_dir, f)) for f in parquet_files]
    total = sum(pf.metadata.num_rows for pf in pf_list)
    log(f"🔨 重建 ChromaDB: {total:,} 块 × {EMBED_DIM} 维 (cosine, {len(pf_list)} 个分片) ...")
    t0 = time.time()
    done = 0
    for pf in pf_list:
        for batch in pf.iter_batches(batch_size=BATCH_READ):
            srcs = batch["source"].to_pylist()
            titles = batch["title"].to_pylist()
            cis = [int(x) for x in batch["chunk_index"].to_pylist()]
            texts = batch["text"].to_pylist()
            emb_col = batch["embedding"]
            if hasattr(emb_col, "combine_chunks"):      # ChunkedArray
                emb_col = emb_col.combine_chunks()
            emb_arr = np.asarray(emb_col.flatten(), dtype=np.float32).reshape(-1, EMBED_DIM)

            n = len(srcs)
            ids = [f'{hashlib.md5(s.encode("utf-8")).hexdigest()[:16]}_{c:06d}'
                   for s, c in zip(srcs, cis)]
            metas = [{"source": s, "title": t, "chunk_index": c}
                     for s, t, c in zip(srcs, titles, cis)]
            for b in range(0, n, BATCH_UPSERT):
                sl = slice(b, b + BATCH_UPSERT)
                col.upsert(ids=ids[sl], embeddings=emb_arr[sl],
                           documents=texts[sl], metadatas=metas[sl])
            done += n
            if done % (BATCH_READ * 4) == 0 or done == total:
                el = time.time() - t0
                rate = done / el if el > 0 else 0
                eta = f" (剩余约 {(total-done)/rate/60:.0f} min)" if rate > 0 else ""
                log(f"  进度 {done:,}/{total:,}  ({rate:,.0f} 块/s){eta}")

    # ---------------- 验证 ----------------
    cnt = col.count()
    peek = col.peek(limit=1)
    dim = len(peek["embeddings"][0]) if (peek["embeddings"] is not None
                                         and len(peek["embeddings"]) > 0) else 0
    log(f"验证: count={cnt:,} (期望 {EXPECTED_ROWS:,}), 维度={dim} (期望 {EMBED_DIM})")
    if cnt != EXPECTED_ROWS or dim != EMBED_DIM:
        print("❌ 重建校验失败, 请检查 parquet 完整性 (可重跑 --force)")
        sys.exit(1)
    if not _hnsw_ok(db_dir):
        print("❌ hnsw 索引文件未落盘 (chroma 1.5.9 Windows 下对非 ASCII 绝对路径的"
              "已知 bug; 已自动改用相对路径, 仍失败请换用纯 ASCII 工作区路径重试)")
        sys.exit(1)
    # 用库内首个分片第 0 行向量自检查询 (top-1 应为自身, 距离≈0)
    try:
        pf0 = pq.ParquetFile(os.path.join(data_dir, parquet_files[0]))
        row0 = pf0.read_row_group(0, columns=["embedding"])["embedding"][0].as_py()
        res = col.query(query_embeddings=[row0], n_results=1)
        d0 = res["distances"][0][0]
        log(f"自检查询 top-1 距离 = {d0:.5f} (应 ≈ 0)")
    except Exception as e:
        log(f"(自检查询跳过: {e!r})")
    el = time.time() - t0
    log(f"✅ ChromaDB 就绪: {db_dir} (重建用时 {el/60:.1f} min)")


def main():
    ap = argparse.ArgumentParser(description="从 Godners/DaoZang 数据集搭建道藏工作区 (离线重建向量库)")
    ap.add_argument("--dir", default=None, help="工作区目录 (默认当前目录)")
    ap.add_argument("--endpoint", default="https://huggingface.co",
                    help="HF 镜像端点, 国内可用 https://hf-mirror.com (默认官方)")
    ap.add_argument("--revision", default="main", help="数据集修订 (默认 main)")
    ap.add_argument("--skip-download", action="store_true", help="数据已就绪, 跳过下载")
    ap.add_argument("--skip-build", action="store_true", help="已有 ChromaDB, 跳过重建")
    ap.add_argument("--force", action="store_true", help="强制重建 ChromaDB")
    ap.add_argument("--local-markdowns", default=None,
                    help="仓库自带 markdowns 目录 (SHA-256 校验后复制, 免在线下载)")
    ap.add_argument("--cache", default=None,
                    help="本地缓存/工作区目录: 其中 Markdowns/|markdowns/, data/*.parquet, "
                         "ChromaDB/ 经 SHA-256/完整性校验后直接复用, 免下载/免重建")
    ap.add_argument("--checksums", default=None,
                    help="校验清单 checksums.json 路径 (默认 <仓库>/checksums/checksums.json)")
    args = ap.parse_args()

    ws = os.path.abspath(args.dir or os.getcwd())
    os.makedirs(ws, exist_ok=True)
    # 镜像端点 (须在 import huggingface_hub 之前设置)
    os.environ["HF_ENDPOINT"] = args.endpoint
    log(f"工作区: {ws}")
    log(f"数据源: {args.endpoint}/datasets/{REPO_ID} (revision={args.revision})")
    if args.cache:
        log(f"本地缓存: {args.cache} (命中且 SHA-256 校验通过则直接复用, 免下载/免重建)")

    manifest = load_manifest(args.checksums)
    need_deps()
    if not args.skip_download:
        download_markdowns(ws, args.revision, args.endpoint,
                           local_src=args.local_markdowns, cache=args.cache, manifest=manifest)
        download_data_shards(ws, args.revision, args.endpoint, cache=args.cache, manifest=manifest)
    else:
        log("⏭  已跳过数据下载 (--skip-download)")

    if not args.skip_build:
        build_chromadb(ws, force=args.force, cache=args.cache)
    else:
        log("⏭  已跳过向量库重建 (--skip-build)")

    print("\n工作区布局:")
    data_dir = os.path.join(ws, "data")
    data_n = len([f for f in os.listdir(data_dir)
                  if f.lower().endswith(".parquet")]) if os.path.isdir(data_dir) else 0
    for label, p in (("Markdowns", os.path.join(ws, "Markdowns")),
                     ("ChromaDB", os.path.join(ws, "ChromaDB")),
                     (f"data/ (parquet × {data_n})", data_dir)):
        print(f"  {'✅' if os.path.exists(p) else '❌'} {label}  {p}")
    print("\n下一步: 运行 python <skill>/scripts/query_daozang.py \"周天火候\" 5 --workspace " + ws)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n被中断 (下载可续传, 重建可重跑)", file=sys.stderr)
        sys.exit(130)
