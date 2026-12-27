# A coupled basin in C++

SWAT+, MODFLOW 6 and a water user, coupled two ways in one C++ program, a day at a time. It shows C++ BMI models working
together with no Python running, and its answer is checked against Basin Ledger's.

It is an example to read and copy from, not a second Basin Ledger. It has one channel, one aquifer and one user, wired
by name in the code. A study belongs in Basin Ledger, which reads the wiring from a config and has the rest: maps, many
users, rules, transport, restarts.

| File | |
|---|---|
| [coupled.cxx](coupled.cxx) | the program: the coupled day, and the checks that water leaving one model enters another |
| [plant.hxx](plant.hxx) | the water user, a small `bmi::Bmi` model with hourly steps |
| [modflow6.hxx](modflow6.hxx) | MODFLOW 6's library, loaded at run time, with a say between its iterations |
| [river.hxx](river.hxx) | the river cells, which can't lose more water than the channel carries |
| [check.py](check.py) | makes the inputs, runs this program and Basin Ledger, and compares them |

SWAT+ comes through [swatplus-bmi](https://github.com/northlinehydrology/swatplus-bmi)'s C++ wrapper.

## The day

1. The plant runs its 24 hours and says what it pumps.
2. SWAT+ runs its day, with yesterday's exchange between the aquifer and the channel put in the channel.
3. MODFLOW 6 runs its day, on SWAT+'s recharge and the plant's pumping. If the river's cells would lose more than the
   channel has, their stages are lowered between MODFLOW 6's iterations until the loss fits.
4. MODFLOW 6's exchange with the river is SWAT+'s for tomorrow. If the channel couldn't supply all of a loss, it owes
   the rest and pays it the next day.

## Build and check

macOS or Linux, with a C++17 compiler, CMake 3.22 or later, and a checkout of swatplus-bmi from after 0.28.0. From the
root of this repository:

```bash
uv run python examples/synthetic/fetch.py --get          # SWAT+ and MODFLOW 6, if they aren't here yet
cmake -S examples/cpp -B build/cpp-example -DSWATPLUS_BMI=../swatplus-bmi
cmake --build build/cpp-example
uv run python examples/cpp/check.py build/cpp-example/coupled
```

The C++ wrapper runs only the SWAT+ built from its own sources, so the checkout and the installed swatplus-bmi have to
be the same version. With the wrapper installed (`cmake --install`), give its folder as `CMAKE_PREFIX_PATH` in place of
`SWATPLUS_BMI`.

To run the program by itself, on a folder `check.py --folder` made:

```bash
SWATPLUS_EXCHANGE=$(uv run swatplus-bmi where) LIBMF6=<libmf6> build/cpp-example/coupled <folder>/cpp results.csv
```

## How close the two are

Over the example's 5,113 days, the channel's flow, the head at the well, the exchange, what the channel owes and the
plant's water are the same to the last bit. In that time the river's loss is held to the channel's water on 67 days and
the channel owes water on 100. Totals over the model's 100 cells agree to about 15 digits, since the cells are added in
another order. Two choices make this possible:

- SWAT+ computes in single precision and its wrapper gives doubles. The program drops the digits past single precision,
  as Basin Ledger does. With them kept, the largest difference in any column is one part in 10 million.
- The compiler is told not to fuse a multiply and an add into one rounding (`-ffp-contract=off`), which Python's
  arithmetic never does.

## Another model in its place

`RunUser` takes any `bmi::Bmi` with the plant's variable names. A model of the land or the channels in SWAT+'s place
needs a daily step, recharge, the channel's flow, and a way to put water in the channel or take it out, with the amount
it really took read back. MODFLOW 6 is not behind `bmi::Bmi` here, because holding the river's loss needs a say inside
its time step and BMI has no function for that.
