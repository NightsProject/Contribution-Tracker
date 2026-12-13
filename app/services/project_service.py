import hashlib
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import (
    AuditLog,
    InvitationStatus,
    Project,
    ProjectContribution,
    ProjectContributionStatus,
    ProjectExpense,
    ProjectExpenseStatus,
    ProjectInvitation,
    ProjectJoinLink,
    ProjectLedgerLock,
    ProjectMember,
    ProjectRole,
    ProjectStatus,
    ProjectVisibility,
    User,
)
from app.models.common import utc_now
from app.services.money import MAX_AMOUNT_CENTAVOS

INVITATION_LIFETIME = timedelta(days=7)


class ProjectError(Exception):
    pass


class ProjectNotFoundError(ProjectError):
    pass


class ProjectPermissionError(ProjectError):
    pass


class ProjectStateError(ProjectError):
    pass


class InvalidProjectError(ProjectError):
    pass


class InsufficientProjectFundsError(ProjectError):
    pass


@dataclass(frozen=True)
class ProjectBalance:
    approved_contributions_centavos: int
    posted_expenses_centavos: int

    @property
    def available_centavos(self) -> int:
        return self.approved_contributions_centavos - self.posted_expenses_centavos


def _audit(
    db: Session,
    *,
    actor_id: UUID | None,
    action: str,
    project_id: UUID,
    details: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=actor_id,
            action=action,
            entity_type="project",
            entity_id=str(project_id),
            details=details or {},
        )
    )


def get_project(db: Session, project_id: UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectNotFoundError("Project not found.")
    return project


def membership_for(db: Session, project_id: UUID, user_id: UUID) -> ProjectMember | None:
    return db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )


def require_membership(db: Session, project: Project, user: User) -> ProjectMember:
    member = membership_for(db, project.id, user.id)
    if member is None:
        raise ProjectNotFoundError("Project not found.")
    return member


def require_project_access(db: Session, project: Project, user: User) -> ProjectMember | None:
    member = membership_for(db, project.id, user.id)
    if member is not None:
        return member
    if project.visibility == ProjectVisibility.PUBLIC and project.status == ProjectStatus.ACTIVE:
        return None
    raise ProjectNotFoundError("Project not found.")


def require_manager(db: Session, project: Project, user: User) -> ProjectMember:
    member = require_membership(db, project, user)
    if member.role not in {ProjectRole.OWNER, ProjectRole.CO_OWNER}:
        raise ProjectPermissionError("Only the owner or co-owner can do that.")
    return member


def get_project_balance(db: Session, project_id: UUID) -> ProjectBalance:
    approved = db.scalar(
        select(func.coalesce(func.sum(ProjectContribution.amount_centavos), 0)).where(
            ProjectContribution.project_id == project_id,
            ProjectContribution.status == ProjectContributionStatus.APPROVED,
        )
    )
    posted = db.scalar(
        select(func.coalesce(func.sum(ProjectExpense.amount_centavos), 0)).where(
            ProjectExpense.project_id == project_id,
            ProjectExpense.status == ProjectExpenseStatus.POSTED,
        )
    )
    return ProjectBalance(
        approved_contributions_centavos=int(approved or 0),
        posted_expenses_centavos=int(posted or 0),
    )


def acquire_project_lock(db: Session, project_id: UUID) -> None:
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(
            postgresql_insert(ProjectLedgerLock)
            .values(project_id=project_id)
            .on_conflict_do_nothing(index_elements=[ProjectLedgerLock.project_id])
        )
    elif dialect == "sqlite":
        db.execute(
            sqlite_insert(ProjectLedgerLock)
            .values(project_id=project_id)
            .on_conflict_do_nothing(index_elements=[ProjectLedgerLock.project_id])
        )
    else:
        if db.get(ProjectLedgerLock, project_id) is None:
            db.add(ProjectLedgerLock(project_id=project_id))
            db.flush()
    db.scalar(
        select(ProjectLedgerLock)
        .where(ProjectLedgerLock.project_id == project_id)
        .with_for_update()
    )


def create_project(
    db: Session,
    *,
    owner: User,
    name: str,
    description: str,
    visibility: ProjectVisibility,
    payment_instructions: str,
) -> Project:
    normalized_name = name.strip()
    normalized_description = description.strip()
    normalized_instructions = payment_instructions.strip()
    if not normalized_name or len(normalized_name) > 120:
        raise InvalidProjectError("Enter a project name of 1 to 120 characters.")
    if len(normalized_description) > 2000:
        raise InvalidProjectError("Project description must be 2000 characters or fewer.")
    if len(normalized_instructions) > 5000:
        raise InvalidProjectError("Payment instructions must be 5000 characters or fewer.")

    project = Project(
        owner_id=owner.id,
        name=normalized_name,
        description=normalized_description or None,
        payment_instructions=normalized_instructions or None,
        visibility=visibility,
        status=ProjectStatus.ACTIVE,
    )
    db.add(project)
    db.flush()
    db.add(
        ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.OWNER)
    )
    _audit(
        db,
        actor_id=owner.id,
        action="project.created",
        project_id=project.id,
        details={"name": project.name, "visibility": visibility.value},
    )
    db.commit()
    return project


def archive_project(db: Session, *, project: Project, actor: User) -> None:
    if project.owner_id != actor.id:
        raise ProjectPermissionError("Only the owner can archive a project.")
    if project.status == ProjectStatus.ARCHIVED:
        raise ProjectStateError("This project is already archived.")
    project.status = ProjectStatus.ARCHIVED
    project.updated_at = utc_now()
    _audit(db, actor_id=actor.id, action="project.archived", project_id=project.id)
    db.commit()


def unarchive_project(db: Session, *, project: Project, actor: User) -> None:
    if project.owner_id != actor.id:
        raise ProjectPermissionError("Only the owner can unarchive a project.")
    if project.status != ProjectStatus.ARCHIVED:
        raise ProjectStateError("This project is not archived.")
    project.status = ProjectStatus.ACTIVE
    project.updated_at = utc_now()
    _audit(db, actor_id=actor.id, action="project.unarchived", project_id=project.id)
    db.commit()


def join_public_project(db: Session, *, project: Project, user: User) -> ProjectMember:
    if project.visibility != ProjectVisibility.PUBLIC or project.status != ProjectStatus.ACTIVE:
        raise ProjectNotFoundError("Project not found.")
    existing = membership_for(db, project.id, user.id)
    if existing is not None:
        return existing
    member = ProjectMember(project_id=project.id, user_id=user.id, role=ProjectRole.MEMBER)
    db.add(member)
    _audit(db, actor_id=user.id, action="project.member_joined", project_id=project.id)
    db.commit()
    return member


def invite_member(
    db: Session,
    *,
    project: Project,
    inviter: User,
    username: str,
    now: datetime | None = None,
) -> ProjectInvitation:
    require_manager(db, project, inviter)
    if project.visibility != ProjectVisibility.PRIVATE:
        raise ProjectStateError("Public projects are joined directly; invitations are for private projects.")
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    invitee = db.scalar(select(User).where(User.username == username.strip().lower()))
    if invitee is None or not invitee.is_active:
        raise InvalidProjectError("No active user has that username.")
    if membership_for(db, project.id, invitee.id) is not None:
        raise ProjectStateError("That user is already a member.")
    if db.scalar(
        select(ProjectInvitation.id).where(
            ProjectInvitation.project_id == project.id,
            ProjectInvitation.invitee_id == invitee.id,
            ProjectInvitation.status == InvitationStatus.PENDING,
        )
    ) is not None:
        raise ProjectStateError("That user already has a pending invitation.")

    current_time = now or utc_now()
    invitation = ProjectInvitation(
        project_id=project.id,
        inviter_id=inviter.id,
        invitee_id=invitee.id,
        status=InvitationStatus.PENDING,
        expires_at=current_time + INVITATION_LIFETIME,
    )
    db.add(invitation)
    db.flush()
    _audit(
        db,
        actor_id=inviter.id,
        action="project.invitation_sent",
        project_id=project.id,
        details={"invitation_id": str(invitation.id), "invitee_id": str(invitee.id)},
    )
    db.commit()
    return invitation


def respond_to_invitation(
    db: Session,
    *,
    invitation: ProjectInvitation,
    user: User,
    accept: bool,
    now: datetime | None = None,
) -> None:
    if invitation.invitee_id != user.id:
        raise ProjectNotFoundError("Invitation not found.")
    if invitation.status != InvitationStatus.PENDING:
        raise ProjectStateError("This invitation is no longer open.")
    current_time = now or utc_now()
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=current_time.tzinfo)
    if expires_at <= current_time:
        invitation.status = InvitationStatus.DECLINED
        invitation.responded_at = current_time
        db.commit()
        raise ProjectStateError("This invitation has expired.")

    invitation.status = InvitationStatus.ACCEPTED if accept else InvitationStatus.DECLINED
    invitation.responded_at = current_time
    if accept and membership_for(db, invitation.project_id, user.id) is None:
        db.add(
            ProjectMember(
                project_id=invitation.project_id, user_id=user.id, role=ProjectRole.MEMBER
            )
        )
    _audit(
        db,
        actor_id=user.id,
        action="project.invitation_accepted" if accept else "project.invitation_declined",
        project_id=invitation.project_id,
        details={"invitation_id": str(invitation.id)},
    )
    db.commit()


def hash_join_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def rotate_join_link(db: Session, *, project: Project, actor: User) -> tuple[ProjectJoinLink, str]:
    if project.owner_id != actor.id:
        raise ProjectPermissionError("Only the owner can manage the join link.")
    if project.visibility != ProjectVisibility.PRIVATE:
        raise ProjectStateError("Join links are only for private projects.")
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")

    token = secrets.token_urlsafe(32)
    token_hash = hash_join_token(token)
    link = db.scalar(select(ProjectJoinLink).where(ProjectJoinLink.project_id == project.id))
    now = utc_now()
    if link is None:
        link = ProjectJoinLink(
            project_id=project.id,
            token_hash=token_hash,
            is_active=True,
            created_by=actor.id,
            activated_at=now,
        )
        db.add(link)
    else:
        link.token_hash = token_hash
        link.is_active = True
        link.activated_at = now
        link.deactivated_at = None
        link.updated_at = now
    db.flush()
    _audit(
        db,
        actor_id=actor.id,
        action="project.join_link_rotated",
        project_id=project.id,
        details={"link_id": str(link.id)},
    )
    db.commit()
    return link, token


def set_join_link_active(
    db: Session, *, project: Project, actor: User, active: bool
) -> ProjectJoinLink:
    if project.owner_id != actor.id:
        raise ProjectPermissionError("Only the owner can manage the join link.")
    link = db.scalar(select(ProjectJoinLink).where(ProjectJoinLink.project_id == project.id))
    if link is None:
        raise ProjectStateError("Create a join link first.")
    if link.is_active == active:
        return link
    now = utc_now()
    link.is_active = active
    if active:
        link.activated_at = now
        link.deactivated_at = None
    else:
        link.deactivated_at = now
    link.updated_at = now
    _audit(
        db,
        actor_id=actor.id,
        action="project.join_link_activated" if active else "project.join_link_deactivated",
        project_id=project.id,
        details={"link_id": str(link.id)},
    )
    db.commit()
    return link


def join_via_link(db: Session, *, token: str, user: User) -> Project:
    link = db.scalar(
        select(ProjectJoinLink).where(
            ProjectJoinLink.token_hash == hash_join_token(token),
            ProjectJoinLink.is_active.is_(True),
        )
    )
    if link is None:
        raise ProjectNotFoundError("Join link not found.")
    project = db.get(Project, link.project_id)
    if (
        project is None
        or project.visibility != ProjectVisibility.PRIVATE
        or project.status != ProjectStatus.ACTIVE
    ):
        raise ProjectNotFoundError("Join link not found.")
    if membership_for(db, project.id, user.id) is None:
        db.add(ProjectMember(project_id=project.id, user_id=user.id, role=ProjectRole.MEMBER))
        _audit(
            db,
            actor_id=user.id,
            action="project.member_joined_link",
            project_id=project.id,
            details={"link_id": str(link.id)},
        )
        db.commit()
    return project


def set_co_owner(db: Session, *, project: Project, actor: User, member_id: UUID) -> None:
    if project.owner_id != actor.id:
        raise ProjectPermissionError("Only the owner can choose a co-owner.")
    member = db.get(ProjectMember, member_id)
    if member is None or member.project_id != project.id:
        raise ProjectNotFoundError("Member not found.")
    if member.role == ProjectRole.OWNER:
        raise ProjectStateError("The owner role cannot be changed here.")
    if member.role == ProjectRole.CO_OWNER:
        member.role = ProjectRole.MEMBER
        action = "project.co_owner_removed"
    else:
        existing = db.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.role == ProjectRole.CO_OWNER,
                ProjectMember.id != member.id,
            )
        )
        if existing is not None:
            raise ProjectStateError("This project already has a co-owner.")
        member.role = ProjectRole.CO_OWNER
        action = "project.co_owner_appointed"
    member.updated_at = utc_now()
    _audit(
        db,
        actor_id=actor.id,
        action=action,
        project_id=project.id,
        details={"member_id": str(member.id), "user_id": str(member.user_id)},
    )
    db.commit()


def remove_member(
    db: Session, *, project: Project, actor: User, member_id: UUID
) -> None:
    actor_membership = require_manager(db, project, actor)
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    member = db.get(ProjectMember, member_id)
    if member is None or member.project_id != project.id:
        raise ProjectNotFoundError("Member not found.")
    if member.role == ProjectRole.OWNER:
        raise ProjectPermissionError("The project owner cannot be removed.")
    if actor_membership.role == ProjectRole.CO_OWNER and member.role == ProjectRole.CO_OWNER:
        raise ProjectPermissionError("Only the owner can remove the co-owner.")

    removed_user_id = member.user_id
    removed_role = member.role
    db.delete(member)
    _audit(
        db,
        actor_id=actor.id,
        action="project.member_removed",
        project_id=project.id,
        details={
            "user_id": str(removed_user_id),
            "role": removed_role.value,
            "member_id": str(member_id),
        },
    )
    db.commit()


def leave_project(db: Session, *, project: Project, user: User) -> None:
    membership = membership_for(db, project.id, user.id)
    if membership is None:
        raise ProjectNotFoundError("Project not found.")
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    if membership.role == ProjectRole.OWNER:
        raise ProjectPermissionError(
            "The owner cannot leave. Transfer the project or archive it instead."
        )
    db.delete(membership)
    _audit(
        db,
        actor_id=user.id,
        action="project.member_left",
        project_id=project.id,
        details={"user_id": str(user.id), "role": membership.role.value},
    )
    db.commit()


def submit_project_contribution(
    db: Session,
    *,
    project: Project,
    user: User,
    amount_centavos: int,
    payment_reference: str,
    payment_date: date,
    proof_file_key: str | None,
    today: date | None = None,
) -> ProjectContribution:
    require_membership(db, project, user)
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    normalized_reference = payment_reference.strip()
    if not 0 < amount_centavos <= MAX_AMOUNT_CENTAVOS:
        raise InvalidProjectError("Enter a positive PHP amount with no more than two decimal places.")
    if payment_date > (today or date.today()):
        raise InvalidProjectError("Payment date cannot be in the future.")
    if not normalized_reference or len(normalized_reference) > 200:
        raise InvalidProjectError("Payment reference is required and must be 200 characters or fewer.")

    contribution = ProjectContribution(
        project_id=project.id,
        user_id=user.id,
        amount_centavos=amount_centavos,
        payment_reference=normalized_reference,
        payment_date=payment_date,
        proof_file_key=proof_file_key,
        status=ProjectContributionStatus.PENDING,
    )
    db.add(contribution)
    db.flush()
    _audit(
        db,
        actor_id=user.id,
        action="project_contribution.submitted",
        project_id=project.id,
        details={
            "contribution_id": str(contribution.id),
            "amount_centavos": amount_centavos,
            "proof_attached": proof_file_key is not None,
        },
    )
    db.commit()
    return contribution


def review_project_contribution(
    db: Session,
    *,
    contribution_id: UUID,
    reviewer: User,
    approved: bool,
    rejection_reason: str = "",
) -> ProjectContribution:
    contribution = db.get(ProjectContribution, contribution_id)
    if contribution is None:
        raise ProjectNotFoundError("Payment not found.")
    project = db.get(Project, contribution.project_id)
    if project is None or project.status != ProjectStatus.ACTIVE:
        raise ProjectNotFoundError("Payment not found.")
    reviewer_membership = require_manager(db, project, reviewer)
    if contribution.user_id == reviewer.id:
        raise ProjectPermissionError("You cannot review your own payment.")
    submitter_membership = membership_for(db, project.id, contribution.user_id)
    submitter_role = (
        submitter_membership.role if submitter_membership is not None else ProjectRole.MEMBER
    )
    if reviewer_membership.role == ProjectRole.CO_OWNER and submitter_role != ProjectRole.OWNER:
        raise ProjectPermissionError("Only the project owner reviews member payments.")
    if contribution.status != ProjectContributionStatus.PENDING:
        raise ProjectStateError("This payment has already been reviewed.")

    reason = rejection_reason.strip()
    if not approved and (not reason or len(reason) > 1000):
        raise InvalidProjectError("A rejection reason of 1 to 1000 characters is required.")

    acquire_project_lock(db, project.id)
    now = utc_now()
    contribution.reviewed_by = reviewer.id
    contribution.reviewed_at = now
    contribution.updated_at = now
    if approved:
        contribution.status = ProjectContributionStatus.APPROVED
        contribution.posted_at = now
    else:
        contribution.status = ProjectContributionStatus.REJECTED
        contribution.rejection_reason = reason
    _audit(
        db,
        actor_id=reviewer.id,
        action=(
            "project_contribution.approved" if approved else "project_contribution.rejected"
        ),
        project_id=project.id,
        details={
            "contribution_id": str(contribution.id),
            "amount_centavos": contribution.amount_centavos,
            "reason": reason or None,
        },
    )
    db.commit()
    return contribution


def reverse_project_contribution(
    db: Session,
    *,
    contribution_id: UUID,
    actor: User,
    reason: str,
) -> ProjectContribution:
    contribution = db.get(ProjectContribution, contribution_id)
    if contribution is None:
        raise ProjectNotFoundError("Payment not found.")
    project = db.get(Project, contribution.project_id)
    if project is None:
        raise ProjectNotFoundError("Payment not found.")
    require_manager(db, project, actor)
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    normalized_reason = reason.strip()
    if not normalized_reason or len(normalized_reason) > 1000:
        raise InvalidProjectError("A reversal reason of 1 to 1000 characters is required.")
    if contribution.status != ProjectContributionStatus.APPROVED:
        raise ProjectStateError("Only an approved payment can be reversed.")

    acquire_project_lock(db, project.id)
    if contribution.amount_centavos > get_project_balance(db, project.id).available_centavos:
        db.rollback()
        raise InsufficientProjectFundsError(
            "This payment cannot be reversed because the project funds have been spent."
        )
    now = utc_now()
    contribution.status = ProjectContributionStatus.REVERSED
    contribution.reversed_at = now
    contribution.reversal_reason = normalized_reason
    contribution.updated_at = now
    _audit(
        db,
        actor_id=actor.id,
        action="project_contribution.reversed",
        project_id=project.id,
        details={
            "contribution_id": str(contribution.id),
            "amount_centavos": contribution.amount_centavos,
            "reason": normalized_reason,
        },
    )
    db.commit()
    return contribution


def post_project_expense(
    db: Session,
    *,
    project: Project,
    actor: User,
    description: str,
    category: str,
    amount_centavos: int,
    expense_date: date,
    receipt_file_key: str | None,
) -> ProjectExpense:
    require_manager(db, project, actor)
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    normalized_description = description.strip()
    normalized_category = category.strip()
    if (
        not normalized_description
        or len(normalized_description) > 500
        or not normalized_category
        or len(normalized_category) > 100
        or not 0 < amount_centavos <= MAX_AMOUNT_CENTAVOS
    ):
        raise InvalidProjectError("Enter a description, category, and valid positive amount.")

    acquire_project_lock(db, project.id)
    balance = get_project_balance(db, project.id)
    if amount_centavos > balance.available_centavos:
        db.rollback()
        raise InsufficientProjectFundsError("Expense exceeds the available project balance.")

    expense = ProjectExpense(
        project_id=project.id,
        created_by=actor.id,
        description=normalized_description,
        category=normalized_category,
        amount_centavos=amount_centavos,
        expense_date=expense_date,
        receipt_file_key=receipt_file_key,
        status=ProjectExpenseStatus.POSTED,
    )
    db.add(expense)
    db.flush()
    _audit(
        db,
        actor_id=actor.id,
        action="project_expense.posted",
        project_id=project.id,
        details={
            "expense_id": str(expense.id),
            "amount_centavos": amount_centavos,
            "description": normalized_description,
            "receipt_attached": receipt_file_key is not None,
        },
    )
    db.commit()
    return expense


def reverse_project_expense(
    db: Session, *, expense_id: UUID, actor: User, reason: str
) -> ProjectExpense:
    expense = db.get(ProjectExpense, expense_id)
    if expense is None:
        raise ProjectNotFoundError("Expense not found.")
    project = db.get(Project, expense.project_id)
    if project is None:
        raise ProjectNotFoundError("Expense not found.")
    require_manager(db, project, actor)
    if project.status != ProjectStatus.ACTIVE:
        raise ProjectStateError("This project is archived.")
    normalized_reason = reason.strip()
    if not normalized_reason or len(normalized_reason) > 1000:
        raise InvalidProjectError("A reversal reason of 1 to 1000 characters is required.")
    if expense.status != ProjectExpenseStatus.POSTED:
        raise ProjectStateError("Only a posted expense can be reversed.")

    acquire_project_lock(db, project.id)
    now = utc_now()
    expense.status = ProjectExpenseStatus.REVERSED
    expense.reversed_by = actor.id
    expense.reversed_at = now
    expense.reversal_reason = normalized_reason
    expense.updated_at = now
    _audit(
        db,
        actor_id=actor.id,
        action="project_expense.reversed",
        project_id=project.id,
        details={
            "expense_id": str(expense.id),
            "amount_centavos": expense.amount_centavos,
            "reason": normalized_reason,
        },
    )
    db.commit()
    return expense
