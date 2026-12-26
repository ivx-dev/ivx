"""The disk with the maps: the one named, or the one that this machine keeps for every start of the demo."""
import pytest

from ivxemu import demo


def test_maps_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("IVX_MAPS", raising=False)
    assert demo.maps_disk() == ""
    kept = tmp_path / ".local/share/ivxemu/maps/ivx-maps.img"
    kept.parent.mkdir(parents=True)
    kept.touch()
    assert demo.maps_disk() == str(kept)
    monkeypatch.setenv("IVX_MAPS", str(tmp_path / "none"))
    assert demo.maps_disk() == ""
    named = tmp_path / "other.img"
    with pytest.raises(FileNotFoundError):
        demo.maps_disk(str(named))
    named.touch()
    assert demo.maps_disk(str(named)) == str(named)
