# -*- coding: utf-8 -*-
"""
本地 bge-m3 嵌入适配器 (完全离线, 不调用任何 API)
===================================================
用 onnxruntime 加载 ONNX 模型 + tokenizers 分词器, 对查询文本做 CLS 池化 +
L2 归一化, 得到与 ChromaDB 库中 bge-m3 向量 (1024 维) 兼容的查询向量。

支持两种来源 (可用 setup_local_model.py 下载):
    A. 官方 BAAI/bge-m3 onnx/ 导出 (FP32): <dir>/onnx/model.onnx +
       onnx/model.onnx_data + onnx/tokenizer.json
    B. Xenova/bge-m3 int8 量化版: <dir>/model_quantized.onnx + tokenizer.json

模型目录查找顺序:
    1. 环境变量 DAOZANG_EMBED_MODEL
    2. <工作区>/models/bge-m3
    3. <本脚本所在目录>/../models/bge-m3
    4. <本脚本所在目录>/models/bge-m3
"""
import os
import glob
import numpy as np


def find_model_dir(extra_hints=()):
    """返回 (目录, onnx 候选列表); 找不到返回 (None, None)"""
    cands = []
    env = os.environ.get("DAOZANG_EMBED_MODEL")
    if env:
        cands.append(env)
    cands.extend(extra_hints)
    here = os.path.dirname(os.path.abspath(__file__))
    cands.extend([
        os.path.join(os.getcwd(), "models", "bge-m3"),
        os.path.join(os.path.dirname(here), "models", "bge-m3"),
        os.path.join(here, "models", "bge-m3"),
    ])
    for c in cands:
        if c and os.path.isdir(c):
            # 官方 onnx/ 布局或 Xenova 扁平布局
            onnx_files = (glob.glob(os.path.join(c, "onnx", "*.onnx"))
                          + glob.glob(os.path.join(c, "*.onnx")))
            tok = (os.path.exists(os.path.join(c, "onnx", "tokenizer.json"))
                   or os.path.exists(os.path.join(c, "tokenizer.json")))
            if onnx_files and tok:
                return c, onnx_files
    return None, None


class LocalBgeM3:
    """本地 bge-m3 ONNX 推理器: encode(texts) -> list[1024维向量]"""

    def __init__(self, model_dir=None, onnx_file=None):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.dir, onnx_files = find_model_dir([model_dir] if model_dir else [])
        if self.dir is None:
            raise FileNotFoundError(
                "未找到本地 bge-m3 模型。请先运行 setup_local_model.py 下载, "
                "或用环境变量 DAOZANG_EMBED_MODEL 指定模型目录。")
        path = onnx_file or self._pick_onnx(onnx_files)
        self.session = ort.InferenceSession(
            path, providers=["CPUExecutionProvider"])
        tok_path = os.path.join(self.dir, "onnx", "tokenizer.json")
        if not os.path.exists(tok_path):
            tok_path = os.path.join(self.dir, "tokenizer.json")
        self.tok = Tokenizer.from_file(tok_path)
        self.max_len = self._max_len()
        self.input_names = [i.name for i in self.session.get_inputs()]
        self.output_name = self.session.get_outputs()[0].name

    def _pick_onnx(self, onnx_files):
        # 偏好: int8 量化版 (快) > 官方 FP32
        q = [f for f in onnx_files if "quantized" in os.path.basename(f)]
        if q:
            return q[0]
        official = [f for f in onnx_files if os.path.basename(f) == "model.onnx"]
        return official[0] if official else onnx_files[0]

    def _max_len(self):
        for cfg in (os.path.join(self.dir, "onnx", "config.json"),
                    os.path.join(self.dir, "config.json")):
            try:
                import json
                with open(cfg, encoding="utf-8") as f:
                    return int(json.load(f).get("max_position_embeddings", 8192))
            except Exception:
                continue
        return 8192

    def encode(self, texts):
        """texts: str 或 list[str] -> list[list[float]]"""
        if isinstance(texts, str):
            texts = [texts]
        self.tok.enable_truncation(max_length=self.max_len)
        self.tok.enable_padding(pad_id=1, pad_token="<pad>")  # XLMRoberta pad=1
        enc = self.tok.encode_batch(texts)
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self.input_names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        out = self.session.run([self.output_name], feeds)[0]  # [B, L, H]
        cls = out[:, 0, :]                                   # CLS 池化
        norm = np.linalg.norm(cls, axis=1, keepdims=True)
        cls = cls / np.maximum(norm, 1e-9)                    # L2 归一化
        return [v.tolist() for v in cls]
