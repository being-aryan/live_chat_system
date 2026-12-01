from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

BASE_DIR = Path(__file__).resolve().parent.parent
CLIENT_SECRET_FILE = BASE_DIR / "secrets" / "google-oauth-client.json"

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


def main() -> None:
    if not CLIENT_SECRET_FILE.exists():
        raise FileNotFoundError(f"OAuth client file not found: {CLIENT_SECRET_FILE}")

    flow = InstalledAppFlow.from_client_secrets_file(
        str(CLIENT_SECRET_FILE),
        scopes=SCOPES,
    )

    credentials = flow.run_local_server(
        host="localhost",
        port=0,
        access_type="offline",
        prompt="consent",
    )

    if not credentials.refresh_token:
        raise RuntimeError(
            "Google did not return a refresh token. "
            "Revoke the app's previous access and authorize again."
        )

    print("\nOAuth authorization successful.")
    print("Add this value to GOOGLE_REFRESH_TOKEN in your .env:\n")
    print(credentials.refresh_token)


if __name__ == "__main__":
    main()
