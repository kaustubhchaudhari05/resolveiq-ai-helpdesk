"""Knowledge document endpoints: upload validation, visibility, permissions,
tenant isolation and audit (test database).

Setup per test: Acme (alice ORG_ADMIN, sam SUPPORT_AGENT, emma EMPLOYEE) and
Globex (oscar ORG_ADMIN); see api_helpers.
"""

from typing import Any

import pytest
from httpx import Response

from app.modules.knowledge.extraction import MAX_FILE_BYTES
from tests.integration.api_helpers import Api, error_code
from tests.pdf_helpers import text_pdf

pytestmark = pytest.mark.integration

DOCS = "/knowledge/documents"
VPN_GUIDE = b"How to reset the VPN token\n\nOpen the self-service portal."


def upload(
    api: Api,
    user: str,
    org: str,
    filename: str = "vpn-guide.txt",
    data: bytes = VPN_GUIDE,
    **fields: str,
) -> Response:
    return api.call(
        "POST", DOCS, user, org, files={"file": (filename, data, "text/plain")}, data=fields
    )


def uploaded(api: Api, user: str = "alice", **kwargs: Any) -> dict[str, Any]:
    response = upload(api, user, api.acme, **kwargs)
    assert response.status_code == 201, response.text
    return dict(response.json())


def knowledge_events(api: Api) -> list[dict[str, Any]]:
    response = api.call(
        "GET",
        "/organization/audit-events",
        "alice",
        api.acme,
        params={"targetType": "knowledge_document"},
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


# --- upload --------------------------------------------------------------------


def test_upload_text_document(api: Api) -> None:
    document = uploaded(api)
    assert set(document) == {
        "id",
        "title",
        "filename",
        "contentType",
        "sizeBytes",
        "charCount",
        "pageCount",
        "visibility",
        "uploadedBy",
        "createdAt",
        "updatedAt",
        "indexStatus",
        "indexErrorCode",
        "chunkCount",
        "text",
    }
    assert document["title"] == "vpn-guide"
    assert document["filename"] == "vpn-guide.txt"
    assert document["contentType"] == "text/plain"
    assert document["sizeBytes"] == len(VPN_GUIDE)
    assert document["charCount"] == len(document["text"])
    assert document["pageCount"] is None
    assert document["visibility"] == "STAFF"  # the safe default
    assert document["uploadedBy"]["username"] == "alice"
    assert document["text"] == VPN_GUIDE.decode()


def test_upload_with_title_and_visibility(api: Api) -> None:
    document = uploaded(api, "sam", title="  VPN help  ", visibility="EVERYONE")
    assert (document["title"], document["visibility"]) == ("VPN help", "EVERYONE")
    assert document["uploadedBy"]["username"] == "sam"


def test_blank_title_uses_file_name(api: Api) -> None:
    assert uploaded(api, title="   ")["title"] == "vpn-guide"


def test_upload_pdf(api: Api) -> None:
    document = uploaded(api, filename="printer.pdf", data=text_pdf("Printer", "Toner"))
    assert document["contentType"] == "application/pdf"
    assert document["pageCount"] == 2
    assert document["text"] == "Printer\n\nToner"


def test_client_content_type_is_ignored(api: Api) -> None:
    response = api.call(
        "POST",
        DOCS,
        "alice",
        api.acme,
        files={"file": ("notes.md", b"# Notes", "application/pdf")},
    )
    assert response.status_code == 201
    assert response.json()["contentType"] == "text/markdown"


@pytest.mark.parametrize("user", ["emma", "oscar", "nobody"])
def test_only_staff_of_the_organization_upload(api: Api, user: str) -> None:
    assert upload(api, user, api.acme).status_code == 403


def test_duplicate_file_in_same_organization(api: Api) -> None:
    first = uploaded(api)
    response = upload(api, "sam", api.acme, filename="copy.txt", title="Copy")
    assert (response.status_code, error_code(response)) == (409, "DOCUMENT_DUPLICATE")
    assert response.json()["error"]["details"] == {"documentId": first["id"]}


def test_same_file_in_another_organization(api: Api) -> None:
    uploaded(api)
    assert upload(api, "oscar", api.globex).status_code == 201


@pytest.mark.parametrize(
    ("filename", "data", "status", "code"),
    [
        ("setup.exe", b"MZ", 415, "UNSUPPORTED_FILE_TYPE"),
        ("report.docx", b"PK", 415, "UNSUPPORTED_FILE_TYPE"),
        ("fake.pdf", b"not a pdf", 415, "UNSUPPORTED_FILE_TYPE"),
        ("latin.txt", "caf\u00e9".encode("latin-1"), 415, "UNSUPPORTED_FILE_TYPE"),
        ("empty.txt", b"", 422, "DOCUMENT_EMPTY"),
        ("scan.pdf", text_pdf(""), 422, "DOCUMENT_EMPTY"),
        ("broken.pdf", b"%PDF-1.4 garbage", 422, "TEXT_EXTRACTION_FAILED"),
    ],
)
def test_rejected_files(api: Api, filename: str, data: bytes, status: int, code: str) -> None:
    response = upload(api, "alice", api.acme, filename=filename, data=data)
    assert (response.status_code, error_code(response)) == (status, code)


def test_file_too_large(api: Api) -> None:
    response = upload(api, "alice", api.acme, data=b"x" * (MAX_FILE_BYTES + 1))
    assert (response.status_code, error_code(response)) == (413, "FILE_TOO_LARGE")


def test_upload_needs_content_length(api: Api) -> None:
    body = (
        b"--b\r\nContent-Disposition: form-data; name=file; filename=a.txt\r\n\r\nhi\r\n--b--\r\n"
    )
    response = api.call(
        "POST",
        DOCS,
        "alice",
        api.acme,
        content=iter([body]),  # streamed: chunked, no Content-Length
        headers={"Content-Type": "multipart/form-data; boundary=b"},
    )
    assert (response.status_code, error_code(response)) == (411, "LENGTH_REQUIRED")


def test_oversized_request_refused_before_reading(api: Api) -> None:
    response = api.call(
        "POST",
        DOCS,
        "alice",
        api.acme,
        content=b"",
        headers={"Content-Type": "multipart/form-data; boundary=b", "Content-Length": "99999999"},
    )
    assert (response.status_code, error_code(response)) == (413, "FILE_TOO_LARGE")


@pytest.mark.parametrize(
    ("fields", "field"),
    [
        ({"visibility": "PUBLIC"}, "body.visibility"),
        ({"title": "x" * 201}, "body.title"),
        ({"owner": "me"}, "body.owner"),
    ],
)
def test_invalid_form_fields(api: Api, fields: dict[str, str], field: str) -> None:
    response = api.call(
        "POST", DOCS, "alice", api.acme, files={"file": ("a.txt", b"a", "text/plain")}, data=fields
    )
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")
    assert [f["field"] for f in response.json()["error"]["details"]["fields"]] == [field]


def test_file_is_required(api: Api) -> None:
    response = api.call("POST", DOCS, "alice", api.acme, data={"title": "No file"})
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


def test_only_one_file(api: Api) -> None:
    response = api.call(
        "POST",
        DOCS,
        "alice",
        api.acme,
        files=[("file", ("a.txt", b"a", "text/plain")), ("file", ("b.txt", b"b", "text/plain"))],
    )
    assert response.status_code == 400


# --- reading and visibility ----------------------------------------------------


def test_staff_see_all_employees_see_everyone_documents(api: Api) -> None:
    staff_only = uploaded(api, title="Admin runbook")
    shared = uploaded(api, data=b"Printer FAQ", title="Printer FAQ", visibility="EVERYONE")

    for user in ("alice", "sam"):
        page = api.call("GET", DOCS, user, api.acme).json()
        assert [d["id"] for d in page["items"]] == [shared["id"], staff_only["id"]]
        assert page["total"] == 2
        assert "text" not in page["items"][0]
        assert api.call("GET", f"{DOCS}/{staff_only['id']}", user, api.acme).status_code == 200

    page = api.call("GET", DOCS, "emma", api.acme).json()
    assert ([d["id"] for d in page["items"]], page["total"]) == ([shared["id"]], 1)
    assert api.call("GET", f"{DOCS}/{shared['id']}", "emma", api.acme).json()["text"] == (
        "Printer FAQ"
    )
    hidden = api.call("GET", f"{DOCS}/{staff_only['id']}", "emma", api.acme)
    assert (hidden.status_code, error_code(hidden)) == (404, "KNOWLEDGE_DOCUMENT_NOT_FOUND")


def test_pagination(api: Api) -> None:
    for index in range(3):
        uploaded(api, data=f"doc {index}".encode(), title=f"Doc {index}")
    page = api.call("GET", DOCS, "alice", api.acme, params={"page": 2, "pageSize": 2}).json()
    assert ([d["title"] for d in page["items"]], page["total"]) == (["Doc 0"], 3)
    assert (page["page"], page["pageSize"]) == (2, 2)


@pytest.mark.parametrize("params", [{"page": 0}, {"pageSize": 101}])
def test_invalid_paging(api: Api, params: dict[str, int]) -> None:
    assert api.call("GET", DOCS, "alice", api.acme, params=params).status_code == 422


def test_unknown_document(api: Api) -> None:
    missing = "00000000-0000-0000-0000-0000000000ff"
    for method in ("GET", "DELETE"):
        response = api.call(method, f"{DOCS}/{missing}", "alice", api.acme)
        assert (response.status_code, error_code(response)) == (404, "KNOWLEDGE_DOCUMENT_NOT_FOUND")
    assert api.call("GET", f"{DOCS}/not-a-uuid", "alice", api.acme).status_code == 422


def test_cross_tenant_isolation(api: Api) -> None:
    document = uploaded(api, visibility="EVERYONE")
    path = f"{DOCS}/{document['id']}"
    # Oscar (Globex admin) cannot use the Acme header ...
    assert api.call("GET", DOCS, "oscar", api.acme).status_code == 403
    # ... and in Globex the Acme document does not exist.
    assert api.call("GET", DOCS, "oscar", api.globex).json()["total"] == 0
    for method, kwargs in (
        ("GET", {}),
        ("PATCH", {"json": {"title": "Mine"}}),
        ("DELETE", {}),
    ):
        response = api.call(method, path, "oscar", api.globex, **kwargs)
        assert response.status_code == 404, method
    assert api.call("GET", path, "alice", api.acme).json()["title"] == "vpn-guide"


# --- editing and deleting ------------------------------------------------------


def test_update_title_and_visibility(api: Api) -> None:
    document = uploaded(api)
    response = api.call(
        "PATCH",
        f"{DOCS}/{document['id']}",
        "sam",
        api.acme,
        json={"title": " VPN reset ", "visibility": "EVERYONE"},
    )
    assert response.status_code == 200, response.text
    assert (response.json()["title"], response.json()["visibility"]) == ("VPN reset", "EVERYONE")
    assert api.call("GET", DOCS, "emma", api.acme).json()["total"] == 1


@pytest.mark.parametrize(
    "body",
    [
        {"title": ""},
        {"title": "x" * 201},
        {"title": None},
        {"visibility": None},
        {"visibility": "PUBLIC"},
        {"text": "replaced"},
    ],
)
def test_invalid_updates(api: Api, body: dict[str, Any]) -> None:
    document = uploaded(api)
    response = api.call("PATCH", f"{DOCS}/{document['id']}", "alice", api.acme, json=body)
    assert (response.status_code, error_code(response)) == (422, "VALIDATION_ERROR")


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_employees_cannot_change_documents(api: Api, method: str) -> None:
    document = uploaded(api, visibility="EVERYONE")
    response = api.call(
        method, f"{DOCS}/{document['id']}", "emma", api.acme, json={"title": "Mine"}
    )
    assert response.status_code == 403


def test_delete_document(api: Api) -> None:
    document = uploaded(api)
    path = f"{DOCS}/{document['id']}"
    assert api.call("DELETE", path, "sam", api.acme).status_code == 204
    assert api.call("GET", path, "alice", api.acme).status_code == 404
    assert api.call("GET", DOCS, "alice", api.acme).json()["total"] == 0
    # The same file may be uploaded again after deletion.
    assert upload(api, "alice", api.acme).status_code == 201


# --- audit ---------------------------------------------------------------------


def test_changes_are_audited_without_text(api: Api) -> None:
    document = uploaded(api)
    path = f"{DOCS}/{document['id']}"
    api.call("PATCH", path, "alice", api.acme, json={"title": "vpn-guide"})  # no change
    api.call("PATCH", path, "sam", api.acme, json={"visibility": "EVERYONE"})
    api.call("DELETE", path, "alice", api.acme)

    events = knowledge_events(api)
    assert [(e["action"], e["actor"]["username"]) for e in events] == [
        ("knowledge_document.deleted", "alice"),
        ("knowledge_document.updated", "sam"),
        ("knowledge_document.uploaded", "alice"),
    ]
    assert all(e["targetId"] == document["id"] for e in events)
    deleted, updated, created = (e["changes"] for e in events)
    assert updated == {"visibility": {"from": "STAFF", "to": "EVERYONE"}}
    assert created["sha256"] == deleted["sha256"]
    assert set(created) == {
        "title",
        "filename",
        "contentType",
        "sizeBytes",
        "sha256",
        "visibility",
    }
    assert "VPN token" not in str(events)


def test_rejected_upload_is_not_audited(api: Api) -> None:
    upload(api, "alice", api.acme, filename="a.exe")
    assert knowledge_events(api) == []
