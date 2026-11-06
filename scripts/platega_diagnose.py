"""Read-only Platega diagnostics. Run from the bot directory on the hosting server.

    python scripts/platega_diagnose.py ORDER_ID

Does not create payments, credit subscriptions, or print credentials/payment links.
"""
import argparse
import asyncio
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import sqlite3
import sys

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from payment_providers import Platega, PaymentError


def matches_amount(left, right):
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError, TypeError):
        return False


def summarize(order, data):
    details = data.get('paymentDetails')
    details = details if isinstance(details, dict) else {}
    # Only explicit fields are exposed; never dump the provider response.
    return {
        'order_status': order['status'],
        'failure_code': order.get('failure_code'),
        'expected_amount': order['amount'],
        'expected_currency': order['currency'],
        'provider_amount': details.get('amount'),
        'provider_currency': details.get('currency'),
        'provider_status': data.get('status'),
        'expires_in': data.get('expiresIn'),
        'amount_matches': matches_amount(order['amount'], details.get('amount')),
        'currency_matches': order['currency'] == details.get('currency'),
        'payload_matches': order['id'] == data.get('payload'),
        'invoice_id_matches': order['invoice_id'] == data.get('id'),
        'has_redirect': bool(data.get('redirect')),
        'has_url': bool(data.get('url')),
        'has_qr': bool(data.get('qr')),
    }


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('order_id')
    args = parser.parse_args()
    load_dotenv(ROOT / '.env')
    database = Path(os.getenv('DB_PATH', 'messages.sqlite3'))
    if not database.is_absolute():
        database = ROOT / database
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute('SELECT * FROM purchase_orders WHERE id=? AND provider=?',
                         (args.order_id, 'platega')).fetchone()
    if row is None:
        raise SystemExit('Platega order not found in this database.')
    order = dict(row)
    if not order['invoice_id']:
        print(json.dumps({'order_status': order['status'],
                          'failure_code': order.get('failure_code'),
                          'has_invoice_id': False}))
        return
    if not os.getenv('PLATEGA_MERCHANT_ID') or not os.getenv('PLATEGA_SECRET'):
        raise SystemExit('Platega credentials are missing from the hosting environment.')
    provider = Platega(os.environ['PLATEGA_MERCHANT_ID'], os.environ['PLATEGA_SECRET'],
                      'https://example.test')
    invoice_id = provider.transaction_id(order['invoice_id'])
    try:
        data = await provider.request('GET', '/transaction/'+invoice_id)
    except PaymentError as exc:
        print(json.dumps({'error_code': exc.code, 'http_status': exc.http_status}))
        return
    print(json.dumps(summarize(order, data), ensure_ascii=True, indent=2))


if __name__ == '__main__':
    asyncio.run(main())
