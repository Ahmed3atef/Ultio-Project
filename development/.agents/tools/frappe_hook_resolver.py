"""Show which app code is active for DocTypes and whitelisted methods on a site.

Usage (from the repository root):
    frappe-bench/env/bin/python .agents/tools/frappe_hook_resolver.py --site SITE \
        --doctype "Payment Entry" [--doctype ...] [--method dotted.path ...]

Inputs: a site, one or more DocTypes, and optional whitelisted method paths.
Output: the resolved controller class and its MRO, the doctype_js, list_js, and doc_events
hook entries per DocType, and the override_whitelisted_methods entry per method.
Writes: nothing. The connection is rolled back on exit.
"""

import argparse

import frappe
from frappe.model.base_document import get_controller

from site_connection import connected_site

DOCTYPE_HOOKS = ("override_doctype_class", "doctype_js", "doctype_list_js")


def main() -> None:
    args = parse_args()
    with connected_site(args.site):
        for doctype in args.doctype:
            print_doctype_hooks(doctype)
        for method in args.method:
            print(f"== {method}")
            print("override:", frappe.get_hooks("override_whitelisted_methods").get(method))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--site", required=True)
    parser.add_argument("--doctype", action="append", default=[])
    parser.add_argument("--method", action="append", default=[])
    return parser.parse_args()


def print_doctype_hooks(doctype: str) -> None:
    controller = get_controller(doctype)
    print(f"== {doctype}")
    print(f"controller: {controller.__module__}.{controller.__name__}")
    print("mro:")
    for cls in controller.__mro__[:-1]:
        print(f"  {cls.__module__}.{cls.__name__}")
    for hook in DOCTYPE_HOOKS:
        print(f"{hook}:", frappe.get_hooks(hook).get(doctype))
    print("doc_events:")
    for key, events in frappe.get_hooks("doc_events").items():
        if key == "*" or key == doctype or (isinstance(key, tuple) and doctype in key):
            for event, handlers in events.items():
                print(f"  [{key if isinstance(key, str) else 'group'}] {event}: {handlers}")


if __name__ == "__main__":
    main()
