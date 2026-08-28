# -*- coding: utf-8 -*-
"""
dao-zang skill 便携可用性自检
================================
纯标准库实现 (不 import chromadb), 检查 Python / 依赖包 / 工作区 / 本地模型
是否就绪, 并给出可直接复制的命令。加 --selftest 会真实打开数据库跑一次
text 引擎查询 (此时才需要 chromadb, 也才可能触发 DSH 沙箱限制)。

用法:
    python check_env.py [--workspace 目录] [--selftest] [--json]

    不带任何参数:  静态检查 (快, 零第三方依赖)
    --selftest:    额外做一次真实检索冒烟测试
    --json:        输出 JSON (供脚本/工具消费)

退出码: 0 = 全部就绪; 1 = 可用但有警告 (如缺语义模型, 自动回退 text);
        2 = 不可用 (缺 Python 依赖或工作区)。
"""
import os
import sys
import glob
import json
import argparse
import importlib.util
import importlib.metadata as im

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REQUIRED_PKGS = ["chromadb"]                 # 打开数据库必需
SEMANTIC_PKGS = ["numpy", "onnxruntime", "tokenizers"]  # 语义引擎可选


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
    """与 query_daozang.py 相同的自动定位逻辑 (两目录齐全才算工作区)"""
    cands = [explicit, os.environ.get("DAOZANG_WORKSPACE")]
    for d in (os.getcwd(), os.path.dirname(os.path.abspath(__file__))):
        while True:
            if _looks_like_ws(d):
                cands.append(d)
                break
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "ChromaDB")):
            return os.path.abspath(c)
    return None


def pkg_version(name):
    try:
        return im.version(name)
    except Exception:
        return None


def model_status(ws):
    """检查 <ws>/models/bge-m3 的完整性, 返回 (ok, detail)"""
    d = os.path.join(ws, "models", "bge-m3")
    if not os.path.isdir(d):
        return False, "未找到 (可运行 setup_local_model.py 下载)"
    onnx = (glob.glob(os.path.join(d, "onnx", "*.onnx"))
            + glob.glob(os.path.join(d, "*.onnx")))
    tok = (os.path.exists(os.path.join(d, "onnx", "tokenizer.json"))
           or os.path.exists(os.path.join(d, "tokenizer.json")))
    if not onnx or not tok:
        return False, f"模型不完整: onnx={len(onnx)}, tokenizer={tok}"
    size = sum(os.path.getsize(f) for f in onnx) / 1024 / 1024
    return True, f"{os.path.basename(onnx[0])} ({size:.0f} MB)"


def run_selftest(ws):
    """真实冒烟: 打开 DaoZang collection 并跑一次 text 引擎查询"""
    os.chdir(ws)  # chroma 1.5.9 在 Windows 下需相对路径, 先切到工作区
    import query_daozang as q
    col = q.open_collection()
    results, used = q.text_search(col, "清静经", 2, None)
    return {
        "collection": "DaoZang",
        "chunks": col.count(),
        "engine": used,
        "hits": len(results),
        "sample": (results[0][1][:60] + "…") if results else None,
    }


def main():
    ap = argparse.ArgumentParser(description="dao-zang 便携可用性自检")
    ap.add_argument("--workspace", default=None, help="道藏工作区 (默认自动定位)")
    ap.add_argument("--selftest", action="store_true", help="额外跑一次真实检索冒烟测试")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    rep = {"ok": True, "warnings": [], "fatal": [], "checks": {}}

    # ---- 1. Python ----
    py_ok = sys.version_info >= (3, 10)
    rep["checks"]["python"] = {
        "ok": py_ok, "version": sys.version.split()[0],
        "executable": sys.executable or "?",
    }
    if not py_ok:
        rep["fatal"].append("需要 Python >= 3.10")

    # ---- 2. 依赖包 ----
    for name in REQUIRED_PKGS:
        v = pkg_version(name)
        ok = v is not None and spec_found(name)
        rep["checks"].setdefault("packages", {})[name] = {"ok": ok, "version": v or "缺失"}
        if not ok:
            rep["fatal"].append(f"缺少必需依赖 {name} (pip install {name})")
    sem = {}
    for name in SEMANTIC_PKGS:
        v = pkg_version(name)
        ok = v is not None and spec_found(name)
        sem[name] = {"ok": ok, "version": v or "缺失"}
        if not ok:
            rep["warnings"].append(f"缺少语义引擎依赖 {name} (将自动回退 text 引擎)")
    rep["checks"]["semantic_pkgs"] = sem

    # ---- 3. 工作区 ----
    ws = find_workspace(args.workspace)
    rep["checks"]["workspace"] = {"ok": ws is not None, "path": ws or "未定位到"}
    if ws is None:
        rep["fatal"].append("未找到含 ChromaDB/ 的工作区 (用 --workspace 或设置 DAOZANG_WORKSPACE)")
    else:
        md_dir = os.path.join(ws, "Markdowns")
        n_md = len([f for f in os.listdir(md_dir) if f.lower().endswith(".md")]) \
            if os.path.isdir(md_dir) else 0
        rep["checks"]["data"] = {
            "chromadb_dir": os.path.isdir(os.path.join(ws, "ChromaDB")),
            "markdowns_dir": os.path.isdir(md_dir),
            "md_files": n_md,
        }
        if not rep["checks"]["data"]["chromadb_dir"]:
            rep["fatal"].append("工作区缺少 ChromaDB/ 目录")
        if not rep["checks"]["data"]["markdowns_dir"] or n_md == 0:
            rep["fatal"].append("工作区缺少 Markdowns/ 原文目录")

        # ---- 4. 本地语义模型 (可选) ----
        m_ok, m_detail = model_status(ws)
        rep["checks"]["model"] = {"ok": m_ok, "detail": m_detail}
        if not m_ok:
            rep["warnings"].append("本地语义模型不可用, auto 引擎将回退 text")

    # ---- 5. 冒烟测试 ----
    if args.selftest:
        if rep["fatal"]:
            rep["checks"]["selftest"] = {"ok": False, "detail": "前置检查失败, 跳过"}
        else:
            try:
                rep["checks"]["selftest"] = {"ok": True, **run_selftest(ws)}
            except Exception as e:
                rep["checks"]["selftest"] = {"ok": False, "detail": f"{e!r}"}
                rep["fatal"].append(f"冒烟测试失败: {e!r}")

    rep["ok"] = not rep["fatal"]
    rep["status"] = ("✅ 就绪" if rep["ok"] and not rep["warnings"]
                     else "⚠️ 可用 (有警告)" if rep["ok"]
                     else "❌ 不可用")

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        def mark(ok):
            return "✅" if ok else "❌"

        print("=" * 60)
        print(" dao-zang skill 便携自检")
        print("=" * 60)
        c = rep["checks"]
        py = c["python"]
        print(f"{mark(py['ok'])} Python      {py['version']}  {py['executable']}")
        for name, p in c.get("packages", {}).items():
            print(f"{mark(p['ok'])} 依赖 {name:<12} {p['version']}")
        for name, p in c.get("semantic_pkgs", {}).items():
            print(f"{mark(p['ok'])} 语义 {name:<12} {p['version']}")
        ws_ = c["workspace"]
        print(f"{mark(ws_['ok'])} 工作区      {ws_['path']}")
        if "data" in c:
            d = c["data"]
            print(f"{mark(d['chromadb_dir'])} ChromaDB/    存在")
            print(f"{mark(d['markdowns_dir'])} Markdowns/   {d['md_files']:,} 个 .md 文件")
        if "model" in c:
            m = c["model"]
            print(f"{mark(m['ok'])} 语义模型    {m['detail']}")
        if "selftest" in c:
            s = c["selftest"]
            if s["ok"]:
                print(f"{mark(True)} 冒烟测试    collection={s['collection']} "
                      f"块数={s['chunks']:,} 引擎={s['engine']} 命中={s['hits']}")
                print(f"             样例: {s['sample']}")
            else:
                print(f"{mark(False)} 冒烟测试    {s['detail']}")
        print("-" * 60)
        print(f"状态: {rep['status']}")
        for w in rep["warnings"]:
            print(f"  ⚠️  {w}")
        for f in rep["fatal"]:
            print(f"  ❌  {f}")
        if rep["ok"]:
            print()
            print("可直接使用:")
            print("  daozang.cmd query \"周天火候\" 5")
            print("  daozang.cmd extract 清静经 --list")
            print("  daozang.cmd check --selftest")
        print("=" * 60)

    sys.exit(0 if rep["ok"] else (1 if rep["warnings"] else 2))


def spec_found(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


if __name__ == "__main__":
    main()
