"""YAML yapilandirma, PromptRegistry, SmartRetriever ve ChatHistoryStore birim testleri."""

from __future__ import annotations

from rag_assistant.core.chat_store import ChatHistoryStore
from rag_assistant.core.settings import Settings, load_yaml_config
from rag_assistant.rag.prompts import get_prompt_registry


def test_yaml_configs_are_loaded() -> None:
    rag_cfg = load_yaml_config("rag.yaml")
    llm_cfg = load_yaml_config("llm.yaml")
    prompts_cfg = load_yaml_config("prompts.yaml")

    assert rag_cfg["chunk_size"] == 800
    assert llm_cfg["llm_model"] == "qwen2.5:7b"
    assert llm_cfg["num_ctx"] == 4096
    assert "general_system" in prompts_cfg
    assert "with_docs_system" in prompts_cfg


def test_prompt_registry_small_talk_and_doc_hints() -> None:
    registry = get_prompt_registry()
    assert registry.is_small_talk("selam")
    assert registry.is_small_talk("selam nasılsın")
    assert registry.is_small_talk("teşekkürler!")
    assert not registry.is_small_talk("Atlas Üniversitesi sınav tarihleri nedir?")
    assert registry.has_doc_hint("Yüklediğim PDF dosyasını özetle")
    assert registry.has_doc_hint("Atlas e-postalarında ne yazıyor?")


def test_chat_history_store_crud(temp_settings: Settings) -> None:
    store = ChatHistoryStore(app_settings=temp_settings)
    assert store.list_sessions() == []

    store.upsert_session(
        {
            "id": "s1",
            "title": "İlk Sohbet",
            "category": "okul",
            "messages": [],
            "updatedAt": "2026-12-05T12:00:00Z",
        }
    )
    assert len(store.list_sessions()) == 1
    renamed = store.rename_session("s1", "Sınav Hazırlığı")
    assert renamed is not None and renamed["title"] == "Sınav Hazırlığı"
    assert store.delete_session("s1") is True
    assert store.list_sessions() == []


def test_docs_prompt_has_no_echo_prone_format_list() -> None:
    """Küçük modeller 'CEVAP FORMATI' madde listesini cevabın başına tekrar yazıyordu."""
    prompt = load_yaml_config("prompts.yaml")["with_docs_system"]

    assert "CEVAP FORMATI" not in prompt
    assert "Kullanılan kaynakların listesi" not in prompt
    assert "ASLA tekrar etme" in prompt
