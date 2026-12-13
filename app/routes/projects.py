from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import DbSession, current_session, require_csrf, signed_in_user
from app.config import get_settings
from app.models import (
    InvitationStatus,
    Project,
    ProjectContribution,
    ProjectContributionStatus,
    ProjectExpense,
    ProjectExpenseStatus,
    ProjectInvitation,
    ProjectJoinLink,
    ProjectMember,
    ProjectRole,
    ProjectStatus,
    ProjectVisibility,
    User,
    UserSession,
)
from app.services.file_storage import InvalidImageError, private_image_path, store_private_image
from app.services.money import (
    MAX_AMOUNT_CENTAVOS,
    format_amount,
    format_amount_input,
    parse_amount_centavos,
)
from app.services.project_service import (
    InvalidProjectError,
    InsufficientProjectFundsError,
    ProjectError,
    ProjectNotFoundError,
    ProjectPermissionError,
    ProjectStateError,
    archive_project,
    create_project,
    get_project,
    get_project_balance,
    invite_member,
    join_public_project,
    join_via_link,
    leave_project,
    membership_for,
    post_project_expense,
    remove_member,
    require_project_access,
    respond_to_invitation,
    reverse_project_contribution,
    reverse_project_expense,
    review_project_contribution,
    rotate_join_link,
    set_co_owner,
    set_join_link_active,
    submit_project_contribution,
    unarchive_project,
)
from app.web import templates

router = APIRouter()
CsrfDependency = Annotated[None, Depends(require_csrf)]


def format_timestamp(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(ZoneInfo(get_settings().timezone)).strftime("%Y-%m-%d %I:%M %p")


def format_upload_size(size_bytes: int) -> str:
    megabyte = 1024 * 1024
    if size_bytes % megabyte == 0:
        return f"{size_bytes // megabyte} MB"
    return f"{size_bytes // 1024} KB"


def redirect_to_project(project_id: UUID, message: str) -> RedirectResponse:
    return RedirectResponse(f"/projects/{project_id}?message={quote(message)}", status_code=303)


def ensure_contribution_in_project(
    db: Session, project_id: UUID, contribution_id: UUID
) -> None:
    contribution = db.get(ProjectContribution, contribution_id)
    if contribution is None or contribution.project_id != project_id:
        raise HTTPException(status_code=404, detail="Payment not found.")


def ensure_expense_in_project(db: Session, project_id: UUID, expense_id: UUID) -> None:
    expense = db.get(ProjectExpense, expense_id)
    if expense is None or expense.project_id != project_id:
        raise HTTPException(status_code=404, detail="Expense not found.")


def project_page(
    request: Request,
    db: Session,
    user: User,
    project: Project,
    membership: ProjectMember | None,
    *,
    error: str | None = None,
    success: str | None = None,
    new_join_link: str | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    balance = get_project_balance(db, project.id)
    can_manage = membership is not None and membership.role in {
        ProjectRole.OWNER,
        ProjectRole.CO_OWNER,
    }
    is_owner = membership is not None and membership.role == ProjectRole.OWNER
    members = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project.id)
        .order_by(ProjectMember.role, User.full_name)
    ).all()
    contributions_query = (
        select(ProjectContribution, User)
        .join(User, User.id == ProjectContribution.user_id)
        .where(ProjectContribution.project_id == project.id)
    )
    if not can_manage:
        if membership is None:
            contributions_query = contributions_query.where(
                ProjectContribution.status == ProjectContributionStatus.APPROVED
            )
        else:
            contributions_query = contributions_query.where(
                (ProjectContribution.status == ProjectContributionStatus.APPROVED)
                | (ProjectContribution.user_id == user.id)
            )
    contributions = db.execute(
        contributions_query.order_by(
            ProjectContribution.created_at.desc(), ProjectContribution.id.desc()
        )
    ).all()
    pending_contributions = [
        row for row in contributions if row[0].status == ProjectContributionStatus.PENDING
    ]
    expenses = (
        db.execute(
            select(ProjectExpense, User)
            .join(User, User.id == ProjectExpense.created_by)
            .where(ProjectExpense.project_id == project.id)
            .order_by(ProjectExpense.expense_date.desc(), ProjectExpense.created_at.desc())
        ).all()
        if membership is not None
        else []
    )
    join_link = (
        db.scalar(select(ProjectJoinLink).where(ProjectJoinLink.project_id == project.id))
        if is_owner
        else None
    )
    owner = db.get(User, project.owner_id)
    return templates.TemplateResponse(
        request=request,
        name="project_detail.html",
        context={
            "user": user,
            "csrf_token": request.state.csrf_token,
            "project": project,
            "owner": owner,
            "membership": membership,
            "can_manage": can_manage,
            "is_owner": is_owner,
            "members": members,
            "contributions": contributions,
            "pending_contributions": pending_contributions,
            "expenses": expenses,
            "balance": balance,
            "join_link": join_link,
            "new_join_link": new_join_link,
            "error": error,
            "success": success,
            "format_amount": format_amount,
            "format_timestamp": format_timestamp,
            "max_amount_php": format_amount_input(MAX_AMOUNT_CENTAVOS),
            "max_upload_size": format_upload_size(get_settings().max_upload_size_bytes),
            "today": datetime.now(ZoneInfo(get_settings().timezone)).date().isoformat(),
            "project_status": ProjectStatus,
            "project_role": ProjectRole,
            "contribution_status": ProjectContributionStatus,
            "expense_status": ProjectExpenseStatus,
        },
        status_code=status_code,
    )


def public_profile_page(
    request: Request, db: Session, viewer: User, profile_user: User
) -> HTMLResponse:
    projects = db.scalars(
        select(Project)
        .where(
            Project.owner_id == profile_user.id,
            Project.visibility == ProjectVisibility.PUBLIC,
            Project.status == ProjectStatus.ACTIVE,
        )
        .order_by(Project.name)
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="public_profile.html",
        context={
            "user": viewer,
            "csrf_token": request.state.csrf_token,
            "profile_user": profile_user,
            "projects": projects,
        },
    )


@router.get("/projects", response_class=HTMLResponse)
def project_directory(
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
) -> HTMLResponse:
    my_projects = db.execute(
        select(Project, ProjectMember)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == user.id)
        .order_by(Project.created_at.desc())
    ).all()
    public_projects = db.execute(
        select(Project, User.username)
        .join(User, User.id == Project.owner_id)
        .where(
            Project.visibility == ProjectVisibility.PUBLIC,
            Project.status == ProjectStatus.ACTIVE,
        )
        .order_by(Project.created_at.desc())
    ).all()
    pending_invitations = db.execute(
        select(ProjectInvitation, Project, User.username)
        .join(Project, Project.id == ProjectInvitation.project_id)
        .join(User, User.id == ProjectInvitation.inviter_id)
        .where(
            ProjectInvitation.invitee_id == user.id,
            ProjectInvitation.status == InvitationStatus.PENDING,
            ProjectInvitation.expires_at > datetime.now(UTC),
        )
        .order_by(ProjectInvitation.created_at.desc())
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="projects.html",
        context={
            "user": user,
            "csrf_token": user_session.data["csrf_token"],
            "my_projects": my_projects,
            "public_projects": public_projects,
            "pending_invitations": pending_invitations,
            "format_timestamp": format_timestamp,
            "error": request.query_params.get("error"),
            "message": request.query_params.get("message"),
        },
    )


@router.get("/projects/new", response_class=HTMLResponse)
def new_project_page(
    request: Request,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="project_new.html",
        context={
            "user": user,
            "csrf_token": user_session.data["csrf_token"],
            "error": None,
            "name": "",
            "description": "",
            "visibility": ProjectVisibility.PRIVATE.value,
            "payment_instructions": "",
        },
    )


@router.post("/projects", response_class=HTMLResponse, response_model=None)
def create_project_route(
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
    _csrf: CsrfDependency,
    name: Annotated[str, Form(max_length=120)],
    visibility: Annotated[str, Form(max_length=10)],
    description: Annotated[str, Form(max_length=2000)] = "",
    payment_instructions: Annotated[str, Form(max_length=5000)] = "",
) -> HTMLResponse | RedirectResponse:
    try:
        visibility_value = ProjectVisibility(visibility)
    except ValueError:
        visibility_value = ProjectVisibility.PRIVATE
    try:
        project = create_project(
            db,
            owner=user,
            name=name,
            description=description,
            visibility=visibility_value,
            payment_instructions=payment_instructions,
        )
    except InvalidProjectError as error:
        return templates.TemplateResponse(
            request=request,
            name="project_new.html",
            context={
                "user": user,
                "csrf_token": user_session.data["csrf_token"],
                "error": str(error),
                "name": name,
                "description": description,
                "visibility": visibility,
                "payment_instructions": payment_instructions,
            },
            status_code=400,
        )
    return RedirectResponse(f"/projects/{project.id}?message=Project+created", status_code=303)


@router.get("/projects/{project_id}", response_class=HTMLResponse)
def project_detail(
    project_id: UUID,
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
) -> HTMLResponse:
    request.state.csrf_token = user_session.data["csrf_token"]
    try:
        project = get_project(db, project_id)
        membership = require_project_access(db, project, user)
    except ProjectNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return project_page(
        request,
        db,
        user,
        project,
        membership,
        error=request.query_params.get("error"),
        success=request.query_params.get("message"),
    )


@router.post("/projects/{project_id}/join")
def join_public_project_route(
    project_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        join_public_project(db, project=project, user=user)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "You joined this project.")


@router.get("/join/{token:path}", response_class=HTMLResponse)
def join_link_route(
    token: str,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
) -> RedirectResponse:
    try:
        project = join_via_link(db, token=token, user=user)
    except ProjectNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return redirect_to_project(project.id, "You joined this project.")


@router.get("/invitations", response_class=HTMLResponse)
def invitation_list(
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
) -> HTMLResponse:
    rows = db.execute(
        select(ProjectInvitation, Project, User.username)
        .join(Project, Project.id == ProjectInvitation.project_id)
        .join(User, User.id == ProjectInvitation.inviter_id)
        .where(
            ProjectInvitation.invitee_id == user.id,
            ProjectInvitation.status == InvitationStatus.PENDING,
        )
        .order_by(ProjectInvitation.created_at.desc())
    ).all()
    now = datetime.now(UTC)

    def is_expired(value: datetime) -> bool:
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value <= now

    invitations = [
        (invitation, project, inviter, is_expired(invitation.expires_at))
        for invitation, project, inviter in rows
    ]
    return templates.TemplateResponse(
        request=request,
        name="invitations.html",
        context={
            "user": user,
            "csrf_token": user_session.data["csrf_token"],
            "invitations": invitations,
            "format_timestamp": format_timestamp,
            "message": request.query_params.get("message"),
        },
    )


@router.post("/invitations/{invitation_id}/accept")
def accept_invitation_route(
    invitation_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    invitation = db.get(ProjectInvitation, invitation_id)
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    try:
        respond_to_invitation(db, invitation=invitation, user=user, accept=True)
    except ProjectError as error:
        return RedirectResponse(f"/invitations?message={quote(str(error))}", status_code=303)
    return RedirectResponse(
        f"/projects/{invitation.project_id}?message=Invitation+accepted", status_code=303
    )


@router.post("/invitations/{invitation_id}/decline")
def decline_invitation_route(
    invitation_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    invitation = db.get(ProjectInvitation, invitation_id)
    if invitation is None:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    try:
        respond_to_invitation(db, invitation=invitation, user=user, accept=False)
    except ProjectError as error:
        return RedirectResponse(f"/invitations?message={quote(str(error))}", status_code=303)
    return RedirectResponse("/invitations?message=Invitation+declined", status_code=303)


@router.post("/projects/{project_id}/invitations")
def invite_member_route(
    project_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
    username: Annotated[str, Form(max_length=30)],
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        invite_member(db, project=project, inviter=user, username=username)
    except (ProjectNotFoundError, ProjectPermissionError, ProjectStateError, InvalidProjectError) as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, f"Invitation sent to {username.strip().lower()}.")


@router.post("/projects/{project_id}/members/{member_id}/co-owner")
def co_owner_route(
    project_id: UUID,
    member_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        set_co_owner(db, project=project, actor=user, member_id=member_id)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Project roles updated.")


@router.post("/projects/{project_id}/join-link", response_class=HTMLResponse, response_model=None)
def rotate_join_link_route(
    project_id: UUID,
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
    _csrf: CsrfDependency,
) -> HTMLResponse | RedirectResponse:
    request.state.csrf_token = user_session.data["csrf_token"]
    try:
        project = get_project(db, project_id)
        _, token = rotate_join_link(db, project=project, actor=user)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    membership = membership_for(db, project.id, user.id)
    join_url = str(request.base_url).rstrip("/") + f"/join/{token}"
    return project_page(
        request,
        db,
        user,
        project,
        membership,
        new_join_link=join_url,
        success="New join link created. Share it with the people you want to invite.",
    )


@router.post("/projects/{project_id}/join-link/state")
def join_link_state_route(
    project_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
    action: Annotated[str, Form(max_length=10)],
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        set_join_link_active(db, project=project, actor=user, active=action == "activate")
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Join link updated.")


@router.post("/projects/{project_id}/archive")
def archive_project_route(
    project_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        archive_project(db, project=project, actor=user)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Project archived. It is now read-only.")


@router.post("/projects/{project_id}/unarchive")
def unarchive_project_route(
    project_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        unarchive_project(db, project=project, actor=user)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Project is active again.")


@router.post("/projects/{project_id}/members/{member_id}/remove")
def remove_member_route(
    project_id: UUID,
    member_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        remove_member(db, project=project, actor=user, member_id=member_id)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Member removed.")


@router.post("/projects/{project_id}/leave")
def leave_project_route(
    project_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    try:
        project = get_project(db, project_id)
        leave_project(db, project=project, user=user)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return RedirectResponse("/projects?message=You+left+the+project.", status_code=303)


@router.post("/projects/{project_id}/contributions", response_class=HTMLResponse, response_model=None)
async def submit_project_contribution_route(
    project_id: UUID,
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
    _csrf: CsrfDependency,
    amount: Annotated[str, Form(max_length=32)],
    payment_reference: Annotated[str, Form(max_length=200)],
    payment_date: Annotated[date, Form()],
    proof: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse | RedirectResponse:
    request.state.csrf_token = user_session.data["csrf_token"]
    try:
        project = get_project(db, project_id)
        membership = require_project_access(db, project, user)
    except ProjectNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

    amount_centavos = parse_amount_centavos(amount)
    if amount_centavos is None:
        return project_page(
            request,
            db,
            user,
            project,
            membership,
            error="Enter a positive PHP amount with no more than two decimal places.",
            status_code=400,
        )

    proof_key: str | None = None
    proof_path: Path | None = None
    if proof is not None and proof.filename:
        contents = await proof.read(get_settings().max_upload_size_bytes + 1)
        if len(contents) > get_settings().max_upload_size_bytes:
            return project_page(
                request,
                db,
                user,
                project,
                membership,
                error=f"Proof image exceeds the {format_upload_size(get_settings().max_upload_size_bytes)} upload limit.",
                status_code=413,
            )
        try:
            proof_key, _, proof_path = store_private_image(contents)
        except InvalidImageError as error:
            return project_page(
                request, db, user, project, membership, error=str(error), status_code=400
            )

    try:
        submit_project_contribution(
            db,
            project=project,
            user=user,
            amount_centavos=amount_centavos,
            payment_reference=payment_reference,
            payment_date=payment_date,
            proof_file_key=proof_key,
            today=datetime.now(ZoneInfo(get_settings().timezone)).date(),
        )
    except ProjectError as error:
        if proof_path is not None:
            proof_path.unlink(missing_ok=True)
        return project_page(
            request, db, user, project, membership, error=str(error), status_code=400
        )
    return redirect_to_project(project_id, "Payment submitted for review.")


@router.get("/projects/{project_id}/contributions/{contribution_id}/proof")
def project_contribution_proof(
    project_id: UUID,
    contribution_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
) -> FileResponse:
    contribution = db.get(ProjectContribution, contribution_id)
    if contribution is None or contribution.project_id != project_id:
        raise HTTPException(status_code=404, detail="Proof image not found")
    project = db.get(Project, project_id)
    membership = membership_for(db, project_id, user.id) if project is not None else None
    can_manage = membership is not None and membership.role in {
        ProjectRole.OWNER,
        ProjectRole.CO_OWNER,
    }
    if not can_manage and not (
        contribution.user_id == user.id and membership is not None
    ):
        raise HTTPException(status_code=404, detail="Proof image not found")
    if contribution.proof_file_key is None:
        raise HTTPException(status_code=404, detail="Proof image not found")
    file_path = private_image_path(contribution.proof_file_key)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Proof image not found")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(
        file_path.suffix
    )
    if media_type is None:
        raise HTTPException(status_code=404, detail="Proof image not found")
    return FileResponse(
        file_path,
        media_type=media_type,
        filename=f"proof{file_path.suffix}",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/projects/{project_id}/contributions/{contribution_id}/approve")
def approve_project_contribution_route(
    project_id: UUID,
    contribution_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
) -> RedirectResponse:
    ensure_contribution_in_project(db, project_id, contribution_id)
    try:
        review_project_contribution(
            db, contribution_id=contribution_id, reviewer=user, approved=True
        )
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Payment approved.")


@router.post("/projects/{project_id}/contributions/{contribution_id}/reject")
def reject_project_contribution_route(
    project_id: UUID,
    contribution_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
    reason: Annotated[str, Form(max_length=1000)],
) -> RedirectResponse:
    ensure_contribution_in_project(db, project_id, contribution_id)
    try:
        review_project_contribution(
            db,
            contribution_id=contribution_id,
            reviewer=user,
            approved=False,
            rejection_reason=reason,
        )
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Payment rejected.")


@router.post("/projects/{project_id}/contributions/{contribution_id}/reverse")
def reverse_project_contribution_route(
    project_id: UUID,
    contribution_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
    reason: Annotated[str, Form(max_length=1000)],
) -> RedirectResponse:
    ensure_contribution_in_project(db, project_id, contribution_id)
    try:
        reverse_project_contribution(
            db, contribution_id=contribution_id, actor=user, reason=reason
        )
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Payment reversed.")


@router.post("/projects/{project_id}/expenses", response_class=HTMLResponse, response_model=None)
async def create_project_expense_route(
    project_id: UUID,
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
    _csrf: CsrfDependency,
    description: Annotated[str, Form(max_length=500)],
    category: Annotated[str, Form(max_length=100)],
    amount: Annotated[str, Form(max_length=32)],
    expense_date: Annotated[date, Form()],
    receipt: Annotated[UploadFile | None, File()] = None,
) -> HTMLResponse | RedirectResponse:
    request.state.csrf_token = user_session.data["csrf_token"]
    try:
        project = get_project(db, project_id)
        membership = require_project_access(db, project, user)
    except ProjectNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error

    amount_centavos = parse_amount_centavos(amount)
    if amount_centavos is None:
        return project_page(
            request,
            db,
            user,
            project,
            membership,
            error="Enter a positive PHP amount with no more than two decimal places.",
            status_code=400,
        )

    receipt_key: str | None = None
    receipt_path: Path | None = None
    if receipt is not None and receipt.filename:
        contents = await receipt.read(get_settings().max_upload_size_bytes + 1)
        if len(contents) > get_settings().max_upload_size_bytes:
            return project_page(
                request,
                db,
                user,
                project,
                membership,
                error=f"Receipt image exceeds the {format_upload_size(get_settings().max_upload_size_bytes)} upload limit.",
                status_code=413,
            )
        try:
            receipt_key, _, receipt_path = store_private_image(contents)
        except InvalidImageError as error:
            return project_page(
                request, db, user, project, membership, error=str(error), status_code=400
            )

    try:
        post_project_expense(
            db,
            project=project,
            actor=user,
            description=description,
            category=category,
            amount_centavos=amount_centavos,
            expense_date=expense_date,
            receipt_file_key=receipt_key,
        )
    except ProjectError as error:
        if receipt_path is not None:
            receipt_path.unlink(missing_ok=True)
        return project_page(
            request, db, user, project, membership, error=str(error), status_code=400
        )
    return redirect_to_project(project_id, "Expense posted.")


@router.get("/projects/{project_id}/expenses/{expense_id}/receipt")
def project_expense_receipt(
    project_id: UUID,
    expense_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
) -> FileResponse:
    expense = db.get(ProjectExpense, expense_id)
    if expense is None or expense.project_id != project_id:
        raise HTTPException(status_code=404, detail="Receipt image not found")
    project = db.get(Project, project_id)
    if project is None or membership_for(db, project_id, user.id) is None:
        raise HTTPException(status_code=404, detail="Receipt image not found")
    if expense.receipt_file_key is None:
        raise HTTPException(status_code=404, detail="Receipt image not found")
    file_path = private_image_path(expense.receipt_file_key)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Receipt image not found")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(
        file_path.suffix
    )
    if media_type is None:
        raise HTTPException(status_code=404, detail="Receipt image not found")
    return FileResponse(
        file_path,
        media_type=media_type,
        filename=f"receipt{file_path.suffix}",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/projects/{project_id}/expenses/{expense_id}/reverse")
def reverse_project_expense_route(
    project_id: UUID,
    expense_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    _csrf: CsrfDependency,
    reason: Annotated[str, Form(max_length=1000)],
) -> RedirectResponse:
    ensure_expense_in_project(db, project_id, expense_id)
    try:
        reverse_project_expense(db, expense_id=expense_id, actor=user, reason=reason)
    except ProjectError as error:
        return redirect_to_project(project_id, str(error))
    return redirect_to_project(project_id, "Expense reversed.")


@router.get("/users/{username}", response_class=HTMLResponse)
def user_profile(
    username: str,
    request: Request,
    db: DbSession,
    user: Annotated[User, Depends(signed_in_user)],
    user_session: Annotated[UserSession, Depends(current_session)],
) -> HTMLResponse:
    request.state.csrf_token = user_session.data["csrf_token"]
    profile_user = db.scalar(
        select(User).where(User.username == username.strip().lower(), User.is_active.is_(True))
    )
    if profile_user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return public_profile_page(request, db, user, profile_user)
