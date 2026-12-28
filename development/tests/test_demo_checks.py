"""Check the demo probe without a live Bench.

frappe supplies isolated site, queue and database APIs. test_orphans checks
read-only queue inspection. test_verify checks the demo company and its orders.
"""

import json
import runpy
import sys
from pathlib import Path
from unittest.mock import MagicMock, call

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "ultio/demo_checks.py"


@pytest.fixture
def frappe(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    api = MagicMock()
    monkeypatch.setitem(sys.modules, "frappe", api)
    monkeypatch.setitem(sys.modules, "frappe.utils", api.utils)
    monkeypatch.setitem(sys.modules, "frappe.utils.background_jobs", api.utils.background_jobs)
    return api


def test_orphans(frappe: MagicMock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    frappe.utils.get_sites.return_value = ["target.localhost"]
    get_queue = frappe.utils.background_jobs.get_queue
    queue = get_queue.return_value
    queue.job_ids = ["unscoped", "target.localhost::1", "removed.localhost::2", "removed.localhost::3"]
    registry = queue.started_job_registry
    registry.key = "rq:wip:bench:default"
    registry.connection.zrange.return_value = [
        b"gone.localhost::scheduled_job::backup",
        b"target.localhost::4",
        b"unexpired.localhost::5",
    ]
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "orphans"])
    runpy.run_path(str(SCRIPT), run_name="__main__")

    assert json.loads(capsys.readouterr().out) == [
        "gone.localhost",
        "removed.localhost",
        "unexpired.localhost",
    ]
    get_queue.assert_called_once_with("default")
    assert queue.mock_calls == [call.started_job_registry.connection.zrange(registry.key, 0, -1)]


@pytest.mark.parametrize(
    ("company", "missing", "expected"),
    [
        (None, None, ["Company"]),
        ("Acme Demo", "Company", ["Company"]),
        ("Acme Demo", "Sales Order", ["Sales Order"]),
        ("Acme Demo", None, []),
    ],
)
def test_verify(
    frappe: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
    company: str | None,
    missing: str | None,
    expected: list[str],
) -> None:
    frappe.db.get_single_value.return_value = company
    frappe.db.exists.side_effect = lambda doctype, filters: doctype != missing
    frappe.get_hooks.return_value = ["purchase_order", "sales_order"]
    frappe.unscrub.side_effect = lambda name: name.replace("_", " ").title()
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "verify", "target.localhost"])
    runpy.run_path(str(SCRIPT), run_name="__main__")

    assert json.loads(capsys.readouterr().out) == expected
    frappe.init_site.assert_called_once_with("target.localhost")
    frappe.connect.assert_called_once_with()
    frappe.db.get_single_value.assert_called_once_with("Global Defaults", "demo_company")
    if company:
        frappe.db.exists.assert_any_call("Company", company)
    if "Company" not in expected:
        frappe.get_hooks.assert_called_once_with("demo_transaction_doctypes")
        for doctype in ("Purchase Order", "Sales Order"):
            frappe.db.exists.assert_any_call(doctype, {"company": company, "docstatus": 1})
