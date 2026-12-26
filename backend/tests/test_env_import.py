"""Offline import checks with synthetic credentials and a mocked DB session."""

import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.auth.auth_service import get_current_operator
from app.auth.env_import import parse_env_file
from app.auth.secrets_cipher import decrypt_secret_value, encrypt_secret_value
from app.config import get_settings
from app.db.database import get_db_session
from app.db.models import AuditLog, Environment, EnvironmentVariable, Project, User
from app.deployments.deployment_service import build_config_snapshot, build_workload_spec_from_revision
from app.errors import PermanentDeploymentError
from app.main import app


def test_dotenv_preserves_literal_references_and_multiline_values():
    data = b'\xef\xbb\xbf# local\r\nexport Mixed="a=b#c\nline2"\r\nEMPTY=\nREF=${HOME}\n'
    assert parse_env_file(data, 3) == {"Mixed": "a=b#c\nline2", "EMPTY": "", "REF": "${HOME}"}


@pytest.mark.parametrize(
    "data",
    [
        b"X=sample\nX=two",
        b"X=sample\nNO_VALUE",
        b"X='sample",
        b"X=sample\x00",
        b"X=sample\xff",
        b"X=sample\nY=two",
        b"# sample",
        b"bad.key=sample",
    ],
)
def test_invalid_files_do_not_echo_content(data):
    with pytest.raises(PermanentDeploymentError) as exc:
        parse_env_file(data, 1)
    assert "sample" not in str(exc.value)


@pytest.mark.mocked
def test_import_reviews_before_writing_and_rejects_stale_or_cross_environment_changes(monkeypatch):
    actor = User(id=uuid.uuid4(), email="operator")
    project = Project(id=uuid.uuid4(), owner_id=actor.id)
    env = Environment(id=uuid.uuid4(), project_id=project.id, kind="production")
    session = Mock(spec=Session)
    session.get.side_effect = lambda model, _: env if model is Environment else project
    session.scalars.return_value = [EnvironmentVariable(key="Mixed", kind="secret", version=2)]
    monkeypatch.setitem(app.dependency_overrides, get_current_operator, lambda: actor)
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: session)
    client = TestClient(app)
    path = f"/api/v1/environments/{env.id}/variables/import"
    headers = {"Content-Type": "application/octet-stream"}
    data = b"Mixed=sample123\nOTHER=value"
    preview = client.post(path, content=data, headers=headers)
    assert preview.json()["keys"] == [["Mixed", 2], ["OTHER", 0]]
    assert "sample123" not in preview.text
    headers["If-Match"] = preview.json()["revision"]
    assert client.post(path, content=data + b"changed", headers=headers).status_code == 409
    session.scalars.return_value = [EnvironmentVariable(key="Mixed", kind="secret", version=3)]
    assert client.post(path, content=data, headers=headers).status_code == 409
    session.scalars.return_value = [EnvironmentVariable(key="Mixed", kind="secret", version=2)]
    env.kind = "preview"
    assert client.post(path, content=data, headers=headers).status_code == 409
    env.kind = "production"
    project.owner_id = uuid.uuid4()
    assert client.post(path, content=data, headers=headers).status_code == 404
    project.owner_id = actor.id
    session.add.assert_not_called()
    result = client.post(path, content=data, headers=headers)
    assert result.json() == {"saved": 2}
    session.commit.assert_called_once()
    rows = [call.args[0] for call in session.add.call_args_list]
    secrets = [row for row in rows if isinstance(row, EnvironmentVariable)]
    assert [row.version for row in secrets] == [3, 1]
    assert all(row.plain_value is None and row.kind == "secret" for row in secrets)
    assert decrypt_secret_value(secrets[0].encrypted_value) == "sample123"
    assert all("sample123" not in str(row.detail) for row in rows if isinstance(row, AuditLog))


@pytest.mark.mocked
def test_replace_review_includes_deletions_and_empty_values_and_rejects_stale_versions(monkeypatch):
    actor = User(id=uuid.uuid4(), email="operator")
    project = Project(id=uuid.uuid4(), owner_id=actor.id)
    env = Environment(id=uuid.uuid4(), project_id=project.id, kind="production", tombstone=False)
    session = Mock(spec=Session)
    session.get.side_effect = lambda model, _: env if model is Environment else project
    current = [
        EnvironmentVariable(key="KEEP", kind="secret", version=2),
        EnvironmentVariable(key="REMOVE", kind="secret", version=4),
        EnvironmentVariable(key="ALREADY_DELETED", kind="deleted", version=3),
    ]
    session.scalars.return_value = current
    monkeypatch.setitem(app.dependency_overrides, get_current_operator, lambda: actor)
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: session)
    client = TestClient(app)
    path = f"/api/v1/environments/{env.id}/variables/import?replace_all=true"
    content = b"KEEP=private-value\nEMPTY="
    headers = {"Content-Type": "application/octet-stream"}
    review = client.post(path, content=content, headers=headers)
    assert review.status_code == 200
    assert review.json()["keys"] == [["KEEP", 2], ["EMPTY", 0]]
    assert review.json()["removed"] == ["REMOVE"]
    assert review.json()["empty"] == ["EMPTY"]
    assert "private-value" not in review.text

    headers["If-Match"] = review.json()["revision"]
    session.scalars.return_value = [current[0], EnvironmentVariable(key="REMOVE", kind="deleted", version=5), current[2]]
    assert client.post(path, content=content, headers=headers).status_code == 409
    session.add.assert_not_called()
    session.scalars.return_value = current
    saved = client.post(path, content=content, headers=headers)
    assert saved.status_code == 200
    assert saved.json() == {"saved": 2}
    assert "private-value" not in saved.text
    rows = [call.args[0] for call in session.add.call_args_list if isinstance(call.args[0], EnvironmentVariable)]
    assert [(row.key, row.kind, row.version) for row in rows] == [
        ("REMOVE", "deleted", 5), ("KEEP", "secret", 3), ("EMPTY", "secret", 1)
    ]
    assert decrypt_secret_value(rows[-1].encrypted_value) == ""


@pytest.mark.mocked
def test_snapshot_uses_secret_versions_and_preview_has_no_production_secrets():
    project = Project(id=uuid.uuid4(), default_port=8000, ready_path="/readyz", health_path="/healthz")
    production = Environment(id=uuid.uuid4(), project_id=project.id, kind="production")
    preview = Environment(id=uuid.uuid4(), project_id=project.id, kind="preview")
    session = Mock(spec=Session)
    secret = EnvironmentVariable(environment_id=production.id, key="TOKEN", kind="secret", version=7,
                                 encrypted_value=encrypt_secret_value("private-value"))
    deleted = EnvironmentVariable(environment_id=production.id, key="REMOVED", kind="deleted", version=3)
    session.scalars.side_effect = [[secret, deleted], []]
    production_snapshot = build_config_snapshot(session, project, production)
    preview_snapshot = build_config_snapshot(session, project, preview)
    assert production_snapshot["secret_versions"] == {"TOKEN": 7}
    assert preview_snapshot["secret_versions"] == {}
    assert "private-value" not in str(production_snapshot)
    assert "REMOVED" not in str(production_snapshot)

    # Even a copied production snapshot cannot resolve its secret in a preview.
    session.scalars.reset_mock(side_effect=True)
    session.scalars.return_value = []
    copied_revision = SimpleNamespace(config_snapshot=production_snapshot)
    with pytest.raises(PermanentDeploymentError) as exc:
        build_workload_spec_from_revision(session, project, preview, copied_revision, 1, get_settings())
    assert exc.value.code == "SECRET_VERSION_MISSING"
    lookup = session.scalars.call_args.args[0]
    assert preview.id in lookup.compile().params.values()


@pytest.mark.mocked
def test_import_validation_and_preview_rejection_do_not_echo_secret(monkeypatch):
    actor = User(id=uuid.uuid4(), email="operator")
    project = Project(id=uuid.uuid4(), owner_id=actor.id)
    env = Environment(id=uuid.uuid4(), project_id=project.id, kind="production", tombstone=False)
    session = Mock(spec=Session)
    session.get.side_effect = lambda model, _: env if model is Environment else project
    monkeypatch.setitem(app.dependency_overrides, get_current_operator, lambda: actor)
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: session)
    client = TestClient(app)
    path = f"/api/v1/environments/{env.id}/variables/import"
    content = b"TOKEN=private-value\nTOKEN=another-private-value"
    response = client.post(path, content=content, headers={"Content-Type": "application/octet-stream"})
    assert response.status_code == 400
    assert "private-value" not in response.text
    env.kind = "preview"
    response = client.post(path, content=b"TOKEN=private-value", headers={"Content-Type": "application/octet-stream"})
    assert response.status_code == 409
    assert "private-value" not in response.text
    session.add.assert_not_called()
