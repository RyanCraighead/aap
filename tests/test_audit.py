def test_audit_chain_verifies_and_detects_tampering(services):
    first = services.audit.record("user", "binding.attach", "binding-1")
    second = services.audit.record("agent", "adapter.execute", "binding-1", {"ok": True})

    assert first.sequence == 1
    assert second.previous_hash == first.event_hash
    assert services.audit.verify_chain()["valid"] is True

    with services.db._lock, services.db._connection:
        services.db._connection.execute(
            "UPDATE audit_events SET details=? WHERE sequence=?",
            ('{"ok":false}', second.sequence),
        )

    verification = services.audit.verify_chain()
    assert verification["valid"] is False
    assert any("event hash mismatch" in error for error in verification["errors"])
