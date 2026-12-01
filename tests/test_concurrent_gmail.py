import asyncio

from app.services.email_service import email_service


async def main() -> None:
    recipient = "ashishkundu1708@gmail.com"

    tasks = [
        email_service.send_email(
            recipient=recipient,
            subject=f"Concurrent Gmail Test {number}",
            text_body=f"This is concurrent test email number {number}.",
        )
        for number in range(1, 4)
    ]

    await asyncio.gather(*tasks)

    print("All concurrent emails sent successfully!")


if __name__ == "__main__":
    asyncio.run(main())
