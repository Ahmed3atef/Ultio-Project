# Tools

Reusable scripts and helpers for agents working in this workspace.

- One tool per file. Start each file with a docstring that states its purpose, inputs, and whether it writes data.
- Tools that read site data take `--site` explicitly and do not commit.
- Temporary or one-off scripts do not go here.

## Available Tools

Run each tool from the repository root with `frappe-bench/env/bin/python`. Use `--help` to see its arguments.

| Tool | Purpose | Writes |
|---|---|---|
| `frappe_hook_resolver.py` | Shows the active controller class, its MRO, and the hook entries for DocTypes and whitelisted methods. | No |
| `doctype_field_inspector.py` | Shows the field types and options of any DocType (Custom Fields and Property Setters applied), and record counts grouped by any field. | No |
| `doc_method_dry_run.py` | Calls any controller method on a new or existing document, with fields and child rows you set, then rolls back. | No (rolled back) |

Example: check whether a Payment Entry accepts a reference doctype.

```bash
frappe-bench/env/bin/python .agents/tools/doc_method_dry_run.py --site SITE --doctype "Payment Entry" \
    --set party_type=Supplier --set party=SUPPLIER \
    --append-json '{"references": [{"reference_doctype": "DOCTYPE", "reference_name": "NAME", "allocated_amount": 1}]}' \
    --method validate_reference_documents
```
| `site_connection.py` | Shared helper: connects to a site and rolls back on exit. Not run directly. | No |
