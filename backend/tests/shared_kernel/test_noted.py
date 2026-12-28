"""Notes saying what was being done when an error was raised."""

from app.shared_kernel.errors import NotFoundError, noted


def test_a_noted_error_keeps_its_message_and_carries_the_note() -> None:
    """The message a person reads is unchanged; the note is for the log."""
    error = noted(NotFoundError("TMDB has no such film."), "get /movie/603")

    assert str(error) == "TMDB has no such film."
    assert error.__notes__ == ["get /movie/603"]
