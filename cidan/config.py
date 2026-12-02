import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    groq_api_key: str | None
    cidan_access_token: str | None
    llm_model: str
    embedding_model: str
    chroma_persist_directory: Path
    outputs_directory: Path
    source_pdf_directory: Path
    log_level: str
    max_pdf_bytes: int = 25 * 1024 * 1024
    llm_timeout_seconds: float = 60
    llm_max_output_tokens: int = 400
    sandbox_llm_max_output_tokens: int = 2000
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_sender_name: str = "CIDAN Regulatory AI"
    database_url: str | None = None
    supabase_url: str = "https://vettckrwudnnvoalvjno.supabase.co"
    supabase_service_role_key: str | None = None
    supabase_anon_key: str | None = None
    groq_api_keys: tuple[str, ...] = ()
    railway_llm_base_url: str | None = None
    railway_llm_api_key: str | None = None
    railway_llm_model: str = "qwen2.5-3b-instruct"
    nvidia_api_key: str | None = None
    nvidia_api_keys: tuple[str, ...] = ()
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"

    @property
    def llm_configured(self) -> bool:
        return bool(
            self.nvidia_api_key
            or self.nvidia_api_keys
            or self.groq_api_key
            or self.groq_api_keys
            or self.railway_llm_base_url
        )


def _load_nvidia_api_keys() -> tuple[str, ...]:
    keys: list[str] = []
    primary = os.getenv("NVIDIA_API_KEY", "").strip()
    if primary:
        keys.append(primary)

    multi = os.getenv("NVIDIA_API_KEYS", "")
    for item in multi.split(","):
        cleaned = item.strip()
        if cleaned and cleaned not in keys:
            keys.append(cleaned)

    for idx in range(1, 11):
        numbered = os.getenv(f"NVIDIA_API_KEY_{idx}", "").strip()
        if numbered and numbered not in keys:
            keys.append(numbered)

    return tuple(keys)


def _load_groq_api_keys() -> tuple[str, ...]:
    keys: list[str] = []
    primary = os.getenv("GROQ_API_KEY", "").strip()
    if primary:
        keys.append(primary)

    multi = os.getenv("GROQ_API_KEYS", "")
    for item in multi.split(","):
        cleaned = item.strip()
        if cleaned and cleaned not in keys:
            keys.append(cleaned)

    for idx in range(1, 11):
        numbered = os.getenv(f"GROQ_API_KEY_{idx}", "").strip()
        if numbered and numbered not in keys:
            keys.append(numbered)

    return tuple(keys)


def get_settings() -> Settings:
    source_dir = Path(os.getenv("SOURCE_PDF_DIRECTORY", "data/source_pdfs"))
    chroma_dir = Path(
        os.getenv("CHROMA_PERSIST_DIRECTORY")
        or os.getenv("CHROMA_PERSIST_DIRECTOR")
        or "storage/chroma"
    )
    outputs_dir = Path(os.getenv("OUTPUTS_DIRECTORY", "outputs"))
    try:
        llm_max_output_tokens = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "400"))
    except ValueError as exc:
        raise ValueError("LLM_MAX_OUTPUT_TOKENS must be a positive integer.") from exc
    if llm_max_output_tokens < 1:
        raise ValueError("LLM_MAX_OUTPUT_TOKENS must be a positive integer.")
    try:
        sandbox_llm_max_output_tokens = int(os.getenv("SANDBOX_LLM_MAX_OUTPUT_TOKENS", "2000"))
    except ValueError as exc:
        raise ValueError("SANDBOX_LLM_MAX_OUTPUT_TOKENS must be a positive integer.") from exc
    if sandbox_llm_max_output_tokens < 1:
        raise ValueError("SANDBOX_LLM_MAX_OUTPUT_TOKENS must be a positive integer.")
    source_dir = source_dir if source_dir.is_absolute() else ROOT / source_dir
    chroma_dir = chroma_dir if chroma_dir.is_absolute() else ROOT / chroma_dir
    outputs_dir = outputs_dir if outputs_dir.is_absolute() else ROOT / outputs_dir
    groq_keys = _load_groq_api_keys()
    nvidia_keys = _load_nvidia_api_keys()
    return Settings(
        groq_api_key=groq_keys[0] if groq_keys else None,
        groq_api_keys=groq_keys,
        cidan_access_token=os.getenv("CIDAN_ACCESS_TOKEN") or None,
        llm_model=os.getenv("LLM_MODEL", "qwen/qwen3.8-27b"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"),
        chroma_persist_directory=chroma_dir,
        outputs_directory=outputs_dir,
        source_pdf_directory=source_dir,
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        llm_max_output_tokens=llm_max_output_tokens,
        sandbox_llm_max_output_tokens=sandbox_llm_max_output_tokens,
        smtp_host=os.getenv("SMTP_HOST", "smtp.gmail.com"),
        smtp_port=int(os.getenv("SMTP_PORT", "587")),
        smtp_user=os.getenv("SMTP_USER") or None,
        smtp_password=os.getenv("SMTP_PASSWORD") or None,
        smtp_sender_name=os.getenv("SMTP_SENDER_NAME", "CIDAN Regulatory AI"),
        database_url=os.getenv("DATABASE_URL") or os.getenv("SUPABASE_DB_URL") or None,
        supabase_url=os.getenv("SUPABASE_URL", "https://vettckrwudnnvoalvjno.supabase.co"),
        supabase_service_role_key=os.getenv("SUPABASE_SERVICE_ROLE_KEY") or None,
        supabase_anon_key=os.getenv("SUPABASE_ANON_KEY") or None,
        railway_llm_base_url=(os.getenv("RAILWAY_LLM_BASE_URL") or "").strip() or None,
        railway_llm_api_key=(os.getenv("RAILWAY_LLM_API_KEY") or "").strip() or None,
        railway_llm_model=os.getenv("RAILWAY_LLM_MODEL", "qwen2.5-3b-instruct"),
        nvidia_api_key=nvidia_keys[0] if nvidia_keys else None,
        nvidia_api_keys=nvidia_keys,
        nvidia_base_url=(os.getenv("NVIDIA_BASE_URL") or "https://integrate.api.nvidia.com/v1").strip(),
        nvidia_model=(os.getenv("NVIDIA_MODEL") or "nvidia/nemotron-3.5-lightning-30b-a3b").strip(),
    )


class ConfigurationError(RuntimeError):
    """Raised when a requested LLM or embedding operation lacks configuration."""


def require_llm_settings(settings: Settings | None = None) -> Settings:
    active = settings or get_settings()
    if not active.llm_configured:
        raise ConfigurationError(
            "GROQ_API_KEY is not configured. Copy .env.example to .env and set "
            "the key in your local environment before running analysis."
        )
    return active
