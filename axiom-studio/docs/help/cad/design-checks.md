# Design checks
Tools: Design checks
Keywords: rule, wall thickness, hole, fillet radius, edge distance, title block, DFM

**Tools > Design checks** compares the part and the drawing settings with rules you edit: minimum wall thickness, hole diameter, fillet radius, hole-to-edge distance, dimensions shown on the drawing and required title block fields. A rule value of 0 turns it off. Findings are listed in the panel and in the Problems tab.

How it measures: wall thickness is a ray from sample points on every flat face straight into the part; hole diameters come from concave round faces spanning 170 degrees or more; fillets are round faces spanning less; hole-to-edge is measured in the face the hole opens in. Curved walls, tapers and threads are not judged. This is an engineering aid, not a manufacturing sign-off.
