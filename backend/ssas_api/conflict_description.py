"""Deterministic mutable QA lines for stored conflict descriptions."""

QA_SENTENCES = {
    "approved": "人工審查已通過本事件。",
    "rejected": "人工審查已排除本事件。",
    "needs_review": "本事件的品質旗標要求人工複核。",
    "pending": "本事件目前等待人工審查。",
}


def qa_sentence(qa_status: str) -> str:
    return QA_SENTENCES.get(qa_status, f"本事件的人工審查狀態為 {qa_status}。")


def conclusion_sentence(*, geometry_valid: bool, qa_status: str) -> str:
    if geometry_valid and qa_status != "rejected":
        return "本事件屬於最終有效衝突。"
    return "本事件不屬於最終有效衝突。"


def refresh_qa_lines(
    description: str | None,
    *,
    geometry_valid: bool,
    qa_status: str,
) -> str | None:
    """Replace QA/conclusion lines without recalculating any metric."""
    if not description:
        return description
    mutable_prefixes = (
        "人工審查已",
        "本事件的品質旗標要求人工複核。",
        "本事件目前等待人工審查。",
        "本事件屬於最終有效衝突。",
        "本事件不屬於最終有效衝突。",
    )
    lines = [
        line
        for line in description.splitlines()
        if line and not line.startswith(mutable_prefixes)
    ]
    lines.append(qa_sentence(qa_status))
    lines.append(conclusion_sentence(geometry_valid=geometry_valid, qa_status=qa_status))
    return "\n".join(lines)
