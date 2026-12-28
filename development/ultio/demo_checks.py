"""Read-only demo checks run by the Bench interpreter from its sites directory.

orphaned_sites lists missing sites referenced by the default queue.
missing_records verifies the target site's demo company and submitted transactions.
"""

import json
import sys

import frappe
from frappe.utils import get_sites
from frappe.utils.background_jobs import get_queue


def orphaned_sites() -> list[str]:
    with frappe.init_site():
        queue = get_queue("default")
        # RQ's registry.get_job_ids() runs cleanup and the failing callbacks.
        registry = queue.started_job_registry
        started = registry.connection.zrange(registry.key, 0, -1)
        jobs = queue.job_ids + [job.decode() for job in started]
        sites = {job.split("::", 1)[0] for job in jobs if "::" in job}
        return sorted(sites.difference(get_sites()))


def missing_records(site: str) -> list[str]:
    with frappe.init_site(site):
        frappe.connect()
        company = frappe.db.get_single_value("Global Defaults", "demo_company")
        if not company or not frappe.db.exists("Company", company):
            return ["Company"]

        # ERPNext sets demo_company before creating the transactions.
        doctypes = (frappe.unscrub(name) for name in frappe.get_hooks("demo_transaction_doctypes"))
        return [dt for dt in doctypes if not frappe.db.exists(dt, {"company": company, "docstatus": 1})]


if __name__ == "__main__":
    result = orphaned_sites() if sys.argv[1] == "orphans" else missing_records(sys.argv[2])
    json.dump(result, sys.stdout)
