import os
from pathlib import Path

import httpx2
from dotenv import load_dotenv
from google import genai
from google.genai._interactions import APIError as InteractionsAPIError
from google.genai.errors import APIError


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("Set GEMINI_API_KEY in the environment or the project's .env file.")
        return 2

    model = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-4-hydrogen"
    try:
        with genai.Client(
            api_key=api_key,
            http_options=genai.types.HttpOptions(
                timeout=30_000,
                retry_options=genai.types.HttpRetryOptions(attempts=1),
            ),
        ) as client:
            interaction = client.interactions.create(
                model=model,
                input=(
                    "For a fictional MedFlow demo, give one short question a "
                    "billing associate could ask to confirm the next step on a mock claim."
                ),
                store=False,
                automatic_continuation=False,
            )
    except InteractionsAPIError as error:
        if error.status_code is None:
            print(f"Gemini Interactions request failed ({type(error).__name__}).")
        else:
            print(f"Gemini Interactions request failed with HTTP {error.status_code}.")
        return 1
    except APIError as error:
        print(f"Gemini request failed with HTTP {error.code} ({error.status}).")
        return 1
    except httpx2.RequestError as error:
        print(f"Gemini connection failed ({type(error).__name__}).")
        return 1

    if not interaction.output_text:
        print(f"Gemini returned no text (status: {interaction.status}).")
        return 1
    print(interaction.output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
