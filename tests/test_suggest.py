import pytest

from reel_creator.models import ReelIdea
from reel_creator.suggest import llm, suggest
from reel_creator.suggest.formats import FORMATS
from reel_creator.suggest.heuristic import generate_ideas


def test_ideas_are_distinct_complete_and_within_format_length(report):
    ideas = generate_ideas(report, 5)
    assert len(ideas) == 5 and len({i.format for i in ideas}) == 5
    for idea in ideas:
        fmt = FORMATS[idea.format]
        assert fmt.min_duration - 3 <= idea.duration <= fmt.max_duration + 3
        assert idea.shots[0].role == "hook" and idea.shots[0].on_screen_text
        assert [s.index for s in idea.shots] == list(range(1, len(idea.shots) + 1))
        assert all(s.duration >= 1.5 and s.description for s in idea.shots)
        assert "Latte Art" in idea.hook and "{" not in idea.hook + idea.title
        assert idea.hashtags[: len(report.hashtags)] == report.hashtags
        assert idea.why and idea.caption.startswith(idea.hook)


def test_thin_evidence_does_not_rank_first(report):
    for fmt in report.formats:
        fmt.update(lift=1.0, lift_adjusted=1.0, count=20, share=0.1, confidence="hoch")
    myth = next(f for f in report.formats if f["key"] == "myth")
    myth.update(lift=6.0, lift_adjusted=1.9, count=3, share=0.04, confidence="niedrig")
    solid = next(f for f in report.formats if f["key"] == "tutorial")
    solid.update(lift=1.6, lift_adjusted=1.5, count=15, share=0.2)
    assert generate_ideas(report, 3)[0].format == "tutorial"


def test_idea_roundtrip(report):
    idea = generate_ideas(report, 1)[0]
    again = ReelIdea.from_dict(idea.to_dict())
    assert again.to_dict() == idea.to_dict()


def test_auto_mode_falls_back_and_says_so(report):
    ideas, note = suggest(report, 3, mode="auto")
    assert len(ideas) == 3 and ideas[0].source == "heuristic" and "Claude nicht genutzt" in note
    with pytest.raises(llm.LLMError):
        suggest(report, 3, mode="claude")


def test_schema_is_strict_everywhere():
    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(llm.SCHEMA)


def test_prompt_contains_report_but_no_raw_posts(report):
    prompt = llm.build_prompt(report, 4, "de", "Ich bin Barista in Wien")
    assert "Latte Art" in prompt and "Barista in Wien" in prompt and "lift_adjusted" in prompt
    assert "demo_account" not in prompt, "account names of analysed posts are not sent"


def test_parse_ideas_validates_model_output(report):
    data = {"ideas": [
        {"title": "Milchschaum-Fehler", "format": "mistakes", "hook": "Stopp!", "concept": "c", "why": "w",
         "audio": "a", "caption": "cap", "hashtags": ["#Latte Art", "kaffee", ""],
         "shots": [{"role": "hook", "duration": 2.26, "framing": "nah", "description": "d", "on_screen_text": "t",
                    "voiceover": "", "tip": ""},
                   {"role": "erfunden", "duration": 999, "framing": "", "description": "d2", "on_screen_text": "",
                    "voiceover": "", "tip": ""},
                   {"role": "cta", "duration": "kaputt", "framing": "", "description": "", "on_screen_text": "",
                    "voiceover": "", "tip": ""}]},
        {"title": "", "format": "x", "shots": []},
    ]}
    ideas = llm.parse_ideas(data, report)
    assert len(ideas) == 1
    idea = ideas[0]
    assert idea.source == "claude" and idea.hashtags == ["latteart", "kaffee"]
    assert [s.duration for s in idea.shots] == [2.5, 30.0]
    assert idea.shots[1].role == "value"


def test_claude_request_shape(report, monkeypatch):
    """The request uses structured output and handles a refusal without reading content."""
    anthropic = pytest.importorskip("anthropic")
    captured = {}

    class Block:
        type = "text"
        text = '{"ideas": []}'

    class Response:
        stop_reason = "refusal"
        content = [Block()]

    class Messages:
        def create(self, **kwargs):
            captured.update(kwargs)
            return Response()

    class Client:
        def __init__(self):
            self.beta = type("Beta", (), {"messages": Messages()})()

    monkeypatch.setattr(anthropic, "Anthropic", Client)
    with pytest.raises(llm.LLMError, match="refusal"):
        llm.generate_ideas(report, 3)
    assert captured["model"] == "claude-opus-5-6"
    assert captured["output_config"]["format"]["type"] == "json_schema"
    assert captured["fallbacks"] == "default" and captured["betas"] == ["server-side-fallback-2026-07-01"]
    assert "thinking" not in captured and "temperature" not in captured
