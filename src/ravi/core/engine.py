"""Local Hugging Face GGUF engine for zero-API-key offline inference."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from ravi.config import RaviConfig

SYSTEM_PROMPT = (
    "You are RAVI (Reasoning Assistant for Virtual Intelligence), a local-first, "
    "private coding assistant. Be concise, accurate, and grounded in observed files."
)


def runtime_capabilities() -> dict[str, bool]:
    """Check which optional local inference packages are installed."""
    return {
        "huggingface_hub": importlib.util.find_spec("huggingface_hub") is not None,
        "llama_cpp": importlib.util.find_spec("llama_cpp") is not None,
    }


class LocalEngine:
    """Manages local GGUF model downloads and offline inference."""

    def __init__(self, config: RaviConfig) -> None:
        self.config = config

    def local_model_path(self) -> Path:
        """Return the expected local path for the configured GGUF model."""
        return Path(self.config.models_dir) / self.config.model_file

    def is_model_downloaded(self) -> bool:
        """Check whether the configured GGUF file already exists locally."""
        return self.local_model_path().is_file()

    def pull_model(self) -> Path:
        """Download the configured GGUF weights from Hugging Face."""
        caps = runtime_capabilities()
        if not caps["huggingface_hub"]:
            raise RuntimeError(
                "huggingface_hub is not installed. Run: pip install -e '.[local]'"
            )

        from huggingface_hub import hf_hub_download

        target_dir = Path(self.config.models_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        downloaded = hf_hub_download(
            repo_id=self.config.model_repo,
            filename=self.config.model_file,
            local_dir=str(target_dir),
        )
        return Path(downloaded)

    def generate(self, prompt: str, context: str = "") -> str:
        """Run offline inference against the local GGUF model."""
        caps = runtime_capabilities()
        if not caps["llama_cpp"]:
            raise RuntimeError(
                "llama-cpp-python is not installed. Run: pip install -e '.[local]'"
            )

        model_path = self.local_model_path()
        if not model_path.is_file():
            raise FileNotFoundError(
                f"Model weights not found at {model_path}. Run: ravi model pull"
            )

        from llama_cpp import Llama

        llm = Llama(
            model_path=str(model_path),
            n_gpu_layers=self.config.n_gpu_layers,
            n_ctx=self.config.n_ctx,
            verbose=False,
        )
        user_content = f"{context}\n\n{prompt}".strip() if context else prompt
        response = llm.create_chat_completion(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ]
        )
        return response["choices"][0]["message"]["content"].strip()
