"""Numbers shared by the stage 1 scripts. How things look is set in settings/look.py instead."""

# Blender units per km for Apophis. Its positions are measured from its own centre: far from
# the origin, Blender's single precision couldn't tell neighbouring particles apart.
UNITS_PER_KM = 50.0

# Surface style: telling the body from loose pieces (fragments.py)
INTACT_SIZE_RATIO = 1.15       # until the body has grown this much, treat it as one piece
MIN_CLUSTER_FRAC = 0.50        # widen the search until one cluster holds this share of particles
LINK_FACTOR_INIT = 2.5         # particles this many typical spacings apart are connected
LINK_FACTOR_MAX = 40.0
FRAGMENT_MIN_MASS_FRAC = 0.05  # a piece needs this share of the mass to get its own mesh
MAX_LOOSE_PARTICLES = 50_000
