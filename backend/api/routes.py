from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from pydantic import BaseModel
from datetime import datetime
from backend.graph.graph_client import graph_client
from backend.core.auth import get_current_user
from fastapi.responses import StreamingResponse
from backend.agents.orchestrator import chat, chat_stream, process_memory_background
import json

router = APIRouter()


# Node labels that belong in the memory graph. TraceEvent and other
# operational nodes carry user_id too, so an unfiltered match returns them.
GRAPH_TYPES = ["Episode", "Concept", "Entity", "Source", "Contradiction"]


# ────────────────────────────────────────────────────────────────
# Request models — NO user_id from client. It comes from the JWT.
# ────────────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str


class FeedbackRequest(BaseModel):
    node_id: str
    feedback: str  # "correct" | "incorrect" | "edit"
    corrected_value: str = ""


# ────────────────────────────────────────────────────────────────
# Ownership check — even with valid JWT, verify the target node
# actually belongs to this user before any mutation.
# ────────────────────────────────────────────────────────────────
def _assert_owns(node_id: str, user_id: str):
    result = graph_client.run(
        "MATCH (n {id: $id}) RETURN n.user_id as owner",
        {"id": node_id}
    )
    if not result:
        raise HTTPException(status_code=404, detail="Node not found")
    if result[0]["owner"] != user_id:
        # Same message as "not found" — never leak node existence to non-owners
        raise HTTPException(status_code=404, detail="Node not found")


# ────────────────────────────────────────────────────────────────
# Endpoints — every one requires a valid JWT via get_current_user
# ────────────────────────────────────────────────────────────────
@router.post("/chat")
def chat_endpoint(
    request: ChatRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user),
):
    result = chat(request.message, user_id=user_id)

    # Pull the internal field out — the frontend never sees it
    safe_message = result.pop("_safe_message")

    # Schedule memory processing to run AFTER the response is sent
    background_tasks.add_task(
        process_memory_background,
        safe_message,
        user_id,
        result["trace_id"],
    )

    return result


@router.get("/memory/graph")
def get_graph(user_id: str = Depends(get_current_user)):
    nodes = graph_client.run("""
        MATCH (n)
        WHERE n.user_id = $user_id
          AND any(l IN labels(n) WHERE l IN $types)
        RETURN [l IN labels(n) WHERE l IN $types][0] as type,
               n.id as id,
               coalesce(n.summary, n.content, n.name, '') as label,
               n.confidence as confidence,
               n.ttl_tier as tier
        """, {"user_id": user_id, "types": GRAPH_TYPES})

    edges = graph_client.run("""
        MATCH (a)-[r]->(b)
        WHERE a.user_id = $user_id AND b.user_id = $user_id
          AND any(l IN labels(a) WHERE l IN $types)
          AND any(l IN labels(b) WHERE l IN $types)
        RETURN a.id as source, b.id as target, type(r) as relationship
        """, {"user_id": user_id, "types": GRAPH_TYPES})

    return {"nodes": nodes, "edges": edges}


@router.get("/memory/episodes")
def get_episodes(user_id: str = Depends(get_current_user)):
    episodes = graph_client.run("""
        MATCH (e:Episode)
        WHERE e.user_id = $user_id
        RETURN e.id as id, e.summary as summary,
               e.created_at as created_at, e.confidence as confidence
        ORDER BY e.created_at DESC
        """, {"user_id": user_id})
    return {"episodes": episodes}


@router.get("/memory/health")
def get_health(user_id: str = Depends(get_current_user)):
    from backend.agents.curator_agent import graph_health_report
    return graph_health_report(user_id)


@router.post("/memory/feedback")
def feedback_endpoint(
    request: FeedbackRequest,
    user_id: str = Depends(get_current_user),
):
    _assert_owns(request.node_id, user_id)
    now = datetime.utcnow().isoformat()

    if request.feedback == "correct":
        graph_client.run("""
            MATCH (n {id: $id, user_id: $user_id})
            SET n.confidence = CASE
                    WHEN n.confidence + 0.1 > 1.0 THEN 1.0
                    ELSE n.confidence + 0.1
                END,
                n.confirmation_count = coalesce(n.confirmation_count, 0) + 1,
                n.last_accessed = $now
            RETURN n.id as id, n.confidence as confidence
            """, {"id": request.node_id, "user_id": user_id, "now": now})
        return {"status": "confirmed", "node_id": request.node_id}

    elif request.feedback == "incorrect":
        from backend.graph.versioning import version_node
        version_node(request.node_id, change_reason="user marked incorrect")
        graph_client.run("""
            MATCH (n {id: $id, user_id: $user_id})
            SET n.confidence = n.confidence * 0.5,
                n.status = 'disputed'
            RETURN n.id as id, n.confidence as confidence
            """, {"id": request.node_id, "user_id": user_id})
        return {"status": "disputed", "node_id": request.node_id}

    elif request.feedback == "edit" and request.corrected_value:
        from backend.graph.versioning import version_node
        from backend.core.embeddings import embed_text
        version_node(
            request.node_id,
            change_reason=f"user edit: {request.corrected_value[:50]}"
        )
        new_embedding = embed_text(request.corrected_value)
        graph_client.run("""
            MATCH (n {id: $id, user_id: $user_id})
            SET n.content = $content,
                n.embedding = $embedding,
                n.confidence = 1.0,
                n.status = 'edited'
            RETURN n.id as id
            """, {
            "id": request.node_id,
            "user_id": user_id,
            "content": request.corrected_value,
            "embedding": new_embedding
        })
        return {"status": "edited", "node_id": request.node_id}

    raise HTTPException(status_code=400, detail="Invalid feedback type")


@router.post("/chat/stream")
def chat_stream_endpoint(
    request: ChatRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user),
):
    """
    Server-Sent Events variant of /chat.

    Tokens are pushed as Claude generates them rather than buffered until the
    full response exists. Memory processing is scheduled when the stream emits
    its 'done' event.
    """
    trace_id_holder = {}
    safe_message_holder = {}

    def event_source():
        for chunk in chat_stream(request.message, user_id):
            # Intercept the terminal event to capture what the background
            # task needs, then strip safe_message before forwarding.
            if '"type": "done"' in chunk:
                payload = json.loads(chunk[len("data: "):].strip())
                trace_id_holder["value"] = payload.get("trace_id")
                safe_message_holder["value"] = payload.pop("safe_message", "")
                yield f"data: {json.dumps(payload)}\n\n"
            else:
                yield chunk

        # Stream is exhausted — schedule memory processing
        if safe_message_holder.ge  t("value"):
            background_tasks.add_task(
                process_memory_background,
                safe_message_holder["value"],
                user_id,
                trace_id_holder.get("value"),
            )

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",   # stops nginx buffering the stream
        },
    )