

def test_web_tools():
    from app.chat.agent import web_tools

    assert web_tools(0) == []
    t = web_tools(5)[0]
    assert t["name"] == "web_search" and t["max_uses"] == 5 and t["allowed_callers"] == ["direct"]


def test_satellite_tool_registered():
    from app.chat import tools as T

    assert "satellite_catalog" in T.BY_NAME
    assert T.label_for("satellite_catalog", {"query": "RISAT-1"}) == "Suche im Satellitenkatalog: RISAT-1"


def test_assistant_text_with_citation_blocks():
    from app.api.chat import assistant_text

    blocks = [
        {"type": "thinking", "thinking": "…"},
        {"type": "text", "text": "Ich suche."},
        {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "RISAT-1"}},
        {"type": "web_search_tool_result", "tool_use_id": "s1", "content": []},
        {"type": "text", "text": "Laut ISRO "},
        {"type": "text", "text": "trat RISAT-1 am 5. Dezember ein", "citations": [{"url": "https://x"}]},
        {"type": "text", "text": "."},
    ]
    assert assistant_text(blocks) == "Ich suche.\n\nLaut ISRO trat RISAT-1 am 5. Dezember ein."


def test_render_hides_claim_instructions():
    from types import SimpleNamespace

    from app.api.chat import render
    from app.chat.agent import CLAIM_PROMPT

    m = SimpleNamespace(id=1, role="user", created_at=None, content=[{"type": "text", "text": CLAIM_PROMPT + "(Herkunft laut Nutzer: msn)\n„Satellit abgestürzt“"}])
    assert render([m], [])[0]["text"] == "(Herkunft laut Nutzer: msn)\n„Satellit abgestürzt“"
