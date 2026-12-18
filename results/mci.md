# Mass casualty: S2 bus rollover (SIMULATED)

20 casualties reported by the crew, 8 of them walking wounded (T6-minor). Severity Mass casualty (T3).
NHAI fleet: 2 ambulances. State 108 back-up (ASSUMED): 4 ambulances at Panvel, Khopoli, Lonavala and Talegaon, modelled at the expressway exits, callable only by T3, with an ASSUMED extra activation delay of 10 min. Stretcher patients ride one per trip; walking wounded share a trip (ASSUMED up to 4) to the nearest casualty department.

| state 108 back-up | walking wounded share a transport | on scene at 60 min | at 90 min | at 150 min | last patient leaves the scene | ambulances used |
|---|---|---|---|---|---|---|
| no | no | 18 | 17 | 16 | +694 min | 2 (AMB-1, AMB-2) |
| no | yes | 18 | 17 | 16 | +483 min | 2 (AMB-1, AMB-2) |
| yes | no | 17 | 13 | 8 | +250 min | 6 (108-KHO, 108-LON, 108-PAN, 108-TAL, AMB-1, AMB-2) |
| yes | yes | 17 | 13 | 8 | +178 min | 6 (108-KHO, 108-LON, 108-PAN, 108-TAL, AMB-1, AMB-2) |

'On scene' = reported casualties not yet driven away. Ambulance trips to the hospital are long here (the T3 target hospital is about 26 min away, then about 38 min back), so each ambulance clears about one stretcher patient an hour.
Walking wounded go after all stretcher patients, so sharing a transport changes nothing in the first 150 min; it only shortens the tail (last column).
Limits: no bus or other mass transport for walking wounded; no triage tags beyond walking / not walking; 108 availability on the night is assumed, not known.
