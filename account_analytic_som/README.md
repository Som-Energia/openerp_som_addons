# Manual journal entry analytics

Install `account_analytic_som` to select an analytic account in the journal entry
line popup and apply existing `account.analytic.default` rules when changing its
accounting account.

## Installation

1. Remove the equivalent temporary ERP source patches and update `account` and
   `account_analytic_distribution` to restore their original database views.
2. Make this addon available in the ERP addons path, restart the service and
   install `account_analytic_som` with its declared dependencies.
3. Add a manual entry line, choose an accounting account with an analytic default,
   and check the analytic account is populated and saved. Also check an account
   without a matching default and the existing distribution column in the list.

## Scope

- Inherits the distribution view so its existing list extension is applied before
  adding the popup field; no ERP source changes are required.
- Normalizes the legacy `account_analytic_id` result to `analytic_account_id`
  after `super()`, preserving taxes, distribution and other inherited values.
- Keeps an already-correct `analytic_account_id` if the parent supplies it.
- Keeps `account.analytic.default.account_get()` as the shared selector for manual
  entries, invoices, synchronization and any other caller. The inherited domain
  excludes product-specific rules when the caller explicitly passes
  `product_id=False`; matching products and generic rules remain eligible.
  Omitting `product_id` preserves unrestricted product lookup.
- Preserves sequence tie-breaking, date filters, analytic
   distribution constraints and lack of company filtering. Manual entry onchanges
   still use the current date.
- Does not replace invoice onchanges, inline list editing or import/create APIs;
  their existing `account_get()` calls use the shared matching behavior.
   The two invoice return fixes from ERP PR #142 remain separate.

## Analytic defaults by access tariff

In **Analytic Defaults**, select an **Access Tariff** for the relevant ledger
accounts. The journal entry uses the tariff recorded on the electricity
invoice. A rule gains one point for specifying a ledger account and one for
specifying an access tariff. The lowest sequence wins when scores tie.
Rules without a tariff remain eligible and are the only candidates when the
caller has no tariff. Collections and grouped payment entries fall back to
those rules.

| Access Tariff | Analytic Account |
| --- | --- |
| 2.0TD | 010107-Vendes 2.0 |
| 3.0TD | 010108-Vendes 3.0 |
| 6.1TD | 010109-Vendes 6.1 |

Upgrade `account_analytic_som` to add the field and views. Integrations can call
`account.move.line.get_default_analytic_account()` to resolve a default for an
existing entry line without writing to it.

## Reassign analytics on a posted entry

Select one posted journal entry and open **Actions → Reassign entry analytics...**.
Review the proposed account for each item, change the desired assignments and
click **Apply analytics**. Canceling does not change the entry.

- Proposals use the item's explicit analytic account, otherwise the current
  `account.analytic.default` rule, evaluated using the item's accounting date,
  accounting account, partner, product, billed tariff and current user.
- Leaving a choice empty applies the current default, if any. It does not force
  an empty analytic assignment when a default exists.
- Confirmation stores the resolved assignments locally and uses the standard
  accounting validation to rebuild analytic movements. Amounts, accounts,
  posted state and reconciliations are not changed.
- The wizard rejects stale journal items and requires every item exactly once.
  Items with an existing analytic distribution cannot be changed to a single
  analytic account here; their distribution must be managed separately.
- This is ERP-only: proposals are not read from Odoo and confirmation does not
  synchronize Odoo or change its synchronization status.

Upgrade existing installations to register the wizard, action and accounting-user
permissions. The migration is under `migrations/5.0.25.5.0/`.

### Integration extension point

`account.move.apply_analytic_assignments(cursor, uid, move_id, assignments,
context=None)` accepts all item IDs mapped to local analytic account IDs (or
`False` for default lookup). The wizard calls it once per confirmation. Integration
addons can inherit it, call `super()` and enqueue remote updates on commit.
This module does not depend on `som_sync_openerp`.

## Tests

From the repository checkout with the ERP environment and services available:

```sh
OPENERP_WORKTREE_TEST_WORKSPACE=/path/to/workspace PYENV_VERSION=erp \
    scripts/run-tests-worktree.sh --addon account_analytic_som -- \
    --no-requirements -m account_analytic_som
```
