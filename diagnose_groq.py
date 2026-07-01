"""Connectivity check — run: python diagnose_groq.py"""

import json
import socket
import sys
import urllib.error
import urllib.request

from config import GROQ_API_KEY, LLM_MODEL

API_HOST = "api.groq.com"
API_URL = f"https://{API_HOST}/openai/v1/chat/completions"


def check_dns() -> None:
    ip = socket.gethostbyname(API_HOST)
    print(f"DNS OK: {API_HOST} -> {ip}")


def check_urllib() -> None:
    print("\n--- Test 1: urllib (raw HTTP) ---")
    body = json.dumps(
        {
            "model": LLM_MODEL,
            "messages": [{"role": "user", "content": "Reply with exactly: SCORE: 0.1"}],
            "max_tokens": 10,
            "temperature": 0,
        }
    ).encode()

    req = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode())
            print(f"HTTP {resp.status} OK — {payload['choices'][0]['message']['content']!r}")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode()[:500]
        print(f"HTTP {exc.code}")
        print(err_body)
        if exc.code == 403 and "1010" in err_body:
            print("Cloudflare 1010: client fingerprint blocked (common with urllib/curl).")
    except TimeoutError:
        print("TIMEOUT")


def check_groq_sdk() -> None:
    print("\n--- Test 2: official Groq SDK (what the app uses) ---")
    print("Calling Groq (10s timeout, no retries)...", flush=True)
    try:
        from groq import (
            APIConnectionError,
            APITimeoutError,
            Groq,
            PermissionDeniedError,
        )

        client = Groq(api_key=GROQ_API_KEY, timeout=10.0, max_retries=0)
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[{"role": "user", "content": "Reply with exactly: SCORE: 0.1"}],
            max_tokens=10,
            temperature=0,
            timeout=10.0,
        )
        content = response.choices[0].message.content
        print(f"SDK OK — {content!r}")
        print("Refresh Groq console Logs — a new entry should appear.")
    except PermissionDeniedError as exc:
        print(f"SDK 403 — Cloudflare/network block: {exc}")
        print("Same root cause as urllib 1010. Try another network or disable VPN.")
    except (APIConnectionError, APITimeoutError) as exc:
        print(f"SDK TIMEOUT/CONNECTION — {type(exc).__name__}: {exc}")
        print("Groq edge may be dropping httpx connections from this network.")
    except Exception as exc:
        print(f"SDK FAILED: {type(exc).__name__}: {exc}")


def main() -> None:
    if not GROQ_API_KEY:
        print("ERROR: GROQ_API_KEY not loaded from .env")
        sys.exit(1)
    print(f"Key loaded: yes (len={len(GROQ_API_KEY)})")
    print(f"Model: {LLM_MODEL}")
    check_dns()
    check_urllib()
    check_groq_sdk()


if __name__ == "__main__":
    main()
