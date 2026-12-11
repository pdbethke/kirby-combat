"""`weapon_groups.wf_vocabulary`: the WF groups a GM may state, the same set
`check_statement` validates against (a caller can never offer one the engine
then refuses)."""
from __future__ import annotations

import pytest

from kirby_combat import weapon_groups
from kirby_combat.weapon_groups import wf_vocabulary
from tests.corpus import require_template


def test_vocabulary_is_a_sorted_tuple_of_strings():
    require_template()  # the vocabulary is read from the licensed template
    vocab = wf_vocabulary()
    assert isinstance(vocab, tuple) and vocab
    assert all(isinstance(x, str) and x for x in vocab)
    assert list(vocab) == sorted(vocab)


def test_vocabulary_is_in_all():
    assert "wf_vocabulary" in weapon_groups.__all__


def test_check_statement_reads_the_vocabulary(monkeypatch):
    """The engine's refusal and the published list are one source: emptying
    the vocabulary makes every group unknown."""
    require_template()  # the vocabulary is read from the licensed template
    from types import SimpleNamespace

    from kirby_combat import ending, weapons

    src = SimpleNamespace(source_id="w1", name="gun")
    monkeypatch.setattr(ending, "is_money_fight", lambda s: True)
    monkeypatch.setattr(weapons, "real_attack_sources", lambda s, c: [src])
    session = SimpleNamespace(combatants={"a": object()})
    group = weapon_groups.WeaponGroup(weapon_id="w1", wf=wf_vocabulary()[0])
    weapon_groups.check_statement(session, "a", [group])  # accepted
    monkeypatch.setattr(weapon_groups, "wf_vocabulary", lambda: ())
    with pytest.raises(weapon_groups.WeaponGroupWrong, match="not a"):
        weapon_groups.check_statement(session, "a", [group])


def test_a_group_outside_the_vocabulary_is_refused(monkeypatch):
    require_template()  # the vocabulary is read from the licensed template
    from types import SimpleNamespace

    from kirby_combat import ending, weapons

    src = SimpleNamespace(source_id="w1", name="gun")
    monkeypatch.setattr(ending, "is_money_fight", lambda s: True)
    monkeypatch.setattr(weapons, "real_attack_sources", lambda s, c: [src])
    session = SimpleNamespace(combatants={"a": object()})
    bad = weapon_groups.WeaponGroup(weapon_id="w1", wf="NOT_A_GROUP_XMLID")
    assert "NOT_A_GROUP_XMLID" not in wf_vocabulary()
    with pytest.raises(weapon_groups.WeaponGroupWrong, match="NOT_A_GROUP_XMLID"):
        weapon_groups.check_statement(session, "a", [bad])
