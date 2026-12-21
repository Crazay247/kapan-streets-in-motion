# tests/test_library_showcase_api.py
# `api` comes from tests/conftest.py.
import json
from datetime import datetime

CSRF = {"X-Thesis-Admin": "1"}

def upload(client, name="chapter.pdf", data=b"%PDF-1.7\nx\n"):
    return client.post("/admin/api/upload", params={"name": name},
                       content=data, headers={**CSRF, "Content-Type": "application/pdf"})

def test_thesis_round_trip(api):
    client, _ = api
    saved = client.post("/admin/api/thesis", headers=CSRF, json={
        "title": "Kapan", "overview_md": "# Hi",
        "chapters": [{"title": "Introduction", "status": "drafting", "notes": "", "item_ids": []}]})
    assert saved.status_code == 200
    assert saved.json()["thesis"]["chapters"][0]["title"] == "Introduction"
    assert client.get("/admin/api/thesis").json()["thesis"]["title"] == "Kapan"

def test_showcase_share_returns_token_once_and_revokes(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw = client.post("/admin/api/showcases", headers=CSRF, json={
        "title": "Review", "subtitle": "",
        "sections": [{"heading": "Study area", "note": "", "item_ids": [item["id"]]}]}).json()["showcase"]
    share = client.post(f"/admin/api/showcases/{shw['id']}/share", headers=CSRF,
                        json={"days": 7, "allow_download": False}).json()
    assert share["token"] and share["url"].startswith("/s/")
    lib = client.get("/admin/api/library").json()
    assert share["token"] not in str(lib)
    assert client.post(f"/admin/api/showcases/{shw['id']}/shares/{share['id']}/revoke",
                       headers=CSRF).status_code == 200

def test_charts_endpoint_returns_three_payloads(api):
    client, _ = api
    payload = client.get("/admin/api/charts").json()["charts"]
    assert [c["id"] for c in payload] == ["scenario", "unlit", "quake"]
    assert all(c["available"] is False for c in payload)


# -- beyond the brief -------------------------------------------------------

def _share_meta(client, share_id):
    for shw in client.get("/admin/api/library").json()["showcases"]:
        for share in shw["shares"]:
            if share["id"] == share_id:
                return share
    raise AssertionError(f"share {share_id} not in the library snapshot")

def _delta_days(meta):
    start = datetime.fromisoformat(meta["created_at"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(meta["expires_at"].replace("Z", "+00:00"))
    return (end - start).total_seconds() / 86400

def test_thesis_get_returns_the_seeded_default_before_any_save(api):
    client, _ = api
    thesis = client.get("/admin/api/thesis").json()["thesis"]
    assert thesis["title"] == "Kapan Agents Based Modelling"
    assert thesis["chapters"] == [] and thesis["pinned"] == []

def test_thesis_save_passes_only_present_keys(api):
    client, _ = api
    client.post("/admin/api/thesis", headers=CSRF,
                json={"title": "First", "overview_md": "one"})
    thesis = client.post("/admin/api/thesis", headers=CSRF,
                         json={"title": "Second", "unknown": "ignored"}).json()["thesis"]
    assert thesis["title"] == "Second"
    assert thesis["overview_md"] == "one"  # untouched by the second patch
    assert "unknown" not in thesis

def test_thesis_rejects_a_non_object_body_and_bad_chapters(api):
    client, _ = api
    assert client.post("/admin/api/thesis", headers=CSRF, json=[1, 2]).status_code == 400
    assert client.post("/admin/api/thesis", headers=CSRF,
                       json={"chapters": "nope"}).status_code == 400

def test_showcase_rejects_unknown_item_ids(api):
    client, _ = api
    res = client.post("/admin/api/showcases", headers=CSRF, json={
        "title": "Bad", "sections": [{"heading": "x", "item_ids": ["itm_missing"]}]})
    assert res.status_code == 400
    assert "itm_missing" in res.json()["detail"]
    assert client.get("/admin/api/library").json()["showcases"] == []

def test_showcase_updates_by_id(api):
    client, _ = api
    shw = client.post("/admin/api/showcases", headers=CSRF,
                      json={"title": "Old"}).json()["showcase"]
    updated = client.post("/admin/api/showcases", headers=CSRF,
                          json={"id": shw["id"], "title": "New", "subtitle": "sub"}).json()["showcase"]
    assert updated["id"] == shw["id"]
    assert updated["title"] == "New" and updated["subtitle"] == "sub"
    assert client.post("/admin/api/showcases", headers=CSRF,
                       json={"id": "shw_missing", "title": "x"}).status_code == 404

def test_showcase_delete(api):
    client, _ = api
    shw = client.post("/admin/api/showcases", headers=CSRF,
                      json={"title": "Gone"}).json()["showcase"]
    assert client.post(f"/admin/api/showcases/{shw['id']}/delete",
                       headers=CSRF).status_code == 200
    assert client.get("/admin/api/library").json()["showcases"] == []
    assert client.post(f"/admin/api/showcases/{shw['id']}/delete",
                       headers=CSRF).status_code == 404

def test_share_days_are_clamped_to_one_to_ninety(api):
    client, _ = api
    shw = client.post("/admin/api/showcases", headers=CSRF,
                      json={"title": "Clamp"}).json()["showcase"]
    base = f"/admin/api/showcases/{shw['id']}/share"
    short = client.post(base, headers=CSRF, json={"days": 0}).json()
    long = client.post(base, headers=CSRF, json={"days": 1000}).json()
    default = client.post(base, headers=CSRF).json()
    assert _delta_days(_share_meta(client, short["id"])) == 1
    assert _delta_days(_share_meta(client, long["id"])) == 90
    assert _delta_days(_share_meta(client, default["id"])) == 14

def test_share_rejects_bad_days_and_unknown_showcase(api):
    client, _ = api
    shw = client.post("/admin/api/showcases", headers=CSRF,
                      json={"title": "Days"}).json()["showcase"]
    assert client.post(f"/admin/api/showcases/{shw['id']}/share", headers=CSRF,
                       json={"days": "soon"}).status_code == 400
    assert client.post("/admin/api/showcases/shw_missing/share", headers=CSRF,
                       json={}).status_code == 404

def test_share_token_is_only_stored_hashed(api):
    client, _ = api
    shw = client.post("/admin/api/showcases", headers=CSRF,
                      json={"title": "Hashed"}).json()["showcase"]
    token = client.post(f"/admin/api/showcases/{shw['id']}/share",
                        headers=CSRF, json={}).json()["token"]
    raw = json.dumps(client.get("/admin/api/library").json())
    assert token not in raw and "token_sha256" not in raw

def test_revoke_marks_the_share_and_unknown_share_is_404(api):
    client, _ = api
    shw = client.post("/admin/api/showcases", headers=CSRF,
                      json={"title": "Revoke"}).json()["showcase"]
    share = client.post(f"/admin/api/showcases/{shw['id']}/share",
                        headers=CSRF, json={}).json()
    assert _share_meta(client, share["id"])["revoked_at"] is None
    assert client.post(f"/admin/api/showcases/{shw['id']}/shares/{share['id']}/revoke",
                       headers=CSRF).status_code == 200
    assert _share_meta(client, share["id"])["revoked_at"] is not None
    assert client.post(f"/admin/api/showcases/{shw['id']}/shares/shr_missing/revoke",
                       headers=CSRF).status_code == 404

def test_every_route_requires_a_session_and_mutations_the_csrf_header(api):
    client, _ = api
    assert client.post("/admin/api/thesis", json={"title": "x"}).status_code == 403
    assert client.post("/admin/api/showcases", json={"title": "x"}).status_code == 403
    client.cookies.clear()
    assert client.get("/admin/api/thesis").status_code == 401
    assert client.get("/admin/api/charts").status_code == 401
    assert client.post("/admin/api/showcases", headers=CSRF,
                       json={"title": "x"}).status_code == 401
