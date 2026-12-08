"""Call a controller method on a new or existing document and roll back the result.

Usage (from the repository root):
    frappe-bench/env/bin/python .agents/tools/doc_method_dry_run.py --site SITE --doctype DOCTYPE \
        [--name NAME] [--set FIELD=VALUE ...] [--append-json JSON] \
        --method METHOD [--kwargs-json JSON] [--show FIELD ...]

Inputs:
    --name         load this document; without it, a new document is built
    --set          set a field before the call; VALUE is parsed as JSON, else kept as text
    --append-json  child rows to append, for example '{"references": [{"reference_doctype": "X"}]}'
    --method       controller method to call, for example validate, get_valid_reference_doctypes
    --kwargs-json  keyword arguments for the method, for example '{"submit": false}'
    --show         fields to print before the call
Output: the shown fields, then OK with the return value, or FAIL with the error and its last frames.
Writes: nothing is kept. The call runs inside a savepoint and the connection is rolled back on exit.
A code path that calls frappe.db.commit() itself would bypass this, so prefer a test site.
"""

import argparse
import json
import traceback
from typing import Any

import frappe

from site_connection import connected_site


def main() -> None:
    args = parse_args()
    with connected_site(args.site):
        doc = build_document(args)
        for fieldname in args.show:
            print(f"{fieldname}: {doc.get(fieldname)}")
        call_method(doc, args.method, json.loads(args.kwargs_json))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", required=True)
    parser.add_argument("--doctype", required=True)
    parser.add_argument("--name")
    parser.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE")
    parser.add_argument("--append-json", default="{}")
    parser.add_argument("--method", required=True)
    parser.add_argument("--kwargs-json", default="{}")
    parser.add_argument("--show", action="append", default=[])
    return parser.parse_args()


def build_document(args: argparse.Namespace):
    doc = frappe.get_doc(args.doctype, args.name) if args.name else frappe.new_doc(args.doctype)
    doc.flags.ignore_permissions = True
    for assignment in args.set:
        fieldname, value = assignment.split("=", 1)
        doc.set(fieldname, parse_value(value))
    for table, rows in json.loads(args.append_json).items():
        for row in rows:
            doc.append(table, row)
    return doc


def parse_value(value: str) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def call_method(doc, method: str, kwargs: dict) -> None:
    frappe.db.savepoint("tool_dry_run")
    try:
        result = getattr(doc, method)(**kwargs)
        print("OK:", getattr(result, "name", None) or result)
    except Exception as error:
        print(f"FAIL: {type(error).__name__}: {error}")
        traceback.print_exc(limit=-4)
    finally:
        frappe.db.rollback(save_point="tool_dry_run")


if __name__ == "__main__":
    main()
