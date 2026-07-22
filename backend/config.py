import os
from pathlib import Path


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


def _should_override_env_file() -> bool:
    return _env_flag("ENV_FILE_OVERRIDE", False)


# 自动加载项目根目录的 .env 文件，但默认不覆盖部署环境变量。
try:
    from dotenv import load_dotenv
    env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(env_path, override=_should_override_env_file())
except ImportError:
    pass

ENV = os.getenv("ENV", "development")
APP_VERSION = os.getenv("APP_VERSION", "1.13.0")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TRIAGE_STATIC_DATA_DIR = os.path.join(BASE_DIR, "triage_data")
DEFAULT_TRIAGE_RUNTIME_DATA_DIR = os.path.join(BASE_DIR, "runtime_triage_data")
LEGACY_TRIAGE_RUNTIME_DATA_DIR = DEFAULT_TRIAGE_STATIC_DATA_DIR


def _anchor_sqlite_url(url: str) -> str:
    """将相对路径的 sqlite URL 锚定到 backend 目录。

    否则同一份 .env（如 sqlite:///./yjfz.db）从仓库根目录和 backend/
    启动会各自建库，导致用户数据分叉。绝对路径与非 sqlite URL 原样返回。
    """
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        return url
    raw_path = url[len(prefix):]
    # :memory:（测试用内存库）与 file: URI 不是文件路径，保持原样
    if not raw_path or raw_path == ":memory:" or raw_path.startswith("file:") or os.path.isabs(raw_path):
        return url
    return prefix + os.path.abspath(os.path.join(BASE_DIR, raw_path))


def _anchor_data_dir(path: str) -> str:
    if not path or os.path.isabs(path):
        return path
    return os.path.abspath(os.path.join(BASE_DIR, path))


def _env_data_dir(name: str, default: str) -> str:
    raw = os.getenv(name)
    value = raw.strip() if raw is not None else ""
    return _anchor_data_dir(value or default)


def _bcrypt_rounds_from_env(env: str, raw_value: str | None) -> int:
    try:
        rounds = int(str(raw_value or "12").strip())
    except ValueError:
        rounds = 12
    rounds = max(4, min(31, rounds))
    if env.strip().lower() in {"production", "prod"} and rounds < 12:
        raise RuntimeError("BCRYPT_ROUNDS must be at least 12 in production.")
    return rounds


DATABASE_URL = _anchor_sqlite_url(
    os.getenv("DATABASE_URL", f"sqlite:///{os.path.join(BASE_DIR, 'data.db')}")
)

_raw_secret = os.getenv("SECRET_KEY", "")
_SECRET_PLACEHOLDERS = {"", "change-me-to-a-random-secret-key", "virtual-patient-secret-key-change-in-production"}
if _raw_secret in _SECRET_PLACEHOLDERS:
    raise RuntimeError(
        "SECRET_KEY 未配置或仍为默认值。请在项目根目录的 .env 文件中设置一个随机字符串作为 SECRET_KEY。\n"
        "例如: SECRET_KEY=aB3xK9mW7qR2tY6v\n"
        "可使用 python -c \"import secrets; print(secrets.token_urlsafe(32))\" 生成安全密钥。"
    )
SECRET_KEY = _raw_secret
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))
BCRYPT_ROUNDS = _bcrypt_rounds_from_env(ENV, os.getenv("BCRYPT_ROUNDS", "12"))

# LLM 成本估算
LLM_PRICE_INPUT_PER_1M = float(os.getenv("LLM_PRICE_INPUT_PER_1M", "0"))
LLM_PRICE_OUTPUT_PER_1M = float(os.getenv("LLM_PRICE_OUTPUT_PER_1M", "0"))
LLM_COST_CURRENCY = os.getenv("LLM_COST_CURRENCY", "CNY")

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
TRIAGE_REQUIRE_LLM_PATIENT_REPLY = _env_flag("TRIAGE_REQUIRE_LLM_PATIENT_REPLY", True)

# LLM 调用参数
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_REQUEST_TIMEOUT = int(os.getenv("LLM_REQUEST_TIMEOUT", "90"))
LLM_CONCURRENT_LIMIT = int(os.getenv("LLM_CONCURRENT_LIMIT", "10"))
LLM_CONNECTION_POOL_SIZE = int(os.getenv("LLM_CONNECTION_POOL_SIZE", "20"))
LLM_CONNECTION_KEEPALIVE = int(os.getenv("LLM_CONNECTION_KEEPALIVE", "10"))

# 聊天和评分使用不同的超时和 token 限制
# 聊天参数：短输出（患者回答1-3句话约80-120 tokens）、temperature 0.6-0.7 保持自然
LLM_CHAT_TIMEOUT = int(os.getenv("LLM_CHAT_TIMEOUT", "20"))
LLM_CHAT_MAX_TOKENS = int(os.getenv("LLM_CHAT_MAX_TOKENS", "120"))
LLM_CHAT_TEMPERATURE = float(os.getenv("LLM_CHAT_TEMPERATURE", "0.6"))
LLM_SCORING_TIMEOUT = int(os.getenv("LLM_SCORING_TIMEOUT", "120"))
LLM_SCORING_MAX_TOKENS = int(os.getenv("LLM_SCORING_MAX_TOKENS", "2048"))

# ── 数据目录（P0-02: 静态病例只读 / 运行时数据可写分离）──
# 静态数据：cases, cases_dynamic, rubrics, rules, intents, mappings
TRIAGE_STATIC_DATA_DIR = _env_data_dir("TRIAGE_STATIC_DATA_DIR", DEFAULT_TRIAGE_STATIC_DATA_DIR)
# 运行时数据：records, cohorts, tasks, reviews, learning_paths, ai_events 等
TRIAGE_RUNTIME_DATA_DIR = _env_data_dir("TRIAGE_RUNTIME_DATA_DIR", DEFAULT_TRIAGE_RUNTIME_DATA_DIR)
TRIAGE_RUNTIME_DATA_DIR_EXPLICIT = bool(os.getenv("TRIAGE_RUNTIME_DATA_DIR", "").strip())
MIGRATE_LEGACY_RUNTIME_DATA = _env_flag("MIGRATE_LEGACY_RUNTIME_DATA", True)
