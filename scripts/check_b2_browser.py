"""Browser checks against synthetic local responses; no merchant login or actions.

Run with a Python environment containing Playwright and installed Chromium:
    venv/bin/python scripts/check_b2_browser.py
This is a frontend interaction test, not a PostgreSQL/backend integration test.
"""
import copy
import mimetypes
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8000'


def fixture():
    kinds = ['manager', 'analyst', 'bidder', 'customer_service', 'buyer', 'merchandiser', 'store_operator']
    data = {'workspace': {'name': '画布交互测试 · 模拟数据'},
            'member': {'name': '测试管理员', 'role': 'admin'},
            'physical_stores': [], 'channel_stores': [], 'agents': [], 'operators': []}
    for index in range(50):
        store_id = 'store-' + str(index)
        data['physical_stores'].append({'id': store_id, 'name': '测试实体店 ' + str(index),
                                       'address': '测试地址', 'archived': False, 'version': 1, 'relation_version': 1})
        for platform in ('meituan', 'taobao_flash', 'jd_instant'):
            channel_id = store_id + '-' + platform
            data['channel_stores'].append({'id': channel_id, 'physical_store_id': store_id,
                                          'platform': platform, 'name': channel_id, 'archived': False,
                                          'version': 1, 'relation_version': 1, 'external_store_id':'synthetic-store', 'cookie_id': None, 'session_status': 'login_required'})
            for kind in kinds:
                data['agents'].append({'id': channel_id + '-' + kind, 'channel_store_id': channel_id,
                                       'kind': kind, 'current_version': 1, 'lifecycle': 'disabled', 'relation_version': 1})
                data['agents'][-1]['collections'] = (['traffic','promo'] if kind in ('manager','analyst') else ['promo'] if kind=='bidder' else []) if platform=='meituan' else []
    data['operators'] = [{'id': 'operator-0', 'name': '测试运营', 'physical_store_ids': ['store-0']},
                         {'id': 'operator-1', 'name': '第二位运营', 'physical_store_ids': []}]
    return data


def check_identity_picker(browser):
    context = browser.new_context()
    try:
        context.route('**/*', lambda route: route.fulfill(content_type='text/html', body=
            '<html><body><header><span>门店 ID：12345</span></header></body></html>'))
        page = context.new_page()
        page.goto(BASE + '/synthetic-identity-picker')
        picker = (ROOT / 'scripts' / 'identity_picker.js').read_text()
        args = {'key': '__test_identity', 'expected': '12345', 'confirmSelection': True}
        page.evaluate(picker, args)
        page.get_by_text('门店 ID：12345', exact=True).click()
        assert page.evaluate('window.__test_identity.selection') is None
        page.get_by_role('button', name='重新点选', exact=True).click()
        expect(page.get_by_role('button', name='确认这是当前门店 ID', exact=True)).to_be_hidden()
        page.get_by_text('门店 ID：12345', exact=True).click()
        page.get_by_role('button', name='确认这是当前门店 ID', exact=True).click()
        selected = page.evaluate('window.__test_identity.selection')
        assert selected['text'] == '门店 ID：12345'
        assert '12345' not in selected['scope_selector'] + selected['store_id_selector']
        assert page.locator(selected['scope_selector']).locator(selected['store_id_selector']).inner_text() == selected['text']
        page.evaluate(picker, dict(args, key='__test_cancel'))
        page.keyboard.press('Escape')
        assert page.evaluate('window.__test_cancel.cancelled')
        assert page.evaluate('window.__test_cancel.selection') is None
        expect(page.get_by_role('button', name='确认这是当前门店 ID', exact=True)).to_have_count(0)
        # Exercise the actual extension's isolated-world picker on synthetic DOM.
        extension_dom = (ROOT / 'chrome-extension' / 'dom.mjs').read_text().replace('export function ', 'function ')
        page.evaluate('() => {' + extension_dom + '\nidentityPicker({key:"__extension_pick",expected:"12345"});}')
        page.get_by_text('门店 ID：12345', exact=True).click()
        assert page.evaluate('window.__extension_pick.selection') is None
        page.get_by_role('button', name='重新点选', exact=True).click()
        expect(page.get_by_role('button', name='确认这是当前门店 ID', exact=True)).to_be_hidden()
        page.get_by_text('门店 ID：12345', exact=True).click()
        page.get_by_role('button', name='确认这是当前门店 ID', exact=True).click()
        selected = page.evaluate('window.__extension_pick.selection')
        assert selected['store_id_text_mode'] == 'labelled_id'
        assert '12345' not in selected['scope_selector'] + selected['store_id_selector']
        page.evaluate('() => {' + extension_dom + '\nidentityPicker({key:"__extension_cancel",expected:"12345"});}')
        page.get_by_role('button', name='取消', exact=True).click()
        assert page.evaluate('window.__extension_cancel.cancelled')
    finally:
        context.close()


def main():
    data = fixture()
    data['channel_stores'][-1]['archived'] = True
    saved = {'version': 0, 'layout': {'positions': {}, 'collapsed': ['physical:' + s['id'] for s in data['physical_stores']],
                                     'viewport': {'x': 50, 'y': 50, 'zoom': .8}}}
    requests, errors = [], []
    browser_commands = {}
    verification_error = None

    def respond(route):
        request = route.request
        url = urlsplit(request.url)
        if url.netloc != '127.0.0.1:8000':
            errors.append('Unexpected external request: ' + url.netloc)
            route.abort()
            return
        path = url.path
        if path.startswith('/local/'):
            requests.append((request.method, path))
            if path == '/local/overview':
                result = data
            elif path.endswith('/restore') and request.method == 'POST':
                channel = next(c for c in data['channel_stores'] if c['id'] == path.split('/')[3])
                channel['archived'] = False
                saved['layout']['collapsed'] = [key for key in saved['layout']['collapsed'] if key != 'physical:' + channel['physical_store_id']]
                saved['version'] += 1
                result = {'status': 'restored', 'channel_store_id': channel['id']}
            elif path.endswith('/chrome-options'):
                channel = next(c for c in data['channel_stores'] if c['id'] == path.split('/')[3])
                result = {'hosts': [{'id': 'test-host', 'name': '测试电脑', 'online': True}], 'profiles': [],
                          'existing_profiles': [{'host_id': 'test-host', 'directory': 'Profile 2', 'name': '重庆001'}]}
                if channel.get('chrome_profile_id'):
                    result['profiles'].append({'id': channel['chrome_profile_id'], 'name': channel['chrome_profile_name'], 'host_id': 'test-host'})
            elif path.endswith('/browser/login') and request.method == 'POST':
                channel = next(c for c in data['channel_stores'] if c['id'] == path.split('/')[3])
                body = request.post_data_json
                assert body.get('host_id') == 'test-host' or body.get('profile_id') == channel.get('chrome_profile_id')
                channel.update(chrome_profile_id='test-profile', chrome_profile_name='重庆001' if body.get('source_directory') else body.get('profile_name', channel.get('chrome_profile_name')),
                               source_directory=body.get('source_directory'),
                               cookie_id='test-cookie', session_status='login_required')
                result = {'id': 'login-test', 'status': 'queued'}
                browser_commands[result['id']] = dict(result, status='succeeded')
            elif path.endswith('/browser/verify') and request.method == 'POST':
                channel = next(c for c in data['channel_stores'] if c['id'] == path.split('/')[3])
                channel['session_status'] = 'identity_unverified' if verification_error else 'ready'
                result = {'id': 'verify-test', 'kind': 'verify', 'status': 'queued'}
                browser_commands[result['id']] = dict(result, status='failed' if verification_error else 'succeeded', error_code=verification_error)
            elif path.startswith('/local/browser/commands/'):
                result = browser_commands[path.rsplit('/', 1)[1]]
            elif path.startswith('/local/agents/') and path.endswith('/runs'):
                result = [command for command in browser_commands.values() if command.get('agent_id')==path.split('/')[3]]
            elif path.startswith('/local/agents/') and path.endswith('/collect') and request.method == 'POST':
                body=request.post_data_json
                assert set(body)=={'dataset','command_id'}
                result={'id':'collection-test','agent_id':path.split('/')[3], 'kind':'agent.collect_'+body['dataset'], 'status':'queued', 'created_at':'2026-11-13T10:00:00Z'}
                browser_commands[result['id']]=dict(result,status='succeeded',result={'collection':{
                    'quality':'complete','dataset':'traffic','observed_store_id':'synthetic-store',
                    'collected_at':'2026-11-13T10:00:00Z','parts':['funnel'],
                    'metrics':{'poi_view_uv':123,'poi_enter_uv':20,'poi_ord_uv':3}}})
            elif path.startswith('/local/physical-stores/') and path.endswith('/channels') and request.method == 'POST':
                body = request.post_data_json
                result = {'id': 'created-channel-' + str(len(data['channel_stores'])),
                          'physical_store_id': path.split('/')[3], 'platform': body['platform'],
                          'name': body['name'], 'external_store_id': body.get('external_store_id'),
                          'archived': False, 'version': 1, 'relation_version': 1,
                          'cookie_id': None, 'session_status': 'login_required'}
                data['channel_stores'].append(result)
            elif path == '/local/canvas/relation' and request.method == 'PUT':
                body = request.post_data_json
                kind, child_id = body['child'].split(':', 1)
                parent_kind, parent_id = body['parent'].split(':', 1)
                assert {'physical': 'operator', 'channel': 'physical', 'agent': 'channel'}[kind] == parent_kind
                collection = {'physical': 'physical_stores', 'channel': 'channel_stores', 'agent': 'agents'}[kind]
                child = next(item for item in data[collection] if item['id'] == child_id)
                if kind == 'physical':
                    owner = next((o for o in data['operators'] if child_id in o['physical_store_ids']), None)
                    previous = 'operator:' + owner['id'] if owner else None
                else:
                    field = 'physical_store_id' if kind == 'channel' else 'channel_store_id'
                    previous = parent_kind + ':' + child[field]
                if child['relation_version'] != body['expected_version'] or previous != body['expected_parent']:
                    route.fulfill(status=409, json={'message': '归属已变化，请刷新后重试'})
                    return
                if kind == 'physical':
                    for operator in data['operators']:
                        operator['physical_store_ids'] = [s for s in operator['physical_store_ids'] if s != child_id]
                        if operator['id'] == parent_id:
                            operator['physical_store_ids'].append(child_id)
                else:
                    child[field] = parent_id
                child['relation_version'] += 1
                result = {'changed': True, 'relation_version': child['relation_version']}
            elif path == '/local/canvas/layout':
                if request.method == 'PUT':
                    body = request.post_data_json
                    if body['version'] != saved['version']:
                        route.fulfill(status=409, json={'message': '另一窗口已保存画布，请重新加载后继续'})
                        return
                    saved.update(version=saved['version'] + 1, layout=copy.deepcopy(body['layout']))
                result = saved
            elif path.endswith('/jobs'):
                result = []
            else:
                errors.append('Unexpected local operation: ' + request.method + ' ' + path)
                route.fulfill(status=404, json={'message': 'Test route missing'})
                return
            route.fulfill(json=result)
            return
        file = ROOT / 'frontend' / ('index.html' if path == '/' else path.lstrip('/'))
        if file.is_file() and file.resolve().is_relative_to((ROOT / 'frontend').resolve()):
            mime = 'text/javascript' if file.suffix in ('.js', '.mjs') else mimetypes.guess_type(str(file))[0]
            route.fulfill(body=file.read_bytes(), content_type=mime or 'application/octet-stream', headers={
                'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data:; connect-src 'self'"})
        else:
            route.fulfill(status=404, body='Not found')

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        check_identity_picker(browser)
        context = browser.new_context(viewport={'width': 1440, 'height': 1000})
        context.route('**/*', respond)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.add_init_script("sessionStorage.setItem('ops-token', 'synthetic-test-token');")
        page.goto(BASE)
        expect(page.locator('.canvas-stage')).to_be_visible()
        expect(page.locator('.canvas-summary')).to_contain_text('50 家实体店')
        assert page.locator('.canvas-node').count() <= 180
        # Drag a real connection handle; the mock records the authoritative write.
        source = page.locator('[data-node-id="operator:operator-1"] .port-out')
        target = page.locator('[data-node-id="physical:store-0"] .port-in')
        start, end = source.bounding_box(), target.bounding_box()
        assert start and end
        page.once('dialog', lambda dialog: dialog.accept())
        with page.expect_response(lambda response: response.url.endswith('/local/canvas/relation')):
            page.mouse.move(start['x'] + start['width']/2, start['y'] + start['height']/2)
            page.mouse.down()
            page.mouse.move(end['x'] + end['width']/2, end['y'] + end['height']/2, steps=8)
            page.mouse.up()
        expect(page.locator('#toast')).to_contain_text('关联已保存')
        assert 'store-0' not in data['operators'][0]['physical_store_ids']
        assert data['operators'][1]['physical_store_ids'] == ['store-0']
        # Keyboard/click selection can restore a different single owner.
        source = page.locator('[data-node-id="operator:operator-0"] .port-out')
        source.press('Enter')
        page.once('dialog', lambda dialog: dialog.accept())
        with page.expect_response(lambda response: response.url.endswith('/local/canvas/relation')):
            target.press('Enter')
        expect(page.locator('.canvas-hint')).not_to_contain_text('正在保存')
        assert data['operators'][0]['physical_store_ids'] == ['store-0']
        assert data['operators'][1]['physical_store_ids'] == []
        # The picker can change a channel not currently mounted in the viewport.
        page.get_by_role('button', name='手动连线', exact=True).click()
        page.get_by_label('关联类型', exact=True).select_option('channel')
        page.get_by_label('上级组件', exact=True).select_option('physical:store-49')
        page.get_by_label('下级组件', exact=True).select_option('channel:store-48-meituan')
        page.once('dialog', lambda dialog: dialog.accept())
        page.get_by_role('button', name='建立关联', exact=True).click()
        expect(page.locator('#detail-dialog')).not_to_be_visible()
        assert next(c for c in data['channel_stores'] if c['id'] == 'store-48-meituan')['physical_store_id'] == 'store-49'
        page.locator('#create-primary').click()
        expect(page.locator('#detail-title')).to_have_text('新增画布对象')
        page.locator('#detail-close').click()
        search = page.get_by_role('textbox', name='搜索画布节点')
        search.fill('测试实体店 0')
        expect(page.locator('.canvas-summary')).to_contain_text('1 家实体店')
        page.locator('.canvas-toolbar').get_by_role('button', name='保存', exact=True).click()
        expect(page.locator('.canvas-save-status')).to_contain_text('已保存')
        # A title drag changes personal coordinates only.
        handle = page.locator('[data-node-id="physical:store-0"] .canvas-node-handle')
        rect = handle.bounding_box()
        assert rect
        start_x, start_y = rect['x'] + rect['width'] / 2, rect['y'] + rect['height'] / 2
        page.mouse.move(start_x, start_y)
        page.mouse.down()
        page.mouse.move(start_x + 70, start_y + 38, steps=5)
        page.mouse.up()
        page.locator('.canvas-toolbar').get_by_role('button', name='保存', exact=True).click()
        expect(page.locator('.canvas-save-status')).to_contain_text('已保存')
        assert 'physical:store-0' in saved['layout']['positions']
        assert data['channel_stores'][0]['physical_store_id'] == 'store-0'
        # Zooming in around a searched channel makes its management button accessible.
        search.fill('store-0-meituan')
        expect(page.locator('.canvas-summary')).to_contain_text('1 家实体店')
        channel = page.locator('[data-node-id="channel:store-0-meituan"]')
        expect(channel).to_be_visible()
        channel.get_by_role('button', name='管理门店', exact=True).click()
        expect(page.locator('#detail-title')).to_have_text('store-0-meituan')
        expect(page.locator('#detail-body')).to_contain_text('本地采集数据')
        page.locator('#detail-close').click()
        # Simulate another tab saving. A stale tab must surface a conflict.
        saved['version'] += 1
        search.fill('测试实体店 1')
        expect(page.locator('.canvas-save-status')).to_contain_text('有未保存更改')
        page.locator('.canvas-toolbar').get_by_role('button', name='保存', exact=True).click()
        expect(page.locator('.canvas-save-status')).to_contain_text('保存失败')
        page.once('dialog', lambda dialog: dialog.accept())
        page.get_by_role('button', name='重新加载布局').click()
        expect(page.locator('.canvas-save-status')).to_have_text('已重新加载')
        # Rapid navigation must not leave a detached canvas instance active.
        page.locator('[data-tab="stores"]').click()
        page.locator('[data-tab="canvas"]').click()
        expect(page.locator('.ops-canvas')).to_have_count(1)
        # Reproduce creating under a collapsed offscreen parent with an active
        # filter that excludes the new channel. Creation must reveal it by ID.
        page.get_by_role('button', name='收起门店', exact=True).click()
        page.get_by_label('按渠道筛选', exact=True).select_option('jd_instant')
        page.locator('#create-primary').click()
        page.locator('#detail-body .row').filter(has=page.get_by_text('测试实体店 49', exact=True)).get_by_role('button', name='＋ 渠道门店', exact=True).click()
        page.locator('#generic-form [name="name"]').fill('新建后立即可见的美团店')
        page.locator('#form-submit').click()
        expect(page.locator('#form-dialog')).not_to_be_visible()
        new_id = data['channel_stores'][-1]['id']
        card = page.locator('[data-node-id="channel:' + new_id + '"]')
        expect(card).to_be_in_viewport(ratio=1)
        expect(card).to_have_class(re.compile(r'.*search-match.*'))
        expect(page.get_by_label('按渠道筛选', exact=True)).to_have_value('')
        page.locator('.canvas-toolbar').get_by_role('button', name='保存', exact=True).click()
        expect(page.locator('.canvas-save-status')).to_contain_text('已保存')
        assert 'physical:store-49' not in saved['layout']['collapsed']
        assert 'physical:store-0' in saved['layout']['collapsed']
        page.locator('#refresh').click()
        expect(card).to_be_in_viewport(ratio=1)
        # Existing stores can be located without creating duplicates.
        page.locator('[data-tab="stores"]').click()
        page.locator('.channel').filter(has=page.get_by_text('新建后立即可见的美团店', exact=True)).get_by_role('button', name='画布定位', exact=True).click()
        expect(card).to_be_in_viewport(ratio=1)
        # Login selection queues a host command, and opening Chrome alone remains
        # unverified. This mock does not launch a merchant browser or assert login.
        card.get_by_role('button', name='登录门店绑定', exact=True).click()
        expect(page.locator('#form-dialog')).to_be_visible()
        expect(page.locator('#generic-form [name="selection"]')).to_have_value('')
        page.locator('#generic-form [name="selection"]').select_option('new:test-host')
        page.locator('#generic-form [name="profile_name"]').fill('本店 Chrome 测试账号')
        page.locator('#form-submit').click()
        expect(page.locator('#form-dialog')).not_to_be_visible()
        card.get_by_role('button', name='管理门店', exact=True).click()
        expect(page.locator('#detail-body')).to_contain_text('本店 Chrome 测试账号')
        expect(page.locator('#detail-body')).to_contain_text('test-cookie')
        expect(page.locator('#detail-body')).to_contain_text('待登录')
        expect(page.get_by_role('button', name='归档此渠道门店', exact=True)).to_have_count(0)
        page.get_by_role('button', name='完成登录并核验', exact=True).click()
        expect(page.locator('#detail-body .badge').first).to_have_text('已核验')
        page.locator('#detail-close').click()
        card.get_by_role('button', name='登录门店绑定', exact=True).click()
        page.locator('#generic-form [name="selection"]').select_option('existing:test-host:Profile 2')
        page.locator('#form-submit').click()
        expect(page.locator('#form-dialog')).not_to_be_visible()
        card.get_by_role('button', name='管理门店', exact=True).click()
        expect(page.locator('#detail-body')).to_contain_text('重庆001')
        expect(page.locator('#detail-body')).to_contain_text('Profile 2')
        expect(page.locator('#detail-body')).to_contain_text('待登录')
        page.locator('#detail-close').click()
        page.locator('[data-tab="stores"]').click()
        expect(page.get_by_role('button', name='归档', exact=True)).to_have_count(0)
        page.locator('[data-tab="canvas"]').click()
        page.locator('#main-panel > .panel .row').filter(has_text='store-49-jd_instant').get_by_role('button', name='恢复并定位', exact=True).click()
        recovered = page.locator('[data-node-id="channel:store-49-jd_instant"]')
        expect(recovered).to_be_in_viewport(ratio=1)
        expect(page.get_by_text('1 个历史归档渠道未在画布显示', exact=True)).to_have_count(0)
        # Run the actual Agent UI against synthetic command results; no merchant
        # data is collected by this browser interaction test.
        data['channel_stores'][0]['session_status']='login_required'
        data['channel_stores'][0]['cookie_id']='synthetic-cookie'
        data['channel_stores'][0]['chrome_profile_id']='synthetic-profile'
        page.locator('#refresh').click()
        page.locator('[data-tab="agents"]').click()
        page.locator('.agent-card').first.get_by_role('button',name='运行与结果',exact=True).click()
        expect(page.get_by_role('button',name='核验并启动流量采集',exact=True)).to_be_enabled()
        verification_error='IDENTITY_RULE_MISSING'
        before=len(requests)
        page.get_by_role('button',name='核验并启动流量采集',exact=True).click()
        expect(page.locator('#detail-body [role="status"]')).to_contain_text('未加载本渠道的门店识别规则')
        expect(page.get_by_role('button',name='核验并启动流量采集',exact=True)).to_be_enabled()
        posted=[path for method,path in requests[before:] if method=='POST']
        assert len(posted)==1 and posted[0].endswith('/browser/verify'), posted
        verification_error=None
        before=len(requests)
        page.get_by_role('button',name='核验并启动流量采集',exact=True).click()
        expect(page.locator('#detail-body')).to_contain_text('123')
        expect(page.locator('#detail-body')).to_contain_text('采集完成')
        posted=[path for method,path in requests[before:] if method=='POST']
        assert posted[0].endswith('/browser/verify') and posted[1].endswith('/collect'), posted
        page.locator('#detail-close').click()
        # Desktop Profile collection bypasses failed legacy DOM rules and submits
        # only a read job. The backend still validates response identity on finish.
        data['channel_stores'][0].update(source_directory='Profile 2',chrome_profile_name='重庆001',
            session_status='identity_unverified',verification_status='failed',verification_error='IDENTITY_UNVERIFIED')
        page.locator('.agent-card').first.get_by_role('button',name='运行与结果',exact=True).click()
        expect(page.locator('#detail-body')).to_contain_text('Chrome Profile 已绑定')
        expect(page.get_by_role('button',name='启动流量采集',exact=True)).to_be_enabled()
        before=len(requests)
        page.get_by_role('button',name='启动流量采集',exact=True).click()
        expect(page.locator('#detail-body')).to_contain_text('采集完成')
        posted=[path for method,path in requests[before:] if method=='POST']
        assert len(posted)==1 and posted[0].endswith('/collect'), posted
        page.locator('#detail-close').click()
        page.locator('[data-tab="canvas"]').click()
        assert all(method == 'GET' or path in ('/local/canvas/layout', '/local/canvas/relation')
                   or (method == 'POST' and path.startswith('/local/physical-stores/') and path.endswith('/channels'))
                   or (method == 'POST' and path.endswith(('/browser/login', '/browser/verify', '/restore')))
                   or (method == 'POST' and path.startswith('/local/agents/') and path.endswith('/collect'))
                   for method, path in requests)
        assert not errors, errors
        output = ROOT / '.local' / 'verification'
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(output / 'b2-canvas.png'))
        context.close()
        browser.close()
    print('Canvas browser interactions passed against synthetic responses (no backend/merchant verification).')


if __name__ == '__main__':
    main()
