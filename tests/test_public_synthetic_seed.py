from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_public_invoice_seed_is_declared_synthetic_and_well_formed():
    payload = json.loads((ROOT / 'app' / 'demo_assets' / 'owner_collection_invoice_seed.json').read_text(encoding='utf-8'))
    assert payload['synthetic'] is True
    assert len(payload['rows']) == 110
    numbers = [row['invoice_no'] for row in payload['rows']]
    assert numbers[0] == 'DEMO-INV-0001' and numbers[-1] == 'DEMO-INV-0110'
    assert len(set(numbers)) == len(numbers)
    for row in payload['rows']:
        assert row['source_document'].startswith('synthetic_invoice_seed.json')
        assert row['contract_name'] == '合成演示合同'
        assert date.fromisoformat(row['confirm_date']) >= date(2021, 10, 1)
        assert Decimal(row['confirmed_gross_rub']) > 0
        assert Decimal(row['reported_received_net_rub']) >= 0


def test_no_private_fixture_directories_are_published():
    assert not (ROOT / 'tests' / 'fixtures').exists()
    assert not (ROOT / 'app' / 'sample_data').exists()
    assert not (ROOT / '交付成果').exists()
