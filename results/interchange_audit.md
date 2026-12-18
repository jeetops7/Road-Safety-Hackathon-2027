# Interchange audit

Source: OSM `highway=motorway_junction` nodes in the corridor bounding box (cached Overpass response, 36 nodes). A node counts as an interchange of the expressway if it is within 1.5 km of the Pune-bound line; nodes further away belong to other roads (Navi Mumbai, the old NH 48, Pune city) or to the old Khandala/Lonavla alignment, which is 1.9 to 2.9 km off our line.

## Every OSM junction node within 5 km of the line

| chainage km | distance to line m | OSM node | name | ref | used in corridor.json |
|---|---|---|---|---|---|
| 0.0 | 4661 | node/12137334638 | Panvel T Junction |  | no (more than 1.5 km off the line) |
| 4.5 | 2118 | node/7559768164 | Palaspa Junction |  | no (more than 1.5 km off the line) |
| 6.2 | 0 | node/315831361 |  |  | yes |
| 7.6 | 130 | node/245655914 |  |  | yes |
| 7.6 | 263 | node/7391787527 |  |  | yes |
| 7.9 | 20 | node/315828799 |  |  | yes |
| 30.8 | 28 | node/2305256793 | Khalapur |  | yes |
| 31.3 | 0 | node/245651847 | Khopoli |  | yes |
| 37.8 | 136 | node/11925445636 | Khopoli Exit |  | yes |
| 41.1 | 1878 | node/245651039 | Khandala Exit |  | no (more than 1.5 km off the line) |
| 48.5 | 2867 | node/1131077113 |  |  | no (more than 1.5 km off the line) |
| 48.7 | 2379 | node/533742997 | Lonavla Exit |  | no (more than 1.5 km off the line) |
| 58.7 | 19 | node/533748481 |  |  | yes |
| 74.0 | 0 | node/315811119 | Talegaon | 14 | yes |
| 74.1 | 20 | node/315810348 |  | 14 | yes |
| 74.8 | 0 | node/13327556608 |  |  | yes |
| 75.9 | 3638 | node/12317647657 | Chatrapati shivaji maharaj chawk |  | no (more than 1.5 km off the line) |
| 77.5 | 1 | node/315806090 |  | 15 | yes |
| 85.0 | 76 | node/2302230032 |  |  | yes |

## Interchanges in `data/corridor.json` after merging nodes within 0.5 km (14)

| chainage km | name | source | gap to previous km |
|---|---|---|---|
| 0.0 | corridor start (Kalamboli) | assumed (ASSUMED stand-in) |  |
| 6.21 | junction | osm_motorway_junction | 6.2 |
| 7.63 | junction | osm_motorway_junction | 1.4 |
| 7.64 | junction | osm_motorway_junction | 0.0 |
| 7.87 | junction | osm_motorway_junction | 0.2 |
| 30.85 | Khalapur | osm_motorway_junction | 23.0 |
| 31.3 | Khopoli | osm_motorway_junction | 0.4 |
| 37.82 | Khopoli Exit | osm_motorway_junction | 6.5 |
| 58.71 | junction | osm_motorway_junction | 20.9 |
| 74.03 | Talegaon | osm_motorway_junction | 15.3 |
| 74.07 | 14 | osm_motorway_junction | 0.0 |
| 74.78 | junction | osm_motorway_junction | 0.7 |
| 77.51 | 15 | osm_motorway_junction | 2.7 |
| 85.04 | junction | osm_motorway_junction | 7.5 |

**Largest gap between turning points: 23.0 km (km 7.9 to 30.9).** Next: 20.9 km (km 37.8-58.7), 15.3 km (km 58.7-74.0).

## Is that realistic?

- The expressway is access-controlled with few exits, and OSM tags the path from about km 36 to 50 on our axis as "Mumbai - Pune Expressway Missing Link" ways (a newer alignment with no junction nodes), so long gaps are plausible. The two largest gaps match stretches where OSM has no junction node near the line.
- We could NOT confirm the list against an NHAI interchange list, so it is not corrected. If real exits are missing from OSM, wrong-carriageway ETAs are OVERestimated.
- Emergency median openings, which expressways may have for response vehicles, are not in OSM and are not modelled. If they exist, a unit could cross sooner than our model allows.
- Two nodes (km 7.63 and 7.64) and a few others are the same junction split over several OSM nodes; they are merged within 0.5 km.
- Replace with: the NHAI interchange and median-opening list with chainage.
