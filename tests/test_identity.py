from aap_platform.identity import IdentityManager


def test_identity_persists_and_verifies(tmp_path):
    identity_dir = tmp_path / "identity"
    first = IdentityManager(identity_dir)
    payload = {"action": "inspect", "count": 1}
    signature = first.sign_payload(payload)

    second = IdentityManager(identity_dir)
    assert second.fingerprint == first.fingerprint
    assert second.public_key_b64 == first.public_key_b64
    assert second.verify_payload(payload, signature)
    assert not second.verify_payload({"action": "write", "count": 1}, signature)
