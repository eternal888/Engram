"""
Fix content[0].text assumptions after the model upgrade.

Models that emit thinking blocks put a ThinkingBlock at content[0], so
indexing position 0 for text raises AttributeError. This adds a
response_text() helper to llm_client.py and rewrites every call site.

Run once from the project root:
    python fix_thinking_blocks.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).parent
LLM_CLIENT = ROOT / "backend" / "core" / "llm_client.py"

HELPER = '''

def response_text(response) -> str:
    """
    Pull the text out of a response.

    Models that emit thinking blocks put a ThinkingBlock at content[0], so
    indexing position 0 is unsafe. Join every text block instead.
    """
    return "".join(
        block.text for block in response.content
        if getattr(block, "type", None) == "text"
    ).strip()
'''

IMPORT_LINE = "from backend.core.llm_client import response_text"

# var.content[0].text  or  var.content[0].text.strip()
CALL_SITE = re.compile(r"(\w+)\.content\[0\]\.text(?:\.strip\(\))?")

TARGETS = [
    "backend/agents/consolidation_agent.py",
    "backend/agents/contradiction_agent.py",
    "backend/agents/curator_agent.py",
    "backend/agents/extraction_agent.py",
    "backend/agents/grounding_agent.py",
    "backend/agents/orchestrator.py",
    "backend/agents/retrieval_agent.py",
]


def add_helper():
    text = LLM_CLIENT.read_text(encoding="utf-8")
    if "def response_text(" in text:
        print("llm_client.py — helper already present, skipped")
        return
    LLM_CLIENT.write_text(text.rstrip() + "\n" + HELPER, encoding="utf-8")
    print("llm_client.py — added response_text()")


def add_import(text: str) -> str:
    """Insert the import after the last top-level import line."""
    if IMPORT_LINE in text:
        return text
    lines = text.split("\n")
    last_import = 0
    for i, line in enumerate(lines):
        if line.startswith("import ") or line.startswith("from "):
            last_import = i
        # stop scanning once the body starts
        if line.startswith("def ") or line.startswith("class "):
            break
    lines.insert(last_import + 1, IMPORT_LINE)
    return "\n".join(lines)


def fix_file(rel_path: str):
    path = ROOT / rel_path
    if not path.exists():
        print(f"{rel_path} — NOT FOUND, skipped")
        return

    text = path.read_text(encoding="utf-8")
    new_text, count = CALL_SITE.subn(r"response_text(\1)", text)

    if count == 0:
        print(f"{rel_path} — nothing to change")
        return

    new_text = add_import(new_text)
    path.write_text(new_text, encoding="utf-8")
    print(f"{rel_path} — {count} call site(s) rewritten")


if __name__ == "__main__":
    add_helper()
    for target in TARGETS:
        fix_file(target)
    print("\nDone. Run: findstr /s /i /n \"content\\[0\\]\" backend\\*.py")
