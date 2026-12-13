import re
import uuid

from sqlalchemy import select

from app.models import (
    Contribution,
    Project,
    ProjectContribution,
    ProjectContributionStatus,
    ProjectExpense,
    ProjectMember,
    ProjectRole,
    ProjectStatus,
    User,
    UserRole,
)
from app.security import hash_password
from app.services.accounting import get_pool_balance

PASSWORD = "correct horse battery staple"
CSRF_PATTERN = re.compile(r'name="csrf_token" value="([^"]+)"')


def create_user(test_db, *, email: str, username: str, full_name: str = "Test Account") -> uuid.UUID:
    with test_db() as db:
        user = User(
            id=uuid.uuid4(),
            full_name=full_name,
            email=email,
            username=username,
            password_hash=hash_password(PASSWORD),
            role=UserRole.USER,
            is_active=True,
        )
        db.add(user)
        db.commit()
        return user.id


def get_csrf(response) -> str:
    match = CSRF_PATTERN.search(response.text)
    assert match is not None
    return match.group(1)


def sign_in(client, email: str) -> None:
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"email": email, "password": PASSWORD, "csrf_token": get_csrf(page)},
    )
    assert response.status_code == 303


def create_project(client, *, name: str, visibility: str = "PRIVATE") -> str:
    page = client.get("/projects/new")
    response = client.post(
        "/projects",
        data={
            "csrf_token": get_csrf(page),
            "name": name,
            "description": "Test project",
            "visibility": visibility,
            "payment_instructions": "Send to 0917 000 0000.",
        },
    )
    assert response.status_code == 303
    location = response.headers["location"]
    return location.split("?")[0].rsplit("/", 1)[1]


def project_detail(client, project_id: str):
    response = client.get(f"/projects/{project_id}")
    assert response.status_code == 200
    return response


def submit_payment(client, project_id: str, amount: str = "100.00") -> None:
    page = project_detail(client, project_id)
    response = client.post(
        f"/projects/{project_id}/contributions",
        data={
            "csrf_token": get_csrf(page),
            "amount": amount,
            "payment_reference": f"REF-{uuid.uuid4()}",
            "payment_date": "2026-12-13",
        },
    )
    assert response.status_code == 303


def latest_project_contribution(test_db, project_id: str) -> ProjectContribution:
    with test_db() as db:
        return db.scalar(
            select(ProjectContribution)
            .where(ProjectContribution.project_id == uuid.UUID(project_id))
            .order_by(ProjectContribution.created_at.desc())
        )


def approve_contribution_directly(test_db, contribution_id) -> None:
    with test_db() as db:
        contribution = db.get(ProjectContribution, contribution_id)
        contribution.status = ProjectContributionStatus.APPROVED
        contribution.posted_at = contribution.created_at
        db.commit()


def test_signup_generates_a_unique_username(client, test_db) -> None:
    page = client.get("/signup")
    response = client.post(
        "/signup",
        data={
            "csrf_token": get_csrf(page),
            "full_name": "New Person",
            "email": "new.person@example.com",
            "password": PASSWORD,
            "password_confirmation": PASSWORD,
        },
    )
    assert response.status_code == 303

    with test_db() as db:
        user = db.scalar(select(User).where(User.email == "new.person@example.com"))
    assert user is not None
    assert user.username == "new_person"


def test_private_project_is_hidden_and_requires_an_accepted_invitation(client, test_db) -> None:
    owner_id = create_user(test_db, email="owner@example.com", username="owner")
    create_user(test_db, email="member@example.com", username="member_one")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Private Court Repair")
    authenticated = project_detail(client, project_id)

    invite_response = client.post(
        f"/projects/{project_id}/invitations",
        data={"csrf_token": get_csrf(authenticated), "username": "member_one"},
    )
    assert invite_response.status_code == 303

    sign_in(client, "member@example.com")
    assert client.get(f"/projects/{project_id}").status_code == 404

    invitations = client.get("/invitations")
    assert "Private Court Repair" in invitations.text

    with test_db() as db:
        from app.models import ProjectInvitation

        invitation = db.scalar(
            select(ProjectInvitation).where(
                ProjectInvitation.project_id == uuid.UUID(project_id)
            )
        )
        assert invitation is not None
        invitation_id = str(invitation.id)

    accepted = client.post(
        f"/invitations/{invitation_id}/accept",
        data={"csrf_token": get_csrf(invitations)},
    )
    assert accepted.status_code == 303
    assert client.get(f"/projects/{project_id}").status_code == 200

    with test_db() as db:
        membership = db.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == uuid.UUID(project_id),
                ProjectMember.role == ProjectRole.MEMBER,
            )
        )
    assert membership is not None
    assert owner_id is not None


def test_public_project_discovery_and_direct_join(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="owner_public")
    create_user(test_db, email="viewer@example.com", username="viewer")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Public Court Repair", visibility="PUBLIC")

    sign_in(client, "viewer@example.com")
    directory = client.get("/projects")
    assert directory.status_code == 200
    assert "Public Court Repair" in directory.text

    detail = client.get(f"/projects/{project_id}")
    assert detail.status_code == 200
    joined = client.post(
        f"/projects/{project_id}/join",
        data={"csrf_token": get_csrf(detail)},
    )
    assert joined.status_code == 303
    submit_payment(client, project_id, "25.00")

    with test_db() as db:
        count = len(
            db.scalars(
                select(ProjectContribution).where(
                    ProjectContribution.project_id == uuid.UUID(project_id)
                )
            ).all()
        )
    assert count == 1


def test_public_profile_does_not_expose_private_projects(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="profile_owner")
    create_user(test_db, email="viewer@example.com", username="profile_viewer")

    sign_in(client, "owner@example.com")
    create_project(client, name="Secret Private Project", visibility="PRIVATE")
    create_project(client, name="Open Public Project", visibility="PUBLIC")

    sign_in(client, "viewer@example.com")
    profile = client.get("/users/profile_owner")
    assert profile.status_code == 200
    assert "Open Public Project" in profile.text
    assert "Secret Private Project" not in profile.text


def test_owner_cannot_review_own_payment_and_co_owner_can(client, test_db) -> None:
    owner_id = create_user(test_db, email="owner@example.com", username="review_owner")
    create_user(test_db, email="member@example.com", username="review_member")
    create_user(test_db, email="outsider@example.com", username="review_outsider")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Review Project")
    detail = project_detail(client, project_id)
    client.post(
        f"/projects/{project_id}/invitations",
        data={"csrf_token": get_csrf(detail), "username": "review_member"},
    )

    sign_in(client, "member@example.com")
    invitations = client.get("/invitations")
    with test_db() as db:
        from app.models import ProjectInvitation

        invitation_id = str(
            db.scalar(
                select(ProjectInvitation).where(
                    ProjectInvitation.project_id == uuid.UUID(project_id)
                )
            ).id
        )
    client.post(f"/invitations/{invitation_id}/accept", data={"csrf_token": get_csrf(invitations)})
    submit_payment(client, project_id, "40.00")
    member_payment = latest_project_contribution(test_db, project_id)

    sign_in(client, "owner@example.com")
    detail = project_detail(client, project_id)
    approved = client.post(
        f"/projects/{project_id}/contributions/{member_payment.id}/approve",
        data={"csrf_token": get_csrf(detail)},
    )
    assert approved.status_code == 303
    with test_db() as db:
        stored = db.get(ProjectContribution, member_payment.id)
        assert stored.status == ProjectContributionStatus.APPROVED

    submit_payment(client, project_id, "60.00")
    owner_payment = latest_project_contribution(test_db, project_id)
    detail = project_detail(client, project_id)
    self_review = client.post(
        f"/projects/{project_id}/contributions/{owner_payment.id}/approve",
        data={"csrf_token": get_csrf(detail)},
    )
    assert self_review.status_code == 303
    assert "cannot" in self_review.headers["location"].lower()
    with test_db() as db:
        stored = db.get(ProjectContribution, owner_payment.id)
        assert stored.status == ProjectContributionStatus.PENDING

    with test_db() as db:
        member = db.scalar(select(ProjectMember).where(ProjectMember.user_id != owner_id))
        assert member is not None
        member_row_id = str(member.id)
    detail = project_detail(client, project_id)
    promoted = client.post(
        f"/projects/{project_id}/members/{member_row_id}/co-owner",
        data={"csrf_token": get_csrf(detail)},
    )
    assert promoted.status_code == 303

    sign_in(client, "member@example.com")
    detail = project_detail(client, project_id)
    co_owner_approval = client.post(
        f"/projects/{project_id}/contributions/{owner_payment.id}/approve",
        data={"csrf_token": get_csrf(detail)},
    )
    assert co_owner_approval.status_code == 303
    with test_db() as db:
        stored = db.get(ProjectContribution, owner_payment.id)
        assert stored.status == ProjectContributionStatus.APPROVED


def test_project_ledger_is_isolated_from_the_shared_pool(client, test_db) -> None:
    owner_id = create_user(test_db, email="owner@example.com", username="pool_owner")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Pool Isolation Project", visibility="PUBLIC")
    submit_payment(client, project_id, "100.00")
    contribution = latest_project_contribution(test_db, project_id)
    approve_contribution_directly(test_db, contribution.id)

    expense_response = client.post(
        f"/projects/{project_id}/expenses",
        data={
            "csrf_token": get_csrf(project_detail(client, project_id)),
            "description": "Bought paint",
            "category": "supplies",
            "amount": "30.00",
            "expense_date": "2026-12-13",
        },
    )
    assert expense_response.status_code == 303

    with test_db() as db:
        balance = get_pool_balance(db)
        v1_contributions = db.scalars(select(Contribution)).all()
    assert balance.available_centavos == 0
    assert v1_contributions == []
    assert owner_id is not None


def test_project_expenses_reject_overspending_and_can_be_reversed(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="expense_owner")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Expense Project", visibility="PUBLIC")
    submit_payment(client, project_id, "50.00")
    contribution = latest_project_contribution(test_db, project_id)
    approve_contribution_directly(test_db, contribution.id)

    too_large = client.post(
        f"/projects/{project_id}/expenses",
        data={
            "csrf_token": get_csrf(project_detail(client, project_id)),
            "description": "Too big",
            "category": "supplies",
            "amount": "500.00",
            "expense_date": "2026-12-13",
        },
    )
    assert too_large.status_code == 400

    posted = client.post(
        f"/projects/{project_id}/expenses",
        data={
            "csrf_token": get_csrf(project_detail(client, project_id)),
            "description": "Valid expense",
            "category": "supplies",
            "amount": "20.00",
            "expense_date": "2026-12-13",
        },
    )
    assert posted.status_code == 303
    with test_db() as db:
        expense = db.scalar(
            select(ProjectExpense).where(ProjectExpense.project_id == uuid.UUID(project_id))
        )
        assert expense is not None
        expense_id = str(expense.id)

    reversed_response = client.post(
        f"/projects/{project_id}/expenses/{expense_id}/reverse",
        data={"csrf_token": get_csrf(project_detail(client, project_id)), "reason": "Wrong entry"},
    )
    assert reversed_response.status_code == 303
    with test_db() as db:
        expense = db.get(ProjectExpense, uuid.UUID(expense_id))
        assert expense.status.value == "REVERSED"


def test_join_link_grants_and_stops_access(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="link_owner")
    create_user(test_db, email="first@example.com", username="link_first")
    create_user(test_db, email="second@example.com", username="link_second")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Link Project")
    detail = project_detail(client, project_id)
    created = client.post(
        f"/projects/{project_id}/join-link",
        data={"csrf_token": get_csrf(detail)},
    )
    assert created.status_code == 200
    match = re.search(r"/join/([A-Za-z0-9_\-]+)", created.text)
    assert match is not None
    token = match.group(1)

    sign_in(client, "first@example.com")
    joined = client.get(f"/join/{token}")
    assert joined.status_code == 303
    assert client.get(f"/projects/{project_id}").status_code == 200

    sign_in(client, "owner@example.com")
    detail = project_detail(client, project_id)
    deactivated = client.post(
        f"/projects/{project_id}/join-link/state",
        data={"csrf_token": get_csrf(detail), "action": "deactivate"},
    )
    assert deactivated.status_code == 303

    sign_in(client, "second@example.com")
    assert client.get(f"/join/{token}").status_code == 404
    assert client.get(f"/projects/{project_id}").status_code == 404


def test_archived_project_is_read_only(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="archive_owner")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Archive Project")
    detail = project_detail(client, project_id)
    archived = client.post(
        f"/projects/{project_id}/archive",
        data={"csrf_token": get_csrf(detail)},
    )
    assert archived.status_code == 303

    with test_db() as db:
        project = db.get(Project, uuid.UUID(project_id))
        assert project.status == ProjectStatus.ARCHIVED

    page = client.get(f"/projects/{project_id}")
    assert page.status_code == 200
    assert "Submit a payment" not in page.text


def test_owner_can_unarchive_and_archived_projects_refuse_reversals(client, test_db) -> None:
    owner_id = create_user(test_db, email="owner@example.com", username="unarchive_owner")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Unarchive Project", visibility="PUBLIC")
    submit_payment(client, project_id, "30.00")
    contribution = latest_project_contribution(test_db, project_id)
    approve_contribution_directly(test_db, contribution.id)

    detail = project_detail(client, project_id)
    client.post(f"/projects/{project_id}/archive", data={"csrf_token": get_csrf(detail)})
    page = project_detail(client, project_id)
    assert "Unarchive project" in page.text

    blocked = client.post(
        f"/projects/{project_id}/contributions/{contribution.id}/reverse",
        data={"csrf_token": get_csrf(page), "reason": "Should not work"},
    )
    assert blocked.status_code == 303
    with test_db() as db:
        stored = db.get(ProjectContribution, contribution.id)
        assert stored.status == ProjectContributionStatus.APPROVED

    restored = client.post(
        f"/projects/{project_id}/unarchive", data={"csrf_token": get_csrf(page)}
    )
    assert restored.status_code == 303
    with test_db() as db:
        project = db.get(Project, uuid.UUID(project_id))
        assert project.status == ProjectStatus.ACTIVE
    assert "Submit a payment" in project_detail(client, project_id).text
    assert owner_id is not None


def test_owner_removes_member_and_pending_payment_stays_reviewable(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="remove_owner")
    member_id = create_user(test_db, email="member@example.com", username="remove_member")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Remove Member Project")
    with test_db() as db:
        member = ProjectMember(
            project_id=uuid.UUID(project_id), user_id=member_id, role=ProjectRole.MEMBER
        )
        db.add(member)
        db.commit()
        member_row_id = str(member.id)

    sign_in(client, "member@example.com")
    submit_payment(client, project_id, "40.00")
    contribution = latest_project_contribution(test_db, project_id)

    sign_in(client, "owner@example.com")
    detail = project_detail(client, project_id)
    removed = client.post(
        f"/projects/{project_id}/members/{member_row_id}/remove",
        data={"csrf_token": get_csrf(detail)},
    )
    assert removed.status_code == 303
    with test_db() as db:
        assert db.get(ProjectMember, uuid.UUID(member_row_id)) is None

    sign_in(client, "member@example.com")
    assert client.get(f"/projects/{project_id}").status_code == 404

    sign_in(client, "owner@example.com")
    detail = project_detail(client, project_id)
    approved = client.post(
        f"/projects/{project_id}/contributions/{contribution.id}/approve",
        data={"csrf_token": get_csrf(detail)},
    )
    assert approved.status_code == 303
    with test_db() as db:
        stored = db.get(ProjectContribution, contribution.id)
        assert stored.status == ProjectContributionStatus.APPROVED


def test_co_owner_can_remove_members_but_not_the_owner(client, test_db) -> None:
    owner_id = create_user(test_db, email="owner@example.com", username="limit_owner")
    co_owner_id = create_user(test_db, email="co@example.com", username="limit_co")
    member_id = create_user(test_db, email="member@example.com", username="limit_member")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Role Limits Project")
    with test_db() as db:
        co_owner = ProjectMember(
            project_id=uuid.UUID(project_id), user_id=co_owner_id, role=ProjectRole.CO_OWNER
        )
        member = ProjectMember(
            project_id=uuid.UUID(project_id), user_id=member_id, role=ProjectRole.MEMBER
        )
        owner_member = db.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == uuid.UUID(project_id),
                ProjectMember.user_id == owner_id,
            )
        )
        db.add_all([co_owner, member])
        db.commit()
        co_owner_row_id = str(co_owner.id)
        member_row_id = str(member.id)
        owner_row_id = str(owner_member.id)

    sign_in(client, "co@example.com")
    detail = project_detail(client, project_id)
    blocked = client.post(
        f"/projects/{project_id}/members/{owner_row_id}/remove",
        data={"csrf_token": get_csrf(detail)},
    )
    assert blocked.status_code == 303
    with test_db() as db:
        assert db.get(ProjectMember, uuid.UUID(owner_row_id)) is not None

    detail = project_detail(client, project_id)
    removed = client.post(
        f"/projects/{project_id}/members/{member_row_id}/remove",
        data={"csrf_token": get_csrf(detail)},
    )
    assert removed.status_code == 303
    with test_db() as db:
        assert db.get(ProjectMember, uuid.UUID(member_row_id)) is None

    sign_in(client, "owner@example.com")
    detail = project_detail(client, project_id)
    self_remove = client.post(
        f"/projects/{project_id}/members/{owner_row_id}/remove",
        data={"csrf_token": get_csrf(detail)},
    )
    assert self_remove.status_code == 303
    leave = client.post(
        f"/projects/{project_id}/leave", data={"csrf_token": get_csrf(detail)}
    )
    assert leave.status_code == 303
    with test_db() as db:
        assert db.get(ProjectMember, uuid.UUID(owner_row_id)) is not None
        assert db.get(ProjectMember, uuid.UUID(co_owner_row_id)) is not None


def test_member_can_leave_a_private_project(client, test_db) -> None:
    create_user(test_db, email="owner@example.com", username="leave_owner")
    member_id = create_user(test_db, email="member@example.com", username="leave_member")

    sign_in(client, "owner@example.com")
    project_id = create_project(client, name="Leave Project")
    with test_db() as db:
        db.add(
            ProjectMember(
                project_id=uuid.UUID(project_id), user_id=member_id, role=ProjectRole.MEMBER
            )
        )
        db.commit()

    sign_in(client, "member@example.com")
    detail = project_detail(client, project_id)
    left = client.post(
        f"/projects/{project_id}/leave", data={"csrf_token": get_csrf(detail)}
    )
    assert left.status_code == 303
    assert left.headers["location"] == "/projects?message=You+left+the+project."
    assert client.get(f"/projects/{project_id}").status_code == 404

    with test_db() as db:
        assert (
            db.scalar(
                select(ProjectMember).where(
                    ProjectMember.project_id == uuid.UUID(project_id),
                    ProjectMember.user_id == member_id,
                )
            )
            is None
        )
