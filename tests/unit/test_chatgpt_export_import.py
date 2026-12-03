import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
from import_chatgpt_export import message_text, normalize_conversation


def test_message_text_extracts_text_parts_only():
    message = {"content": {"parts": ["hello", {"text": "world"}, {"image": "ignored"}]}}
    assert message_text(message) == "hello\nworld"


def test_normalize_conversation_orders_user_and_assistant_messages():
    conversation = {
        "id": "abc",
        "title": "A test",
        "mapping": {
            "b": {"message": {"author": {"role": "assistant"}, "create_time": 2, "content": {"parts": ["answer"]}}},
            "a": {"message": {"author": {"role": "user"}, "create_time": 1, "content": {"parts": ["question"]}}},
            "c": {"message": {"author": {"role": "system"}, "create_time": 0, "content": {"parts": ["hidden"]}}},
        },
    }
    result = normalize_conversation(conversation)
    assert result["conversation_id"] == "abc"
    assert [item["role"] for item in result["messages"]] == ["user", "assistant"]
    assert [item["content"] for item in result["messages"]] == ["question", "answer"]


def test_normalize_conversation_splits_long_messages_without_losing_text():
    long_text = "x" * 25000
    conversation = {
        "id": "long",
        "title": "Long",
        "mapping": {
            "a": {"message": {"author": {"role": "user"}, "create_time": 1, "content": {"parts": [long_text]}}}
        },
    }
    result = normalize_conversation(conversation)
    assert len(result["messages"]) == 2
    assert "".join(item["content"] for item in result["messages"]) == long_text
    assert all(len(item["content"]) <= 18000 for item in result["messages"])
