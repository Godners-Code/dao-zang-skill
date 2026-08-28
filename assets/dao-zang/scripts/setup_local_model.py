# -*- coding: utf-8 -*-
r"""
本地 bge-m3 模型下载/安装脚本 (离线语义检索用)
================================================
默认从官方仓库拉取: https://huggingface.co/BAAI/bge-m3/ 的 onnx/ 导出
(模型 ~2.2GB, FP32, 与库中向量同模型同维度)。

用法:
    python setup_local_model.py [--dir 目标目录] [--base-url 镜像] [--quantized]
    python setup_local_model.py --dir ... --cache D:\Manuals\中华道藏

    --dir        默认: <当前目录>/models/bge-m3
    --base-url   默认: https://huggingface.co; 国内可改 https://hf-mirror.com
                 (也可用环境变量 HF_ENDPOINT)
    --quantized  改下 Xenova/bge-m3 的 int8 量化版 (~543MB, CPU 推理快 2~4 倍,
                 检索质量损失很小)
    --cache      本地缓存/工作区目录: 其中的 models/bge-m3 (或 bge-m3) 经
                 SHA-256 校验 (依据 <仓库>/checksums/checksums.json) 通过后
                 直接复制复用, 免在线下载; 校验不一致则正常下载。

官方仓库文件 (repo: BAAI/bge-m3):
    onnx/model.onnx + onnx/model.onnx_data   模型 (FP32, 外部权重)
    onnx/tokenizer.json / config.json / tokenizer_config.json /
    special_tokens_map.json / sentencepiece.bpe.model   分词器与配置

断点续传: 已下载部分自动跳过 (按本地文件大小发 Range 请求)。
"""
import hashlib
import json
import os
import shutil
import sys
import time
import argparse
import urllib.request
import urllib.error

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 校验清单位于仓库根: <仓库>/checksums/checksums.json (本脚本位于 <仓库>/dao-zang/scripts/)
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load_manifest(path=None):
    """载入校验清单 → dict; 不存在/解析失败返回 None"""
    p = path or os.path.join(REPO_ROOT, "checksums", "checksums.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
        print(f"✅ 校验清单: {p} ({len(m.get('files', {}))} 个文件)")
        return m
    except Exception as e:
        print(f"⚠️  checksums.json 解析失败 ({e!r}), 将不做哈希校验")
        return None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_from_cache(cache, local, dest, manifest):
    """缓存中目标文件哈希与清单一致 → 复制到 dest, 返回 True"""
    if not cache or manifest is None:
        return False
    want = (manifest.get("files") or {}).get("model/" + local.replace(os.sep, "/"))
    if not want or not want.startswith("sha256:"):
        return False
    for base in (os.path.join(cache, "models", "bge-m3"), os.path.join(cache, "bge-m3")):
        p = os.path.join(base, local)
        if os.path.isfile(p) and sha256_file(p) == want[7:]:
            os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
            shutil.copy2(p, dest)
            print(f"  ✅ 本地缓存复用 (SHA-256 校验通过): {local}")
            return True
    return False

# 官方仓库的 onnx/ 文件清单 (目标子目录 -> 远程路径)
OFFICIAL_FILES = [
    ("onnx/model.onnx", "onnx/model.onnx"),
    ("onnx/model.onnx_data", "onnx/model.onnx_data"),
    ("onnx/tokenizer.json", "onnx/tokenizer.json"),
    ("onnx/config.json", "onnx/config.json"),
    ("onnx/tokenizer_config.json", "onnx/tokenizer_config.json"),
    ("onnx/special_tokens_map.json", "onnx/special_tokens_map.json"),
    ("onnx/sentencepiece.bpe.model", "onnx/sentencepiece.bpe.model"),
]
# Xenova int8 量化版 (flatten 到目录根)
QUANTIZED_FILES = [
    ("model_quantized.onnx", "onnx/model_quantized.onnx"),
    ("tokenizer.json", "tokenizer.json"),
    ("config.json", "config.json"),
    ("tokenizer_config.json", "tokenizer_config.json"),
    ("special_tokens_map.json", "special_tokens_map.json"),
]
CHUNK = 512 * 1024


def download(url, dest, total_hint=None):
    """带断点续传的下载, 返回 (ok, size)"""
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    if total_hint and have >= total_hint:
        os.replace(part, dest)
        print(f"  ✅ 已完成: {os.path.basename(dest)}")
        return True, have
    headers = {"Range": f"bytes={have}-"} if have else {}
    req = urllib.request.Request(url, headers=headers)
    t0 = time.time()
    last = time.time()
    try:
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab") as f:
            total = int(r.headers.get("Content-Length", 0)) + have
            while True:
                buf = r.read(CHUNK)
                if not buf:
                    break
                f.write(buf)
                have += len(buf)
                now = time.time()
                if now - last >= 2:
                    elapsed = max(now - t0, 1e-9)
                    print(f"  {os.path.basename(dest)}: {have/1024/1024:.0f}/{total/1024/1024:.0f} MB "
                          f"({have/1024/1024/elapsed:.2f} MB/s)", flush=True)
                    last = now
        os.replace(part, dest)
        print(f"  ✅ 完成: {os.path.basename(dest)} "
              f"({have/1024/1024:.0f} MB, {time.time()-t0:.0f}s)")
        return True, have
    except urllib.error.HTTPError as e:
        if e.code == 416:  # 已完整
            os.replace(part, dest)
            print(f"  ✅ 已完成: {os.path.basename(dest)}")
            return True, have
        print(f"  ❌ 下载失败: {os.path.basename(dest)} HTTP {e.code}")
        return False, have
    except Exception as e:
        print(f"  ⏸ 中断 (可重跑续传): {os.path.basename(dest)} — {e!r}")
        return False, have


def main():
    ap = argparse.ArgumentParser(description="下载 bge-m3 本地模型 (官方 BAAI/bge-m3)")
    ap.add_argument("--dir", default=None, help="目标目录, 默认 <当前目录>/models/bge-m3")
    ap.add_argument("--base-url", default=None,
                    help="基础地址, 默认 https://huggingface.co (可设环境变量 HF_ENDPOINT, "
                         "国内可用 https://hf-mirror.com)")
    ap.add_argument("--quantized", action="store_true",
                    help="下载 Xenova/bge-m3 int8 量化版 (~543MB) 代替官方 FP32 (~2.2GB)")
    ap.add_argument("--cache", default=None,
                    help="本地缓存/工作区目录: 其中的 models/bge-m3 (或 bge-m3) "
                         "经 SHA-256 校验通过后直接复制复用")
    ap.add_argument("--checksums", default=None,
                    help="校验清单 checksums.json 路径 (默认 <仓库>/checksums/checksums.json)")
    args = ap.parse_args()

    manifest = load_manifest(args.checksums)
    if args.cache:
        print(f"本地缓存: {args.cache} (命中且 SHA-256 校验通过则直接复用)")

    base = args.base_url or os.environ.get("HF_ENDPOINT", "https://huggingface.co")
    target = args.dir or os.path.join(os.getcwd(), "models", "bge-m3")
    os.makedirs(target, exist_ok=True)

    if args.quantized:
        repo, files = "Xenova/bge-m3", QUANTIZED_FILES
        print("模式: int8 量化版 (Xenova/bge-m3)")
    else:
        repo, files = "BAAI/bge-m3", OFFICIAL_FILES
        print("模式: 官方 FP32 (BAAI/bge-m3 onnx/)")
    print(f"仓库: {base}/{repo}")
    print(f"目标目录: {target}")

    ok_all = True
    for local, remote in files:
        url = f"{base}/{repo}/resolve/main/{remote}"
        dest = os.path.join(target, local)
        if os.path.exists(dest):
            print(f"  ⏭ 已存在: {local}")
            continue
        if copy_from_cache(args.cache, local, dest, manifest):
            continue
        total_hint = None
        try:
            req = urllib.request.Request(url, method="HEAD")
            with urllib.request.urlopen(req, timeout=30) as r:
                cl = r.headers.get("Content-Length")
                total_hint = int(cl) if cl else None
        except Exception:
            pass
        ok, _ = download(url, dest, total_hint)
        ok_all = ok_all and ok

    print("=" * 50)
    if ok_all:
        print("✅ 本地模型就绪。使用方式:")
        print(f"   set DAOZANG_EMBED_MODEL={target}")
        print('   python query_daozang.py "你的问题" --engine semantic')
        print("   (语义推理需要: pip install onnxruntime tokenizers)")
    else:
        print("⚠️ 部分文件未完成, 重新运行本脚本即可续传。")


if __name__ == "__main__":
    main()
