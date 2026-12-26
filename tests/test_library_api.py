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


def test_raster_image_thumbnail_is_small_webp_and_cached(api):
    import io

    from PIL import Image

    client, _ = api
    noise = Image.effect_noise((1400, 900), 80).convert("RGB")
    buf = io.BytesIO()
    noise.save(buf, format="PNG")
    original = buf.getvalue()
    item = upload(client, name="figure.png", data=original).json()["item"]
    url = f"/admin/api/items/{item['id']}/file"
    # The original endpoint is untouched (full size, original type, no-store).
    full = client.get(url, params={"inline": 1})
    assert full.status_code == 200 and full.content == original
    assert full.headers["content-type"] == "image/png"
    assert full.headers["cache-control"] == "no-store"
    # thumb=1 answers a small WebP preview that keeps the aspect ratio.
    thumb = client.get(url, params={"inline": 1, "thumb": 1})
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/webp"
    assert int(thumb.headers["content-length"]) == len(thumb.content)
    assert len(thumb.content) < len(original) // 4
    assert "private" in thumb.headers["cache-control"]
    assert "no-store" not in thumb.headers["cache-control"]
    with Image.open(io.BytesIO(thumb.content)) as img:
        assert img.format == "WEBP"
        assert max(img.size) <= 640
        assert img.width > img.height  # 1400x900 stays landscape
        assert abs(img.width / img.height - 1400 / 900) < 0.02
    # A second request is answered from the in-memory cache, byte for byte.
    again = client.get(url, params={"inline": 1, "thumb": 1})
    assert again.status_code == 200 and again.content == thumb.content
    # Range requests never take the thumbnail path.
    ranged = client.get(url, params={"inline": 1, "thumb": 1},
                        headers={"Range": "bytes=0-15"})
    assert ranged.status_code == 206 and ranged.content == original[:16]


def test_thumbnail_flattens_transparency_onto_paper(api):
    import io

    from PIL import Image

    client, _ = api
    buf = io.BytesIO()
    Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(buf, format="PNG")
    item = upload(client, name="clear.png", data=buf.getvalue()).json()["item"]
    res = client.get(f"/admin/api/items/{item['id']}/file",
                     params={"inline": 1, "thumb": 1})
    assert res.status_code == 200 and res.headers["content-type"] == "image/webp"
    with Image.open(io.BytesIO(res.content)) as img:
        assert img.mode == "RGB"  # flattened, no alpha channel left
        pixel = img.convert("RGB").getpixel((10, 10))
        assert all(abs(pixel[i] - (241, 239, 234)[i]) <= 2 for i in range(3))


def test_thumbnail_flag_falls_back_for_undecodable_and_non_raster(api):
    client, _ = api
    # A .png whose bytes are not an image is served unchanged, never a 500.
    broken = b"\x89PNG\r\n\x1a\n" + b"not really a png" * 40
    item = upload(client, name="broken.png", data=broken).json()["item"]
    url = f"/admin/api/items/{item['id']}/file"
    res = client.get(url, params={"inline": 1, "thumb": 1})
    assert res.status_code == 200
    assert res.content == broken
    assert res.headers["content-type"] == "image/png"
    assert res.headers["cache-control"] == "no-store"
    # PDFs stay PDFs even if thumb=1 is passed.
    pdf = b"%PDF-1.7\n" + b"x" * 100
    doc = upload(client, data=pdf).json()["item"]
    got = client.get(f"/admin/api/items/{doc['id']}/file",
                     params={"inline": 1, "thumb": 1})
    assert got.status_code == 200 and got.content == pdf
    assert got.headers["content-type"] == "application/pdf"
    # thumb=1 without inline stays a plain attachment download.
    attachment = client.get(url, params={"thumb": 1})
    assert attachment.headers["content-disposition"].startswith("attachment")
    assert attachment.content == broken
    # Active content is still refused inline, thumb or not.
    evil = upload(client, name="evil.html", data=b"<script>alert(1)</script>").json()["item"]
    assert client.get(f"/admin/api/items/{evil['id']}/file",
                      params={"inline": 1, "thumb": 1}).status_code == 400


def test_thumbnail_cache_is_bounded_and_lru():
    from website.library import api as library_api

    cache = library_api._ThumbCache(max_entries=2, max_bytes=10)
    cache.put("a", b"12345")
    cache.put("b", b"67890")
    assert cache.get("a") == b"12345"  # a is now most recently used
    cache.put("c", b"abc")  # evicts b, not a
    assert cache.get("b") is None
    assert cache.get("a") == b"12345" and cache.get("c") == b"abc"
    # A value larger than the whole budget is refused, leaving the cache intact.
    cache.put("huge", b"x" * 11)
    assert cache.get("huge") is None
    assert cache.get("a") == b"12345"
    # Byte budget evicts the oldest entries once exceeded.
    byte_cache = library_api._ThumbCache(max_entries=10, max_bytes=6)
    byte_cache.put("one", b"1234")
    byte_cache.put("two", b"5678")
    assert byte_cache.get("one") is None and byte_cache.get("two") == b"5678"
    byte_cache.clear()
    assert byte_cache.get("two") is None
