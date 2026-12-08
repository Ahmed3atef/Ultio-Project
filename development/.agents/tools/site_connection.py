"""Open a Frappe site connection for standalone tool scripts.

connected_site: connect to a site, then roll back and close on exit, so tools never persist changes.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import frappe

SITES_PATH = Path(__file__).resolve().parents[2] / "frappe-bench" / "sites"


@contextmanager
def connected_site(site: str) -> Iterator[None]:
    os.chdir(SITES_PATH)
    frappe.init(site=site, sites_path=str(SITES_PATH))
    frappe.connect()
    try:
        yield
    finally:
        frappe.db.rollback()
        frappe.destroy()
