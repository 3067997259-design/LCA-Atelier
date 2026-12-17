"""Small, reproducible variations in the location of a page below a sitter."""

import sys
from .gaze_move import draw_gaze, test


def scan(offset):
    def move(a, e, amount):
        return draw_gaze(a, e, amount, lateral=e["image_direction"] * offset)

    return move


if __name__ == "__main__":
    offset = float(sys.argv[3])
    test(sys.argv[1], float(sys.argv[2]), scan(offset), offset)
