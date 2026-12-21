"""The larger thumbnails kept beside the small one, so a screen can pick its size."""

from typing import Final

# The longest side, in pixels, of each larger thumbnail, smallest first. The small
# thumbnail every photo has (320) is not listed. A size is kept only for a photo that
# is bigger than it, since a thumbnail is never enlarged.
THUMBNAIL_SIZES: Final = (640, 1280)
