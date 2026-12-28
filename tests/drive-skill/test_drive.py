"""DriveClient behaviour against an in-memory fake Drive."""

import json

import pytest
from drive_skill.drive import DriveClient
from fake_drive import FakeDownloader, FakeDrive


class CountingLimiter:
    count = 0

    def acquire(self):
        self.count += 1


@pytest.fixture
def fake():
    return FakeDrive(page_size=2)  # small pages exercise pagination


@pytest.fixture
def root(fake):
    return fake.add("hermes-artifacts", fake.add("edward", "root", folder=True), folder=True)


@pytest.fixture
def wk_a(fake, root):
    return fake.add("wk-a", root, folder=True)


@pytest.fixture
def root_map(tmp_path, root):
    p = tmp_path / "map.json"
    p.write_text(json.dumps({"root": root, "exports": "retired-zone-id"}))
    return str(p)


@pytest.fixture
def limiter():
    return CountingLimiter()


@pytest.fixture
def client(fake, root_map, limiter):
    return DriveClient(service=fake, root_map_path=root_map, limiter=limiter, downloader=FakeDownloader(fake))


def write(tmp_path, name, data=b"hello"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


# ---- upload ----

def test_upload_puts_file_directly_in_a_new_project(client, fake, root, tmp_path):
    result = client.upload(write(tmp_path, "report.md", b"# r"), "wk-new")
    assert fake.find("wk-new", "report.md", parent=root) == result["id"]
    assert fake.content[result["id"]] == b"# r"
    assert result["webViewLink"].startswith("https://")


def test_upload_allows_project_defined_subdirectories(client, fake, root, tmp_path):
    result = client.upload(write(tmp_path, "f.png", b"P"), "wk-a/anything/2026-11")
    assert fake.find("wk-a", "anything", "2026-11", "f.png", parent=root) == result["id"]
    assert fake.uploads[-1] == {"resumable": False, "mimetype": "image/png",
                                "chunksize": fake.uploads[-1]["chunksize"]}


def test_upload_to_the_root_is_refused(client, tmp_path):
    for path in ("", "/", "hermes-artifacts/"):
        with pytest.raises(PermissionError, match="<project>"):
            client.upload(write(tmp_path, "x.md"), path)


def test_upload_dest_naming_the_file_is_refused(client, fake, root, tmp_path):
    """`upload report.md wk-a/report.md` must not create a folder called report.md."""
    with pytest.raises(ValueError, match="--filename"):
        client.upload(write(tmp_path, "report.md"), "wk-a/report.md")
    assert fake.find("wk-a", "report.md", parent=root) is None


def test_upload_file_named_like_its_project(client, fake, root, tmp_path):
    client.upload(write(tmp_path, "wk-a"), "wk-a")
    assert fake.find("wk-a", "wk-a", parent=root)


def test_upload_large_file_is_resumable_and_chunked(client, fake, tmp_path):
    client.SIMPLE_UPLOAD_LIMIT = 4
    result = client.upload(write(tmp_path, "model.pt", b"0123456789"), "wk-a")
    assert fake.content[result["id"]] == b"0123456789"
    assert fake.uploads[-1]["resumable"] is True
    assert any(kind == "create.chunk" for kind, _ in fake.calls)


def test_upload_chunk_size_grows_for_very_large_files(client):
    assert client._chunk_size(50 * 1024**2) == 8 * 1024**2
    assert client._chunk_size(600 * 1024**2) == 32 * 1024**2


def test_upload_same_name_replaces_content(client, fake, tmp_path):
    client.upload(write(tmp_path, "it's.json", b"v1"), "wk-a")
    client.upload(write(tmp_path, "it's.json", b"v2+"), "wk-a")
    hits = [i for i, v in fake.live().items() if v["name"] == "it's.json"]
    assert len(hits) == 1
    assert fake.content[hits[0]] == b"v2+"


def test_upload_missing_local_file(client):
    with pytest.raises(FileNotFoundError, match="Local file not found"):
        client.upload("/nonexistent/file.txt", "wk-a")


def test_upload_filename_override(client, fake, root, tmp_path):
    client.upload(write(tmp_path, "x.txt"), "wk-a", filename="y.txt")
    assert fake.find("wk-a", "y.txt", parent=root)


def test_non_critical_upload_skipped_when_quota_low(client, fake, root, tmp_path):
    fake.quota = {"limit": "1000", "usage": "950"}
    assert client.upload(write(tmp_path, "x"), "wk-a", non_critical=True)["skipped"] is True
    assert fake.find("wk-a", "x", parent=root) is None
    assert "id" in client.upload(write(tmp_path, "x"), "wk-a")


# ---- write verification: Drive has answered 200 without changing state ----

def lying(fake, monkeypatch, method, **changes):
    """Make `method` answer 200 while the stored item ends up different."""
    real = getattr(fake, method)

    def wrapper(**kw):
        req = real(**kw)
        run = req._fn

        def lie():
            out = run()
            fake.items[out["id"]].update(changes)
            return out
        req._fn = lie
        return req
    monkeypatch.setattr(fake, method, wrapper)


@pytest.mark.parametrize("changes", [{"size": "0"}, {"parents": ["elsewhere"]}, {"name": "Untitled"},
                                     {"trashed": True}])
def test_upload_that_did_not_land_raises(client, fake, wk_a, monkeypatch, tmp_path, changes):
    lying(fake, monkeypatch, "create", **changes)
    with pytest.raises(OSError, match="verif"):
        client.upload(write(tmp_path, "a.md"), "wk-a")


def test_mkdir_that_did_not_land_raises(client, fake, wk_a, monkeypatch):
    lying(fake, monkeypatch, "create", parents=["elsewhere"])
    with pytest.raises(OSError, match="verif"):
        client.mkdir("wk-a/x")


def test_delete_that_did_not_land_raises(client, fake, wk_a, monkeypatch):
    fake.add("a.md", wk_a)
    lying(fake, monkeypatch, "update", trashed=False)
    with pytest.raises(OSError, match="verif"):
        client.delete("wk-a/a.md")


def test_move_that_did_not_land_raises(client, fake, wk_a, monkeypatch):
    fake.add("a.md", wk_a)
    lying(fake, monkeypatch, "update", parents=[wk_a])
    with pytest.raises(OSError, match="verif"):
        client.move("wk-a/a.md", "wk-b")


# ---- root liveness ----

def test_trashed_root_fails_closed(client, fake, root, tmp_path):
    fake.items[root]["trashed"] = True
    with pytest.raises(ValueError, match="trash"):
        client.upload(write(tmp_path, "x.md"), "wk-a")


def test_invisible_root_fails_closed(client, fake, root, monkeypatch):
    from googleapiclient.errors import HttpError

    class Resp:
        status = 404
        reason = "Not Found"

    def get(**kw):
        raise HttpError(Resp(), b"{}")
    monkeypatch.setattr(fake, "get", get)
    with pytest.raises(ValueError, match=root):
        client.list()


# ---- list / download ----

def test_list_without_a_path_lists_projects(client, fake, root, wk_a):
    fake.add("number-counter", root, folder=True)
    assert sorted(f["name"] for f in client.list()) == ["number-counter", "wk-a"]


def test_list_project_paginates(client, fake, wk_a):
    for i in range(5):
        fake.add(f"f{i}", wk_a)
    assert sorted(f["name"] for f in client.list("wk-a")) == [f"f{i}" for i in range(5)]


def test_list_recursive_includes_relative_paths(client, fake, wk_a):
    fake.add("m.pt", fake.add("run-1", wk_a, folder=True))
    assert sorted(f["path"] for f in client.list("wk-a", recursive=True)) == ["run-1", "run-1/m.pt"]


def test_download_file_and_folder(client, fake, wk_a, tmp_path):
    sub = fake.add("shards", wk_a, folder=True)
    for i in range(3):  # > page_size
        fake.add(f"s{i}", sub, data=b"1")
    fake.add("c.json", wk_a, data=b"{}")
    out = client.download("wk-a/c.json", dest=str(tmp_path / "d"))
    assert out == tmp_path / "d" / "c.json" and out.read_bytes() == b"{}"
    out = client.download("wk-a", dest=str(tmp_path))
    assert sorted(p.name for p in (out / "shards").iterdir()) == ["s0", "s1", "s2"]


def test_download_refuses_the_whole_root_and_missing_files(client, wk_a, tmp_path):
    with pytest.raises(PermissionError, match="<project>"):
        client.download("", dest=str(tmp_path))
    with pytest.raises(FileNotFoundError, match="nope"):
        client.download("wk-a/nope", dest=str(tmp_path))


# ---- mkdir / delete ----

def test_mkdir_nested_is_idempotent(client, fake, root):
    a = client.mkdir("wk-new/x/y")
    assert client.mkdir("wk-new/x/y")["id"] == a["id"] == fake.find("wk-new", "x", "y", parent=root)


def test_delete_trashes_a_file(client, fake, wk_a):
    fid = fake.add("old.txt", wk_a)
    client.delete("wk-a/old.txt")
    assert fake.items[fid]["trashed"] is True


def test_delete_nonempty_folder_requires_recursive(client, fake, wk_a):
    sub = fake.add("run-1", wk_a, folder=True)
    fake.add("m.pt", sub)
    with pytest.raises(OSError, match="not empty"):
        client.delete("wk-a/run-1")
    client.delete("wk-a/run-1", recursive=True)
    assert fake.items[sub]["trashed"] is True


def test_delete_accepts_a_404_on_read_back(client, fake, wk_a, monkeypatch):
    """Drive may stop serving a trashed item by ID; it is gone, which is what was asked."""
    from googleapiclient.errors import HttpError

    class Resp:
        status = 404
        reason = "Not Found"
    fid = fake.add("old.txt", wk_a)
    real_get = fake.get

    def get(fileId=None, **kw):
        if fileId == fid:
            raise HttpError(Resp(), b"{}")
        return real_get(fileId=fileId, **kw)
    monkeypatch.setattr(fake, "get", get)
    assert client.delete("wk-a/old.txt")["trashed"] is True


@pytest.mark.parametrize("path", ["", "wk-a", "hermes-artifacts/wk-a"])
def test_whole_project_or_root_cannot_be_deleted_or_moved(client, wk_a, path):
    with pytest.raises(PermissionError, match="<project>"):
        client.delete(path, recursive=True)
    with pytest.raises(PermissionError, match="<project>"):
        client.move(path, "wk-b")


# ---- copy / move ----

def test_copy_folder_recursively_keeps_source(client, fake, root, wk_a):
    run = fake.add("run-3", wk_a, folder=True)
    fake.add("a.pt", run, data=b"A")
    client.copy("wk-a/run-3", "wk-b")
    assert fake.content[fake.find("wk-b", "run-3", "a.pt", parent=root)] == b"A"
    assert fake.find("a.pt", parent=run)


def test_move_file(client, fake, root, wk_a):
    fid = fake.add("draft.csv", wk_a, data=b"d")
    assert client.move("wk-a/draft.csv", "wk-b")["id"] == fid
    assert fake.items[fid]["parents"] == [fake.find("wk-b", parent=root)]


def test_copy_and_move_refuse_to_overwrite(client, fake, root, wk_a):
    fake.add("a", wk_a)
    fake.add("a", fake.add("wk-b", root, folder=True))
    for op in (client.copy, client.move):
        with pytest.raises(FileExistsError):
            op("wk-a/a", "wk-b")


# ---- search, quota, requests, auth ----

def test_search_escapes_and_filters_mime(client, fake, monkeypatch):
    seen = {}
    real_list = fake.list
    monkeypatch.setattr(fake, "list", lambda **kw: seen.update(kw) or real_list(**kw))
    client.search("bob's report", mime_types=["application/pdf"])
    assert "name contains 'bob\\'s report'" in seen["q"]
    assert "mimeType = 'application/pdf'" in seen["q"]


def test_quota(client, fake):
    fake.quota = {"limit": "1000", "usage": "250"}
    assert client.quota()["remaining_pct"] == 75.0
    fake.quota = {"usage": "250"}
    assert client.quota()["remaining_pct"] == 100.0


def test_requests_are_rate_limited_and_retried(client, fake, limiter, wk_a):
    client.list("wk-a")
    assert limiter.count == len(fake.calls) > 0
    assert all(retries >= 3 for _, retries in fake.calls)


def test_missing_token_is_reported_not_repaired(root_map, tmp_path):
    c = DriveClient(token_path=str(tmp_path / "missing.json"), root_map_path=root_map)
    with pytest.raises(PermissionError, match="[Rr]eport") as e:
        c.list()
    assert "setup.py" not in str(e.value)
