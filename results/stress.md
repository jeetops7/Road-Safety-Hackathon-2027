# Failure cases (SIMULATED, assumed speeds and unit sites)

## 1. Night versus day (same crash, km 52 Pune-bound)
- night 19:30: CASE-001 km 52.0 pune_bound: first unit on scene +19.0 min, first hospital +55.0 min, definitive care +55.0 min, rules T2,T5,H1,H2,E2,E5
- day 12:00: CASE-001 km 52.0 pune_bound: first unit on scene +16.0 min, first hospital +48.0 min, definitive care +48.0 min, rules T2,T5,H1,H2,E2,E5
Night is slower because every speed is lowered (assumed 80 to 70 km/h for ambulances). It is slower, not broken.

## 2. No mobile data: location only from the operator's chainage (+/-500 m)
- phone GNSS (+/-50 m): CASE-001 km 52.0 pune_bound: first unit on scene +19.0 min, first hospital +55.0 min, definitive care +55.0 min, rules T2,T5,H1,H2,E2,E5
- operator chainage (+/-500 m): CASE-001 km 52.0 pune_bound: first unit on scene +19.0 min, first hospital +55.0 min, definitive care +55.0 min, rules T2,T5,H1,H2,E2,E5
The case is flagged 'operator chainage +/-500 m' in the UI. The engine still dispatches; a +/-0.5 km error is under one minute of driving at 80 km/h, but a wrong carriageway is a much bigger error (see 3).

## 3. Wrong carriageway: the same km 30 crash entered on each carriageway
- AMB-1 (on pune_bound, km 30.68): ETA to km 30 if the crash is Pune-bound 43.2 min, if Mumbai-bound 2.9 min
- AMB-2 (on mumbai_bound, km 71.91): ETA to km 30 if the crash is Pune-bound 76.3 min, if Mumbai-bound 35.9 min
- Carriageway NOT stated (call ticket with chainage only): the engine computed both sides {'pune_bound': 43.2, 'mumbai_bound': 2.9}, planned on the worse one (pune_bound), dispatched ['AMB-1'] and flagged carriageway_unconfirmed=True until a crew update or GNSS fix. The cost of planning on the worse side: if the crash is really on the better side, the plan (ETAs, E2 volunteers, hospital timing) is pessimistic until confirmed. The operator should get the carriageway on the call.
A unit can only change carriageway at an interchange (assumed 2 min turn), so the carriageway matters a lot: the same km can be 3 min or 43 min away. A carriageway that is NOT stated is now handled (planned on the worse side, flagged). A carriageway that is stated but WRONG is still not detected: the engine dispatches on the wrong ETAs until a crew update or a better location fix corrects it.

## 4. Two crashes at once (km 30 Pune-bound and km 31 Mumbai-bound, same minute, both trapped/unresponsive)
- BEFORE: E2 reserve 0 (old behaviour)
  - CASE-001 (pune_bound): first ambulance on scene +44 min; first hospital +54.0; definitive care +130.1 min; E2 held: False; ambulances ['AMB-1', 'AMB-2']
  - CASE-002 (mumbai_bound): first ambulance on scene +68 min; first hospital +77.0; definitive care not reached within 150 min; E2 held: False; ambulances ['AMB-1']
- AFTER: E2 reserve 1
  - CASE-001 (pune_bound): first ambulance on scene +44 min; first hospital +54.0; definitive care +130.1 min; E2 held: True; ambulances ['AMB-1', 'AMB-2']
  - CASE-002 (mumbai_bound): first ambulance on scene +36 min; first hospital +45.0; definitive care +121.1 min; E2 held: False; ambulances ['AMB-2', 'AMB-1']
With a reserve of 1 the second ambulance stays free, so the second crash gets its own ambulance instead of waiting for the first crash's ambulance to return. The cost: the first crash no longer gets a speculative second ambulance at once (E2 held); its second patient is picked up when an ambulance frees up (the 'patients still on scene' dispatch). A T3 mass casualty is exempt from the reserve.
- Crash-to-care is DEFINITIVE care: arrival at a hospital that meets the need, including the 40 min handling delay and the second leg when we stabilise first (E3). The transfer leg is projected, not animated.
