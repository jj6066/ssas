"""Send one authenticated local chat request through SSAS to OpenClaw."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))

from api_client import ApiTestFailure, validate_base_url  # noqa: E402
from api_test_runtime import local_api_as_user  # noqa: E402


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Send one local authenticated-style SSAS chat request to OpenClaw."
    )
    result.add_argument("--user", required=True, help="Existing API account email or unique display name")
    result.add_argument("--message", required=True, help="Message sent to the configured OpenClaw agent")
    result.add_argument("--base-url", help="Optional local API origin")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.base_url:
        try:
            validate_base_url(args.base_url)
        except ValueError as exc:
            parser().error(str(exc))

    report = {
        "test": "openclaw_chat_api",
        "mode": "local_test_client",
        "passed": False,
    }
    api = None
    session_id = f"manual-{uuid4()}"
    try:
        with local_api_as_user(args.user, base_url=args.base_url) as api:
            response = api.request(
                "POST",
                "/api/chat",
                payload={"message": args.message, "session_id": session_id},
            )
            api.expect(response, 200)
            result = api.json(response)
            answer = result.get("answer") if isinstance(result, dict) else None
            if not isinstance(answer, str) or not answer.strip():
                raise ApiTestFailure("Chat API returned no displayable answer")
            if result.get("session_id") != session_id:
                raise ApiTestFailure("Chat API returned a different browser session ID")
            report.update({
                "answer_characters": len(answer.strip()),
                "session_preserved": True,
                "passed": True,
            })
    except ApiTestFailure as exc:
        report["error"] = str(exc)
    finally:
        report["requests"] = api.steps if api is not None else []
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
