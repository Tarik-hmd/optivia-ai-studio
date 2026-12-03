from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ownership import get_store, require_job
from security import MEDIA_PATH, MEDIA_TTL, current_user, media_ticket

router = APIRouter()


class ProfileEdit(BaseModel, extra="forbid"):
    display_name: str = Field(max_length=80)


class MediaRequest(BaseModel, extra="forbid"):
    path: str = Field(max_length=160)


@router.get("/account/plan")
def account_plan(request: Request, response: Response, user: str = Depends(current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return {"plan": request.state.plan}


@router.get("/account/profile")
def profile(response: Response, user: str = Depends(current_user), store=Depends(get_store)):
    response.headers["Cache-Control"] = "private, no-store"
    return store.profile(user)


@router.patch("/account/profile")
def update_profile(edit: ProfileEdit, user: str = Depends(current_user), store=Depends(get_store)):
    return store.update_profile(user, edit.display_name.strip())


@router.get("/projects")
def projects(response: Response, user: str = Depends(current_user), store=Depends(get_store)):
    response.headers["Cache-Control"] = "private, no-store"
    return store.projects(user)


@router.delete("/projects/{job_id}", status_code=204)
def hide_project(job_id: str, user: str = Depends(current_user), store=Depends(get_store)):
    require_job(store, user, job_id)
    if not store.hide(user, job_id):
        raise HTTPException(404, "Project not found")
    return Response(status_code=204)


@router.post("/media/ticket")
def issue_media_ticket(body: MediaRequest, response: Response,
                       user: str = Depends(current_user), store=Depends(get_store)):
    if not MEDIA_PATH.fullmatch(body.path):
        raise HTTPException(400, "Invalid media path")
    parts = body.path.split("/")
    job = parts[2]
    require_job(store, user, job)
    if len(parts) == 6 and not store.owns_export(user, job, int(parts[3]), parts[5]):
        raise HTTPException(404, "Export not found")
    response.headers["Cache-Control"] = "private, no-store"
    return {"url": f"{body.path}?ticket={media_ticket(user, body.path)}", "expires_in": MEDIA_TTL}
