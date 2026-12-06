"""Code shared by the InsightGraph services."""


def placeholder_text(row: int) -> str:
    """The text of row `row` of the reference corpus where its texts are absent (the text-free fixture of
    `fixtures/reference`), in the journal import and the mention import alike. Not ASCII: its characters and bytes
    differ."""
    return f"chunk {row} ·"
