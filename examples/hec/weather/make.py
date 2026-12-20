"""weather/tifton.csv: three days of made-up hourly rain for the HEC examples (Sep 3 to 5, 1998, the days of HEC-RAS's
groundwater interflow example). A storm on the first morning, a dry day, a shower on the third afternoon. The numbers
mean nothing; they give HEC-HMS's subbasin a storm to take hour by hour."""

from pathlib import Path

rain = {(0, h): mm for h, mm in zip(range(6, 12), (2.0, 5.0, 8.0, 4.0, 1.0, 0.5))}
rain.update({(2, h): mm for h, mm in zip(range(14, 17), (3.0, 6.0, 2.0))})
lines = ["time,precipitation"]
for d in range(3):
    for h in range(24):
        lines.append(f"1998-09-{3 + d:02d}T{h:02d}:00,{rain.get((d, h), 0.0)}")
Path(__file__).with_name("tifton.csv").write_text("\n".join(lines) + "\n")

# weather/tifton_winter.csv: a made-up winter week for the snow example (Jan 5 to 11, 1998): three cold days with
# snow on the first two, then a thaw with rain on the fifth; the temperature swings 8 degC a day. One hour past the
# run's end, so the last hour's temperature has its end. The numbers mean nothing.
import math

snow = {(0, h): mm for h, mm in zip(range(4, 12), (1.0, 2.0, 3.0, 4.0, 3.0, 2.0, 1.0, 0.5))}
snow.update({(1, h): mm for h, mm in zip(range(14, 20), (1.0, 2.0, 2.0, 1.5, 1.0, 0.5))})
snow.update({(4, h): mm for h, mm in zip(range(8, 14), (1.0, 3.0, 5.0, 4.0, 2.0, 1.0))})
lines = ["time,precipitation,temperature"]
for k in range(6 * 24 + 1):
    d, h = divmod(k, 24)
    mean = -6.0 if d < 3 else 7.0
    t = mean + 4.0 * math.sin(2 * math.pi * (h - 9) / 24)
    lines.append(f"1998-01-{5 + d:02d}T{h:02d}:00,{snow.get((d, h), 0.0)},{t:.3f}")
Path(__file__).with_name("tifton_winter.csv").write_text("\n".join(lines) + "\n")

# weather/tifton_eto.csv: made-up daily reference ET for the Specified ET example (Sep 3 to 5, 1998), mm a day, in the
# layout a study's gridMET ETo comes in (date, a column per place). Values that 24 doesn't divide evenly in binary, so
# spreading them over the hours is checked to the bit. The numbers mean nothing.
lines = ["date,tifton"] + [f"1998-09-{3 + d:02d},{v}" for d, v in enumerate((4.37, 5.21, 3.93))]
Path(__file__).with_name("tifton_eto.csv").write_text("\n".join(lines) + "\n")

# weather/tifton_month.csv: a made-up month of hourly rain for MODFLOW 6 under HEC-HMS (Sep 3 to Oct 2, 1998): the
# three days of tifton.csv, then a storm every fifth day, alternating 40 mm and 10 mm over six hours. The numbers mean
# nothing; they give the soil and the groundwater layers water to pass to the aquifer, and the loop days to be timed.
import datetime as dt

month = dict(rain)
for d in range(5, 30, 5):
    total = 40.0 if (d // 5) % 2 else 10.0
    month.update({(d, h): total * w for h, w in zip(range(10, 16), (0.1, 0.2, 0.3, 0.2, 0.1, 0.1))})
lines = ["time,precipitation"]
for d in range(30):
    day = dt.date(1998, 9, 3) + dt.timedelta(days=d)
    for h in range(24):
        lines.append(f"{day.isoformat()}T{h:02d}:00,{round(month.get((d, h), 0.0), 6)}")
Path(__file__).with_name("tifton_month.csv").write_text("\n".join(lines) + "\n")
