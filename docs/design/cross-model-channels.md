# One channel in several groundwater models

Status: designed and built Jan 2, 2027 (`tests/test_cross_model_channels.py`); the questions at the end are open.
Asked by the Rappahannock study: nine of its SWAT+ channels cross the edge of a 7 km inset.

## The gap

With `[modflow6] models = [...]`, a channel whose river entries fall in two coupled models was refused ("a channel's
reaches are in one model"). A detailed inset placed on a real stream network has channels crossing its edge, so it
couldn't be coupled without a SWAT+ outlet at every crossing. Basin Ledger takes any inset however it was made; cutting
one out of a basin model is another tool's job.

Where a channel was taken to be in one model:

| place | what it assumed | now |
|---|---|---|
| `driver._build_exchanges` | the maps of two models may not share a channel | they may (RIV) |
| `exchange.StreamExchanges.limit` | each model limits its own channels against the whole `available` | one limit over the models that share channels |
| `exchange.StreamExchanges.after_solve` | a later model's result replaces an earlier one's | added up |
| `StreamExchanges.channels`, `lake_lowered` | each channel listed once | each channel once, whichever models it is in |
| `exchange.part_map`, `lake_map` | a drain's or lake's channel has reaches in its own model | the channel may be another model's (RIV) |
| `driver._exchange_models` | only the rivers' map names models | the drains' and lakes' maps count too |
| `driver._enter_exchange` | one model per channel, so no share to book | each model's share booked |
| `exchange.sfr_problems` | a channel's reaches are one chain in one SFR package | unchanged: refused, with the reason |
| `[rivers] exchange_in_stage = "today"` | one model's exchange | unchanged: refused |

`[rivers]` stages, restarts, the owed water, `check_link`, same-day timing and the temperature and balance reports work
by channel, and needed nothing.

## The decision: how one limit is shared

A channel can't lose more than it has (`available`: its flow without today's exchange, less what it owes). In one
model the limit lowers the channel's river and lake stages by one depth, found inside the solve from the heads as they
are, until the net loss fits. With entries in two models solved together, the options are:

- **A. One depth for the channel, across the models (chosen).** After each outer iteration, take every river and lake
  entry of the channel in every model, at its own stage, bottom, conductance and head; add every model's drains'
  seepage to what it has; find the one depth that makes the net loss fit; lower the stages in all the models by it.
  - It is what the single model does, with the entries read from several places. So a model cut in two at the same
    cell size must give the single model's answer, which is a test nobody has to argue about.
  - It is what the limit stands for: a river falling, which falls on both sides of an edge that isn't there in the
    field. A gain in one model pays for a loss in the other, as along one reach.
  - No head is averaged, and no split has to be chosen: how the loss divides follows from the heads and conductances.
- **B. A fixed share of the supply for each model** (by length or conductance). Simple, and the sum can't exceed the
  supply. But water one side doesn't use is lost to the other, a gain in one can't pay for a loss in the other, the
  shares are one more assumption, and the answer depends on where the edge was drawn.
- **C. In turn:** the first model takes what it wants, the next what is left. No water is counted twice, but the
  answer depends on the order the models are listed in, and the loss piles up on one side of the edge.
- **D. Each model limited alone, then both scaled to fit.** Scaling a loss isn't a stage MODFLOW 6 can solve for, so
  it would move after the heads converged, and the budget wouldn't close.

Two things follow from A:

- **The models must be in one solution.** The limit reads both models' heads in the same outer iteration. MODFLOW 6
  solves models joined by a GWF-GWF exchange in one solution anyway. Models sharing a channel but solved apart are
  refused by name.
- **Models that share no channel keep their own limit.** They decide apart, as before, whether their stages have
  settled. One test over all of them would be as right, but would change existing runs in their last digits.

## The rest

- **Drains and lakes at a fixed stage** follow: each is part of the channel's one balance, and it doesn't matter
  which model holds it. A drain or lake may belong to a channel with no river entry in its own model, or sit in a
  model with no river package. A lake's channel must still be one the rivers or drains couple. Rows of the drains'
  or lakes' map for a model the rivers' map didn't name were dropped without a word when two other models had rivers;
  they are coupled now.
- **The ledger.** The channel's accounts stay one each (`exchange:<c>:due`, `applied`, `to_stream`, `owed`, ...). A
  channel in several models also has each model's share, `exchange:<c>:to_stream:<model>`, the model's rivers, drains
  and lakes together, paired every day with `to_stream`. Runs without such a channel have no new account. Each
  model's closure already counts its own river, drain and lake flows.
- **Restarts** keep each model's list of depths (`limit_lowered`), as now. A shared channel's depth is in each.
- **Wells and returns to the ground.** A `[[wellfields]]` entry over wells in several models already works: each
  `[[wells]]` entry names its own model. One `[[wells]]` or `[[ground]]` entry's `cells` are in one model (`model`), and
  a user's return takes one route, so a return area on both sides of an edge can't be written yet. See the questions.

## SFR: still refused

A channel split between two SFR packages isn't the same problem:

- SFR has no shared limit to move. Each reach loses what reaches it, so the water has to get from the last reach in one
  model to the first in the other inside the solve. That is the mover between models. Today a channel's water goes in
  at one top reach, and a move within a channel is refused.
- Putting the channel's water in at the top of each part would count it twice. Splitting it needs the upper part's loss
  before the solve that finds it.
- A channel can cross an edge more than once, so it can have several parts in each model, in an order only the stream
  geometry knows. The line-up rule (one chain, one top reach) would have to run across packages and their mover.

It could be built by leaving the move within a channel uncut and checking the chain across both packages. No study
needs it. A SWAT+ outlet at the crossing works today, as on Pleasant Lake, and so does RIV.

Drains and lakes of another model's channel are refused with SFR as well: the line-up rule wants every coupled channel
to have a top reach in the package.

## `[rivers] exchange_in_stage = "today"`: leave it refused

It could follow from A: each channel's depth found from all its entries, in every model. It would also need the channel
network's levels to index entries of several models, the maps' agreement checked per model, and its own split-model
test. No run asks for it: the study works with "yesterday". Same-day timing needs "today", so it stays one-model too.
Build it when a study needs either.

## For Andrew

1. **A `model` column in the `cells` CSV of `[[wells]]` and `[[ground]]`** (a row without one is the entry's `model`, or the
   first). It is how every other map names a row's model, existing files read as before, and it is the only way one
   return area can lie on both sides of an edge. It adds to the config format, so it isn't built. Recommended.
2. **SFR and `exchange_in_stage = "today"`**: leave both refused until a study needs them. Recommended.
