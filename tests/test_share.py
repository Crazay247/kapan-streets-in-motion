# tests/test_share.py
# `api` comes from tests/conftest.py.
import json
from datetime import datetime, timedelta, timezone

CSRF = {"X-Thesis-Admin": "1"}

def upload(client, name="chapter.pdf", data=b"%PDF-1.7\nx\n"):
    return client.post("/admin/api/upload", params={"name": name},
                       content=data, headers={**CSRF, "Content-Type": "application/pdf"})

def make_share(client, item_ids, days=7, allow_download=False):
    shw = client.post("/admin/api/showcases", headers=CSRF, json={
        "title": "Review", "subtitle": "S", "sections": [
            {"heading": "One", "note": "n", "item_ids": item_ids}]}).json()["showcase"]
    return shw, client.post(f"/admin/api/showcases/{shw['id']}/share", headers=CSRF,
                            json={"days": days, "allow_download": allow_download}).json()

def test_share_page_and_data_are_scoped(api):
    client, _ = api
    inside = upload(client, name="inside.pdf").json()["item"]
    outside = upload(client, name="outside.pdf", data=b"%PDF-1.7\nother\n").json()["item"]
    shw, share = make_share(client, [inside["id"]])
    assert client.get(f"/s/{share['token']}").status_code == 200
    data = client.get(f"/s/{share['token']}/data").json()
    assert [i["id"] for i in data["sections"][0]["items"]] == [inside["id"]]
    assert "key" not in str(data)
    assert client.get(f"/s/{share['token']}/items/{outside['id']}").status_code == 404

def test_expired_and_revoked_tokens_are_404(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw, share = make_share(client, [item["id"]])
    client.post(f"/admin/api/showcases/{shw['id']}/shares/{share['id']}/revoke", headers=CSRF)
    assert client.get(f"/s/{share['token']}").status_code == 404
    assert client.get(f"/s/{share['token']}/data").status_code == 404

def test_share_headers_and_download_gate(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw, share = make_share(client, [item["id"]], allow_download=False)
    page = client.get(f"/s/{share['token']}")
    assert page.headers["x-robots-tag"].startswith("noindex")
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    got = client.get(f"/s/{share['token']}/items/{item['id']}")
    assert got.headers["content-disposition"].startswith("attachment")
    assert client.get(f"/s/{share['token']}/items/{item['id']}",
                      params={"inline": 1}).status_code == 200

def test_views_increment(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw, share = make_share(client, [item["id"]])
    client.get(f"/s/{share['token']}/data")
    client.get(f"/s/{share['token']}/data")
    lib = client.get("/admin/api/library").json()
    views = [s for x in lib["showcases"] for s in x["shares"] if s["id"] == share["id"]][0]["views"]
    assert views == 2


# -- beyond the brief -------------------------------------------------------

def _share_meta(client, share_id):
    for shw in client.get("/admin/api/library").json()["showcases"]:
        for share in shw["shares"]:
            if share["id"] == share_id:
                return share
    raise AssertionError(f"share {share_id} not in the library snapshot")

def test_expired_token_is_404_everywhere(api, monkeypatch):
    client, _ = api
    item = upload(client).json()["item"]
    _shw, share = make_share(client, [item["id"]], days=1)
    import library.service as service
    later = datetime.now(timezone.utc) + timedelta(days=2)
    monkeypatch.setattr(service, "_now", lambda: later)
    assert client.get(f"/s/{share['token']}").status_code == 404
    assert client.get(f"/s/{share['token']}/data").status_code == 404
    assert client.get(f"/s/{share['token']}/items/{item['id']}").status_code == 404

def test_unknown_expired_and_revoked_are_indistinguishable(api, monkeypatch):
    client, _ = api
    item = upload(client).json()["item"]
    _shw, expired = make_share(client, [item["id"]], days=1)
    shw, revoked = make_share(client, [item["id"]], days=7)
    client.post(f"/admin/api/showcases/{shw['id']}/shares/{revoked['id']}/revoke",
                headers=CSRF)
    import library.service as service
    later = datetime.now(timezone.utc) + timedelta(days=2)
    monkeypatch.setattr(service, "_now", lambda: later)
    responses = [client.get(f"/s/{token}") for token in
                 ("not-a-real-token", expired["token"], revoked["token"])]
    assert {r.status_code for r in responses} == {404}
    assert len({r.text for r in responses}) == 1

def test_share_data_never_leaks_storage_internals(api):
    client, _ = api
    item = upload(client).json()["item"]
    _shw, share = make_share(client, [item["id"]])
    response = client.get(f"/s/{share['token']}/data")
    assert response.status_code == 200
    text = json.dumps(response.json())
    assert "key" not in text
    assert "sha256" not in text
    assert "token" not in text
    assert item["sha256"] not in text
    assert "files/" not in text

def test_markdown_items_carry_sanitized_html(api):
    client, _ = api
    item = client.post(
        "/admin/api/upload", params={"name": "notes.md"},
        content=b"# Head\n\n**bold** <script>alert(1)</script>\n",
        headers={**CSRF, "Content-Type": "text/markdown"}).json()["item"]
    _shw, share = make_share(client, [item["id"]])
    entry = client.get(f"/s/{share['token']}/data").json()["sections"][0]["items"][0]
    assert entry["id"] == item["id"]
    assert "<h1>Head</h1>" in entry["html"]
    assert "<strong>bold</strong>" in entry["html"]
    assert "<script>" not in entry["html"] and "alert(1)" not in entry["html"]

def test_item_in_another_showcase_is_404(api):
    client, _ = api
    inside = upload(client, name="inside.pdf").json()["item"]
    other = upload(client, name="other.pdf", data=b"%PDF-1.7\nother\n").json()["item"]
    _shw1, share1 = make_share(client, [inside["id"]])
    _shw2, share2 = make_share(client, [other["id"]])
    assert client.get(f"/s/{share1['token']}/items/{other['id']}").status_code == 404
    assert client.get(f"/s/{share2['token']}/items/{inside['id']}").status_code == 404
    assert client.get(f"/s/{share1['token']}/items/{inside['id']}").status_code == 200

def test_deleted_item_is_skipped_not_an_error(api):
    client, _ = api
    gone = upload(client, name="gone.pdf").json()["item"]
    keep = upload(client, name="keep.pdf", data=b"%PDF-1.7\nkeep\n").json()["item"]
    _shw, share = make_share(client, [gone["id"], keep["id"]])
    assert client.post(f"/admin/api/items/{gone['id']}/delete",
                       headers=CSRF).status_code == 200
    data = client.get(f"/s/{share['token']}/data").json()
    assert [i["id"] for i in data["sections"][0]["items"]] == [keep["id"]]
    assert client.get(f"/s/{share['token']}/items/{gone['id']}").status_code == 404

def test_only_data_loads_count_as_views(api):
    client, _ = api
    item = upload(client).json()["item"]
    _shw, share = make_share(client, [item["id"]])
    client.get(f"/s/{share['token']}")
    client.get(f"/s/{share['token']}/items/{item['id']}")
    assert _share_meta(client, share["id"])["views"] == 0
    client.get(f"/s/{share['token']}/data")
    meta = _share_meta(client, share["id"])
    assert meta["views"] == 1 and meta["last_viewed_at"]

def test_data_carries_showcase_metadata_and_gate(api):
    client, _ = api
    item = upload(client).json()["item"]
    _shw, share = make_share(client, [item["id"]], allow_download=False)
    data = client.get(f"/s/{share['token']}/data").json()
    assert data["title"] == "Review" and data["subtitle"] == "S"
    assert data["allow_download"] is False
    assert data["expires_at"] == share["expires_at"]
    assert data["sections"][0]["heading"] == "One"
    entry = data["sections"][0]["items"][0]
    assert entry["type"] == "paper" and entry["mime"] == "application/pdf"
    assert entry["size"] > 0 and entry["inline_ok"] is True
    assert "html" not in entry

def test_download_gate_never_upgrades_a_request(api):
    client, _ = api
    item = upload(client).json()["item"]
    _shw, share = make_share(client, [item["id"]], allow_download=True)
    got = client.get(f"/s/{share['token']}/items/{item['id']}")
    assert got.headers["content-disposition"].startswith("attachment")
    view = client.get(f"/s/{share['token']}/items/{item['id']}", params={"inline": 1})
    assert view.headers["content-disposition"].startswith("inline")
    assert view.headers["content-type"].startswith("application/pdf")
