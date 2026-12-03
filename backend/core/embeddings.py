import time

from openai import OpenAI, APIConnectionError, APITimeoutError, RateLimitError
from backend.core.config import OPENAI_API_KEY

# Explicit timeout — without one a hung connection blocks indefinitely.
# max_retries=0 because the retry loop below handles backoff itself.
client = OpenAI(api_key=OPENAI_API_KEY, timeout=30.0, max_retries=0)

EMBED_MODEL = "text-embedding-3-small"
MAX_ATTEMPTS = 5
BASE_DELAY = 1.0

# Transient: worth retrying. Anything else (auth, bad request) is not.
RETRYABLE = (APIConnectionError, APITimeoutError, RateLimitError)


def embed_text(text: str) -> list[float]:
    """
    Embed one string, retrying on transient failures.

    Dropped TLS connections are common enough on unstable networks that a
    single reset would otherwise abort a whole eval run mid-suite.
    """
    last_error = None

    for attempt in range(MAX_ATTEMPTS):
        try:
            response = client.embeddings.create(model=EMBED_MODEL, input=text)
            return response.data[0].embedding
        except RETRYABLE as e:
            last_error = e
            if attempt == MAX_ATTEMPTS - 1:
                break
            delay = BASE_DELAY * (2 ** attempt)
            print(f"⚠️ embedding attempt {attempt + 1} failed ({type(e).__name__}), retrying in {delay:.0f}s")
            time.sleep(delay)

    raise RuntimeError(
        f"Embedding failed after {MAX_ATTEMPTS} attempts: {last_error}"
    ) from last_error