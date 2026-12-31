"""Sync tool: build the site's DuckDB file from a parlamento-aberto release.

Every test builds a tiny release in tmp_path (a few Parquet files and a manifest). No
network: the GitHub path uses a fake HTTP client.
"""

import hashlib
import json
import os
from pathlib import Path

import duckdb
import pytest

from fiscaliza_data import sync
from fiscaliza_data.__main__ import main

SEATS = 230


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_release(root, tag="data-2026-10-20", seated=SEATS, extra_rows=0, schema="1.1.0", attendance=True):
    """A release folder like `release build` writes, with XVII and `seated` deputies."""
    out = Path(root) / tag
    out.mkdir(parents=True)
    con = duckdb.connect()
    con.execute(
        "create table legislatures as select 'XVII' as legislature, 17 as legislature_id, "
        "date '2025-06-03' as start_date, null::date as end_date, date '2026-10-19' as extract_date"
    )
    con.execute(
        "create table mandates as select 'XVII' as legislature, i::bigint as cadastro_id, "
        "(1000 + i)::bigint as deputy_id, (i % 22)::int as circle_id, 'Efetivo' as situation, "
        "true as is_effective, date '2025-06-03' as start_date, null::date as end_date "
        "from range(?) t(i)",
        [seated],
    )
    con.execute(
        "create table deputies as select i::bigint as cadastro_id, 'Deputado ' || i as name from range(?) t(i)",
        [SEATS + extra_rows],
    )
    # The site views (views.sql) also read these; empty is enough here.
    con.execute(
        "create table group_memberships (legislature varchar, cadastro_id bigint, group_id integer, "
        "group_acronym varchar, start_date date, end_date date, is_open boolean)"
    )
    con.execute("create table electoral_circles (legislature varchar, circle_id integer, name varchar)")
    con.execute("create table parliamentary_groups (legislature varchar, group_acronym varchar, name varchar)")
    con.execute(
        "create table initiative_authors (legislature varchar, initiative_id bigint, author_type varchar, "
        "cadastro_id bigint, group_code varchar, name varchar)"
    )
    con.execute(
        "create table initiative_votes (vote_id bigint, initiative_id bigint, initiative_legislature varchar, "
        "body varchar, phase varchar)"
    )
    con.execute("create table votes (vote_id bigint, legislature varchar, date date, body varchar, result varchar)")
    con.execute(
        "create table initiatives (legislature varchar, initiative_id bigint, type_code varchar, type varchar, "
        "first_event_date date)"
    )
    con.execute(
        "create table initiative_events (legislature varchar, initiative_id bigint, phase varchar, phase_date date)"
    )
    con.execute(
        "create table plenary_attendance (legislature varchar, meeting_id bigint, meeting_date date, "
        "is_ceremonial boolean, cadastro_id bigint, code varchar, category varchar, is_pending boolean)"
    )
    con.execute(
        "create table vote_group_positions (vote_id bigint, legislature varchar, body varchar, "
        "group_code varchar, position varchar, deputies integer)"
    )
    con.execute(
        "create table vote_deputy_dissents (vote_id bigint, legislature varchar, body varchar, "
        "position varchar, group_code varchar, cadastro_id bigint)"
    )
    marts = {}
    for mart in (
        *(["plenary_attendance"] if attendance else []),
        "legislatures",
        "mandates",
        "deputies",
        "group_memberships",
        "electoral_circles",
        "parliamentary_groups",
        "initiative_authors",
        "initiative_events",
        "initiative_votes",
        "votes",
        "initiatives",
        "vote_group_positions",
        "vote_deputy_dissents",
    ):
        path = out / f"{mart}.parquet"
        con.execute(f"copy {mart} to '{path}' (format parquet)")
        rows = con.execute(f"select count(*) from {mart}").fetchone()[0]  # noqa: S608
        marts[mart] = {"rows": rows, "files": {"parquet": {"name": path.name, "sha256": _sha(path)}}}
    manifest = {"tag": tag, "schema_version": schema, "source_updated": "2026-10-20", "marts": marts}
    (out / "manifest.json").write_text(json.dumps(manifest))
    return out


def live_tag(data_dir):
    current = Path(data_dir) / "current.duckdb"
    if not current.exists():
        return None
    con = duckdb.connect(str(current), read_only=True)
    try:
        return con.execute("select tag from _meta").fetchone()[0]
    finally:
        con.close()


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return d


def test_happy_path_builds_and_swaps_in_the_new_file(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    result = sync.sync(data_dir, from_dir=release)
    assert result.changed and result.tag == "data-2026-10-20"
    assert result.seated == {"XVII": SEATS}
    current = data_dir / "current.duckdb"
    assert current.is_symlink()
    assert os.readlink(current) == "fiscaliza-data-2026-10-20.duckdb"
    assert live_tag(data_dir) == "data-2026-10-20"
    con = duckdb.connect(str(current), read_only=True)
    assert con.execute("select count(*) from deputies").fetchone()[0] == SEATS
    meta = con.execute("select schema_version, source_updated from _meta").fetchone()
    assert meta == ("1.1.0", "2026-10-20")


def test_seating_macro_is_available_in_the_built_file(tmp_path, data_dir):
    sync.sync(data_dir, from_dir=make_release(tmp_path / "rel"))
    con = duckdb.connect(str(data_dir / "current.duckdb"), read_only=True)
    n = con.execute("select count(*) from seated_on(date '2026-10-19') where legislature = 'XVII'")
    assert n.fetchone()[0] == SEATS


def test_unchanged_tag_does_nothing(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    sync.sync(data_dir, from_dir=release)
    before = (data_dir / "fiscaliza-data-2026-10-20.duckdb").stat().st_mtime_ns
    result = sync.sync(data_dir, from_dir=release)
    assert not result.changed
    assert (data_dir / "fiscaliza-data-2026-10-20.duckdb").stat().st_mtime_ns == before
    assert sorted(p.name for p in data_dir.iterdir()) == ["current.duckdb", "fiscaliza-data-2026-10-20.duckdb"]


def _live_then_fail(tmp_path, data_dir, **bad):
    sync.sync(data_dir, from_dir=make_release(tmp_path / "old", tag="data-2026-10-19"))
    release = make_release(tmp_path / "new", **bad)
    return release


def _assert_previous_still_live(data_dir):
    assert live_tag(data_dir) == "data-2026-10-19"
    assert sorted(p.name for p in data_dir.iterdir()) == ["current.duckdb", "fiscaliza-data-2026-10-19.duckdb"]


def test_tampered_hash_leaves_the_previous_file_live(tmp_path, data_dir):
    release = _live_then_fail(tmp_path, data_dir)
    with (release / "deputies.parquet").open("ab") as f:
        f.write(b"tampered")
    with pytest.raises(sync.SyncError, match="deputies.parquet: SHA-256 does not match"):
        sync.sync(data_dir, from_dir=release)
    _assert_previous_still_live(data_dir)


def test_unsupported_schema_major_leaves_the_previous_file_live(tmp_path, data_dir):
    release = _live_then_fail(tmp_path, data_dir, schema="2.0.0")
    with pytest.raises(sync.SyncError, match="schema_version 2.0.0"):
        sync.sync(data_dir, from_dir=release)
    _assert_previous_still_live(data_dir)


def test_failing_seat_check_leaves_the_previous_file_live(tmp_path, data_dir):
    release = _live_then_fail(tmp_path, data_dir, seated=229)
    with pytest.raises(sync.SyncError, match="XVII has 229 seated deputies on 2026-10-19, expected 230"):
        sync.sync(data_dir, from_dir=release)
    _assert_previous_still_live(data_dir)


def test_row_count_drop_over_five_percent_leaves_the_previous_file_live(tmp_path, data_dir):
    sync.sync(data_dir, from_dir=make_release(tmp_path / "old", tag="data-2026-10-19", extra_rows=100))
    release = make_release(tmp_path / "new")
    with pytest.raises(sync.SyncError, match="deputies: 230 rows, 330 live"):
        sync.sync(data_dir, from_dir=release)
    _assert_previous_still_live(data_dir)


def test_release_without_the_attendance_mart_is_refused(tmp_path, data_dir):
    sync.sync(data_dir, from_dir=make_release(tmp_path / "a", tag="data-2026-10-19"))
    release = make_release(tmp_path / "b", attendance=False)
    with pytest.raises(sync.SyncError, match="plenary_attendance"):
        sync.sync(data_dir, from_dir=release)
    assert live_tag(data_dir) == "data-2026-10-19"


def test_release_without_the_initiative_events_mart_is_refused(tmp_path, data_dir):
    sync.sync(data_dir, from_dir=make_release(tmp_path / "a", tag="data-2026-10-19"))
    release = make_release(tmp_path / "b")
    path = release / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["marts"].pop("initiative_events", None)
    path.write_text(json.dumps(manifest))
    with pytest.raises(sync.SyncError, match="manifest.json lists no initiative_events; the site needs it"):
        sync.sync(data_dir, from_dir=release)
    _assert_previous_still_live(data_dir)


def test_attendance_mart_is_loaded(tmp_path, data_dir):
    result = sync.sync(data_dir, from_dir=make_release(tmp_path))
    con = duckdb.connect(str(result.path), read_only=True)
    try:
        assert con.execute("select count(*) from plenary_attendance").fetchone() == (0,)
    finally:
        con.close()


def test_missing_parquet_leaves_the_previous_file_live(tmp_path, data_dir):
    release = _live_then_fail(tmp_path, data_dir)
    (release / "mandates.parquet").unlink()
    with pytest.raises(sync.SyncError, match="mandates.parquet"):
        sync.sync(data_dir, from_dir=release)
    _assert_previous_still_live(data_dir)


def test_tag_that_does_not_match_the_folder_is_refused(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    with pytest.raises(sync.SyncError, match="data-2026-10-21"):
        sync.sync(data_dir, from_dir=release, tag="data-2026-10-21")
    assert list(data_dir.iterdir()) == []


def test_keeps_only_the_last_two_files(tmp_path, data_dir):
    for day in ("17", "18", "19", "20"):
        sync.sync(data_dir, from_dir=make_release(tmp_path / day, tag=f"data-2026-10-{day}"))
    assert sorted(p.name for p in data_dir.iterdir()) == [
        "current.duckdb",
        "fiscaliza-data-2026-10-19.duckdb",
        "fiscaliza-data-2026-10-20.duckdb",
    ]
    assert live_tag(data_dir) == "data-2026-10-20"


class FakeHttp:
    """Serves a release folder the way the GitHub API and asset downloads would."""

    def __init__(self, release):
        self.release = release
        self.calls = []

    def get_json(self, url):
        self.calls.append(url)
        assets = [
            {"name": p.name, "size": p.stat().st_size, "browser_download_url": f"https://example.invalid/{p.name}"}
            for p in sorted(self.release.iterdir())
        ]
        return {
            "tag_name": self.release.name,
            "html_url": f"https://example.invalid/releases/tag/{self.release.name}",
            "assets": assets,
        }

    def download(self, url, dest):
        self.calls.append(url)
        dest.write_bytes((self.release / url.rsplit("/", 1)[1]).read_bytes())


def test_latest_release_from_github(tmp_path, data_dir):
    http = FakeHttp(make_release(tmp_path / "rel"))
    result = sync.sync(data_dir, http=http)
    assert result.changed and live_tag(data_dir) == "data-2026-10-20"
    assert http.calls[0] == "https://api.github.com/repos/rfsbraz/parlamento-aberto/releases/latest"
    assert all(not c.endswith(".csv.gz") for c in http.calls)


def test_named_tag_from_github(tmp_path, data_dir):
    http = FakeHttp(make_release(tmp_path / "rel"))
    sync.sync(data_dir, tag="data-2026-10-20", http=http)
    assert http.calls[0] == "https://api.github.com/repos/rfsbraz/parlamento-aberto/releases/tags/data-2026-10-20"


def test_github_unchanged_tag_downloads_nothing(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    sync.sync(data_dir, from_dir=release)
    http = FakeHttp(release)
    assert not sync.sync(data_dir, http=http).changed
    assert len(http.calls) == 1


def _release_tables(data_dir):
    con = duckdb.connect(str(Path(data_dir) / "current.duckdb"), read_only=True)
    try:
        release = con.execute("select published, url, manifest from _release").fetchone()
        files = {name: (size, url) for name, size, url in con.execute("select * from _release_files").fetchall()}
        return release, files
    finally:
        con.close()


def test_a_local_build_keeps_its_manifest_and_file_sizes_without_links(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    sync.sync(data_dir, from_dir=release)
    (published, url, manifest), files = _release_tables(data_dir)
    assert published is False and url is None
    assert json.loads(manifest) == json.loads((release / "manifest.json").read_text())
    assert files == {p.name: (p.stat().st_size, None) for p in release.iterdir()}


def test_a_github_release_keeps_its_page_and_every_asset_with_its_size(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    (release / "deputies.csv.gz").write_bytes(b"not downloaded")
    sync.sync(data_dir, http=FakeHttp(release))
    (published, url, _), files = _release_tables(data_dir)
    assert published is True and url == "https://example.invalid/releases/tag/data-2026-10-20"
    assert files["deputies.csv.gz"] == (14, "https://example.invalid/deputies.csv.gz")
    assert files["manifest.json"][1] == "https://example.invalid/manifest.json"
    assert set(files) == {p.name for p in release.iterdir()}


def test_a_release_from_another_commit_is_refused(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    manifest = json.loads((release / "manifest.json").read_text())
    manifest["data_commit"] = "b" * 40
    (release / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(sync.SyncError, match="built from bbbbbbbbb, expected aaaaaaaaa"):
        sync.sync(data_dir, http=FakeHttp(release), data_commit="a" * 40)
    assert not (data_dir / "current.duckdb").exists()
    assert sync.sync(data_dir, http=FakeHttp(release), data_commit="b" * 40).changed


def test_cli_checks_the_data_commit(tmp_path, data_dir, capsys):
    release = make_release(tmp_path / "rel")
    assert main(["sync", "--from-dir", str(release), "--data-dir", str(data_dir), "--data-commit", "c" * 40]) == 1
    assert "expected ccccccccc" in capsys.readouterr().err


def test_cli_exits_non_zero_with_a_clear_message(tmp_path, data_dir, capsys):
    release = make_release(tmp_path / "rel", schema="2.0.0")
    assert main(["sync", "--from-dir", str(release), "--data-dir", str(data_dir)]) == 1
    err = capsys.readouterr().err
    assert "sync failed:" in err and "schema_version 2.0.0" in err


def test_cli_reports_seats(tmp_path, data_dir, capsys):
    release = make_release(tmp_path / "rel")
    assert main(["sync", "--from-dir", str(release), "--data-dir", str(data_dir)]) == 0
    out = capsys.readouterr().out
    assert "data-2026-10-20 is live" in out and "XVII: 230 seated" in out
    assert main(["sync", "--from-dir", str(release), "--data-dir", str(data_dir)]) == 0
    assert "already live" in capsys.readouterr().out


# A local build as a source: the folder, its manifest.json, or an archive of the folder. We may go
# live before parlamento-aberto publishes a release, so a build copied from another machine has to
# go through the same checks.


def _tar(release, dest, arcname=None):
    import tarfile

    with tarfile.open(dest, "w:gz") as tar:
        tar.add(release, arcname=arcname if arcname is not None else release.name)
    return dest


def _zip(release, dest, prefix=None):
    import zipfile

    prefix = release.name if prefix is None else prefix
    with zipfile.ZipFile(dest, "w") as z:
        for p in sorted(release.iterdir()):
            z.write(p, f"{prefix}/{p.name}" if prefix else p.name)
    return dest


def test_source_can_be_the_build_folder(tmp_path, data_dir):
    result = sync.sync(data_dir, source=make_release(tmp_path / "rel"))
    assert result.changed and live_tag(data_dir) == "data-2026-10-20"


def test_source_can_be_the_manifest_file(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    result = sync.sync(data_dir, source=release / "manifest.json")
    assert result.changed and live_tag(data_dir) == "data-2026-10-20"


@pytest.mark.parametrize("suffix", [".tar.gz", ".tgz"])
def test_source_can_be_a_tarball_of_the_build(tmp_path, data_dir, suffix):
    archive = _tar(make_release(tmp_path / "rel"), tmp_path / f"build{suffix}")
    result = sync.sync(data_dir, source=archive)
    assert result.changed and result.seated == {"XVII": SEATS}
    # Nothing from the archive is left behind next to the data files.
    assert sorted(p.name for p in data_dir.iterdir()) == ["current.duckdb", "fiscaliza-data-2026-10-20.duckdb"]


def test_source_can_be_a_zip_with_the_files_at_the_top(tmp_path, data_dir):
    archive = _zip(make_release(tmp_path / "rel"), tmp_path / "build.zip", prefix="")
    assert sync.sync(data_dir, source=archive).changed
    assert live_tag(data_dir) == "data-2026-10-20"


def test_archive_with_a_tampered_file_leaves_the_previous_file_live(tmp_path, data_dir):
    release = _live_then_fail(tmp_path, data_dir)
    with (release / "deputies.parquet").open("ab") as f:
        f.write(b"tampered")
    with pytest.raises(sync.SyncError, match="deputies.parquet: SHA-256 does not match"):
        sync.sync(data_dir, source=_tar(release, tmp_path / "bad.tar.gz"))
    _assert_previous_still_live(data_dir)


def test_archive_that_writes_outside_its_folder_is_refused(tmp_path, data_dir):
    import zipfile

    release = _live_then_fail(tmp_path, data_dir)
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for p in sorted(release.iterdir()):
            z.write(p, p.name)
        z.writestr("../escaped.txt", "x")
    with pytest.raises(sync.SyncError, match="unsafe path"):
        sync.sync(data_dir, source=archive)
    assert not (tmp_path / "escaped.txt").exists()
    assert not (data_dir.parent / "escaped.txt").exists()
    _assert_previous_still_live(data_dir)


def test_source_that_is_not_a_build_is_refused(tmp_path, data_dir):
    other = tmp_path / "notes.txt"
    other.write_text("hello")
    with pytest.raises(sync.SyncError, match="notes.txt"):
        sync.sync(data_dir, source=other)
    with pytest.raises(sync.SyncError, match="does not exist"):
        sync.sync(data_dir, source=tmp_path / "missing")
    assert list(data_dir.iterdir()) == []


def test_source_and_from_dir_are_the_same_thing(tmp_path, data_dir):
    release = make_release(tmp_path / "rel")
    with pytest.raises(sync.SyncError, match="one local source"):
        sync.sync(data_dir, source=release, from_dir=release)


def test_cli_takes_a_local_archive_with_from(tmp_path, data_dir, capsys):
    archive = _tar(make_release(tmp_path / "rel"), tmp_path / "build.tar.gz")
    assert main(["sync", "--from", str(archive), "--data-dir", str(data_dir)]) == 0
    assert "XVII: 230 seated" in capsys.readouterr().out


def test_data_dir_defaults_to_the_environment(tmp_path, monkeypatch, capsys):
    data = tmp_path / "from-env"
    monkeypatch.setenv("FISCALIZA_DATA_DIR", str(data))
    assert main(["sync", "--from", str(make_release(tmp_path / "rel"))]) == 0
    assert live_tag(data) == "data-2026-10-20"


def _run_module(*args, cwd):
    import subprocess
    import sys

    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "PYTHONPATH": str(root)}
    return subprocess.run(
        [sys.executable, "-m", "fiscaliza_data.sync", *args], cwd=cwd, env=env, capture_output=True, text=True
    )


def test_module_entry_point_runs_the_sync(tmp_path, data_dir):
    # `python -m fiscaliza_data.sync` is the command a scheduler runs; it must not be a silent no-op.
    done = _run_module("--from", str(make_release(tmp_path / "rel")), "--data-dir", str(data_dir), cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert "data-2026-10-20 is live" in done.stdout
    assert live_tag(data_dir) == "data-2026-10-20"


def test_module_entry_point_exits_non_zero_on_failure(tmp_path, data_dir):
    release = make_release(tmp_path / "rel", schema="2.0.0")
    done = _run_module("--from", str(release), "--data-dir", str(data_dir), cwd=tmp_path)
    assert done.returncode == 1
    assert "schema_version 2.0.0" in done.stderr


class NoReleasesHttp(FakeHttp):
    """GitHub before parlamento-aberto publishes its first release: releases/latest is a 404."""

    def get_json(self, url):
        self.calls.append(url)
        raise sync.SyncError(f"GET {url}: HTTP 404")


def test_no_release_on_github_points_at_the_pin_build(tmp_path, data_dir):
    with pytest.raises(sync.SyncError, match=r"no published release.*deploy/pages\.py build --parlamento-aberto"):
        sync.sync(data_dir, http=NoReleasesHttp(tmp_path))
    assert not (data_dir / "current.duckdb").exists()


def test_a_missing_named_tag_still_says_so(tmp_path, data_dir):
    with pytest.raises(sync.SyncError, match="HTTP 404"):
        sync.sync(data_dir, tag="data-2026-10-20", http=NoReleasesHttp(tmp_path))
