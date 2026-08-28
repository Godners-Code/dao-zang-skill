# -*- coding: utf-8 -*-
"""
从 Markdowns 原文提取向量命中对应的原文 (完全离线)
====================================================
用法:
    python extract_original.py <文件名关键词> <块序号> [--context 300] [--workspace 目录]
    python extract_original.py 太上老君说常清静妙经 0

    python extract_original.py 清静经 --list      # 先列出匹配的文件及各有多少块

原理:
    ChromaDB 里的每个 chunk 都是"清洗后文本"的连续子串 (清洗 = 去掉 markdown
    语法记号并压缩空白, 与 build_daozang_db.py 的 clean_md 完全一致)。
    本脚本对原始 .md 重放同一清洗流程, 同时记录每个清洗字符在原文中的偏移,
    从而把 chunk 精确映射回原始 Markdown 的位置, 输出保留原文格式的文本窗口,
    并用 ⟦...⟧ 标出命中范围, 同时给出原文行号。

    注意: chroma 1.5.9 在 Windows 下必须用相对路径打开, 脚本会先 chdir 到
    工作区自动定位: --workspace > 环境变量 DAOZANG_WORKSPACE > 从当前目录或
    本脚本所在目录向上找含 ChromaDB/ 的目录。
"""
import os
import re
import sys
import argparse

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")


# ------------------------------------------------------------------ 清洗重放 (带偏移记录)
def _apply_keep_group(pattern, text, origin, group=1, flags=0):
    """删除匹配中除第 group 组外的部分, 保留组内容; 同步维护 origin 偏移表"""
    out, oout = [], []
    pos = 0
    for m in re.finditer(pattern, text, flags):
        out.append(text[pos:m.start()])
        oout.extend(origin[pos:m.start()])
        gs, ge = m.start(group), m.end(group)
        out.append(m.group(group))
        oout.extend(origin[gs:ge])
        pos = m.end()
    out.append(text[pos:])
    oout.extend(origin[pos:])
    return "".join(out), oout


def _apply_delete(pattern, text, origin, flags=0):
    out, oout = [], []
    pos = 0
    for m in re.finditer(pattern, text, flags):
        out.append(text[pos:m.start()])
        oout.extend(origin[pos:m.start()])
        pos = m.end()
    out.append(text[pos:])
    oout.extend(origin[pos:])
    return "".join(out), oout


def _apply_replace(pattern, text, origin, repl, flags=0):
    out, oout = [], []
    pos = 0
    for m in re.finditer(pattern, text, flags):
        out.append(text[pos:m.start()])
        oout.extend(origin[pos:m.start()])
        for ch in repl:
            out.append(ch)
            oout.append(origin[m.start()])
        pos = m.end()
    out.append(text[pos:])
    oout.extend(origin[pos:])
    return "".join(out), oout


def replay_clean(raw):
    """重放与建库完全一致的 clean_md, 返回 (cleaned_text, origin)。
    origin[i] = cleaned_text[i] 在 raw 中的起始偏移 (已填充为整数)。"""
    lines = raw.splitlines()
    body, body_origin = raw, None
    if lines and lines[0].strip() == "---":
        cut = None
        for i in range(1, min(len(lines), 60)):
            if lines[i].strip() == "---":
                cut = i
                break
        if cut is not None:
            offs, pos = [], 0
            for ln in raw.splitlines(keepends=True):
                offs.append(pos)
                pos += len(ln)
            body_lines = lines[cut + 1:]
            body = "\n".join(body_lines)
            body_origin = []
            for j, ln in enumerate(body_lines):
                base = offs[cut + 1 + j]
                body_origin.extend([base + k for k in range(len(ln))])
                if j < len(body_lines) - 1:
                    body_origin.append(base + len(ln))
    if body_origin is None:
        body_origin = list(range(len(body)))

    t, org = body, body_origin
    t, org = _apply_delete(r"```.*?```", t, org, re.S)
    t, org = _apply_keep_group(r"`([^`]*)`", t, org, 1)
    t, org = _apply_keep_group(r"!\[([^\]]*)\]\([^)]*\)", t, org, 1)
    t, org = _apply_keep_group(r"\[([^\]]+)\]\([^)]*\)", t, org, 1)
    t, org = _apply_delete(r"<[^>]+>", t, org)
    t, org = _apply_delete(r"^\s{0,3}#{1,6}\s*", t, org, re.M)
    t, org = _apply_keep_group(r"\*\*([^*]+)\*\*", t, org, 1)
    t, org = _apply_keep_group(r"__([^_]+)__", t, org, 1)
    t, org = _apply_keep_group(r"(?<!\*)\*(?!\*)([^*\n]+)\*(?!\*)", t, org, 1)
    t, org = _apply_keep_group(r"(?<!_)__(?!_)([^_\n]+)__(?!_)", t, org, 1)
    t, org = _apply_replace(r"\r", t, org, "\n")
    t, org = _apply_replace(r"[ \t\u3000]+", t, org, " ")
    t, org = _apply_replace(r"\n{3,}", t, org, "\n\n")
    ls = len(t) - len(t.lstrip())
    t = t.strip()
    org = org[ls:ls + len(t)]
    return t, org


# ------------------------------------------------------------------ 定位 + 窗口
def locate_chunk(cleaned, origin, chunk):
    """返回 chunk 在原文中的 (start, end) 偏移; 找不到返回 None"""
    s = cleaned.find(chunk)
    if s < 0 or s + len(chunk) > len(origin):
        return None
    e = s + len(chunk)
    return origin[s], origin[e - 1] + 1


def extract_window(raw, rs, re_, context=300):
    """把 [rs, re_) 扩展到最近的段落边界, 每侧最多扩展 context 字符"""
    para = re.compile(r"(?:\r?\n){2,}")
    ws = rs
    best = -1
    for m in para.finditer(raw[:rs]):
        best = m.end()
    if best >= 0 and rs - best <= context:
        ws = best
    else:
        ws = max(0, rs - context)
    we = re_
    m = para.search(raw[re_:])
    if m and m.start() <= context:
        we = re_ + m.start()
    else:
        we = min(len(raw), re_ + context)
    return ws, we


def render_window(raw, ws, we, rs, re_):
    win = raw[ws:we]
    return win[:rs - ws] + "⟦" + win[rs - ws:re_ - ws] + "⟧" + win[re_ - ws:]


def line_no(raw, pos):
    return raw.count("\n", 0, pos) + 1


def match_source_files(kw, md_dir):
    """Markdowns 下文件名包含 kw 的文件列表 (与 collection 中 source 字段一致)。
    注意: chroma 的 where 不支持 $contains, 所以用文件系统匹配后按 $in 查询。"""
    return [f for f in sorted(os.listdir(md_dir))
            if f.lower().endswith(".md") and kw in f]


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


# ------------------------------------------------------------------ CLI
def main():
    ap = argparse.ArgumentParser(description="从 Markdowns 原文提取向量命中对应原文")
    ap.add_argument("source_kw", help="Markdowns 下文件名关键词 (如: 清静经)")
    ap.add_argument("chunk", nargs="?", type=int, default=None,
                    help="块序号 (metadata 中的 chunk_index, 从 0 开始)")
    ap.add_argument("--context", type=int, default=300, help="窗口每侧扩展字符数")
    ap.add_argument("--list", action="store_true", help="仅列出匹配文件及各有多少块")
    ap.add_argument("--workspace", default=None, help="道藏工作区目录 (默认当前目录)")
    args = ap.parse_args()

    ws = find_workspace(args.workspace)
    if ws is None:
        print("❌ 未找到含 ChromaDB/ 的道藏工作区; 请用 --workspace 指定, "
              "或设置环境变量 DAOZANG_WORKSPACE")
        sys.exit(1)
    os.chdir(ws)
    md_dir = os.path.join(ws, "Markdowns")

    import chromadb
    from chromadb.config import Settings
    client = chromadb.PersistentClient(
        path="ChromaDB", settings=Settings(anonymized_telemetry=False))
    col = client.get_collection("DaoZang")

    files = match_source_files(args.source_kw, md_dir)
    if not files:
        print(f"❌ Markdowns 下没有文件名包含 '{args.source_kw}' 的文件")
        sys.exit(1)

    if args.list:
        for src in files:
            r = col.get(where={"source": src}, include=["metadatas"])
            if r["ids"]:
                print(f"{len(r['ids']):>6,} 块  {src}")
        return

    if args.chunk is None:
        print("请提供块序号 (chunk_index), 或加 --list 查看各文件块数")
        sys.exit(1)

    for src in files:
        r = col.get(where={"$and": [{"source": src},
                                    {"chunk_index": args.chunk}]},
                    include=["documents", "metadatas"])
        if not r["ids"]:
            print(f"- {src}: 没有块序号 {args.chunk} (可能未入库或块数不足)")
            continue
        for i in range(len(r["ids"])):
            doc = r["documents"][i]
            path = os.path.join(md_dir, src)
            if not os.path.exists(path):
                print(f"! 原文文件不存在: {path}")
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                raw = f.read()
            cleaned, origin = replay_clean(raw)
            loc = locate_chunk(cleaned, origin, doc)
            if loc is None:
                print(f"! 无法在原文中定位该块 ({src}): 清洗重放与建库不一致")
                continue
            rs, re_ = loc
            ws_, we = extract_window(raw, rs, re_, args.context)
            print(f"文件   : {src}")
            print(f"块序号 : {args.chunk}")
            print(f"原文行 : {line_no(raw, rs)} ~ {line_no(raw, re_)}"
                  f"   (显示窗口 {line_no(raw, ws_)} ~ {line_no(raw, we)})")
            print("-" * 60)
            print(render_window(raw, ws_, we, rs, re_))
            print()


if __name__ == "__main__":
    main()
