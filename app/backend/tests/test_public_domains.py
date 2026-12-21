from test_api import Browser
import public_domains

DOMAIN = "chat.example.org"
PATH = "settings/public-domains"
SETTINGS = "settings"


def update(client, previous, domains):
    return client.put(PATH, json={"previous": previous, "domains": domains})


def test_local_management_validation_persistence_and_conflicts(tmp_path, monkeypatch):
    path = tmp_path / "state" / "public-domains.json"
    with Browser(tmp_path) as ui:
        client = ui.http
        assert client.get(PATH).json() == {"domains": []}
        for invalid in [
            "*",
            "*.example.org",
            ".example.org",
            "foo.localhost",
            "localhost",
            "example.org.",
            "example..org",
            "-bad.org",
            "a_b.org",
            "127.0.0.1",
            "127.1",
            "0x7f.0x1",
            "[::1]",
            "https://" + DOMAIN,
            DOMAIN + ":443",
            DOMAIN + "/",
            "name@" + DOMAIN,
            "a" * 64 + ".org",
            "x\n.org",
            "例子.org",
            "",
        ]:
            assert update(client, [], [invalid]).status_code == 422
        assert update(client, [], [DOMAIN, DOMAIN.upper()]).status_code == 422
        assert update(client, [], [f"a{i}.org" for i in range(33)]).status_code == 422
        assert not path.exists()
        assert update(client, [], [" Chat.Example.ORG "]).json() == {
            "domains": [DOMAIN]
        }
        assert DOMAIN not in client.get(SETTINGS).text
        assert DOMAIN not in client.get("capabilities").text
        assert update(client, [], []).status_code == 409
        del client.headers["origin"]
        assert update(client, [DOMAIN], []).status_code == 403

    with Browser(tmp_path) as ui:
        client = ui.http
        assert client.get(PATH).json() == {"domains": [DOMAIN]}

        def fail(*args):
            raise OSError("private error")

        monkeypatch.setattr(public_domains, "write_private", fail)
        assert update(client, [DOMAIN], []).status_code == 503
        assert client.get(PATH).json() == {"domains": [DOMAIN]}


def test_corrupt_file_fails_closed_and_can_be_replaced(tmp_path):
    (tmp_path / "state").mkdir(mode=0o700)
    (tmp_path / "state" / "public-domains.json").write_text('{"domains":[".example.org"]}')
    with Browser(tmp_path) as ui:
        client = ui.http
        assert client.get(PATH).json() == {"domains": []}
        update(client, [], [DOMAIN]).raise_for_status()
