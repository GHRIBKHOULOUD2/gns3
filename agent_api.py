import os, uuid, threading
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from agent import run_agent, Tools, FakeLab, mask_changes

router = APIRouter()
JOBS = {}
HERE = Path(__file__).parent

class StartReq(BaseModel):
    goal: str

class ApproveReq(BaseModel):
    approve: bool

def make_approve(job):
    def approve(summary, changes):
        job["pending"] = {"summary": summary, "changes": mask_changes(changes)}
        job["event"].clear()
        answered = job["event"].wait(timeout=300)
        job["pending"] = None
        return bool(answered and job["decision"])
    return approve

def worker(job):
    try:
        if os.environ.get("AGENT_LAB") == "fake":
            lab = FakeLab()
        else:
            from real_lab import RealLab
            lab = RealLab(os.environ.get("GNS3_PROJECT", "test1"))
        tools = Tools(lab, make_approve(job))
        job["report"] = run_agent(job["goal"], tools, on_step=job["steps"].append)
        job["status"] = "done"
    except Exception as e:
        job["report"], job["status"] = f"Error: {e}", "error"

@router.post("/agent/start")
def start(req: StartReq):
    if any(j["status"] == "running" for j in JOBS.values()):
        raise HTTPException(409, "An agent run is already in progress")   # one console session per node
    job_id = uuid.uuid4().hex[:8]
    job = {"goal": req.goal, "steps": [], "pending": None, "report": None,
           "status": "running", "event": threading.Event(), "decision": False}
    JOBS[job_id] = job
    threading.Thread(target=worker, args=(job,), daemon=True).start()
    return {"job_id": job_id}

@router.get("/agent/status/{job_id}")
def status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return {k: job[k] for k in ("status", "steps", "pending", "report")}

@router.post("/agent/approve/{job_id}")
def approve(job_id: str, req: ApproveReq):
    job = JOBS.get(job_id)
    if not job or not job["pending"]:
        raise HTTPException(400, "Nothing waiting for approval")
    job["decision"] = req.approve
    job["event"].set()
    return {"ok": True}

@router.get("/agent")
def page():
    return FileResponse(HERE / "agent.html")