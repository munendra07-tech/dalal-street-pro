"""Log in to Fyers for today and save the access token.

Run each trading day before starting the app with DATA_PROVIDER=fyers:

    python -m scripts.fyers_login

It opens the Fyers login page. After you log in, Fyers sends your browser to
your redirect URL with ?auth_code=... in the address. Paste that whole address
(or just the code) back here. The token is saved to .fyers_token.json, which is
git-ignored. Nothing is sent anywhere except to Fyers.
"""
from __future__ import annotations

import os
import sys
import webbrowser
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv


def extract_auth_code(pasted: str) -> str:
    pasted = pasted.strip()
    if "auth_code=" in pasted:
        query = parse_qs(urlparse(pasted).query)
        codes = query.get("auth_code")
        if codes:
            return codes[0]
    return pasted


def main() -> int:
    load_dotenv()
    app_id = os.getenv("FYERS_APP_ID")
    secret = os.getenv("FYERS_SECRET_KEY")
    redirect = os.getenv("FYERS_REDIRECT_URI")
    missing = [n for n, v in (("FYERS_APP_ID", app_id), ("FYERS_SECRET_KEY", secret), ("FYERS_REDIRECT_URI", redirect)) if not v]
    if missing:
        print(f"Add {', '.join(missing)} to your .env first. See .env.example.")
        return 1

    try:
        from fyers_apiv3 import fyersModel
    except ImportError:
        print("Run: pip install fyers-apiv3")
        return 1

    from app.providers.fyers import TOKEN_FILE, save_token

    session = fyersModel.SessionModel(
        client_id=app_id,
        secret_key=secret,
        redirect_uri=redirect,
        response_type="code",
        grant_type="authorization_code",
    )
    url = session.generate_authcode()
    print("Opening the Fyers login page. If it doesn't open, visit:\n" + url)
    webbrowser.open(url)

    code = extract_auth_code(input("\nPaste the address you were sent to (or the auth_code): "))
    session.set_token(code)
    response = session.generate_token()
    token = response.get("access_token") if isinstance(response, dict) else None
    if not token:
        print(f"Login failed: {response}")
        return 1

    save_token(token, app_id)
    print(f"Logged in. Token saved to {TOKEN_FILE} for today. Start the app with DATA_PROVIDER=fyers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
