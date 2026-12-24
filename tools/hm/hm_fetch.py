#!/opt/homebrew/bin/python3.13
"""把幻梦那套源码按一份清单摆放到一个目录里，每仓检出清单锁定的提交。

    hm_fetch.py <清单.json> <目标目录> [--skip 路径,…] [--jobs N]

只做克隆与检出，不运行其中任何脚本。清单每个条目有：
  path（在本套里的位置）、owner/repo（该提交所在的 GitHub 仓库）、commit（锁定的提交）、
  ref（可选：按提交取不到时先按这个引用取，再检出提交）。
可以重复跑：已经检出到位的仓库直接跳过。

两份清单：
  manifest/repos-sync.json                 工作区自带的（停在 12-18 的 huanmeng/main）
  manifest/repos-sync.20261223.local.json  本地生成的今天最新版（各 fork 的 huanmeng/20261223 分支＋主仓头里记的子模块锁定）

子模块目录也按清单逐个到位（不从主仓登记的地址取，因为有的提交只在作者的 fork 里），
所以这里不跑"子模块整体更新"——那会把作者用本地模块覆盖的几个驱动退回主仓记的旧锁定。

本机到 github.com 主站时通时断（系统解析到的地址常连不上，GitHub 自己的其它服务器也在秒级波动），
所以每次联网的 git 操作前先探一下：直连通就直连，否则挑一个能应答的地址，只通过环境变量告诉 git。
"""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CANDIDATES = ['20.27.177.113', '20.205.243.166', '140.82.112.3', '140.82.113.4', '140.82.114.4', '4.208.26.197']


def probe(extra=()):
    command = ['curl', '-sS', '-o', '/dev/null', '-m', '10', '-w', '%{http_code}', *extra, 'https://github.com/']
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


def github_env():
    """给 git 用的环境：直连通就什么都不加；否则把 github.com 指到一个能应答的地址。全不通返回 None。"""
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_CONFIG_')}
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='http.lowSpeedLimit', GIT_CONFIG_VALUE_0='1000',
               GIT_CONFIG_KEY_1='http.lowSpeedTime', GIT_CONFIG_VALUE_1='180')
    if probe() == '200':
        return env
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(CANDIDATES)) as pool:
        results = list(pool.map(lambda ip: (ip, probe(['--resolve', f'github.com:443:{ip}'])), CANDIDATES))
    for ip, code in results:
        if code == '200':
            env.update(GIT_CONFIG_COUNT='4', GIT_CONFIG_KEY_2='http.curloptResolve', GIT_CONFIG_VALUE_2=f'github.com:443:{ip}',
                       GIT_CONFIG_KEY_3='http.version', GIT_CONFIG_VALUE_3='HTTP/1.1')
            print(f'    github.com 直连不通，git 改走 {ip}', flush=True)
            return env
    return None


def github_env_retrying():
    for _ in range(12):
        env = github_env()
        if env is not None:
            return env
        print('    github.com 这一会儿直连和候选地址都不通，5 秒后再探', flush=True)
        time.sleep(5)
    raise SystemExit('github.com 直连和候选地址都一直不通')


def git(cwd, *args, tries=8, network=False, allow_failure=False):
    """network=True 的调用（取提交）每次重试前重新探路。allow_failure=True 时失败返回 None。"""
    last = ''
    for attempt in range(1, tries + 1):
        env = github_env_retrying() if network else dict(os.environ)
        result = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True, env=env)
        if result.returncode == 0:
            return result.stdout.strip()
        last = (result.stderr.strip().splitlines() or [''])[-1][:170]
        if allow_failure and not network:
            return None
        if attempt == tries:
            if allow_failure:
                return None
            raise SystemExit(f'!! git -C {cwd} {" ".join(args[:3])}…: {last}')
        print(f'    第 {attempt} 次没成功（{last}），{min(attempt * 4, 20)} 秒后重试', flush=True)
        time.sleep(min(attempt * 4, 20))


def head_of(directory):
    return subprocess.run(['git', '-C', str(directory), 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()


def bring(entry, target):
    """取一个仓到位。返回 (路径, 没到位的原因或 None)。"""
    path, owner, repo, commit = entry['path'], entry.get('owner', 'zus12873'), entry['repo'], entry['commit']
    url = f'https://github.com/{owner}/{repo}.git'
    directory = target / path
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        if not (directory / '.git').exists():
            directory.mkdir(parents=True, exist_ok=True)
            git(directory, 'init', '-q')
        # 地址一律指向清单写的仓库（子模块目录登记的可能是上游，而提交只在作者的 fork 里）
        git(directory, 'remote', 'add', 'origin', url, allow_failure=True)
        git(directory, 'remote', 'set-url', 'origin', url)
        if head_of(directory) != commit:
            if git(directory, 'cat-file', '-e', f'{commit}^{{commit}}', allow_failure=True) is None:
                if git(directory, 'fetch', '-q', '--depth', '1', 'origin', commit, network=True, allow_failure=True) is None:
                    ref = entry.get('ref')
                    if not ref:
                        raise SystemExit(f'按提交取不到 {commit[:12]}，清单里也没给备用引用')
                    print(f'    {path}：按提交取不到，改按引用 {ref} 多取几层再检出', flush=True)
                    git(directory, 'fetch', '-q', '--depth', '40', 'origin', ref, network=True)
            git(directory, 'checkout', '-q', '--detach', commit, allow_failure=True)
            if git(directory, 'status', '--porcelain', '--untracked-files=no').strip():
                # 工作区里有被改过的已跟踪文件，检出没覆盖到：那是我们之前打的适配，还原后重来（适配由 hm_adapt.py 重打）
                git(directory, 'checkout', '-q', '--detach', commit, allow_failure=True)
        if head_of(directory) != commit:
            return path, f'检出的是 {head_of(directory)[:12]}，清单要 {commit[:12]}'
        dirty = git(directory, 'status', '--porcelain', '--untracked-files=no').splitlines()
        return path, None if not dirty else f'已到位，但有 {len(dirty)} 个已跟踪文件被改动（{dirty[0][:60]}）'
    except SystemExit as error:
        return path, str(error)
    except Exception as error:   # noqa: BLE001 - 单仓出错不该中断其它仓
        return path, repr(error)[:200]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--skip', default='', help='不取的仓（清单里的 path，逗号分隔）')
    parser.add_argument('--only', default='', help='只取这些（清单里的 path，逗号分隔；支持路径前缀）')
    parser.add_argument('--jobs', type=int, default=6, help='同时取几个仓')
    args = parser.parse_args()
    skip = {name for name in args.skip.split(',') if name}
    only = [name for name in args.only.split(',') if name]
    entries = json.loads(args.manifest.read_text())['repositories']
    todo = [e for e in entries if e['path'] not in skip and (not only or any(e['path'] == o or e['path'].startswith(o.rstrip('/') + '/') for o in only))]
    args.target.mkdir(parents=True, exist_ok=True)
    failed, stale = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(bring, entry, args.target): entry for entry in todo}
        for future in concurrent.futures.as_completed(futures):
            path, why = future.result()
            note = futures[future].get('note', '')
            if why is None:
                print(f'--- {time.strftime("%H:%M:%S")}  {path}  到位  {note}', flush=True)
            elif why.startswith('已到位'):
                print(f'--- {time.strftime("%H:%M:%S")}  {path}  {why}', flush=True)
                stale.append(path)
            else:
                print(f'--- {time.strftime("%H:%M:%S")}  {path}  !! 没到位：{why}', flush=True)
                failed.append(path)
    print(f'结束：{len(todo) - len(failed)}/{len(todo)} 个仓库到位（跳过 {len(skip)} 个）；没到位的：{failed or "无"}；'
          f'带本地改动的：{stale or "无"}', flush=True)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
