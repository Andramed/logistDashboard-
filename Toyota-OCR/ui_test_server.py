"""Backend separat pentru probele în Chromium. Fără chei sau servicii externe."""
from io import BytesIO
import json
import mimetypes
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

import uvicorn

from local_server import HOSTS, ORIGINS, create_app


def private_test(directory, port=8767):
    """Bundle-ul de producție pe alt port. Înlocuim transportul înainte de pornire."""
    from openai_orders import API, MODEL, Credentials
    from test_dkv import loading_example
    from export import header_test
    from test_openai_orders import COUNT, completion, fixture_ledger

    def respond(req, timeout):
        if req.full_url == API + '/models' and not req.data:
            response = {'data': [{'id': key} for key in
                                 (MODEL.name, 'gpt-6.2-sol', 'unrelated-test', 'gpt-6.3-astra')]}
        else:
            data = json.loads(req.data)
            assert data['model'] in (MODEL.name, 'gpt-6.2-sol', 'gpt-6.3-astra')
            images = [part for part in data['input'][0]['content'] if part['type'] == 'input_image']
            assert 1 <= len(images) <= 3 and all(
                part['image_url'].startswith('data:image/jpeg;base64,') for part in images)
            if req.full_url == API + '/responses/input_tokens':
                # Trei pagini selectate declanșează intenționat cazul de eroare.
                if len(images) == 3:
                    raise HTTPError(req.full_url, 429, 'test-only', {}, BytesIO(b'not-for-ui'))
                response = COUNT
            else:
                assert req.full_url == API + '/responses' and data['store'] is False
                order = loading_example() if data['model'] == 'gpt-6.2-sol' else header_test()
                if port == 8768 and len(images) == 1:
                    from test_dkv_points import delivery_example, loading5
                    if data['model'] == MODEL.name:
                        order = loading5()
                    elif data['model'] == 'gpt-6.3-astra':
                        order = delivery_example()
                        order.orders.append(delivery_example(present=False).orders[0])
                order.orders[0].actions[0].origin = 'upper_left'
                if len(images) == 2 and data['model'] == MODEL.name:
                    # Același antet fictiv incomplet în importuri diferite, pentru catalog.
                    from domain import Reading
                    from export import r
                    item = order.orders[0]
                    item.pages = [1, 2]
                    item.route = Reading.model_validate(r('DKV5 77', 'mixed'))
                    for code, raw in zip(item.header_codes, ('LTM 82?3', 'T0?7', '0?98')):
                        code.reading = Reading.model_validate(r(raw, 'handwritten', 'uncertain'))
                    item.truck = item.header_codes[0].reading.model_copy()
                if len(images) == 2 and data['model'] == 'gpt-6.2-sol':
                    # Antet pe prima imagine, program pe a doua. Ora primei
                    # încărcări este numai tipărită. Nu se poate folosi automat.
                    from domain import readings
                    item = order.orders[0]
                    item.pages = [1, 2]
                    for _, reading in readings(item.stops[1:]):
                        if reading.page:
                            reading.page = 2
                    item.stops[1].time_from.source = 'printed'
                if len(images) == 2 and data['model'] == 'gpt-6.3-astra':
                    # Două ordere fictive. Linia parțială poate fi completată în ciornă.
                    from domain import Reading, readings
                    from export import r
                    item = order.orders[0]
                    item.route = Reading.model_validate(r('DKV5 0', 'mixed', 'uncertain'))
                    item.truck = item.header_codes[0].reading.model_copy()
                    item.trailer = item.header_codes[1].reading.model_copy()
                    item.header_codes[2].reading = Reading.model_validate(r('0018', 'handwritten'))
                    item.order_ref = Reading.model_validate(r('TEST-A012'))
                    item.references = [Reading.model_validate(r('REF-01')), Reading.model_validate(r('REF-02'))]
                    item.notes = [Reading.model_validate(r('Verifică rampa', 'handwritten'))]
                    other = loading_example().orders[0]
                    other.pages = [2]
                    for _, reading in readings(other):
                        if reading.page:
                            reading.page = 2
                    order.orders.append(other)
                if port == 8769:
                    from test_compact_review import compact_example
                    order = compact_example(len(images))
                response = completion(order)
        return BytesIO(json.dumps(response).encode())

    HOSTS.add(f'127.0.0.1:{port}')
    ORIGINS.add(f'http://127.0.0.1:{port}')
    for ext in ('.js', '.mjs'):
        mimetypes.add_type('text/javascript', ext)
    mimetypes.add_type('text/css', '.css')
    with patch('openai_orders.build_opener') as transport, patch('local_server.Ledger', fixture_ledger):
        transport.return_value.open.side_effect = respond
        app = create_app(directory, config=Credentials('browser-fixture'),
                         session_token='playwright-session', web_dist=Path(__file__).parent / 'web' / 'dist')
        uvicorn.run(app, host='127.0.0.1', port=port, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        if sys.argv[1:] == ['--private']:
            private_test(Path(temp))
        elif sys.argv[1:] == ['--dkv-points']:
            private_test(Path(temp), 8768)
        elif sys.argv[1:] == ['--compact']:
            private_test(Path(temp), 8769)
        else:
            uvicorn.run(create_app(Path(temp)), host="127.0.0.1", port=8766,
                        access_log=False, proxy_headers=False)
