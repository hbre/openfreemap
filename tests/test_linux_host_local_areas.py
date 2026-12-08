from types import SimpleNamespace

from linux_host.linux_host_lib import versions


def test_local_area_uses_local_version_without_remote_lookup(monkeypatch):
    config = SimpleNamespace(areas=('planet', 'monaco'), local_areas=('monaco',))
    monkeypatch.setattr(versions, 'get_linux_host_config', lambda: config)

    looked_up = []

    def fake_remote(area):
        looked_up.append(area)
        return f'remote-{area}'

    monkeypatch.setattr(versions, 'get_deployed_version', fake_remote)

    assert versions.get_remote_deployed_versions() == {
        'planet': 'remote-planet',
        'monaco': 'local',
    }
    assert looked_up == ['planet']
