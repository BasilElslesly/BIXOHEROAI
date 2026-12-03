

def test_agent_run_options_never_inherit_the_owner_scope_for_secondary_diva():
    from app.graph import scoped_run_options

    secondary = "diva:" + "c" * 32
    assert scoped_run_options({"assistant": "diva", "user_id": secondary}) == {
        "assistant": "diva",
        "user_id": secondary,
    }
    assert scoped_run_options({"assistant": "diva", "user_id": "basil"})["user_id"] == "basil"
    assert scoped_run_options({"assistant": "bixo", "user_id": "basil"})["user_id"] == "basil"
    # A missing principal falls back to the owner only for owner-style runs.
    assert scoped_run_options({"assistant": "bixo"})["user_id"] == "basil"
