"""
Drive a running server through the whole flow, the way a phone and an office would.

    python manage.py seed_demo
    python scripts/smoke.py http://localhost:8000
"""

import json
import sys

import httpx
from websockets.sync.client import connect

PASSWORD = "demo-pass-123"
NOTE = (
    "Done at Mrs Khan's. Replaced a kitchen mixer tap and two braided hoses, "
    "took an hour and a half."
)


def sign_in(base: str, email: str) -> httpx.Client:
    client = httpx.Client(base_url=f"{base}/api/", timeout=20)
    token = client.post("auth/token/", json={"email": email, "password": PASSWORD})
    token.raise_for_status()
    client.headers["Authorization"] = f"Bearer {token.json()['access']}"
    client.headers["X-Company-ID"] = client.get("auth/me/").json()[0]["company"]["id"]
    return client


def check(response: httpx.Response) -> dict:
    if response.is_error:
        sys.exit(
            f"{response.request.method} {response.url} -> {response.status_code} {response.text}"
        )
    return response.json()


def main(base: str) -> None:
    office = sign_in(base, "owner@demo.test")
    technician = sign_in(base, "technician@demo.test")
    ticket = check(office.post("realtime/ticket/"))["ticket"]
    socket_url = f"{base.replace('http', 'ws', 1)}/ws/events/?ticket={ticket}"

    with connect(socket_url) as socket:
        job = check(technician.get("jobs/"))["results"][0]
        check(technician.post("voice-notes/", json={"job": job["id"], "transcript": NOTE}))
        print("note sent")

        while (message := json.loads(socket.recv(timeout=30)))["event"] != "report.ready":
            pass
        report_url = f"reports/{message['data']['id']}/"
        print("live event: report.ready")

        report = check(office.get(report_url))
        for line in report["lines"]:
            print(f"  {line['quantity']} x {line['description']} @ {line['unit_price']}")
        check(office.post(report_url + "approve/"))
        invoice = check(office.post("invoices/", json={"report": report["id"]}))
        print(f"{invoice['number']} total {invoice['total']} {invoice['currency']}")

        check(office.post(f"invoices/{invoice['id']}/pay/"))
        paid = check(office.post(f"invoices/{invoice['id']}/simulate-payment/"))
        assert paid["status"] == "paid", paid
        print("paid")

    changes = check(technician.get("sync/changes/"))
    assert changes["jobs"], "the technician should receive the job when syncing"
    print(f"sync: {len(changes['price_items'])} price items, {len(changes['jobs'])} job(s)")
    print("OK")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000")
