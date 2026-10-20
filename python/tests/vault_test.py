"""The vault — reversible placeholders and the stream-safe tap around them.

The gate generalises outbound text and the remote answers about placeholders.
These pin the way back: unambiguous values restore, ambiguous ones stay
placeholders, credentials never come back, and a placeholder split across
streaming chunks is never emitted raw.
"""

from __future__ import annotations

from outfall.privacy.generalise import generalise
from outfall.privacy.vault import PlaceholderVault, RehydratingTap


def test_rehydrates_an_unambiguous_placeholder() -> None:
    v = PlaceholderVault()
    v.register("[email]", "alice@corp.com")
    assert v.rehydrate("mail [email] now") == "mail alice@corp.com now"


def test_ambiguous_kinds_stay_placeholders() -> None:
    """Two distinct originals behind one placeholder cannot be restored.

    Replacing every `[email]` with either one would be a lie, so the vault
    leaves the placeholder instead of guessing.
    """
    v = PlaceholderVault()
    v.register("[email]", "alice@corp.com")
    v.register("[email]", "bob@corp.com")
    assert v.rehydrate("mail [email]") == "mail [email]"


def test_the_same_value_twice_is_not_ambiguous() -> None:
    v = PlaceholderVault()
    v.register("[email]", "alice@corp.com")
    v.register("[email]", "alice@corp.com")
    assert v.rehydrate("[email]") == "alice@corp.com"


def test_blank_values_are_never_registered() -> None:
    v = PlaceholderVault()
    v.register("[email]", "   ")
    assert v.empty
    assert v.rehydrate("[email]") == "[email]"


def test_credential_placeholders_never_come_back() -> None:
    """The vault is not a redaction bypass.

    `[REDACTED:…]` comes from the credential detector and is never registered,
    so a response quoting it stays redacted.
    """
    v = PlaceholderVault()
    v.register("[email]", "alice@corp.com")
    assert v.rehydrate("key [REDACTED:aws-access-key] and mail [email]") == (
        "key [REDACTED:aws-access-key] and mail alice@corp.com"
    )


def test_generalise_registers_every_replacement_when_given_a_vault() -> None:
    v = PlaceholderVault()
    res = generalise("edit /home/dana/src/auth.ts in acme-portal", v)
    assert "/home/dana" not in res.text
    assert "acme-portal" not in res.text
    # Every placeholder that was written can be read back — this is the whole
    # point of the vault.
    assert v.rehydrate(res.text) == "edit /home/dana/src/auth.ts in acme-portal"


def test_generalise_without_a_vault_is_unchanged() -> None:
    plain = generalise("mail alice@corp.com")
    with_vault = generalise("mail alice@corp.com", PlaceholderVault())
    assert plain.text == with_vault.text


def test_tap_holds_back_a_placeholder_split_across_chunks() -> None:
    v = PlaceholderVault()
    v.register("[email]", "alice@corp.com")
    out: list[str] = []
    tap = RehydratingTap(v, out.append)
    for chunk in ["sent to [em", "ail] and [fi", "le] now"]:
        tap.push(chunk)
    tap.flush()
    assert "".join(out) == "sent to alice@corp.com and [file] now"


def test_tap_emits_a_plain_bracket_that_never_closes() -> None:
    """A held-back partial is bounded: prose with an unclosed bracket flows."""
    v = PlaceholderVault()
    out: list[str] = []
    tap = RehydratingTap(v, out.append)
    tap.push("look [" + "x" * 80)
    tap.flush()
    assert "".join(out) == "look [" + "x" * 80


def test_tap_flush_delivers_the_held_tail() -> None:
    v = PlaceholderVault()
    out: list[str] = []
    tap = RehydratingTap(v, out.append)
    tap.push("prefix [em")
    assert "".join(out) == "prefix "  # held, not lost
    tap.flush()
    assert "".join(out) == "prefix [em"


def test_tap_rehydrates_before_the_sink_sees_anything() -> None:
    v = PlaceholderVault()
    v.register("[file]", "src/auth.ts")
    out: list[str] = []
    tap = RehydratingTap(v, out.append)
    tap.push("updated [file]")
    tap.flush()
    assert "".join(out) == "updated src/auth.ts"
