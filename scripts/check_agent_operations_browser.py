"""Synthetic UI check: routes every request locally; never contacts a merchant or Feishu."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect
from backend.app.agent_policy import configuration

ROOT=Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:8000'

def main():
    calls=[]
    data={kind:{'config':configuration(kind,{}),'kind':kind,'version':1,'targets':[], 'reports':[],
                'cycles':[], 'deliveries':[], 'proposals':[], 'write_capabilities':{},'write_reason':'平台写入待接入'}
          for kind in ('manager','analyst','bidder')}
    def route(request):
        url=urlsplit(request.request.url)
        if url.netloc!='127.0.0.1:8000': raise RuntimeError('Unexpected external request')
        if url.path.startswith('/assets/'):
            path=ROOT/'frontend'/url.path.lstrip('/')
            request.fulfill(content_type='text/javascript' if path.suffix=='.mjs' else 'text/css',body=path.read_text());return
        if url.path.startswith('/local/'):
            parts=url.path.split('/');kind=parts[3]
            if request.request.method=='GET':
                response=({'items':[],'date':'2026-11-19','timezone':'Asia/Shanghai','next_cursor':None}
                          if url.path.endswith('/history') else data[kind])
            else:
                payload=request.request.post_data_json;calls.append((url.path,payload))
                if url.path.endswith('/config'):
                    data[kind]['config']=configuration(kind,payload['config']);data[kind]['version']+=1
                    response={'version':data[kind]['version']}
                elif url.path.endswith('/targets'):
                    response={'id':payload.get('id','robot'),'version':payload.get('expected_version',0)+1,'name':payload['name'],'enabled':payload['enabled']}
                    data[kind]['targets']=[response]
                elif url.path.endswith('/cycles'):response={'state':'pending'}
                else:response={}
            request.fulfill(content_type='application/json',body=json.dumps(response));return
        request.fulfill(content_type='text/html',body='<html><body><main id="root"></main></body></html>')
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        try:
            context=browser.new_context();context.route('**/*',route)
            page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(BASE)
            for kind in data:
                page.evaluate('''async kind=>{
                  document.querySelector('#root').replaceChildren();
                  const {mountAgentOperations}=await import('/assets/agent-operations.mjs');
                  const api=async(path,method='GET',body)=>{const r=await fetch(path,{method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});return r.json();};
                  await mountAgentOperations(document.querySelector('#root'),{agent:{id:kind,kind,relation_version:1},api,writable:true,admin:true});
                }''',kind)
                expect(page.get_by_role('button',name='保存播报设置' if kind=='manager' else '保存配置',exact=True)).to_be_visible()
                expect(page.get_by_role('heading',name={'manager':'推送记录','analyst':'计划记录','bidder':'投放历史评估'}[kind],exact=True)).to_be_visible()
                expect(page.get_by_role('heading',name='最近报告',exact=True)).to_have_count(0)
                expect(page.get_by_label('查询日期')).to_have_value('2026-11-19')
                if kind=='analyst':
                    page.get_by_label('启用固定半小时采集及每日分析').check()
                    page.get_by_role('button',name='保存配置',exact=True).click()
                    expect(page.get_by_label('启用固定半小时采集及每日分析')).to_be_checked()
                    page.get_by_role('button',name='采集并分析当前时段',exact=True).click()
                if kind=='manager':
                    expect(page.get_by_label('半小时流量播报',exact=True)).to_be_checked()
                    page.get_by_label('接入方式').select_option('app')
                    expect(page.get_by_label('App Secret')).to_be_visible()
                    expect(page.get_by_label('Webhook',exact=True)).to_be_hidden()
                    page.get_by_label('接入方式').select_option('webhook')
                    page.get_by_label('飞书群备注').fill('测试群')
                    page.get_by_label('Webhook',exact=True).fill('https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32)
                    page.get_by_role('button',name='保存播报设置',exact=True).click()
                    expect(page.get_by_label('飞书群备注')).to_have_value('测试群')
                    page.get_by_role('button',name='保存机器人',exact=True).click()
                    expect(page.get_by_text('测试群 · 停用 · 已保存',exact=True)).to_be_visible()
                    expect(page.get_by_label('Webhook',exact=True)).to_have_value('')
                    page.get_by_label('飞书群备注').fill('新名称')
                    page.get_by_role('button',name='保存机器人',exact=True).click()
                    expect(page.get_by_text('新名称 · 停用 · 已保存',exact=True)).to_be_visible()
                if kind=='bidder':
                    page.get_by_label('每日预算（元）',exact=True).fill('120')
                    page.get_by_role('button',name='保存配置',exact=True).click()
                    expect(page.get_by_label('每日预算（元）',exact=True)).to_have_value('120')
            assert not errors,errors
            assert any(path.endswith('/cycles') for path,_ in calls)
            print('Three Agent configuration panels and submission flows passed (synthetic only).')
        finally: browser.close()

if __name__=='__main__':main()
