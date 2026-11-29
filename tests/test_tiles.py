"""Testy siatki kafelków i opisu warstw kafelków, bez bazy."""

import pytest

from spacerownik.queries.tiles import LAYERS, TileLayer, tile_count, tile_for


@pytest.mark.parametrize(
    ("lon", "lat", "z", "expected"),
    [
        (0.0, 0.0, 0, (0, 0)),
        (0.0, 0.0, 1, (1, 1)),
        (-180.0, 85.0, 4, (0, 0)),
        (179.999, -85.0, 4, (15, 15)),
        # Punkt spoza zasięgu Web Mercator trafia do skrajnego kafelka
        (200.0, 89.9, 3, (7, 0)),
    ],
)
def test_tile_for_known_points(lon, lat, z, expected):
    assert tile_for(lon, lat, z) == expected


def test_tile_for_czestochowa_and_next_level_halves_tile():
    x, y = tile_for(19.125, 50.81, 16)
    x2, y2 = tile_for(19.125, 50.81, 17)

    # Częstochowa: północna półkula, wschodnia półkula – kafelek w prawej górnej ćwiartce siatki
    assert tile_count(16) / 2 < x < tile_count(16) and 0 < y < tile_count(16) / 2
    assert (x2 // 2, y2 // 2) == (x, y)


def test_every_layer_is_described_with_minimum_zoom():
    assert set(LAYERS) == set(TileLayer)
    assert {layer: spec.min_zoom for layer, spec in LAYERS.items()} == {
        TileLayer.DZIALKI: 14,
        TileLayer.BUDYNKI: 14,
        TileLayer.STREFY: 10,
        TileLayer.REGULACJE: 12,
    }


def test_building_layer_has_height_and_its_source_from_heights_table():
    spec = LAYERS[TileLayer.BUDYNKI]

    # LEFT JOIN: budynek bez przeliczonej wysokości też jest w kafelku (z pustymi atrybutami wysokości)
    assert spec.join.startswith("LEFT JOIN spacerownik.budynek_wysokosc w")
    assert "AS wysokosc," in spec.attributes and "AS zrodlo_wysokosci," in spec.attributes
    # Budynek poza strefą planu też jest w kafelku (bez limitu i oceny przekroczenia)
    assert "LEFT JOIN LATERAL" in spec.join and spec.attributes.endswith("AS przekroczona_wysokosc")
