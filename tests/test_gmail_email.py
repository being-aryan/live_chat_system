import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import argparse
import asyncio

from app.services.email_service import email_service


async def main(recipient: str) -> None:
    await email_service.send_email(
        recipient=recipient,
        subject="Live Chat System - Gmail API Test",
        text_body=(
            "Hello!\n\n"
            "This is a test email sent through the Gmail API "
            "using OAuth 2.0.\n\n"
            "Your Gmail API integration is working."
        ),
        html_body="""
        <html>
          <body>
            <h2>Gmail API Integration Test</h2>
            <p>This email was sent using OAuth 2.0.</p>
            <p>Your Live Chat System email integration is working.</p>
          </body>
        </html>
        """,
    )

    print("Test email sent successfully!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("recipient", help="Email address to receive the test")
    args = parser.parse_args()

    asyncio.run(main(args.recipient))
