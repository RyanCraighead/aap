from aap_platform.overlay import WindowRect, companion_geometry


def test_companion_geometry_tracks_target_and_clamps_top():
    assert companion_geometry(WindowRect(100, 80, 900, 680), 40) == (100, 40, 800, 40)
    assert companion_geometry(WindowRect(10, 20, 210, 220), 38) == (10, 0, 320, 38)
