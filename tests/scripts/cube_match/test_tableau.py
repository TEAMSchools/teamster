import zipfile
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import tableau

TWB = (Path(__file__).parent / "fixtures" / "small.twb").read_text(encoding="utf-8")


class Expired(Exception):
    """Stands in for Tableau ending a session: a 401002 answer."""

    code = "401002"


class FakeServer:
    def __init__(self, projects=("TEMP-CB", "Production"), expire=0, packaged=False):
        self.packaged = packaged
        self.expire = expire
        self.published = []
        self.csv_filters = []
        self.project_list = [SimpleNamespace(id=f"p-{n}", name=n) for n in projects]
        self.workbooks = SimpleNamespace(
            get_by_id=self._get,
            download=self._download,
            publish=self._publish,
            populate_views=self._populate,
        )
        self.projects = SimpleNamespace(get=lambda: (self.project_list, None))
        self.views = SimpleNamespace(populate_csv=self._populate_csv)

    def _maybe_expire(self):
        if self.expire:
            self.expire -= 1
            raise Expired()

    def _get(self, luid):
        self._maybe_expire()
        return SimpleNamespace(
            id=luid,
            name="Literacy",
            updated_at=datetime(2026, 12, 16, 10, 10, tzinfo=UTC),
            views=[],
        )

    def _download(self, luid, filepath, include_extract):
        if self.packaged:
            path = Path(filepath + ".twbx")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("Literacy.twb", TWB)
                z.writestr("Data/Extracts/x.hyper", b"extract-bytes")
            return str(path)
        path = Path(filepath + ".twb")
        path.write_text(TWB, encoding="utf-8")
        return str(path)

    def _publish(self, item, path, mode):
        path = Path(path)
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                text = z.read("Literacy.twb").decode("utf-8")
                self.extract = z.read("Data/Extracts/x.hyper")
            self.suffix = path.suffix
        else:
            text = path.read_text()
        self.published.append((item.project_id, item.name, text))
        return SimpleNamespace(id="copy-1", name=item.name)

    def _populate(self, wb):
        wb.views = [SimpleNamespace(name="BAN 1", csv=None)]

    def _populate_csv(self, view, opts):
        self._maybe_expire()
        self.csv_filters.append(dict(opts.view_filters))
        view.csv = [b"\xef\xbb\xbfRegion,Rate\nCamden,0.2\n%null%,0.1\n"]


def _client(server):
    return tableau.Tableau(server, sign_in=lambda: server)


def test_publish_copy_only_to_temp_cb():
    server = FakeServer()
    copy_id = _client(server).publish_copy("wb-1", ["BAN 1"])
    project_id, name, text = server.published[0]
    assert copy_id == "copy-1"
    assert project_id == "p-TEMP-CB"
    assert name == "Literacy (cube-match)"
    assert "<window class='worksheet' name='BAN 1' />" in text


def test_publish_copy_refuses_without_temp_cb():
    with pytest.raises(tableau.TableauError):
        _client(FakeServer(projects=("Production",))).publish_copy("wb-1", ["BAN 1"])


def test_export_reads_exported_null_as_none():
    rows = _client(FakeServer()).export("copy-1", "BAN 1", {"Region": ["Camden"]})
    assert rows == [
        {"Region": "Camden", "Rate": "0.2"},
        {"Region": None, "Rate": "0.1"},
    ]


def test_export_applies_view_filters():
    server = FakeServer()
    _client(server).export("copy-1", "BAN 1", {"Region": ["Camden", "Newark"]})
    assert server.csv_filters == [{"Region": "Camden,Newark"}]


def test_session_end_retries_once_then_raises():
    assert _client(FakeServer(expire=1)).published_at("wb-1").year == 2026
    with pytest.raises(tableau.SessionEnded):
        _client(FakeServer(expire=2)).published_at("wb-1")


def test_sign_in_names_missing_variables_only(monkeypatch):
    for name in tableau.ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TABLEAU_SITE_ID", "do-not-print-me")
    with pytest.raises(tableau.TableauError) as err:
        tableau.sign_in_from_env()
    assert "TABLEAU_TOKEN_NAME" in str(err.value)
    assert "do-not-print-me" not in str(err.value)


def test_packaged_workbook_is_republished_as_a_package_with_its_extract():
    server = FakeServer(packaged=True)
    _client(server).publish_copy("wb-1", ["BAN 1"])
    assert server.suffix == ".twbx"
    assert server.extract == b"extract-bytes"
    assert "<window class='worksheet' name='BAN 1' />" in server.published[0][2]


def test_export_escapes_commas_inside_a_value():
    server = FakeServer()
    _client(server).export("copy-1", "BAN 1", {"HOS": ["Healy, Sean", "Doe, Ann"]})
    assert server.csv_filters == [{"HOS": "Healy\\, Sean,Doe\\, Ann"}]
