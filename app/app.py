"""HTTP interface for the single-process AAP reference runtime."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl, ValidationError
from requests import RequestException

from . import agent, sidecar
from .agent_protocol import (
    ActionRequest,
    AgentChatRequest,
    AgentExecuteRequest,
    IntroductionRequest,
    MemoryUpdateRequest,
    PeerRegisterRequest,
    PermissionLevel,
    RelationshipType,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    listener = agent.start_discovery_listener() if agent.DISCOVERY_ENABLED else None
    try:
        yield
    finally:
        if listener:
            listener.set()


app = FastAPI(
    title="Agentic App Protocol",
    description="Local reference runtime for tool execution, peer requests and sidecars.",
    version="2.0.0",
    lifespan=lifespan,
)
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.exception_handler(ValueError)
async def invalid_input(request: Request, exc: ValueError):
    detail = (
        "Invalid configuration or peer response." if isinstance(exc, ValidationError) else str(exc)
    )
    return JSONResponse(status_code=400, content={"detail": detail})


@app.get("/", include_in_schema=False)
def console():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/.well-known/agent.json")
def agent_manifest(request: Request):
    return agent.get_manifest(str(request.base_url).rstrip("/"))


@app.post("/agent/chat")
def agent_chat(req: AgentChatRequest):
    try:
        return agent.chat(req)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/agent/execute")
def agent_execute(req: AgentExecuteRequest):
    return agent.invoke_tool(req.tool, req.parameters, req.sender)


@app.get("/agent/status")
def agent_status():
    return agent.get_status()


@app.get("/agent/peers")
def agent_peers():
    return {"peers": agent.get_peers()}


@app.post("/agent/peers/register")
def agent_peer_register(req: PeerRegisterRequest, request: Request):
    peer = agent.introduce_to(
        str(req.base_url), req.relationship, local_url=str(request.base_url).rstrip("/")
    )
    return {"registered": True, "peer": peer}


@app.post("/agent/peers/unregister")
def agent_peer_unregister(agent_id: str):
    return {"removed": agent.unregister_peer(agent_id)}


@app.post("/agent/introduce")
def agent_introduce(req: IntroductionRequest):
    return agent.handle_introduction(req)


@app.post("/agent/introduce-peers")
def agent_introduce_peers(
    peer_a_url: HttpUrl, peer_b_url: HttpUrl, relationship: RelationshipType = RelationshipType.PEER
):
    try:
        agent.introduce_peers(str(peer_a_url), str(peer_b_url), relationship)
    except RequestException as exc:
        raise HTTPException(status_code=502, detail="Could not introduce the two peers.") from exc
    return {"introduced": True}


@app.post("/agent/request")
def agent_request(req: ActionRequest):
    return agent.handle_action_request(req)


@app.get("/agent/requests/pending")
def agent_pending():
    return {"requests": agent.get_pending_requests()}


class ApproveBody(BaseModel):
    request_id: str
    approved: bool


@app.post("/agent/approve")
def agent_approve(body: ApproveBody):
    return agent.approve_request(body.request_id, body.approved)


class PermissionBody(BaseModel):
    peer_agent_id: str
    level: PermissionLevel
    allowed_tools: list[str] | None = None


@app.post("/agent/permissions")
def agent_set_perm(body: PermissionBody):
    return agent.set_permission(body.peer_agent_id, body.level, body.allowed_tools)


@app.post("/agent/memory")
def agent_memory_write(req: MemoryUpdateRequest):
    return agent.handle_memory_update(req)


@app.get("/agent/memory")
def agent_memory_read():
    return {"entries": agent.get_shared_memories()}


@app.get("/agent/discover")
def agent_discover():
    return {"discovered": agent.get_discovered_agents()}


@app.post("/agent/discover/broadcast")
def agent_broadcast(request: Request):
    if not agent.DISCOVERY_ENABLED:
        raise HTTPException(status_code=409, detail="Set AAP_DISCOVERY=1 to enable discovery.")
    try:
        agent.broadcast_presence(str(request.base_url).rstrip("/"))
    except OSError as exc:
        raise HTTPException(status_code=503, detail="UDP broadcast unavailable.") from exc
    return {"broadcasted": True}


@app.get("/api/hello")
def api_hello():
    return {"message": "Hello from AAP!", "agent_id": agent.AGENT_ID}


class SidecarInspectBody(BaseModel):
    root: str | None = None
    write_config: bool = False
    output_path: str | None = None


@app.get("/sidecar/status")
def sidecar_status():
    return sidecar.get_sidecar_status()


@app.get("/sidecar/config")
def sidecar_config():
    config, path = sidecar.load_sidecar_config()
    status = sidecar.get_sidecar_status(config=config, config_path=path)
    return {"status": status, "config_path": path, "config": config}


@app.post("/sidecar/reload")
def sidecar_reload():
    return sidecar.reload_sidecar_config()


@app.post("/sidecar/inspect")
def sidecar_inspect(body: SidecarInspectBody):
    report = sidecar.inspect_repository(body.root)
    payload = report.model_dump()
    if body.write_config:
        try:
            payload["write_result"] = sidecar.write_inspection_config(report, body.output_path)
        except FileExistsError as exc:
            raise HTTPException(
                status_code=409, detail="Config already exists. No changes made."
            ) from exc
        except OSError as exc:
            raise HTTPException(status_code=400, detail="Could not write the config file.") from exc
    return payload
