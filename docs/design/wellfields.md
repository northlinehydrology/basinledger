# Wellfields: one user's withdrawal over several wells by fixed shares (built Dec 19, 2026)

Asked by the Saline-Raisin study (Dec 19, 2026). Its town water systems report one withdrawal total per system
(Saline from 6 wells, Tecumseh from 8, Milan, Manchester, Clinton, Britton and Dexter from 2 to 6 each), replayed
by `waterledger_models.users.declared:DeclaredUserBmi`. A user had one withdrawal route, and `well:<name>` is one
`[[wells]]` entry, one cell (or one multi-aquifer well), so a system pumping from several wells couldn't be put in
without splitting it into a user per well. That would be the study working around Basin Ledger: the reported total
is one number, and how it divides among the wells is Basin Ledger's structure, not the user's.

## The config

```toml
[[wells]]
name = "milan_1"
cell = [0, 412]                 # layer, icell2d on a DISV grid; or the model's own well, or add = true

[[wells]]
name = "milan_2"
cell = [1, 977]
add = true

[[wells]]
name = "milan_3"
cell = [1, 1040]
add = true

[[wellfields]]
name = "milan"
wells = {"well:milan_1" = 0.4, "well:milan_2" = 0.3, "well:milan_3" = 0.3}

[[users]]
name = "milan"
component = "waterledger_models.users.declared:DeclaredUserBmi"
config = "users/milan.yaml"
withdrawal = "wellfield:milan"
return = "..."
```

## Decisions

**1. A named `[[wellfields]]` section and a `wellfield:<name>` route, not shares inline on the user.** Proposed
alternative: `withdrawal = {"well:milan_1" = 0.4, ...}` on the user. Chosen the section, because:

- the ledger needs a name for the total. `route:<r>:requested`, `:delivered` and `:shortfall` are keyed by the
  route; an inline table would need a made-up route name per user. `wellfield:milan` is the name;
- the total must not be booked as a `well:` route. The groundwater budget, the capture analysis and the whole-basin
  balance add up `route:well:*:delivered` as the pumping (`analysis.groundwater_terms`, `balance.py`). The wellfield's
  wells are booked there each on its own, so the total goes under its own kind, `route:wellfield:<name>:`, and each
  well's water is counted once (`test_each_well_counted_once_in_the_groundwater_budget`);
- a named route works wherever a withdrawal route does: a user's `withdrawal`, and a water system's `sources`
  (`{route = "wellfield:milan", share = 1.0}`), with nothing in the chain changed, since a system reads its sources'
  route accounts;
- one way to write it. The section is the only form.

**2. The shares are the HEC-HMS outlets' rule.** `config.route_shares` is now the one rule for both: each share a
number above 0, the shares summing to 1 within `SHARES_SUM` (1e-9, a study's weights written out in full), each
route at most once. The keys are routes, `well:<name>`, as the outlets' are, and each must be a `[[wells]]` entry.
The run divides the shares by their sum, so they sum to 1 to the float and the wellfield's ledger closes to the
default 1e-9 without a looser tolerance.

**3. Each well is its own route; the wellfield is their sum.** Each day the router splits the request by share
(`Router._add`, recursively, so a wellfield's well over several cells, `cells`, splits again by its weights). Each
well books `route:well:<w>:requested` and `:delivered`, and `:shortfall` where it may pump less (a WEL package with
AUTO_FLOW_REDUCE, a multi-aquifer well; B4). The wellfield books `route:wellfield:<n>:requested` (the user's
request) and `:delivered` (its wells' delivered, added up), and `:shortfall` where any of its wells may pump less.
Pairs: per well `requested = delivered + shortfall`, and the wellfield's `requested = delivered + shortfall`. The
shortfall isn't moved to another well: a well that can't pump its share leaves that share unmet, as a town's
reported total split by fixed shares would. (Making up a dry well's share from the others is an operating rule, not a
fixed share; see "Not built".)

**4. The user is told the sum.** A user that takes its delivered water back (`delivered_input`, B4) gets its
withdrawal at the share the wellfield pumped (`delivered / requested`, over all its wells), as a single reducing
well's user gets its well's share. A user putting its water on the land is held at that share the same way (the
same code as a well's; not tested apart, since it needs SWAT+).

**5. A wellfield's well is the wellfield's only.** A well is in one wellfield at most (refused at load), and its
water is asked only through that wellfield: a user, a water system, `[irrigation]` or a transfer on `well:<w>` of a
wellfield is refused at start-up (`Router.check`), naming the wellfield. Otherwise what a shared well pumped less
would have to be divided between the wellfield and the other user, and the wellfield's `delivered` (the sum of its
wells') would carry the other user's water.

**6. MODFLOW 6 at its own steps.** Each well's share is held as any well's is (`requested = delivered +
held_change`), and the wellfield books its own request and what's held, so its pair closes every day; at the
period's end each well pumps its held volume at the period's mean rate and the wellfield's delivered is their sum.
Building this found a hole: a well over several cells (`cells`) at own steps held none of its cells, so it pumped
nothing and its route booked nothing, and the user's water left the ledger without a pair failing. Fixed first, in
its own commit (`test_a_well_over_several_cells_pumps_at_own_steps`). As before, at own steps a well that pumps less
than held isn't booked as a shortfall [A: all of it]; that is unchanged for wellfields.

**7. Restarts and saving.** A wellfield keeps nothing across a pause: each day's split is from that day's request,
and what a dry well pumps follows from the heads the restart sets back. A restarted run is the unbroken run's,
ledger and heads, to the byte (`test_a_restart_continues_to_the_byte`). Saving at own steps stays refused, as for
any run.

**8. Not with transport, salt or a replay record (yet).** The water a wellfield gives its user is its wells' water
mixed by what each pumped, and the intake's concentration, the land's mass and the replay record would each need
that mixing. Refused at load, as a place of use over several channels (B14) is.

Runs without `[[wellfields]]` are byte-identical: a group's request is split as before (`m3 * w`, one level), and no
account or pair is added. The example builder `build_small_disv` takes new optional arguments (a convertible top
layer, Newton, AUTO_FLOW_REDUCE, the WEL package's cells); at their defaults it writes the same files as before.

## Checked (`tests/test_wellfields.py`, `examples/synthetic/wellfield.toml`)

The example: the small aquifer on its refined DISV grid, a thin convertible top layer over a confined one, a town on
three wells at 0.4, 0.3, 0.3: the model's own well in the top layer on a WEL package with AUTO_FLOW_REDUCE, and two
wells the model doesn't have, added in the second layer. No surface model.

- each well asked its share of the day's request, to the last bit of `m3 * share`;
- the first well pumps about half its share and less each day as its cell dries; its shortfall is the wellfield's;
  the added wells pump all of theirs; every pair closes, per well and in total;
- MODFLOW 6's own WEL flows on the last day are what each well booked, and the wellfield's delivered is their sum;
- the groundwater budget's pumping is the wellfield's delivered water: each well counted once;
- a user taking its delivered water back gets its withdrawal at the wellfield's share, the next day;
- on a structured grid (DIS): the synthetic model's own well and an added one, half each;
- at MODFLOW 6's own steps, a well over two cells among the three: what's held each day, nothing pumped before the
  period's end, and over the period what the daily run pumps, well by well;
- a restart on day 5 of 12, to the byte;
- refused: shares that don't sum to 1, a share at or below 0 or not a number, a route that isn't a `[[wells]]`
  well, a well in two wellfields, a wellfield named twice, transport, salt and replay, a wellfield's well asked for
  directly, and a wellfield that isn't one.

## Not built

- **A dry well's share moved to the others** (a town running its other wells harder). That's an operating rule on
  the wellfield, like a system's priority sources; a later round if a study needs it.
- **Shares that change with time** (a well brought on line, one retired). A dated table of shares, as a water
  system's `outfall_shares` has, is the likely form.
- **Transport, salt and replay**, above.
- **Beside HEC-HMS and HEC-RAS** (PR #139, not yet merged): nothing here depends on the surface model, and once
  #139 merges a wellfield works beside the HEC slots as a well does. A case for `tests/test_hec_mf6.py` (the
  example's town on a wellfield) should follow the merge.
