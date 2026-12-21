"""Tableau, for setup only: the workbook, a `TEMP-CB` copy, and sheet exports.

Tableau publishes dashboards, not the worksheets inside them, so exporting a
sheet needs a copy of the workbook with that sheet unhidden. Copies go to the
`TEMP-CB` project and nowhere else. A run reads only `published_at`.
"""

from __future__ import annotations

import csv
import io
import os
import tempfile
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import tableauserverclient as TSC

from .workbook import unhide

ENV_VARS = (
    "TABLEAU_SERVER_ADDRESS",
    "TABLEAU_SITE_ID",
    "TABLEAU_TOKEN_NAME",
    "TABLEAU_PERSONAL_ACCESS_TOKEN",
)
TEMP_PROJECT = "TEMP-CB"
API_VERSION = "3.25"
# Tableau writes a null dimension member this way in an export.
_NULL = "%null%"


class TableauError(RuntimeError):
    """Tableau refused a request, or a request would write outside `TEMP-CB`."""


class SessionEnded(TableauError):
    """Tableau ended the session again right after a new sign-in."""


def sign_in_from_env() -> TSC.Server:
    """Sign in with the personal access token in the environment.

    Under pytest, the secrets fixture in `tests/conftest.py` sets the variables.

    Raises:
        TableauError: A variable is unset; the message names variables, never
            values.
    """
    missing = [name for name in ENV_VARS if not os.environ.get(name)]
    if missing:
        raise TableauError(f"set {', '.join(missing)} to sign in to Tableau")
    server = TSC.Server(os.environ["TABLEAU_SERVER_ADDRESS"])
    server.version = API_VERSION
    server.auth.sign_in(
        TSC.PersonalAccessTokenAuth(
            os.environ["TABLEAU_TOKEN_NAME"],
            os.environ["TABLEAU_PERSONAL_ACCESS_TOKEN"],
            site_id=os.environ["TABLEAU_SITE_ID"],
        )
    )
    return server


def _session_ended(exc: Exception) -> bool:
    return str(getattr(exc, "code", "")).startswith("401")


class Tableau:
    """Tableau reads, and the one copy setup publishes.

    Args:
        server: A signed-in `tableauserverclient.Server`, or a fake.
        sign_in: Returns a newly signed-in server. The Tableau token is shared
            with Dagster's refreshes, so a sign-in elsewhere can end this one.
    """

    def __init__(self, server: Any, sign_in: Callable[[], Any]) -> None:
        self._server = server
        self._sign_in = sign_in

    def _call(self, fn: Callable[[Any], Any]) -> Any:
        try:
            return fn(self._server)
        except Exception as exc:
            if not _session_ended(exc):
                raise
        self._server = self._sign_in()
        try:
            return fn(self._server)
        except Exception as exc:
            if _session_ended(exc):
                raise SessionEnded(
                    "Tableau ended the session again right after a new sign-in; "
                    "another job is signing in with the same token"
                ) from exc
            raise

    def published_at(self, workbook: str) -> datetime:
        """Return when the workbook was last published."""
        return self._call(lambda s: s.workbooks.get_by_id(workbook).updated_at)

    def download(self, workbook: str) -> str:
        """Return the workbook's XML, downloaded without its extract."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(
                self._call(
                    lambda s: s.workbooks.download(
                        workbook, filepath=str(Path(tmp) / "wb"), include_extract=False
                    )
                )
            )
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as archive:
                    name = next(n for n in archive.namelist() if n.endswith(".twb"))
                    return archive.read(name).decode("utf-8")
            return path.read_text(encoding="utf-8")

    def _temp_project(self) -> str:
        projects, _ = self._call(lambda s: s.projects.get())
        found = [p for p in projects if p.name == TEMP_PROJECT]
        if len(found) != 1:
            raise TableauError(
                f"expected exactly 1 {TEMP_PROJECT} project, found {len(found)}"
            )
        return found[0].id

    def publish_copy(self, workbook: str, sheets: list[str]) -> str:
        """Publish a copy with `sheets` unhidden to `TEMP-CB`; return its id.

        The copy is named `<workbook name> (cube-match)` and overwrites the last
        one, so `TEMP-CB` holds one copy per workbook.
        """
        project = self._temp_project()
        name = self._call(lambda s: s.workbooks.get_by_id(workbook).name)
        with tempfile.TemporaryDirectory() as tmp:
            # The package goes back whole, extract included: Tableau rejects a
            # bare workbook pulled out of a package that holds other files.
            src = Path(
                self._call(
                    lambda s: s.workbooks.download(
                        workbook, filepath=str(Path(tmp) / "base"), include_extract=True
                    )
                )
            )
            path = Path(tmp) / f"copy{src.suffix}"
            if zipfile.is_zipfile(src):
                with zipfile.ZipFile(src) as zin, zipfile.ZipFile(path, "w") as zout:
                    for info in zin.infolist():
                        data = zin.read(info)
                        if info.filename.endswith(".twb"):
                            data = unhide(data.decode("utf-8"), sheets).encode("utf-8")
                        zout.writestr(info, data)
            else:
                text = src.read_text(encoding="utf-8", newline="")
                path.write_text(unhide(text, sheets), encoding="utf-8", newline="")
            item = TSC.WorkbookItem(project_id=project, name=f"{name} (cube-match)")
            published = self._call(
                lambda s: s.workbooks.publish(
                    item, str(path), mode=TSC.Server.PublishMode.Overwrite
                )
            )
        return published.id

    def export(
        self, copy: str, sheet: str, filters: dict[str, str | list[str]]
    ) -> list[dict[str, str | None]]:
        """Export one sheet of the copy as CSV rows, with view filters applied.

        Raises:
            TableauError: The copy has no view named `sheet`.
        """

        def views(s: Any) -> list:
            wb = s.workbooks.get_by_id(copy)
            s.workbooks.populate_views(wb)
            return list(wb.views)

        view = next((v for v in self._call(views) if v.name == sheet), None)
        if view is None:
            raise TableauError(f"the copy has no view {sheet!r}")
        opts = TSC.CSVRequestOptions()
        for caption, value in filters.items():
            # Tableau separates a filter's values with commas, so a comma inside
            # a value ("Last, First") is escaped.
            values = value if isinstance(value, list) else [value]
            opts.vf(caption, ",".join(str(v).replace(",", "\\,") for v in values))

        def rows(s: Any) -> bytes:
            s.views.populate_csv(view, opts)
            return b"".join(view.csv)

        text = self._call(rows).decode("utf-8-sig")
        return [
            {k: (None if v == _NULL else v) for k, v in row.items()}
            for row in csv.DictReader(io.StringIO(text, newline=""))
        ]
