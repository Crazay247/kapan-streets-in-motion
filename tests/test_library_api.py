# tests/test_library_api.py
# `api` comes from tests/conftest.py.
CSRF = {"X-Thesis-Admin": "1"}

def upload(client, name="chapter 3.pdf", data=b"%PDF-1.7\nx\n", collection="col_reports"):
    return client.post("/admin/api/upload", params={"name": name, "collection": collection},
                       content=data, headers={**CSRF, "Content-Type": "application/pdf"})

def test_upload_list_and_delete(api):
    client, _ = api
    res = upload(client)
    assert res.status_code == 200
    item = res.json()["item"]
    library = client.get("/admin/api/library").json()
    assert [i["id"] for i in library["items"]] == [item["id"]]
    assert "key" not in library["items"][0]
    assert client.post(f"/admin/api/items/{item['id']}/delete", headers=CSRF).status_code == 200
    assert client.get("/admin/api/library").json()["items"] == []

def test_pdf_streams_inline_and_with_range(api):
    client, _ = api
    pdf = b"%PDF-1.7\n" + b"x" * 100
    item = upload(client, data=pdf).json()["item"]
    url = f"/admin/api/items/{item['id']}/file"
    full = client.get(url, params={"inline": 1})
    assert full.status_code == 200 and full.content == pdf
    assert full.headers["content-type"] == "application/pdf"
    part = client.get(url, headers={"Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"%PDF"
    assert part.headers["content-range"] == f"bytes 0-3/{len(pdf)}"
    assert client.get(url, headers={"Range": "bytes=999999-"}).status_code == 416

def test_html_upload_can_never_run_inline(api):
    client, _ = api
    item = upload(client, name="evil.html", data=b"<script>alert(1)</script>").json()["item"]
    url = f"/admin/api/items/{item['id']}/file"
    assert client.get(url, params={"inline": 1}).status_code == 400
    got = client.get(url)
    assert got.headers["content-type"].startswith("application/octet-stream")
    assert got.headers["content-disposition"].startswith("attachment")

def test_non_ascii_filename_header(api):
    client, _ = api
    item = upload(client, name="अध्याय ३.pdf").json()["item"]
    got = client.get(f"/admin/api/items/{item['id']}/file")
    assert "filename*=UTF-8''" in got.headers["content-disposition"]

def test_duplicate_bytes_are_refused_by_hash(api):
    client, _ = api
    first = upload(client).json()["item"]
    res = upload(client, name="renamed.pdf")
    assert res.status_code == 409
    assert first["title"] in res.json()["detail"]

def test_upload_cap_leaves_no_entry(api, monkeypatch):
    client, _ = api
    monkeypatch.setenv("THESIS_ADMIN_MAX_UPLOAD_MB", "0.001")
    assert upload(client, data=b"x" * 4096).status_code == 413
    assert client.get("/admin/api/library").json()["items"] == []

def test_mutations_require_csrf(api):
    client, _ = api
    assert client.post("/admin/api/upload", params={"name": "a.pdf"},
                       content=b"%PDF-1.7").status_code == 403

def test_collections_and_csv_preview(api):
    client, _ = api
    col = client.post("/admin/api/collections", json={"name": "Reading"}, headers=CSRF).json()["collection"]
    item = client.post("/admin/api/upload", params={"name": "t.csv", "collection": col["id"]},
                       content=b"a,b\n1,2\n3,4\n", headers=CSRF).json()["item"]
    preview = client.get(f"/admin/api/items/{item['id']}/csv").json()
    assert preview["columns"] == ["a", "b"] and preview["rows"][0] == ["1", "2"]
    assert preview["total_rows"] == 2
