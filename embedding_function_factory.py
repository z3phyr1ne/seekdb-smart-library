"""Embedding 函数工厂：根据环境变量 EMBEDDING_FUNCTION_TYPE 创建不同的 embedding 函数。

支持四种模式：
- zh      : 中文 embedding（shibing624/text2vec-base-chinese，768 维，MNN 推理，无需 API Key）
            对中文文档检索效果远好于官方默认的英文模型，实验推荐使用（默认）；
- default : pyseekdb 内置 DefaultEmbeddingFunction（英文 all-MiniLM-L6-v2，384 维），
            无需 API Key，与官方教程完全一致；
- api     : OpenAI 兼容的 Embedding API（如通义千问 text-embedding-v4）。
            注意：DeepSeek 目前不提供 embedding 接口，因此 api 模式请使用通义千问等；
- local   : 本地 sentence-transformers 模型，需要额外安装依赖（约 2-3GB）。

首次使用 zh / default 模式会自动从 Hugging Face（默认镜像 hf-mirror.com）下载模型，
缓存于 ~/.cache/pyseekdb/ 下，之后离线可用。
"""

import os
from pathlib import Path
from typing import Any

from openai import OpenAI

from pyseekdb import DefaultEmbeddingFunction, EmbeddingFunction
from pyseekdb.client.embedding_function import register_embedding_function

Documents = str | list[str]
Embeddings = list[list[float]]


class SentenceTransformerCustomEmbeddingFunction(EmbeddingFunction[Documents]):
    """使用本地 sentence-transformers 模型的 embedding 函数。"""

    def __init__(self, model_name: str = "all-mpnet-base-v2", device: str = "cpu"):
        self.model_name = model_name or os.environ.get("SENTENCE_TRANSFORMERS_MODEL_NAME")
        self.device = device or os.environ.get("SENTENCE_TRANSFORMERS_DEVICE")
        self._model = None
        self._dimension = None

    def _ensure_model_loaded(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name, device=self.device)
                test_embedding = self._model.encode(["test"], convert_to_numpy=True)
                self._dimension = len(test_embedding[0])
            except ImportError as exc:
                raise ImportError(
                    "sentence-transformers 未安装，请执行：uv sync --extra local"
                ) from exc

    @property
    def dimension(self) -> int:
        self._ensure_model_loaded()
        return self._dimension

    def __call__(self, documents: Documents) -> Embeddings:
        self._ensure_model_loaded()
        if isinstance(documents, str):
            documents = [documents]
        if not documents:
            return []
        embeddings = self._model.encode(documents, convert_to_numpy=True, show_progress_bar=False)
        return [embedding.tolist() for embedding in embeddings]

    @staticmethod
    def name() -> str:
        return "sentence_transformer_local"

    def get_config(self) -> dict[str, Any]:
        return {"model_name": self.model_name, "device": self.device}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "SentenceTransformerCustomEmbeddingFunction":
        return SentenceTransformerCustomEmbeddingFunction(
            model_name=config.get("model_name", "all-mpnet-base-v2"),
            device=config.get("device", "cpu"),
        )


class OpenAIEmbeddingFunction(EmbeddingFunction[Documents]):
    """使用 OpenAI 兼容 Embedding API 的 embedding 函数。

    注意：DeepSeek 不提供 embedding 接口；该模式请使用通义千问（DashScope）等
    提供 embedding 服务的兼容接口。
    """

    def __init__(self, model_name: str = "", api_key: str = "", base_url: str = ""):
        self.model_name = model_name or os.environ.get("EMBEDDING_MODEL_NAME")
        self.api_key = api_key or os.environ.get("EMBEDDING_API_KEY")
        self.base_url = base_url or os.environ.get("EMBEDDING_BASE_URL")
        self._dimension = None
        if not self.api_key:
            raise ValueError("使用 api 模式必须配置 EMBEDDING_API_KEY")

    def _ensure_model_loaded(self):
        try:
            client = OpenAI(api_key=self.api_key, base_url=self.base_url)
            response = client.embeddings.create(model=self.model_name, input=["test"])
            self._dimension = len(response.data[0].embedding)
        except Exception as exc:
            raise ValueError(f"Embedding API 调用失败：{exc}") from exc

    @property
    def dimension(self) -> int:
        self._ensure_model_loaded()
        return self._dimension

    def __call__(self, documents: Documents) -> Embeddings:
        self._ensure_model_loaded()
        if isinstance(documents, str):
            documents = [documents]
        if not documents:
            return []
        client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        response = client.embeddings.create(model=self.model_name, input=documents)
        return [item.embedding for item in response.data]

    @staticmethod
    def name() -> str:
        return "openai_embedding_api"

    def get_config(self) -> dict[str, Any]:
        return {"model_name": self.model_name, "base_url": self.base_url}

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "OpenAIEmbeddingFunction":
        return OpenAIEmbeddingFunction(
            model_name=config.get("model_name", ""),
            base_url=config.get("base_url", ""),
        )


class Text2VecChineseEmbeddingFunction(EmbeddingFunction[Documents]):
    """中文 embedding 函数：shibing624/text2vec-base-chinese（768 维）。

    复用 pyseekdb 的 MnnEmbeddingFunction 做模型下载（ONNX → MNN 转换）与推理，
    无需安装 PyTorch、无需 API Key，CPU 即可流畅运行。

    说明：该模型仓库的 tokenizer.json 位于 onnx/ 子目录，而 pyseekdb 的 MNN 后端
    要求它位于模型缓存目录根，因此这里首次使用时会先把 tokenizer.json 下载到
    缓存目录，其余文件由 pyseekdb 自动下载。
    """

    _MODEL_NAME = "text2vec-base-chinese"
    _HF_MODEL_ID = "shibing624/text2vec-base-chinese"
    # 固定 revision（commit），保证任何时候下载到的模型一致、可复现
    _HF_REVISION = "183bb99aa7af74355fb58d16edf8c13ae7c5433e"
    _DIMENSION = 768
    # 固定 revision 下各文件的 SHA-256，用于校验下载完整性
    _MODEL_SHA256 = {
        "config.json": "fdf4d96b74a9e2dc8ae752d74bcfbbf8b3a754b3d97412477f8768ef65a7db36",
        "model.onnx": "716d380a65efde09842642540749bc0535b05f2c66737fea1106731b8b0d7ffb",
        "special_tokens_map.json": "303df45a03609e4ead04bc3dc1536d0ab19b5358db685b6f3da123d05ec200e3",
        "tokenizer.json": "7dfbf1966ebf99d471c3796e9b457329d2b2182b817e144f1e904b957745c839",
        "tokenizer_config.json": "3da14b28cdfd6bcb24aef5e16a37c868bc6e8428b4180833d5e0ef9cc19931df",
        "vocab.txt": "45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c",
    }

    def __init__(self):
        from pyseekdb.utils.embedding_functions import MnnEmbeddingFunction

        self._backend = MnnEmbeddingFunction(
            model_name=self._MODEL_NAME,
            hf_model_id=self._HF_MODEL_ID,
            dimension=self._DIMENSION,
            hf_revision=self._HF_REVISION,
            expected_sha256=self._MODEL_SHA256,
        )

    @property
    def _model_folder(self) -> Path:
        return Path.home() / ".cache" / "pyseekdb" / "mnn_models" / self._MODEL_NAME / "mnn"

    def _ensure_tokenizer_json(self) -> None:
        """把 onnx/tokenizer.json 提前放到 pyseekdb 期望的缓存位置。"""
        target = self._model_folder / "tokenizer.json"
        if target.exists():
            return
        endpoint = os.environ.get("HF_ENDPOINT", "https://hf-mirror.com").rstrip("/")
        url = f"{endpoint}/{self._HF_MODEL_ID}/resolve/{self._HF_REVISION}/onnx/tokenizer.json"
        self._model_folder.mkdir(parents=True, exist_ok=True)
        import httpx

        print("准备中文模型 tokenizer.json ……")
        temp_path = target.with_suffix(".tmp")
        with httpx.Client(timeout=600.0, follow_redirects=True) as client, client.stream(
            "GET", url
        ) as resp:
            resp.raise_for_status()
            with open(temp_path, "wb") as f:
                for chunk in resp.iter_bytes(8192):
                    f.write(chunk)
        temp_path.replace(target)

    @property
    def dimension(self) -> int:
        return self._DIMENSION

    def __call__(self, documents: Documents) -> Embeddings:
        self._ensure_tokenizer_json()
        return self._backend(documents)

    @staticmethod
    def name() -> str:
        return "zh_text2vec_base"

    def get_config(self) -> dict[str, Any]:
        return {}

    @staticmethod
    def build_from_config(_config: dict[str, Any]) -> "Text2VecChineseEmbeddingFunction":
        return Text2VecChineseEmbeddingFunction()


# 注册到 pyseekdb 的 embedding 函数注册表，使集合重启后能按名称恢复该 embedding 函数
register_embedding_function(Text2VecChineseEmbeddingFunction)


def create_embedding_function() -> EmbeddingFunction:
    """根据 .env 中的 EMBEDDING_FUNCTION_TYPE 创建 embedding 函数。"""
    embedding_function_type = os.environ.get("EMBEDDING_FUNCTION_TYPE", "zh")
    if embedding_function_type == "zh":
        print("使用中文 embedding 模型 text2vec-base-chinese（zh 模式）")
        return Text2VecChineseEmbeddingFunction()
    elif embedding_function_type == "api":
        print("使用 OpenAI 兼容 Embedding API（api 模式）")
        return OpenAIEmbeddingFunction()
    elif embedding_function_type == "local":
        print("使用本地 sentence-transformers 模型（local 模式）")
        return SentenceTransformerCustomEmbeddingFunction()
    elif embedding_function_type == "default":
        print("使用 pyseekdb 内置 DefaultEmbeddingFunction（default 模式）")
        return DefaultEmbeddingFunction()
    else:
        raise ValueError(f"不支持的 embedding 类型：{embedding_function_type}")
