"""Physical limits every link in the route graph must satisfy.

build_nav.py removes links outside these limits and check_nav.py refuses to export a
graph that still contains one. Heights are those of the grid nodes the link joins, not
of the mesh edges it came from, because the grid node is what a route follows.
"""
WALK_MAX_SLOPE = 1.25    # height change / horizontal distance for an ordinary walking link
SAME_CELL_DH = 1.0       # height change allowed on a walking link inside one grid cell
EXTRA_MAX_CELLS = 3      # cells a walking link stored as an explicit pair may span
import os
LEDGE_MAX_RISE = float(os.environ.get('NAV_MAX_UP', 2.0)) + 0.5     # metres a ledge link may go up (a jump, or Torrent)
MOUNTED_MAX_RISE = 3.5   # metres a ledge link may go up on open-world ground, where Torrent's double jump is at hand
LEDGE_MAX_FALL = 16.0    # metres a ledge link may go down (a fall of 16 m costs no health; 20 m kills)
LEDGE_MAX_GAP = 12.0     # horizontal metres a ledge link may span
CONNECTOR_MAX_OFFSET = 15.0   # metres a hand-written link's end may lie from the grace it names
CONNECTOR_MAX_DH = 3.0        # metres its stated height may differ from the ground found there
