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
