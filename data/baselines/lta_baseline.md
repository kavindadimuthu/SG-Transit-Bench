# LTA network baseline

Existing LTA services clipped to each instance (distinct routes after de-duplication), evaluated with `sgtb.evaluate` (symmetric routes, 5-min transfer penalty, calibrated bus travel times). Demand window: weekday daily, trips per day.

| instance             |   n_nodes |   n_routes |   ATT_min |   RTT_min |    d0 |    d1 |   d2 |   d_un |   node_coverage_pct |
|:---------------------|----------:|-----------:|----------:|----------:|------:|------:|-----:|-------:|--------------------:|
| SG-Z15-ChoaChuKang   |        15 |         24 |      7.46 |    924.44 | 98.99 |  1.01 | 0    |   0    |              100    |
| SG-Z15-JurongWest    |        15 |         22 |      7.74 |    728.19 | 99.71 |  0.29 | 0    |   0    |              100    |
| SG-Z15-Woodlands     |        15 |         18 |      9.07 |    676.91 | 99.2  |  0.8  | 0    |   0    |              100    |
| SG-Z15-Yishun        |        15 |         26 |      6.06 |    881.9  | 99.65 |  0.35 | 0    |   0    |              100    |
| SG-Z20-ChoaChuKang   |        20 |         34 |      6.92 |   1135.47 | 98.84 |  1.16 | 0    |   0    |              100    |
| SG-Z20-JurongWest    |        20 |         27 |      8.14 |    943.68 | 99.65 |  0.35 | 0    |   0    |              100    |
| SG-Z20-Woodlands     |        20 |         21 |      9.53 |    846.55 | 99.27 |  0.73 | 0    |   0    |              100    |
| SG-Z20-Yishun        |        20 |         29 |      5.94 |    919.16 | 99.68 |  0.32 | 0    |   0    |              100    |
| SG-Z40-ChoaChuKang   |        40 |         50 |      6.92 |   1568.56 | 99.15 |  0.84 | 0    |   0    |              100    |
| SG-Z40-JurongWest    |        40 |         40 |      7.49 |   1479.88 | 98.26 |  1.74 | 0    |   0    |              100    |
| SG-Z40-Woodlands     |        40 |         39 |      8.56 |   1337.18 | 98.85 |  1.12 | 0.03 |   0    |              100    |
| SG-Z40-Yishun        |        40 |         42 |      6.26 |   1313.83 | 98.66 |  1.34 | 0    |   0    |              100    |
| SG-S-JurongWest      |        71 |         34 |      6.22 |    730.53 | 99.6  |  0.4  | 0    |   0    |               98.59 |
| SG-S-Tampines        |        71 |         35 |      5.37 |    770.64 | 97.46 |  2.46 | 0.09 |   0    |              100    |
| SG-S-Woodlands       |        71 |         28 |      7.42 |    628.79 | 95.38 |  0.95 | 0.63 |   3.04 |              100    |
| SG-S-Yishun          |        68 |         41 |      5.42 |    958.87 | 95.83 |  4.16 | 0.01 |   0    |              100    |
| SG-M-Bedok           |       206 |         82 |      6.47 |   2582.39 | 96.45 |  3.26 | 0.16 |   0.12 |               98.54 |
| SG-M-JurongWest      |       186 |         57 |      7.39 |   1935.19 | 99.21 |  0.77 | 0.02 |   0    |              100    |
| SG-M-SengkangPunggol |       168 |         73 |      5.92 |   2013.87 | 95.7  |  4.27 | 0.03 |   0    |              100    |
| SG-M-Yishun          |       124 |         53 |      5.88 |   1652.75 | 95.57 |  4.39 | 0.04 |   0    |              100    |
| SG-L-CBD             |       448 |        135 |      8.54 |   6536.22 | 80.13 | 14.28 | 2.8  |   2.8  |               96.88 |
| SG-L-Tampines        |       410 |        123 |      7.46 |   5613.24 | 97.71 |  2.21 | 0.07 |   0    |               99.27 |
| SG-L-ToaPayoh        |       378 |        144 |      7.45 |   5172.93 | 88.85 |  7.98 | 1.67 |   1.5  |               98.15 |
| SG-XL-Island         |      3025 |        658 |     10.95 |  50458    | 92.36 |  6.26 | 0.87 |   0.51 |               99.17 |

## Compact setting (zone instances)

A few real LTA routes that form a connected network serving every zone (greedy cover, `baseline_routes_cover.txt`).

| instance           |   n_nodes |   n_routes |   ATT_min |   RTT_min |    d0 |    d1 |   d2 |   d_un |   node_coverage_pct |
|:-------------------|----------:|-----------:|----------:|----------:|------:|------:|-----:|-------:|--------------------:|
| SG-Z15-ChoaChuKang |        15 |          5 |      8.55 |    237.3  | 90.62 |  9.38 | 0    |   0    |                 100 |
| SG-Z15-JurongWest  |        15 |          4 |     10.94 |    189.02 | 84.34 | 15.66 | 0    |   0    |                 100 |
| SG-Z15-Woodlands   |        15 |          4 |     15.1  |    175.91 | 78.1  | 21.35 | 0.55 |   0    |                 100 |
| SG-Z15-Yishun      |        15 |          3 |      8.69 |    150.88 | 78.16 | 20.85 | 0.99 |   0    |                 100 |
| SG-Z20-ChoaChuKang |        20 |          5 |     11.81 |    226.54 | 83.16 | 15.72 | 1.12 |   0    |                 100 |
| SG-Z20-JurongWest  |        20 |          5 |     10.36 |    260.49 | 79.5  | 20.5  | 0    |   0    |                 100 |
| SG-Z20-Woodlands   |        20 |          6 |     11.61 |    291.4  | 83.24 | 16.76 | 0    |   0    |                 100 |
| SG-Z20-Yishun      |        20 |          5 |      7.27 |    224.82 | 83.88 | 15.79 | 0.32 |   0    |                 100 |
| SG-Z40-ChoaChuKang |        40 |          8 |     11.3  |    311.44 | 65.38 | 31.32 | 3.22 |   0.08 |                 100 |
| SG-Z40-JurongWest  |        40 |          7 |     11.36 |    340.16 | 65.17 | 34.57 | 0.26 |   0    |                 100 |
| SG-Z40-Woodlands   |        40 |         11 |     10.56 |    447.47 | 76.27 | 23.32 | 0.24 |   0.18 |                 100 |
| SG-Z40-Yishun      |        40 |          8 |      8.71 |    369    | 72.72 | 26.13 | 1.15 |   0    |                 100 |

Every predefined period (sgtb.od.PERIODS) and both variants are in `lta_baseline.csv`.
