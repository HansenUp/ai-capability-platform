# S14 restricted-view kernel

This directory contains an isolated SQLite query kernel, not an HTTP service or
a production data connector. The test host constructs `Identity`, immutable
`ViewRule` entries and a `Registry`, then calls `query_view` with a database path
and a structured `Query`. Run the audited local regression from the repository
root:

```shell
.venv/bin/python docs/evidence/s14/2026-10-27-local/verify_isolated.py --policy
```

The caller is responsible for the provenance of identities, rule configuration,
database files and view definitions. In particular, the tenant column must
truthfully describe each source row: checking the view's column names cannot
prove the lineage of an arbitrary SQL view. The current kernel must not be used
as a public identity boundary or production authorization adapter. The existing
policy baseline has no `read_data` permit; this example does not add one.

Queries use a read-only SQLite connection and a single read transaction. Allowed
columns and equality predicates are checked against the injected registry, row
tenant matching is text-only and binary exact, and masked columns are replaced
by `[REDACTED]` in the SELECT expression. Filters on masked columns are denied.
The response reports a bounded result and truncation, with no ordering or cursor
guarantee. Errors do not include raw SQL or database messages.

`guarded.py` is a separate local experiment that requires explicitly injected
identity and policy providers and a view-definition hash pin. It has no default
provider, endpoint or connection to the actual policy service. The hash check and
query share one SQLite read transaction, but a hash does not prove source tenant
lineage or protect against an incorrectly labelled row. The experiment performs
only a pre-read policy check; it does not implement a policy deadline, a post-read
revocation check or any production identity/token profile. See the S14 identity
and lineage contract and acceptance report before considering integration.

`reviewed.py`, `local_identity.py` and `local_policy.py` add the C1–C4 isolated
profile with explicit injected providers, a single-table direct-view schema pin,
and pre-read/post-read checks. Its approvals and DataView permit are synthetic,
not production policy or signed governance. The providers must supply trusted,
monotonic, non-replayable generations for revocation to be observable; this
package does not implement that persistence. Schema pins do not prove that source
rows are truthfully labelled. The configured gate timeout does not enforce a
whole-query SQLite deadline or forcibly stop a non-cooperative provider.

## Completed-order amount comparison (isolated)

`order_amount_compare.py` compares two explicit, equal-duration, non-overlapping
creation windows over one complete authorized source. The baseline precedes the
current window; both use `[since, until)` and are limited to 31 elapsed days each.
The shared `status` must be `completed`, meaning the status at read time, not a
historical status snapshot. No implicit calendar period or arbitrary SQL is accepted.

```json
{
  "baseline_since": "2026-10-01T00:00:00Z",
  "baseline_until": "2026-10-02T00:00:00Z",
  "current_since": "2026-10-02T00:00:00Z",
  "current_until": "2026-10-03T00:00:00Z",
  "status": "completed"
}
```

CNY and USD are returned separately, without conversion or a combined total.
Amounts and signed differences are integer strings in minor units; relative
change is the exact difference/baseline fraction. A zero baseline amount retains
the amounts and difference but has no relative change. An empty currency window
or an invalid/missing amount in either window makes that currency's two amounts,
difference and ratio unknown. Counts of completed orders and valid amounts remain
available to explain completeness. Actual zero amounts are retained.

Truncation, more than 100 source rows, conflicting duplicate IDs, invalid creation
facts/statuses, or an unsupported currency in the selected completed cohort
invalidate the whole comparison. `collect_amount_compare` reads through the
authorization boundary again and rejects source or authority changes, including
changes between equal-valued Python numeric types. It does not promise a database
snapshot or retry an operation.

The dedicated `analytics.order_amount_compare` tool and fixed
`f10-order-amount-compare` Agent are registered only by the disposable comparison
fixture. Console `/manage/order-amount-compare` and Portal `/queries` reuse the
owner's prepare/execute/read-only recovery/ACK protocol. This does not enable a
production endpoint, connector, model call, or permission for existing count tools.

Run the deterministic contract tests from the repository root:

```shell
.venv/bin/python -m pytest services/data-hub/tests/test_order_amount_compare.py -q
```
