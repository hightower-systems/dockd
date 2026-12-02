"""2-day orders must never come out of Dockd on a slower service.

Amazon pulls Seller Fulfilled Prime when Prime / Expedited orders miss
2-day delivery. Upstream sends 'FedEx 2 Day' for those orders; these
tests pin that Dockd keeps them 2-day through fallbacks and operator
carrier switches, and refuses rather than printing a ground label.
"""
from unittest.mock import MagicMock

import pytest

from tests.services.test_shiprush_resolve import _make_client

SLOTS = {
    'FEDEX_2DAY': {'carrier_id': '1', 'account_key': 'FEDEX', 'service_code': 'F03'},
    'FEDEX_ONE_RATE': {'carrier_id': '1', 'account_key': 'FEDEX', 'service_code': 'F03', 'is_one_rate': True},
    'FEDEX_GROUND': {'carrier_id': '1', 'account_key': 'FEDEX', 'service_code': 'F92'},
    'UPS_GROUND': {'carrier_id': '1', 'account_key': 'UPS', 'service_code': '03'},
    'UPS_2ND_DAY': {'carrier_id': '1', 'account_key': 'UPS', 'service_code': '02'},
    'USPS_GROUND_ADV': {'carrier_id': '18', 'account_key': 'USPS', 'service_code': 'GA'},
    'USPS_PRIORITY': {'carrier_id': '18', 'account_key': 'USPS', 'service_code': 'PM'},
}


def _only(*names):
    return {k: v for k, v in SLOTS.items() if k in names}


@pytest.mark.parametrize('method,expected', [
    ('FedEx 2 Day', True), ('FedEx 2Day', True), ('fedex second day', True),
    ('UPS 2nd Day Air', True), ('USPS Priority Mail', False),
    ('USPS Ground Advantage', False), ('FedEx Ground', False), ('', False), (None, False),
])
def test_is_two_day_method(method, expected):
    from app.services.shiprush import ShipRushClient
    assert ShipRushClient.is_two_day_method(method) is expected


def test_fedex_2day_uses_2day_slot():
    c = _make_client(services=SLOTS)
    assert c._resolve_slot('fedex 2 day', None)[0] == 'FEDEX_2DAY'


def test_fedex_2day_falls_back_to_one_rate_not_ground():
    c = _make_client(services=_only('FEDEX_ONE_RATE', 'FEDEX_GROUND'))
    assert c._resolve_slot('fedex 2 day', None)[0] == 'FEDEX_ONE_RATE'


def test_ups_switch_on_2day_order_is_ups_2nd_day():
    c = _make_client(services=SLOTS)
    assert c._resolve_slot('fedex 2 day', 'UPS')[0] == 'UPS_2ND_DAY'


def test_usps_switch_on_2day_order_is_priority():
    c = _make_client(services=SLOTS)
    assert c._resolve_slot('fedex 2 day', 'USPS')[0] == 'USPS_PRIORITY'


def test_switches_on_ground_orders_unchanged():
    c = _make_client(services=SLOTS)
    assert c._resolve_slot('usps ground advantage', 'UPS')[0] == 'UPS_GROUND'
    assert c._resolve_slot('ups ground', 'USPS')[0] == 'USPS_GROUND_ADV'


def test_fedex_one_rate_override_unchanged():
    c = _make_client(services=SLOTS)
    assert c._resolve_slot('usps priority mail', 'FEDEX_ONE_RATE_2DAY')[0] == 'FEDEX_ONE_RATE'


def _label(c, method, override=None):
    ff = {'shippingAddress': {'addr1': '1 Main', 'city': 'Denver', 'state': 'CO', 'zip': '80202'},
          'entity': {}, 'shipMethod': {'refName': method}}
    return c.generate_label(ff, {'l': 10, 'w': 8, 'h': 4}, 2.0, order_number='SO-1',
                            carrier_override=override)


@pytest.mark.parametrize('services,override', [
    (_only('FEDEX_GROUND'), None),          # FedEx 2Day slot missing
    ({}, None),                              # nothing set up -> UPS Ground fallback
    (_only('UPS_GROUND'), 'UPS'),            # no UPS 2nd Day slot
    (_only('USPS_GROUND_ADV'), 'USPS'),      # no Priority slot
])
def test_generate_label_refuses_slower_label_for_2day(services, override):
    c = _make_client(services=services)
    with pytest.MonkeyPatch.context() as mp:
        import app.services.shiprush as sr
        post = MagicMock()
        mp.setattr(sr.requests, 'post', post)
        result = _label(c, 'FedEx 2 Day', override)
        post.assert_not_called()
    assert result['status'] == 'error'
    assert '2-day order' in result['message']


def test_refusal_message_survives_user_friendly_error():
    from app.services.shipping import user_friendly_error
    c = _make_client(services={})
    with pytest.MonkeyPatch.context() as mp:
        import app.services.shiprush as sr
        mp.setattr(sr.requests, 'post', MagicMock())
        msg = _label(c, 'FedEx 2 Day')['message']
    assert user_friendly_error(msg) == msg
