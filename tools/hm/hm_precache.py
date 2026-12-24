#!/opt/homebrew/bin/python3.13
"""把编内核、编负载过程中才会联网下载的输入，提前经快通道取好，放进各脚本实际读取的缓存目录。不碰平板。

    hm_precache.py --tree <构建树> --adreno-inputs <核心仓 scripts/data/adreno-inputs.json> --mesa <本机 Mesa 源码检出>
                   --ionet <IONetworkingFamily-188 目录> --ath12k <本地模块 deps/Ath12kWifi> [--ath12k-seed <旧的 deps 目录>]
                   --iris <本地模块 deps/QcomIris> --bluetooth <设备仓 drivers/QcaBluetooth> --native-metal <NativeMetal 目录>
                   --cargo <cargo 路径> --python <python3.13 路径> --feeds <核心仓 feeds.toml> --profile <macOS 档 profile.toml>

构建里有十来处会自己联网，分两类：
  "缓存里有就不再下、每次重新校验哈希"的，这里按同样的清单与校验规则提前取好：
    scripts/fetch-adreno-inputs.py            24 个 Linux 源文件、1 个 Mesa 文件、3 个显卡固件（raw / chromium.googlesource，本机很慢或不通）
    scripts/fetch-sheng-dts.py                设备树源码的包含闭包（raw）
    build-gop-legacy-display-27.py            git clone IONetworkingFamily-188（github.com 主站时通时断）
    build-native-metal-plugin.py              Mesa 源码（镜像站本机不通）＋ mesa-venv 里的 Python 包（PyPI）＋ Rust 依赖包
    Ath12kWifi/tools/fetch-sources.py         Linux、FreeBSD（github）、wpa_supplicant 源码包（w1.fi）
    QcomIris/tools/fetch-sources.py           4 个 Linux 文件（kernel.org）
    QcaBluetooth/tools/prepare-linux.py       2 个 btqca 源文件（raw）
  只认"文件在不在"的：
    scripts/prepare-xnu-source.py             XNU 新版里删掉的 26 个公开头文件。它从清单缓存里读下载地址，清单缓存在它第一次运行前
                                              可以先写好——这里把头文件经接口取到本地，清单里的地址指向本地文件，并另记原地址
除注明外都走 GitHub 接口（本机快），逐个核对清单里的 sha256、字节数、git blob 号。
IONetworkingFamily-188、Mesa 源码、无线驱动已取到的 Linux/FreeBSD 检出从本机已有的目录整目录克隆（APFS 写时复制，不占空间）。
"""
import argparse
import base64
import concurrent.futures
import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys
import tarfile
import time
import tomllib
from pathlib import Path, PurePosixPath
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hm_fetch  # noqa: E402  换线路探路（github_env_retrying）

INCLUDE = re.compile(r'^\s*#\s*include\s*([<"])([^>"\n]+)[>"]', re.M)
DTS_BOARD = 'arch/arm64/boot/dts/qcom/sm8550-xiaomi-sheng.dts'


def gh(url):
    result = None
    for attempt in range(6):
        result = subprocess.run(['gh', 'api', url], capture_output=True, text=True)
        if result.returncode == 0:
            return json.loads(result.stdout)
        time.sleep(3 * (attempt + 1))
    raise SystemExit(f'接口失败 {url}: {(result.stderr if result else "").strip()[:160]}')


def owner_repo(repository):
    return repository.split('github.com/')[1].rstrip('/').split('/')


def blob_sha(data):
    return hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def fetch_path(owner, repo, ref, name):
    """一个文件在某个提交上的原始内容（符号链接则是它的链接目标）。"""
    data = gh(f'repos/{owner}/{repo}/contents/{quote(name, safe="/")}?ref={ref}')
    content = base64.b64decode(data['content']) if data.get('type') == 'file' and data.get('content') else None
    if content is None or blob_sha(content) != data['sha']:
        content = base64.b64decode(gh(f'repos/{owner}/{repo}/git/blobs/{data["sha"]}')['content'])
    if blob_sha(content) != data['sha']:
        raise SystemExit(f'内容与 blob 号不符：{name}')
    return content


def git(directory, *args, env=None):
    return subprocess.run(['git', '-C', str(directory), *args], capture_output=True, text=True, env=env, check=True).stdout.strip()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        path.unlink()
    temporary = path.with_name(path.name + '.part')
    temporary.write_bytes(data)
    temporary.replace(path)


def intact(target, expected):
    return target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected['sha256'] and \
        (not expected.get('bytes') or target.stat().st_size == expected['bytes'])


def check(name, data, expected):
    if hashlib.sha256(data).hexdigest() != expected['sha256'] or (expected.get('bytes') and len(data) != expected['bytes']):
        raise SystemExit(f'取到的 {name} 与清单的哈希或大小不一致')


def pool_map(items, work, workers=8):
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(work, items))


def adreno(pins, cache, mesa_dir):
    """24 个 Linux 文件、1 个 Mesa 文件、3 个显卡固件（显卡固件经构建树里的软链写进设备仓的固件缓存）。"""
    linux = pins['linux']
    owner, repo = owner_repo(linux['repository'])
    todo = [name for name, expected in linux['files'].items() if not intact(cache / 'adreno-source' / name, expected)]
    for name, data in zip(todo, pool_map(todo, lambda n: fetch_path(owner, repo, linux['commit'], n))):
        check(name, data, linux['files'][name])
        write(cache / 'adreno-source' / name, data)
    mesa = pins['mesa']
    for name, expected in mesa['files'].items():
        target = cache / 'adreno-source/mesa' / name
        if intact(target, expected):
            continue
        data = subprocess.run(['git', '-C', str(mesa_dir), 'show', f'{mesa["commit"]}:{name}'], capture_output=True, check=True).stdout
        check('mesa/' + name, data, expected)
        write(target, data)
    firmware = pins['firmware']
    owner, repo = owner_repo(firmware['repository'])
    todo = [name for name, expected in firmware['files'].items() if not intact(cache / 'firmware/sheng-gpu' / name, expected)]
    for name, data in zip(todo, pool_map(todo, lambda n: fetch_path(owner, repo, firmware['tree_sha'], n))):
        expected = firmware['files'][name]
        check(name, data, expected)
        if expected.get('git_blob_sha1') and blob_sha(data) != expected['git_blob_sha1']:
            raise SystemExit(f'git blob 号不对：{name}')
        write(cache / 'firmware/sheng-gpu' / name, data)
    print(f'显卡输入：Linux {len(linux["files"])} 个、Mesa {len(mesa["files"])} 个、固件 {len(firmware["files"])} 个，都已就位并核对')


def dts(cache, board):
    """设备树源码的包含闭包，照 fetch-sheng-dts.py 的规则展开：<…> 算 include/，"…" 算相对路径，整文件是一条相对路径的按符号链接。
    文件先按普通文件放好（符号链接文件里是链接目标），脚本运行时读本地、自己把符号链接换掉。"""
    owner, repo = owner_repo(board['repository'])
    commit = board['commit']
    root = cache / 'linux-dts'
    contents, hashes, links = {}, {}, 0

    def wanted(name):
        return posixpath.normpath(name) not in contents

    pending = {DTS_BOARD}
    while True:
        names = sorted(name for name in pending if wanted(name))
        if not names:
            break
        for name, data in zip(names, pool_map(names, lambda n: fetch_path(owner, repo, commit, posixpath.normpath(n)))):
            contents[posixpath.normpath(name)] = data
        pending = set()
        for name in names:
            data = contents[posixpath.normpath(name)]
            hashes[name] = hashlib.sha256(data).hexdigest()
            text = data.decode()
            if re.fullmatch(r'(\.\./)+[\w/.,+-]+\s*', text):
                links += 1
                pending.add(posixpath.normpath(str(PurePosixPath(name).parent / text.strip())))
                continue
            for opening, include in INCLUDE.findall(text):
                pending.add('include/' + include if opening == '<' else str(PurePosixPath(name).parent / include))
    for name, data in contents.items():
        write(root / name, data)
    expected = board.get('sha256') or {}
    wrong = [name for name, digest in expected.items() if hashes.get(name) != digest]
    if wrong:
        raise SystemExit(f'设备树闭包与清单不一致（缺或哈希不同）：{wrong[:4]}')
    print(f'设备树源码闭包：{len(hashes)} 个文件（其中 {links} 个按符号链接处理），都已就位；清单点名的 {len(expected)} 个全部对上')


def ionet(cache, source):
    target = cache / 'IONetworkingFamily-188'
    if not (target / 'IONetworkController.h').is_file():
        if target.is_symlink() or target.exists():
            raise SystemExit(f'{target} 已存在但不完整，先看清是什么再处理')
        subprocess.run(['cp', '-Rc', str(source), str(target)], check=True)
    print('IONetworkingFamily-188：已就位')


def mesa(cache, source, pins):
    """显卡插件要的 Mesa 源码：提交和树都要与锁一致、稀疏目录齐、工作区干净（干净时构建脚本才会自己把补丁打上）。"""
    target = cache / 'mesa-work'
    if not (target / '.git').exists():
        if not (source / '.git').exists():
            raise SystemExit(f'本机没有可克隆的 Mesa 源码检出：{source}')
        subprocess.run(['cp', '-Rc', str(source), str(target)], check=True)
    head, tree = git(target, 'rev-parse', 'HEAD'), git(target, 'rev-parse', 'HEAD^{tree}')
    if head != pins['mesa']['commit'] or tree != pins['mesa']['tree']:
        raise SystemExit(f'Mesa 检出不是锁定的提交：{head[:12]} {tree[:12]}')
    missing = [name for name in pins['mesa']['sparse_directories'] if not (target / name).is_dir()]
    if missing:
        raise SystemExit(f'Mesa 稀疏检出缺目录：{missing[:5]}')
    if git(target, 'status', '--porcelain', '--untracked-files=no'):
        raise SystemExit('Mesa 检出有改动（应是干净的，补丁由构建脚本打）')
    print(f'Mesa 源码：{head[:12]}，补丁 {len(pins["patches"])} 个留给构建脚本打；已就位')


def venv(cache, tree, python):
    target = cache / 'mesa-venv'
    if not (target / 'bin/python').exists():
        subprocess.run([python, '-m', 'venv', str(target)], check=True)
    requirements = [line.strip() for line in (tree / 'scripts/requirements-adreno-compiler.txt').read_text().splitlines() if line.strip()]
    expected = {line.split('==')[0].lower(): line.split('==')[1] for line in requirements}
    code = 'import importlib.metadata,json; print(json.dumps({d.metadata["Name"].lower():d.version for d in importlib.metadata.distributions()}))'

    def installed():
        return json.loads(subprocess.run([target / 'bin/python', '-c', code], capture_output=True, text=True, check=True).stdout)

    result = None
    for attempt in range(6):
        present = installed()
        if all(present.get(name) == version for name, version in expected.items()):
            print(f'Mesa 的 Python 环境：{len(expected)} 个包版本都对；已就位')
            return
        result = subprocess.run([target / 'bin/pip', 'install', '-q', '-r', str(tree / 'scripts/requirements-adreno-compiler.txt')],
                                capture_output=True, text=True)
        time.sleep(3 * (attempt + 1))
    raise SystemExit('Mesa 的 Python 包装不上（PyPI）：' + (result.stderr if result else '')[-300:])


def with_github(extra=()):
    """给子进程的环境：PATH 里 python3 是 3.13；github.com 直连不通时换线路。"""
    env = hm_fetch.github_env_retrying()
    env['PATH'] = os.pathsep.join([*extra, env.get('PATH', os.defpath)])
    return env


def ath12k(module, seed, python_bin):
    lock = json.loads((module / 'tools/source-lock.json').read_text())
    deps = module / 'deps'
    deps.mkdir(exist_ok=True)
    for name in ('linux', 'freebsd'):
        if not (deps / name).exists() and seed and (seed / name / '.git').exists():
            subprocess.run(['cp', '-Rc', str(seed / name), str(deps / name)], check=True)
            print(f'  {name}：从本机旧的检出克隆')
    # 旧检出里的 FreeBSD 停在分支头上，不在锁定的提交上：取锁定的那个提交再检出（这一步要走 github）
    freebsd, commit = deps / 'freebsd', lock['freebsd']['commit']
    if (freebsd / '.git').exists() and git(freebsd, 'rev-parse', 'HEAD') != commit:
        last = None
        for attempt in range(8):
            env = with_github([python_bin])
            last = subprocess.run(['git', '-C', str(freebsd), 'fetch', '-q', '--depth', '1', 'origin', commit], env=env, capture_output=True, text=True)
            if last.returncode == 0:
                break
            print(f'    FreeBSD 取锁定提交第 {attempt + 1} 次没成功（{last.stderr.strip()[-120:]}），稍后重试', flush=True)
            time.sleep(5 * (attempt + 1))
        else:
            raise SystemExit('FreeBSD 锁定的提交取不到：' + last.stderr.strip()[-200:])
        subprocess.run(['git', '-C', str(freebsd), 'checkout', '-q', '--detach', commit], env=env, check=True)
    # wpa_supplicant 源码包（w1.fi）
    supplicant = lock['supplicant']
    archive = deps / supplicant['archive']
    if not (archive.is_file() and hashlib.sha256(archive.read_bytes()).hexdigest() == supplicant['sha256']):
        last = None
        for attempt in range(6):
            last = subprocess.run(['curl', '-sS', '-L', '--fail', '-m', '900', '-o', str(archive) + '.part', supplicant['url']], capture_output=True, text=True)
            if last.returncode == 0 and hashlib.sha256(Path(str(archive) + '.part').read_bytes()).hexdigest() == supplicant['sha256']:
                Path(str(archive) + '.part').replace(archive)
                break
            time.sleep(5 * (attempt + 1))
        else:
            raise SystemExit('wpa_supplicant 源码包取不到或哈希不对：' + (last.stderr if last else '')[-200:])
    # 最后用驱动自己的准备脚本走一遍（稀疏检出、解压、逐个核对；它见到东西都在就不再下）
    last = None
    for attempt in range(8):
        last = subprocess.run(['bash', str(module / 'tools/fetch-sources.sh')], env=with_github([python_bin]), capture_output=True, text=True)
        if last.returncode == 0:
            break
        print(f'    无线源码准备脚本第 {attempt + 1} 次没成功：{last.stderr.strip()[-160:]}', flush=True)
        time.sleep(5 * (attempt + 1))
    else:
        raise SystemExit('无线源码准备脚本没过：' + last.stderr.strip()[-400:])
    offline = subprocess.run(['bash', str(module / 'tools/fetch-sources.sh'), '--check'], env=with_github([python_bin]), capture_output=True, text=True)
    if offline.returncode:
        raise SystemExit('无线源码离线核对没过：' + offline.stderr.strip()[-400:])
    print('无线驱动源码：Linux、FreeBSD、wpa_supplicant 都已在锁定版本上，离线核对通过')


def iris(module, python_bin):
    """4 个 Linux 文件：先离线核对，缺的才去取（kernel.org）。"""
    offline = subprocess.run([python_bin, str(module / 'tools/fetch-sources.py'), '--offline'], capture_output=True, text=True)
    if offline.returncode:
        last = None
        for attempt in range(6):
            last = subprocess.run([python_bin, str(module / 'tools/fetch-sources.py')], capture_output=True, text=True)
            if last.returncode == 0:
                break
            time.sleep(5 * (attempt + 1))
        else:
            raise SystemExit('视频硬解驱动的 Linux 文件取不到：' + (last.stderr if last else '')[-300:])
    print('视频硬解驱动的 Linux 文件：已就位并核对')


def bluetooth(module):
    lock = json.loads((module / 'tools/source-lock.json').read_text())
    owner, repo = owner_repo(lock['repository'])
    todo = [name for name, digest in lock['files'].items()
            if not ((module / 'out/linux' / Path(name).name).is_file() and
                    hashlib.sha256((module / 'out/linux' / Path(name).name).read_bytes()).hexdigest() == digest)]
    for name, data in zip(todo, pool_map(todo, lambda n: fetch_path(owner, repo, lock['commit'], n))):
        if hashlib.sha256(data).hexdigest() != lock['files'][name]:
            raise SystemExit(f'btqca 源文件哈希不对：{name}')
        write(module / 'out/linux' / Path(name).name, data)
    print(f'蓝牙驱动源码：btqca {len(lock["files"])} 个文件，已就位并核对')


def xnu_headers(cache, driverkit_tag, trustcache_tag):
    """26 个公开头文件的清单缓存（名称与 prepare-xnu-source.py 的一致）。清单已在就不再动。"""
    owner, repo = 'apple-oss-distributions', 'xnu'
    sources = cache / 'sources'
    plan = [(f'xnu-driverkit-{driverkit_tag.removeprefix("xnu-")}.json', 'iokit/DriverKit', driverkit_tag),
            (f'xnu-driverkit-crypto-{driverkit_tag.removeprefix("xnu-")}.json', 'iokit/DriverKit/crypto', driverkit_tag),
            (f'xnu-trustcache-{trustcache_tag.removeprefix("xnu-")}.json', 'EXTERNAL_HEADERS/TrustCache', trustcache_tag)]
    total = 0
    for listing, directory, tag in plan:
        path = sources / listing
        if path.is_file():
            total += len(json.loads(path.read_text()))
            continue
        entries = [entry for entry in gh(f'repos/{owner}/{repo}/contents/{directory}?ref={tag}')
                   if entry['type'] == 'file' and entry['name'].endswith('.h') and '/' not in entry['name']]
        kept = []
        for entry, data in zip(entries, pool_map(entries, lambda e: base64.b64decode(gh(f'repos/{owner}/{repo}/git/blobs/{e["sha"]}')['content']))):
            if blob_sha(data) != entry['sha']:
                raise SystemExit(f'头文件内容与 blob 号不符：{directory}/{entry["name"]}')
            target = sources / 'headers' / directory / entry['name']
            write(target, data)
            kept.append({'type': 'file', 'name': entry['name'], 'sha': entry['sha'], 'download_url': target.as_uri(),
                         'remote_url': entry.get('download_url'), 'source_tag': tag})
        write(path, (json.dumps(kept, indent=2) + '\n').encode())
        total += len(kept)
    print(f'XNU 公开头文件：{total} 个，已取到本地并写好清单（构建时按本地地址读）')


def cargo_fetch(native_metal, cargo, toolchain='1.98.0'):
    """显卡插件的 Rust 依赖。要带 -Z build-std 取：构建用 -Z build-std=std,panic_unwind 从 rust-src 重编标准库，
    标准库自己那一层的依赖包（cfg-if、libc…）不在插件的 Cargo.lock 里，不带这个开关取不到（12-23 第一次开编就卡在这）。
    不加 --locked：带 build-std 解析不会改写插件的 Cargo.lock（实测仍是 7 个包）。"""
    manifest = native_metal / 'Cargo.toml'
    if not manifest.is_file() or not cargo.is_file():
        print('Rust 依赖包：没找到显卡插件的清单或 cargo，跳过（构建时会自己取）')
        return
    command = [str(cargo), f'+{toolchain}', 'fetch', '-Z', 'build-std=std,panic_unwind', '--manifest-path', str(manifest)]
    env = dict(os.environ, RUSTC_BOOTSTRAP='1')
    last = None
    for attempt in range(8):
        last = subprocess.run(command, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if last.returncode == 0:
            print(f'Rust 依赖包（{toolchain}，含标准库那一层）：已备齐')
            return
        time.sleep(5 * (attempt + 1))
    raise SystemExit('Rust 依赖包取不到：' + (last.stderr if last else '')[-300:])


def header_tags(feeds, profile):
    """头文件取自哪个 XNU 标签：macOS 档的 profile.toml [os] 里写了（12377 自带 iokit/DriverKit），没写的退回 feeds.toml 的 xnu 来源。
    与构建流程 kernel.py version_env 的取法一致。"""
    os_profile = tomllib.loads(profile.read_text()).get('os', {})
    xnu = next((entry for entry in tomllib.loads(feeds.read_text()).get('source', []) if entry.get('name') == 'xnu'), {})
    return os_profile.get('driverkit_tag') or xnu.get('driverkit_tag'), os_profile.get('trustcache_tag') or xnu.get('trustcache_tag')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('tree', 'adreno-inputs', 'mesa', 'ionet', 'ath12k', 'iris', 'bluetooth', 'feeds', 'profile'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    parser.add_argument('--ath12k-seed', type=Path, help='本机旧的一份 deps 目录（里有 linux、freebsd 检出），能省一次克隆')
    parser.add_argument('--native-metal', type=Path, help='显卡插件源码目录（取 Rust 依赖包用）')
    parser.add_argument('--cargo', type=Path, help='cargo 的路径')
    parser.add_argument('--python', type=Path, required=True, help='python3.13 所在目录（给子进程的 PATH 用）')
    args = parser.parse_args()
    cache = args.tree / '.cache'
    cache.mkdir(parents=True, exist_ok=True)
    pins = json.loads(args.adreno_inputs.read_text())
    compiler = json.loads((args.tree / 'scripts/data/adreno-compiler-inputs.json').read_text())
    adreno(pins, cache, args.mesa)
    dts(cache, pins['board'])
    ionet(cache, args.ionet)
    mesa(cache, args.mesa, compiler)
    venv(cache, args.tree, args.python / 'python3')
    iris(args.iris, args.python / 'python3')
    bluetooth(args.bluetooth)
    driverkit_tag, trustcache_tag = header_tags(args.feeds, args.profile)
    if not driverkit_tag or not trustcache_tag:
        raise SystemExit('profile.toml / feeds.toml 里没写 driverkit_tag、trustcache_tag')
    xnu_headers(cache, driverkit_tag, trustcache_tag)
    if args.native_metal and args.cargo:
        cargo_fetch(args.native_metal, args.cargo)
    print('无线驱动源码：开始')
    ath12k(args.ath12k, args.ath12k_seed, str(args.python))
    print('预取完成')


if __name__ == '__main__':
    main()
