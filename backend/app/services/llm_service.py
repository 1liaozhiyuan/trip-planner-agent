"""LangChain chat model factory."""

from langchain_openai import ChatOpenAI

from ..config import get_settings

_llm_instance = None


def get_llm() -> ChatOpenAI:
    """Return the shared OpenAI-compatible LangChain chat model."""
    global _llm_instance
    if _llm_instance is None:
        settings = get_settings()
        if not settings.llm_api_key:
            raise ValueError("LLM_API_KEY 未配置，请在 backend/.env 中填写模型密钥")
        _llm_instance = ChatOpenAI(
            model=settings.llm_model_id,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout,
            temperature=0.2,
        )
    return _llm_instance


def reset_llm():
    global _llm_instance
    _llm_instance = None

