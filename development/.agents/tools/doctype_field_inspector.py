"""Show field definitions and value counts for any DocType on a site.

Usage (from the repository root):
    frappe-bench/env/bin/python .agents/tools/doctype_field_inspector.py --site SITE --doctype DOCTYPE \
        [--field FIELD ...] [--fieldtype Select ...] [--count-by FIELD ...] [--filters JSON]

Inputs:
    --field       fields to show; default: all fields (or all fields of --fieldtype)
    --fieldtype   show only fields of these types, for example Link, Select, Dynamic Link
    --count-by    group the DocType's records by these fields and print counts
    --filters     JSON filters for --count-by, for example '{"docstatus": 1}'
Output: fieldname, fieldtype, options, and custom flag of the merged meta (Custom Fields and
Property Setters applied), then the record counts.
Writes: nothing. The connection is rolled back on exit.
"""

import argparse
import json

import frappe

from site_connection import connected_site


def main() -> None:
    args = parse_args()
    with connected_site(args.site):
        print_fields(args.doctype, args.field, args.fieldtype)
        for fieldname in args.count_by:
            print_counts(args.doctype, fieldname, json.loads(args.filters))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", required=True)
    parser.add_argument("--doctype", required=True)
    parser.add_argument("--field", action="append", default=[])
    parser.add_argument("--fieldtype", action="append", default=[])
    parser.add_argument("--count-by", action="append", default=[])
    parser.add_argument("--filters", default="{}")
    return parser.parse_args()


def print_fields(doctype: str, fieldnames: list[str], fieldtypes: list[str]) -> None:
    print(f"== {doctype} fields")
    for field in frappe.get_meta(doctype).fields:
        if fieldnames and field.fieldname not in fieldnames:
            continue
        if fieldtypes and field.fieldtype not in fieldtypes:
            continue
        options = (field.options or "").replace("\n", " / ")
        custom = " [custom]" if field.get("is_custom_field") else ""
        print(f"  {field.fieldname} ({field.fieldtype}){custom}: {options}")


def print_counts(doctype: str, fieldname: str, filters: dict) -> None:
    print(f"== {doctype} count by {fieldname}")
    rows = frappe.get_all(
        doctype,
        filters=filters,
        fields=[fieldname, "count(name) as count"],
        group_by=fieldname,
        order_by=fieldname,
    )
    for row in rows:
        print(f"  {row[fieldname]}: {row.count}")


if __name__ == "__main__":
    main()
