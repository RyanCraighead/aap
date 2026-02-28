"""
Agentic App — FastAPI server with AAP v2.0 protocol endpoints.
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Optional
import os

from .agent import (
    get_manifest, chat, get_status, get_peers, register_peer, unregister_peer,
    handle_introduction, handle_action_request, approve_request,
    set_permission, get_pending_requests, handle_memory_update,
    get_shared_memories, broadcast_presence, start_discovery_listener,
    get_discovered_agents, introduce_peers, AGENT_ID,
)
from .agent_protocol import (
    AgentChatRequest, AgentExecuteRequest, PeerRegisterRequest,
    IntroductionRequest, ActionRequest, MemoryUpdateRequest,
    PermissionLevel, RelationshipType,
)
from .agent_tools import execute_tool

app = FastAPI(title="Agentic App", description="AAP v2.0")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "static")


# ============ AAP v2.0 ENDPOINTS ============

@app.get("/.well-known/agent.json")
def agent_manifest(request: Request):
    return get_manifest(str(request.base_url).rstrip("/")).model_dump()

@app.post("/agent/chat")
def agent_chat(req: AgentChatRequest):
    try:
        return chat(req).model_dump()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/agent/execute")
def agent_execute(req: AgentExecuteRequest):
    result = execute_tool(req.tool, req.parameters)
    return {"tool": req.tool, "success": result.get("success"), "result": result.get("result"), "error": result.get("error")}

@app.get("/agent/status")
def agent_status():
    return get_status().model_dump()

@app.get("/agent/peers")
def agent_peers():
    return {"peers": [p.model_dump() for p in get_peers()]}

@app.post("/agent/peers/register")
def agent_peer_register(req: PeerRegisterRequest):
    try:
        peer = register_peer(req.base_url, req.relationship)
        return {"registered": True, "peer": peer.model_dump()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/agent/peers/unregister")
def agent_peer_unregister(agent_id: str):
    return {"removed": unregister_peer(agent_id)}

@app.post("/agent/introduce")
def agent_introduce(req: IntroductionRequest):
    return handle_introduction(req).model_dump()

@app.post("/agent/introduce-peers")
def agent_introduce_peers(peer_a_url: str, peer_b_url: str, relationship: str = "peer"):
    introduce_peers(peer_a_url, peer_b_url, RelationshipType(relationship))
    return {"introduced": True}

@app.post("/agent/request")
def agent_request(req: ActionRequest):
    return handle_action_request(req).model_dump()

@app.get("/agent/requests/pending")
def agent_pending():
    return {"requests": get_pending_requests()}

class ApproveBody(BaseModel):
    request_id: str
    approved: bool

@app.post("/agent/approve")
def agent_approve(body: ApproveBody):
    return approve_request(body.request_id, body.approved).model_dump()

class PermissionBody(BaseModel):
    peer_agent_id: str
    level: str
    allowed_tools: Optional[list[str]] = None

@app.post("/agent/permissions")
def agent_set_perm(body: PermissionBody):
    return set_permission(body.peer_agent_id, PermissionLevel(body.level), body.allowed_tools).model_dump()

@app.post("/agent/memory")
def agent_memory_write(req: MemoryUpdateRequest):
    return handle_memory_update(req)

@app.get("/agent/memory")
def agent_memory_read():
    return {"entries": [m.model_dump() for m in get_shared_memories()]}

@app.get("/agent/discover")
def agent_discover():
    return {"discovered": get_discovered_agents()}

@app.post("/agent/discover/broadcast")
def agent_broadcast(request: Request):
    broadcast_presence(str(request.base_url).rstrip("/"))
    return {"broadcasted": True}

# ============ YOUR ROUTES ============

@app.get("/api/hello")
def api_hello():
    return {"message": "Hello from your agentic app!", "agent_id": AGENT_ID}

# ============ STATIC & SPA ============

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

@app.on_event("startup")
def on_startup():
    start_discovery_listener()
