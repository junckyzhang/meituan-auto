"""Verify running containers match this checkout. Read-only; no merchant requests."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

# Runs inside the selected service, so it can check the actual served web assets
# without relying on host curl, credentials, or host networking configuration.
PROBE=r'''
import hashlib,json,sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import build_opener,ProxyHandler,Request
manifest=json.load(sys.stdin)
failures=[]
for name,digest in manifest['files'].items():
    path=Path('/app')/name
    if not path.is_file(): failures.append(name+': missing')
    elif hashlib.sha256(path.read_bytes()).hexdigest()!=digest: failures.append(name+': outdated')
if manifest['web']:
    opener=build_opener(ProxyHandler({}))
    try:
        with opener.open('http://127.0.0.1:8000/health',timeout=5) as response:
            health=json.load(response)
        if health.get('status')!='ready' or health.get('schema')!=manifest['schema']:
            failures.append('database migration not current')
        # An unauthenticated request to the live handler must stop at authentication.
        probe=Request('http://127.0.0.1:8000/local/browser/hosts/probe/commands/probe/order-progress',
                      data=b'{}',headers={'Content-Type':'application/json'})
        try:
            with opener.open(probe,timeout=5):
                failures.append('order progress endpoint unexpectedly accepted unauthenticated request')
        except HTTPError as error:
            if error.code!=401:failures.append('order progress endpoint returned HTTP '+str(error.code))
        for name,digest in manifest['files'].items():
            if not name.startswith('frontend/'): continue
            route='/' if name=='frontend/index.html' else '/'+name[len('frontend/'):]
            with opener.open('http://127.0.0.1:8000'+route,timeout=5) as response:
                content=response.read()
            if hashlib.sha256(content).hexdigest()!=digest:
                failures.append('HTTP '+route+': outdated')
    except Exception as exc:
        failures.append('HTTP verification failed: '+type(exc).__name__)
print(json.dumps({'ok':not failures,'failures':failures}))
'''


def schema_head(root):
    revisions,parents=set(),set()
    for path in (root/'backend/migrations/versions').glob('*.py'):
        for node in ast.parse(path.read_text()).body:
            if not isinstance(node,ast.Assign): continue
            for target in node.targets:
                if not isinstance(target,ast.Name) or target.id not in ('revision','down_revision'): continue
                value=ast.literal_eval(node.value)
                if target.id=='revision':revisions.add(value)
                elif value:parents.update(value if isinstance(value,tuple) else [value])
    heads=revisions-parents
    if len(heads)!=1:raise ValueError('Expected exactly one migration head')
    return heads.pop()


def manifest(root,web):
    paths=list((root/'backend/app').glob('*.py'))+list((root/'backend/migrations').rglob('*.py'))+[root/'backend/requirements.txt']
    if web:paths+=list((root/'frontend').rglob('*'))
    paths=[p for p in paths if p.is_file() and '__pycache__' not in p.parts]
    return {'web':web,'schema':schema_head(root),
            'files':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}}


def main():
    failed=False
    for service in ('web','worker','scheduler'):
        try:
            result=subprocess.run(['docker','compose','exec','-T',service,'python','-c',PROBE],
                input=json.dumps(manifest(ROOT,service=='web')),text=True,capture_output=True,cwd=ROOT,timeout=90)
        except (OSError,subprocess.TimeoutExpired) as exc:
            print(service+'：无法执行更新核验（'+type(exc).__name__+'）');failed=True;continue
        if result.returncode:
            print(service+'：无法读取运行容器，请检查 Docker 访问权限及服务状态。');failed=True;continue
        try:data=json.loads(result.stdout)
        except ValueError:
            print(service+'：核验返回格式异常。');failed=True;continue
        if not data.get('ok'):
            print(service+'：检测到未完成更新：')
            for failure in data.get('failures',[]):print('  '+failure)
            failed=True
        else:print(service+'：当前代码一致'+('，网页资源及数据库迁移核验通过' if service=='web' else ''))
    if failed:
        print('更新未核验通过。请保留以上输出，不要将旧页面视为新版已部署。')
        return 1
    print('三个 Agent 页面已更新：店长播报 / 分析师采集分析 / 投手策略。浏览器刷新后进入 Agent 中心。')
    return 0

if __name__=='__main__':sys.exit(main())
