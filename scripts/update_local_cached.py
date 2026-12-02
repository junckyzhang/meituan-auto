"""Update code using verified existing images, without pulling or building."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
SERVICES=('migrate','web','worker','scheduler')
CHECK=r'''
import importlib.metadata,json,sys
from pathlib import Path
requirements=sys.stdin.read()
if sys.version_info[:2]!=(3,12):raise SystemExit('Cached image must use Python 3.12')
if Path('/app/backend/requirements.txt').read_text()!=requirements:
    raise SystemExit('Cached image requirements differ; online rebuild required')
for line in requirements.splitlines():
    if not line.strip() or line.startswith('#'):continue
    package,version=line.split('==',1)
    if importlib.metadata.version(package.split('[')[0])!=version:
        raise SystemExit('Cached image installed dependencies differ')
'''


def command(args,**kwargs):
    return subprocess.run(args,cwd=ROOT,check=True,**kwargs)


def cached_images():
    result={}
    # Inspect IDs first: no command may implicitly pull a missing image.
    for name in (*SERVICES,'postgres','redis'):
        tag='meituan-ops-'+name if name in SERVICES else {'postgres':'postgres:16-alpine','redis':'redis:7-alpine'}[name]
        try:
            image=command(['docker','image','inspect','--format','{{.Id}}',tag],capture_output=True,text=True).stdout.strip()
        except subprocess.CalledProcessError:
            raise RuntimeError('本地缺少镜像 '+tag+'，需要恢复 Docker Hub 连接后运行普通更新。') from None
        if not image.startswith('sha256:') or len(image)!=71:
            raise RuntimeError('无法确认本地镜像 '+tag)
        result[name]=image
    return result


def override_config(images):
    mounts=[{'type':'bind','source':str(ROOT/path),'target':'/app/'+path,'read_only':True}
            for path in ('backend','frontend','docs/b0/legacy-table-schema.json','data_store.py')]
    return {'services':{name:{'image':image,'pull_policy':'never',**({'volumes':mounts} if name in SERVICES else {})}
                        for name,image in images.items()}}


def main():
    try:
        images=cached_images()
        requirements=(ROOT/'backend/requirements.txt').read_text()
        for image in set(images[name] for name in SERVICES):
            command(['docker','run','--rm','--pull=never','--network=none','-i',image,'python','-c',CHECK],input=requirements,text=True)
        # Keep this explicit override for future cached updates/restarts. It has
        # no secrets and does not change the default Compose configuration.
        folder=ROOT/'.local';folder.mkdir(exist_ok=True)
        path=folder/'compose.cached.json';tmp=folder/'compose.cached.json.tmp'
        tmp.write_text(json.dumps(override_config(images),ensure_ascii=False,indent=2));os.replace(tmp,path)
        compose=['docker','compose','-f','compose.yaml','-f',str(path)]
        command(compose+['up','-d','--wait','--no-build','--pull','never','postgres','redis'])
        # `run` has no --no-build flag. The pinned local image is already
        # verified above; omit --build and prohibit pulls for this one-off job.
        command(compose+['run','--rm','--no-deps','--pull','never','migrate'])
        command(compose+['up','-d','--wait','--no-deps','--force-recreate','--no-build','--pull','never','web','worker','scheduler'])
        command([sys.executable,'scripts/verify_local_update.py'])
        print('已有镜像更新核验通过。刷新工作台：AI 分析师 → 生成今日经营总结 → 采集当日订单。')
        print('此模式从当前项目目录加载代码，请保留目录；以后可再次运行 sh scripts/start_local.sh --offline。')
        return 0
    except RuntimeError as exc:
        print(str(exc),file=sys.stderr)
    except subprocess.CalledProcessError:
        print('已有镜像更新未完成。请保留上方错误信息；未宣称新版已生效。',file=sys.stderr)
    return 1


if __name__=='__main__':sys.exit(main())
