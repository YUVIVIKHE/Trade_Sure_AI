from sqlalchemy import select

from app.core.permissions import (AUDITOR, EXCEPTION_INVESTIGATOR, RECONCILIATION_SPECIALIST,
                                  SUPERVISOR, TRADE_OPERATIONS)
from app.models import User, UserRoleGrant, WorkflowEvent, uid
from app.services import auth


def test_role_selection_is_grant_checked_and_persists_across_refresh(db, http, sign_in):
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    operator = db.scalar(select(User).where(User.role == "OPERATIONS"))
    auth.set_workspace_grants(db, admin, operator, [TRADE_OPERATIONS, SUPERVISOR])
    db.commit()
    login = http.post("/api/v1/auth/login", json={"email": operator.email, "password": "Sample-Passw0rd!"})
    assert login.status_code == 200
    assert login.json()["user"]["active_role"] == TRADE_OPERATIONS
    assert {r["name"] for r in login.json()["user"]["roles"]} == {TRADE_OPERATIONS, SUPERVISOR}
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    denied = http.post("/api/v1/auth/select-role", json={"role": AUDITOR}, headers=headers)
    assert denied.status_code == 403
    selected = http.post("/api/v1/auth/select-role", json={"role": SUPERVISOR}, headers=headers)
    assert selected.status_code == 200
    headers["Authorization"] = f"Bearer {selected.json()['access_token']}"
    assert selected.json()["user"]["active_role"] == SUPERVISOR
    assert "approvals:decide" in selected.json()["user"]["permissions"]
    assert "documents:write" not in selected.json()["user"]["permissions"]
    refreshed = http.post("/api/v1/auth/refresh", headers={"X-Requested-With": "tradesure"})
    assert refreshed.status_code == 200
    assert refreshed.json()["user"]["active_role"] == SUPERVISOR
    headers["Authorization"] = f"Bearer {refreshed.json()['access_token']}"
    assert http.post("/api/v1/documents/not-a-real-document/process", headers=headers).status_code == 403


def test_revoked_active_role_is_invalidated_and_direct_access_denied(db, http):
    operator = db.scalar(select(User).where(User.role == "OPERATIONS"))
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    auth.set_workspace_grants(db, admin, operator, [TRADE_OPERATIONS, RECONCILIATION_SPECIALIST])
    db.commit()
    login = http.post("/api/v1/auth/login", json={"email": operator.email, "password": "Sample-Passw0rd!"}).json()
    selected = http.post("/api/v1/auth/select-role", json={"role": RECONCILIATION_SPECIALIST},
                         headers={"Authorization": f"Bearer {login['access_token']}"}).json()
    db.execute(UserRoleGrant.__table__.delete().where(UserRoleGrant.user_id == operator.id,
                                                       UserRoleGrant.role_name == RECONCILIATION_SPECIALIST))
    db.commit()
    headers = {"Authorization": f"Bearer {selected['access_token']}"}
    response = http.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 200 and response.json()["active_role"] is None
    assert http.get("/api/v1/reconciliation/batches", headers=headers).status_code == 403


def test_administrator_grants_cannot_self_grant_and_admin_is_separate(db, http, sign_in):
    admin_client = sign_in("admin")
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    self_grant = admin_client.put(f"/users/{admin.id}/role-grants", json={"roles": [AUDITOR]})
    assert self_grant.status_code == 403
    operator = db.scalar(select(User).where(User.role == "OPERATIONS"))
    grant = admin_client.put(f"/users/{operator.id}/role-grants", json={"roles": [AUDITOR]})
    assert grant.status_code == 200 and grant.json()["roles"] == [AUDITOR]
    assert admin_client.put(f"/users/{operator.id}/role-grants", json={"roles": ["ADMIN"]}).status_code == 422


def test_auditor_is_read_only_and_events_are_persisted_ordered_and_scoped(db, sign_in):
    auditor = sign_in("auditor")
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    first = WorkflowEvent(id=uid(), stage="UPLOAD", event_type="UPLOAD_RECEIVED", status="DONE",
                          message="Synthetic file stored", dedup_key="phase12:first", details={})
    second = WorkflowEvent(id=uid(), stage="PROCESSING", event_type="PROCESSING_FAILED", status="FAILED",
                           message="Synthetic processing error", dedup_key="phase12:second", details={},
                           actor_id=admin.id, attempt=2)
    db.add_all([first, second])
    db.commit()
    response = auditor.get("/activity", params={"limit": 10})
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items][-2:] == [first.id, second.id]
    assert items[-1]["attempt"] == 2
    assert auditor.post("/users", json={}).status_code == 403


def test_lifecycle_maps_clean_and_exception_results_from_existing_batch_records(sign_in, db):
    from tests.test_api import exception_for, reconcile
    operator = sign_in("operations")
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    person = db.scalar(select(User).where(User.role == "OPERATIONS"))
    auth.set_workspace_grants(db, admin, person, [TRADE_OPERATIONS, RECONCILIATION_SPECIALIST])
    db.commit()
    batch = reconcile(operator)
    results = operator.get(f"/reconciliation/batches/{batch['id']}/results").json()["items"]
    clean = next(item for item in results if item["status"] == "MATCHED")
    exception = exception_for(operator, "TRD003")
    clean_flow = operator.get(f"/workflow/results/{clean['id']}/lifecycle").json()
    exception_flow = operator.get(f"/workflow/results/{exception['result_id']}/lifecycle").json()
    assert len(clean_flow["stages"]) == len(exception_flow["stages"]) == 15
    assert clean_flow["stages"][9]["status"] == "SKIPPED"
    assert clean_flow["stages"][11]["status"] == "SKIPPED"
    assert exception_flow["stages"][9]["status"] == "DONE"
    assert exception_flow["result"]["case_status"] == "OPEN"
    selected = operator.post("/auth/select-role", json={"role": RECONCILIATION_SPECIALIST}).json()
    operator.headers["Authorization"] = f"Bearer {selected['access_token']}"
    assert operator.get("/dashboard/work-queue").json()["metrics"]["unmatched_or_ambiguous"] > 0


def test_queue_unavailable_is_recorded_as_failed_not_stuck_queued(sign_in, monkeypatch):
    from app.api import reconciliation as route
    from tests.conftest import upload
    operator = sign_in("operations")
    inbound = upload(operator, "inbound_broker.xlsx", "BROKER_CONFIRMATION").json()
    outbound = upload(operator, "outbound_bank.xlsx", "BANK_RECORD").json()
    monkeypatch.setattr(route, "enqueue", lambda *args: False)
    response = operator.post("/reconciliation/batches", json={
        "inbound_document_ids": [inbound["id"]], "outbound_document_ids": [outbound["id"]]})
    assert response.status_code == 201 and response.json()["status"] == "FAILED"
    events = operator.get("/activity", params={"batch_id": response.json()["id"]}).json()["items"]
    queued = next(event for event in events if event["event_type"] == "MATCHING_QUEUED")
    assert queued["status"] == "FAILED"
    assert any(event["event_type"] == "BATCH_FAILED" for event in events)


def test_twenty_five_explicit_identity_role_combinations_and_self_approval_after_switch(
        db, http, sign_in):
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    roles = [TRADE_OPERATIONS, RECONCILIATION_SPECIALIST, EXCEPTION_INVESTIGATOR,
             SUPERVISOR, AUDITOR]
    users = []
    for n in range(5):
        person = auth.create_user(db, f"phase12-user-{n}@example.test", f"Synthetic User {n}",
                                  "Sample-Passw0rd!", "OPERATIONS")
        auth.set_workspace_grants(db, admin, person, roles)
        users.append(person)
    db.commit()
    for person in users:
        login = http.post("/api/v1/auth/login", json={"email": person.email,
                                                       "password": "Sample-Passw0rd!"})
        assert login.status_code == 200
        assert len(login.json()["user"]["roles"]) == 5
        for role in roles:
            switch = http.post("/api/v1/auth/select-role", json={"role": role},
                               headers={"Authorization": f"Bearer {login.json()['access_token']}"})
            assert switch.status_code == 200 and switch.json()["user"]["active_role"] == role

    # Actor remains the same authenticated user after selecting a supervisor workspace.
    actor = sign_in("operations")
    admin = db.scalar(select(User).where(User.role == "ADMIN"))
    operator = db.scalar(select(User).where(User.role == "OPERATIONS"))
    auth.set_workspace_grants(db, admin, operator, [TRADE_OPERATIONS, SUPERVISOR])
    db.commit()
    # A request created by the same identity cannot become approvable by changing workspace.
    from tests.test_api import reconcile, exception_for
    batch = reconcile(actor)
    case = exception_for(actor, "TRD003")
    request = actor.post("/approvals", json={"case_id": case["id"], "kind": "ACCEPT_EXCEPTION",
                                             "reason": "Synthetic request", "payload": {}})
    assert request.status_code == 201
    login = http.post("/api/v1/auth/login", json={"email": operator.email,
                                                   "password": "Sample-Passw0rd!"}).json()
    selected = http.post("/api/v1/auth/select-role", json={"role": SUPERVISOR},
                         headers={"Authorization": f"Bearer {login['access_token']}"}).json()
    actor.headers["Authorization"] = f"Bearer {selected['access_token']}"
    assert actor.post(f"/approvals/{request.json()['id']}/approve", json={"comment": "self"}).status_code == 403
    refreshed = http.post("/api/v1/auth/refresh", headers={"X-Requested-With": "tradesure"}).json()
    assert refreshed["user"]["active_role"] == SUPERVISOR
    actor.headers["Authorization"] = f"Bearer {refreshed['access_token']}"
    assert actor.post(f"/approvals/{request.json()['id']}/approve", json={"comment": "after refresh"}).status_code == 403
    http.post("/api/v1/auth/logout", headers={"X-Requested-With": "tradesure"})
    relogged = http.post("/api/v1/auth/login", json={"email": operator.email,
                                                      "password": "Sample-Passw0rd!"}).json()
    actor.headers["Authorization"] = f"Bearer {relogged['access_token']}"
    assert actor.post(f"/approvals/{request.json()['id']}/approve", json={"comment": "after login"}).status_code == 403
