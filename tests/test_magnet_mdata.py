"""
Test the /api/magnets/{id}/mdata route.

The route must return the magnet configuration (as /api/sites/{id}/mdata does for
sites) without requiring a working directory.
"""

from unittest.mock import patch

from python_magnetdb.routes.api import magnets


def test_mdata_returns_magnet_config():
    config = {"geom": "M1.yaml", "Helix": [{"geom": "H1.yaml"}]}

    with (
        patch.object(magnets.Magnet.objects, "get") as get_magnet,
        patch.object(magnets, "generate_magnet_config", return_value=config) as gen_config,
    ):
        response = magnets.mdata(id=1, user=None)

    get_magnet.assert_called_once_with(id=1)
    gen_config.assert_called_once_with(1)
    assert response == {"results": config}
