import importlib.util
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).resolve().parents[1] / 'docker' / 'tileserver' / 'prepare_config.py'


def load_prepare_config():
    spec = importlib.util.spec_from_file_location('prepare_config', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_main(monkeypatch, tmp_path, domains):
    module = load_prepare_config()
    config = SimpleNamespace(areas=['monaco'], domains=domains)
    monkeypatch.setattr(module, 'get_linux_host_config', lambda: config)
    monkeypatch.setattr(module, 'CERTS_DIR', tmp_path / 'certs')

    lines = []
    monkeypatch.setattr('builtins.print', lambda *args: lines.append(' '.join(map(str, args))))
    module.main()
    return lines


def test_single_cert_none_domain_enables_catch_all(monkeypatch, tmp_path):
    lines = run_main(
        monkeypatch,
        tmp_path,
        [{'domain': 'tiles.example.com', 'slug': 'tiles', 'cert': {'type': 'none'}}],
    )

    assert lines == ['monaco', 'none', '1']


def test_two_cert_none_domains_disable_catch_all(monkeypatch, tmp_path):
    lines = run_main(
        monkeypatch,
        tmp_path,
        [
            {'domain': 'a.example.com', 'slug': 'a', 'cert': {'type': 'none'}},
            {'domain': 'b.example.com', 'slug': 'b', 'cert': {'type': 'none'}},
        ],
    )

    assert lines == ['monaco', 'none', '0']


def test_single_tls_domain_disables_catch_all(monkeypatch, tmp_path):
    lines = run_main(
        monkeypatch,
        tmp_path,
        [{'domain': 'tiles.example.com', 'slug': 'tiles', 'cert': {'type': 'dummy'}}],
    )

    assert lines == ['monaco', 'dummy', '0']
