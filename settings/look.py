"""How renders look: colours, sizes, lights and camera. Edit this file to change the style.

Colours are (red, green, blue, 1), each from 0 to 1. Distances are Blender units: 50 per km
for Apophis. Changing a value here doesn't change the output folder's name, so use --out
if you want to keep an earlier render. Try changes with --preview first.
"""

# ---- Particles (spheres style)
PARTICLE_SIZE = 1.0          # times the smoothing length; 0.5 halves every sphere
ROCK_COLOUR = (0.35, 0.30, 0.25, 1.0)  # used when assets/rock.blend is absent
ROCK_ROUGHNESS = 0.9         # 0 = mirror, 1 = matt
SPHERE_SEGMENTS = 12         # more segments and rings = rounder, slower spheres
SPHERE_RINGS = 8

# Each particle gets its own random shade within these limits
COLOUR_VARIATION = True
BRIGHTNESS_RANGE = (0.85, 1.15)
HUE_RANGE = (0.48, 0.52)     # 0.5 = unchanged
SATURATION_RANGE = (0.9, 1.1)
TINT_FROM = (0.449, 0.414, 0.37, 1.0)  # a tint between these two is multiplied in
TINT_TO = (0.86, 0.91, 1.0, 1.0)

# ---- Surface style (PARTICLE_SIZE applies to its loose particles, not to the mesh)
SURFACE_COLOUR = (0.38, 0.32, 0.27, 1.0)
LOOSE_PARTICLE_COLOUR = (0.35, 0.30, 0.25, 1.0)
SURFACE_ROUGHNESS = 0.85     # mesh and loose particles
LOOSE_PARTICLE_DETAIL = 3    # 1 = blocky, 5 = very round

# ---- Lights
SUN_BRIGHTNESS = 10.0
SUN_SOFTNESS = 0.00931       # the Sun's angular size in radians; larger = softer shadows
SUN_DIRECTION = (1.0, 0.0, 0.0)  # towards the Sun, for runs that don't contain it
CAMERA_LIGHT_BRIGHTNESS = 20000.0  # lamp at the camera that fills in shadows (spheres style)

# ---- Camera
CAMERA_FOV = 70.0            # degrees; --fov overrides it
CAMERA_DISTANCE = 150.0      # from the middle of the body
BODY_CAMERA_AZIMUTH = 45.0   # degrees; when the camera ignores Earth
BODY_CAMERA_ELEVATION = 20.0
EARTH_CAMERA_ANGLE = 30.0    # --camera auto with Earth: how far off the Earth line it sits
CHASE_CAMERA_DROP = 1 / 3    # earth_chase: how far below the middle Apophis sits (1 = bottom edge)
FIXED_CAMERA_TILT = 20.0     # earth_fixed
FIXED_CAMERA_MARGIN = 1.15   # earth_fixed: space around the path
FIXED_CAMERA_WINDOW = 3.0    # earth_fixed: frame the path within this many closest-approach distances

# ---- Earth, Moon, Sun
EARTH_OCEAN_ROUGHNESS = 0.45  # with assets/earth.blend: sun glint on water. None = as in the file
EARTH_SPECULAR = 0.25
MOON_COLOUR = (0.55, 0.55, 0.55, 1.0)
SUN_COLOUR = (1.0, 1.0, 1.0, 1.0)

# Lens flare, when the Sun is in shot. Strengths and size run from 0 to 1, but small values
# go a long way: a bloom strength of 1 washes out the whole picture.
FLARE_THRESHOLD = 100.0      # only things brighter than this flare. Lit rock is about 3
FLARE_BLOOM_SIZE = 0.5
FLARE_BLOOM_STRENGTH = 0.005
FLARE_STARBURST_STRENGTH = 0.01
FLARE_GHOSTS = True          # faint discs opposite the Sun
