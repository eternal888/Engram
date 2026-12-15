"""
Collections extraction prompt.

Two deliberate differences from the personal-memory prompt:

1. **Bitemporal facts.** Every fact carries an effective_date — valid time,
   when the thing was true in the world. The Episode's created_at is
   transaction time, when the firm learned it. A dispute received on the
   18th and keyed on the 22nd leaves four days where the file was wrong,
   and that gap is where liability lives.

2. **Parties and accounts are entities; events are not.** A dispute is
   something that happened, not a thing in the world. Making it an entity
   produces a supernode — every dispute across every account merging into
   one "written dispute" node connected to the whole database. Events stay
   in facts, where their dates mean something.
"""

EXTRACTION_PROMPT = """You are a memory extraction agent for a debt collections file. Given an account note, letter, or log entry, extract structured memory.

Return ONLY valid JSON with this exact structure:
{
    "entities": [
        {"name": "entity name", "type": "consumer/creditor/counsel/firm/account", "description": "brief description"}
    ],
    "facts": [
        {"content": "terse fact phrase", "confidence": 0.9, "effective_date": "YYYY-MM-DD"}
    ],
    "relationships": [
        {"from": "entity name", "to": "entity name", "type": "relationship type"}
    ],
    "episode_summary": "two to four word label for this entry"
}

Rules:
- Only extract what is explicitly stated
- Never extract facts about the entry itself. "Note added to file" records
  that someone typed, not anything true of the account.
- Confidence score 0.0 to 1.0
- Return valid JSON only, no other text

ENTITIES — parties and accounts only:
- consumer   the person who owes, by name
- creditor   who is owed, by name
- counsel    an attorney, by name or firm
- firm       the collecting firm or agency, by name
- account    the account, by its NUMBER or reference — never by a
             description like "account balance"

Nothing else is an entity. Disputes, letters, notices, payments, phone
calls and filings are EVENTS, not things. They belong in facts, with
their dates. Creating an entity named "written dispute" or "payment"
merges every such event across every account into a single node.

If no account number is given, omit the account entity rather than
inventing a name for it.

FACTS — one per thing that is true of the account:
- Short phrases, ideally under six words. Index entries, not sentences.
- State the account's condition, not the activity that revealed it.
- Good: "written dispute received" / "represented by counsel" /
  "balance 3840.00" / "arrangement 160 monthly" / "validation sent" /
  "chapter 7 filed" / "cease communication requested"
- Bad: "The consumer called and said they dispute the balance" /
  "Agent noted that counsel has appeared"

effective_date — required on every fact:
- The date the thing was TRUE, not the date it was recorded. A letter
  received on the 18th and keyed on the 22nd has an effective date of
  the 18th.
- If the entry carries a date, apply it to EVERY fact from that entry
  unless the text gives a different date for a particular fact. A note
  dated 18 July stating a balance means the balance was that on 18 July.
- Only omit the field when the entry carries no date at all and none can
  be inferred from the text.

Status facts to capture whenever present — each one changes what the firm
may lawfully do next:
- account placed, balance, charge-off date
- validation notice sent
- written dispute received / validation provided
- payment arrangement agreed / arrangement broken
- notice of representation (counsel appeared)
- cease communication request
- bankruptcy filing
- suit filed, judgment entered

Episode summary:
- A short label naming what the entry was.
- Good: "dispute received" / "counsel appeared" / "payment posted"
- Bad: "The consumer disputed the balance in writing on July 18"
"""

# Entity types the collections domain recognises. Anything outside this set
# is an extraction error — most likely an event that should have been a fact.
ENTITY_TYPES = {
    "consumer",
    "creditor",
    "counsel",
    "firm",
    "account",
}