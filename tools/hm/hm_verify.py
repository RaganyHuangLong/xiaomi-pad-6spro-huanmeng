#!/usr/bin/env python3
"""核对幻梦底座编出来的负载能不能给平板上现役的系统用。只读，不碰平板。

    hm_verify.py <payload.img 或 vendor_boot-a-macos.img> [--policies <现役策略目录>] [--board <适配后的 board.toml>] [--dump <目录>]

给的是拆开的一对里的 vendor_boot-a-macos.img 时，先从它的负载槽里取出负载（UNXNFAT1 打包）再解开；
给的是 payload.img（未打包的 FAT 卷）就直接读。
核对项（任何一项不过，最后就报"不通过"）：
  1. 负载里有 EFI/UniXNU/Payloads/ 下的内核、策略包、设备树、数据种子，和 EFI/UniXNU/unixnu.toml
  2. 内核里的根卷公钥是现役那把（摘要 bef7eb8f61ae5016）；策略包里三个签名头与现役策略记录的一致、能用这把公钥验过
  3. 数据种子 scratch-data.img 与现役逐字节相同
  4. 内核认的数据卷编号是本机 Data 卷（546CF687-…），不是幻梦仓库的默认值
  5. 启动参数：条数与字节数（上限 1000）；给了 --board 时逐条与板级配置比对
  6. 列出负载里每个文件的大小，与现役那份（--current）对比；把 GPU 附加件里的文件清单打印出来
     （开机时内核会把这些写进 macOS 数据区）
"""
import argparse
import hashlib
import json
import struct
import sys
import zlib
import pathlib
from pathlib import Path

from uefi_firmware import efi_compressor

EXPECT_KEY = 'bef7eb8f61ae5016'
EXPECT_SEED = 'b7b1e56b02ede5219d2bfba23b19da7d64302f0b21462b96104f171c4aa939c1'
EXPECT_UUID = b'546CF687-2B07-49A0-B65A-147BE7CEC52D'
HUANMENG_DEFAULT_UUID = b'79157BD4-6A8C-45D6-A0EB-11FEA89BDE46'
DIGEST_INFO = bytes.fromhex('3031300d060960864801650304020105000420')
PAYLOADS = 'EFI/UniXNU/Payloads/'


def sha(data):
    return hashlib.sha256(data).hexdigest()


# ---------- FAT ----------
class Fat:
    """FAT12/16/32 只读：列目录、读文件。"""

    def __init__(self, image):
        self.image = image
        u16, u32 = (lambda o: struct.unpack_from('<H', image, o)[0]), (lambda o: struct.unpack_from('<I', image, o)[0])
        bps, spc, rsvd, nfats, root_entries = u16(11), image[13], u16(14), image[16], u16(17)
        total, spf = (u16(19) or u32(32)), (u16(22) or u32(36))
        assert bps and spc and nfats and spf, 'BPB 不对，不是 FAT 镜像'
        self.kind = 32 if u16(22) == 0 else (12 if total < 4085 else 16)
        self.bps, self.spc = bps, spc
        self.fat_off = rsvd * bps
        root_sectors = (root_entries * 32 + bps - 1) // bps if self.kind != 32 else 0
        self.data_start = rsvd + nfats * spf + root_sectors
        self.root_cluster = u32(44) if self.kind == 32 else None
        self.root_offset = self.fat_off + nfats * spf
        self.eoc = 0x0FFFFFF8 if self.kind == 32 else (0xFFF8 if self.kind == 16 else 0xFF8)

    def _nxt(self, c):
        if self.kind == 32:
            return struct.unpack_from('<I', self.image, self.fat_off + c * 4)[0] & 0x0FFFFFFF
        if self.kind == 16:
            return struct.unpack_from('<H', self.image, self.fat_off + c * 2)[0]
        o = self.fat_off + c * 3 // 2
        return (struct.unpack_from('<H', self.image, o)[0] >> 4) if c & 1 else (struct.unpack_from('<H', self.image, o)[0] & 0xFFF)

    def _chain(self, c):
        seen = set()
        while c >= 2 and c < self.eoc:
            assert c not in seen, 'FAT 簇链成环'
            seen.add(c)
            start = (self.data_start + (c - 2) * self.spc) * self.bps
            yield self.image[start:start + self.spc * self.bps]
            c = self._nxt(c)

    def _cluster_data(self, c):
        return b''.join(self._chain(c)) if c else b''

    def _dir_data(self, cluster):
        if cluster is None and self.kind == 32:
            cluster = self.root_cluster          # FAT32 的根目录也是一条簇链，不在固定区域
        if cluster is not None:
            return self._cluster_data(cluster)
        size = struct.unpack_from('<H', self.image, 17)[0] * 32
        return self.image[self.root_offset:self.root_offset + size]

    def entries(self, data):
        lfn = []
        for i in range(0, len(data) - 31, 32):
            e = data[i:i + 32]
            if e[0] == 0:
                break
            if e[0] == 0xE5:
                lfn = []
                continue
            if e[11] == 0x0F:
                lfn.insert(0, (e[1:11] + e[14:26] + e[28:32]).decode('utf-16le', 'replace').split('\0', 1)[0])
                continue
            name = ''.join(lfn) if lfn else (e[0:8].decode('ascii', 'replace').rstrip() +
                                              ('.' + e[8:11].decode('ascii', 'replace').rstrip() if e[8:11].strip() else ''))
            lfn = []
            cluster = (struct.unpack_from('<H', e, 20)[0] << 16) | struct.unpack_from('<H', e, 26)[0]
            yield dict(name=name, dir=bool(e[11] & 0x10), cluster=cluster, size=struct.unpack_from('<I', e, 28)[0])

    def walk(self, prefix='', cluster=None):
        """(路径, 大小, 目录项)。目录项里的目录本身不递归进去前先给出来。"""
        for ent in self.entries(self._dir_data(cluster)):
            if ent['name'] in ('.', '..'):
                continue
            path = prefix + ent['name']
            yield path, ent
            if ent['dir']:
                yield from self.walk(path + '/', ent['cluster'])

    def read(self, path):
        parts = [p for p in path.split('/') if p]
        cluster = None
        for i, part in enumerate(parts):
            ent = next((e for e in self.entries(self._dir_data(cluster)) if e['name'].lower() == part.lower()), None)
            assert ent is not None, f'FAT 里找不到 {path}'
            if i == len(parts) - 1:
                assert not ent['dir'], f'{path} 是目录'
                return self._cluster_data(ent['cluster'])[:ent['size']]
            assert ent['dir'], f'{path} 不是目录'
            cluster = ent['cluster']


# ---------- 负载打包格式 ----------
def unpack_payload(packed):
    """UNXNFAT1 打包的负载 → FAT 卷。"""
    magic, logical, chunk, count = struct.unpack_from('<8sQII', packed, 0)
    assert magic == b'UNXNFAT1', '不是 UNXNFAT1 负载'
    table = [struct.unpack_from('<II', packed, 24 + 8 * i) for i in range(count)]
    assert chunk == 1024 * 1024 and count == (logical + chunk - 1) // chunk, '负载的块几何不对'
    out = bytearray()
    for offset, length in table:
        block = packed[offset:offset + length]
        data = efi_compressor.EfiDecompress(block, len(block)) or efi_compressor.TianoDecompress(block, len(block))
        assert len(data) == min(chunk, logical - len(out)), f'第 {len(out) // chunk} 块解出来 {len(data)} 字节'
        out += data
    assert len(out) == logical, f'解出来 {len(out)} 字节，头里写 {logical}'
    return bytes(out)


def load_split_tool():
    """make_split_pair.py 里的 vendor_boot 解析函数（负载槽在文件里的位置按头里的表算；地址字段是加载地址，不是文件偏移）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location('make_split_pair', Path(__file__).resolve().parent / 'make_split_pair.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------- GPU 附加件 ----------
def addon_entries(data, content=False):
    """NGPUADD2 里的条目：(路径, 大小)；content=True 时再带上解压后的内容 (路径, 大小, 内容, 权限)。"""
    assert data[:8] == b'NGPUADD2', '不是 GPU 附加件'
    at, result = 24, []
    for _ in range(struct.unpack_from('<I', data, 8)[0]):
        length, mode, size, packed = struct.unpack_from('<IIQQ', data, at)
        at += 24
        name = data[at:at + length - 1].decode()
        at += (length + 7) & ~7
        body = zlib.decompress(data[at:at + packed]) if content else b''
        at += (packed + 7) & ~7
        if content:
            assert len(body) == size, f'GPU 附加件里 {name} 的长度不对'
            result.append((name, size, body, mode & 0o777))
        else:
            result.append((name, size))
    assert at == len(data), 'GPU 附加件长度不对'
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('image', type=Path, help='payload.img（FAT 卷）或 vendor_boot-a-macos.img（带打包负载）')
    ap.add_argument('--policies', type=Path, default=Path.home() / 'src/unixnu-local/device/preserved/policies')
    ap.add_argument('--board', type=Path, help='适配后的幻梦 board.toml（给了就逐条比对启动参数）')
    ap.add_argument('--extra', default='', help='构建时用 --kernel-arg 追加的参数（逗号分隔，如 dp=3,aks-keybag=0）；'
                    '与负载比的预期值＝追加项在前＋板级配置里不同名的项（与构建流程 payload.py 的合并规则一致）')
    ap.add_argument('--current', type=Path, help='现役那份 vendor_boot-a-macos.img（给了就对比文件大小）')
    ap.add_argument('--dump', type=Path, help='把 FAT 卷里的文件解到这个目录')
    ap.add_argument('--extract-addon', type=Path, help='把 GPU 附加件里的文件按原路径解到这个目录（会覆盖同名文件）')
    a = ap.parse_args()

    raw = a.image.read_bytes()
    if raw[:8] == b'UNXNFAT1':
        fat = unpack_payload(raw)
        print(f'负载：{a.image.name} 是已打包的负载，{len(raw)} 字节')
    elif raw[:8] == b'VNDRBOOT':
        parts = load_split_tool().parse_vendor_boot(raw)
        fat = unpack_payload(parts['ramdisk'])
        print(f'负载：取自 {a.image.name} 的负载槽（{len(parts["ramdisk"])} 字节，加载地址 0x{parts["ramdisk_address"]:X}）')
    else:
        fat = raw
        print(f'负载：{a.image.name} 是未打包的 FAT 卷，{len(raw)} 字节')
    fs = Fat(fat)
    files = {path: ent for path, ent in fs.walk()}
    problems = []

    def need(name):
        if name not in files:
            problems.append(f'负载里没有 {name}')
            return None
        return fs.read(name)

    print(f'FAT 卷 {len(fat)} 字节；文件 {len(files)} 个')
    kernel = need(PAYLOADS + 'kernel.macho')
    bundle = need(PAYLOADS + 'kernel.macho.vroot')
    seed = need(PAYLOADS + 'scratch-data.img')
    adt = need(PAYLOADS + 'kernel.macho.adt')
    addon = need(PAYLOADS + 'kernel.macho.gpuaddon')
    trust = files.get(PAYLOADS + 'kernel.macho.trustcache')
    config = need('EFI/UniXNU/unixnu.toml')

    # 1. 文件清单
    print('\n== 负载里的文件 ==')
    for path, ent in sorted(files.items()):
        if ent['dir']:
            continue
        print(f'  {path:52s} {ent["size"]:11d}')
    if a.current and a.current.exists():
        cur = Fat(unpack_payload(load_split_tool().parse_vendor_boot(a.current.read_bytes())['ramdisk']))
        cur_files = {p: e for p, e in cur.walk() if not e['dir']}
        print('  与现役对比（现役 → 这次）：')
        for path in sorted(set(cur_files) | {p for p, e in files.items() if not e['dir']}):
            old = cur_files[path]['size'] if path in cur_files else None
            new = files[path]['size'] if path in files and not files[path]['dir'] else None
            if old != new:
                print(f'    {path:48s} {old} → {new}')

    # 2. 公钥与策略包
    print('\n== 根卷策略 ==')
    key = None
    if kernel is not None and bundle is not None:
        hits = [i for i in range(len(kernel)) if kernel.startswith(b'VROOTKEY', i)]
        if len(hits) != 1:
            problems.append(f'内核里 VROOTKEY 出现 {len(hits)} 次，应为 1')
        else:
            key = kernel[hits[0]:hits[0] + 395]
            digest = sha(key)[:16]
            print(f'  公钥摘要 {digest}（{"现役那把" if digest == EXPECT_KEY else "不是现役那把"}）')
            if digest != EXPECT_KEY:
                problems.append('公钥不是现役那把：新内核不认平板上已装好的系统卷')
            magic, version, count, length = struct.unpack_from('<8sQQQ', bundle)
            if (magic, version, count, length) != (b'VROOTB01', 1, 3, len(bundle)):
                problems.append('策略包不是三个窗口的 VROOTB01')
            else:
                n_mod, exponent = int.from_bytes(key[8:392], 'big'), int.from_bytes(key[392:], 'big')
                for index, name in enumerate(('OS', 'SystemOS', 'App')):
                    record = json.loads((a.policies / name / 'verification.json').read_text())
                    offset, size = struct.unpack_from('<QQ', bundle, 32 + 16 * index)
                    header = bundle[offset:offset + size]
                    ok_size = size == 544
                    ok_image = ok_size and header[56:88].hex() == record['image_sha256']
                    encoded = DIGEST_INFO + hashlib.sha256(header[:160]).digest() if ok_size else b''
                    expected = b'\0\1' + b'\xff' * (384 - len(encoded) - 3) + b'\0' + encoded if ok_size else b''
                    ok_sig = ok_size and pow(int.from_bytes(header[160:], 'big'), exponent, n_mod).to_bytes(384, 'big') == expected
                    print(f'  {name:9s} 签名头 {"与现役一致" if ok_image else "与现役不同"}，{"验签通过" if ok_sig else "验签不过"}')
                    if not (ok_image and ok_sig):
                        problems.append(f'{name} 的签名头与现役不一致或验签不过')

    # 3. 数据种子
    print('\n== 数据种子 ==')
    if seed is not None:
        digest = sha(seed)
        print(f'  scratch-data.img {len(seed)} 字节，sha256 {digest[:16]}…（{"与现役相同" if digest == EXPECT_SEED else "与现役不同"}）')
        if digest != EXPECT_SEED:
            problems.append('数据种子与现役不同')

    # 4. 数据卷编号
    print('\n== 数据卷编号 ==')
    if kernel is not None:
        have, default = EXPECT_UUID in kernel, HUANMENG_DEFAULT_UUID in kernel
        print(f'  内核里有本机 Data 卷编号：{"是" if have else "否"}；有幻梦仓库默认编号：{"是" if default else "否"}')
        if not have or default:
            problems.append('内核认的数据卷编号不对')

    # 5. 启动参数
    print('\n== 启动参数 ==')
    if config is not None:
        import tomllib
        menu = tomllib.loads(config.decode())
        want = None
        if a.board:
            board = tomllib.loads(a.board.read_text())['os_overrides']['macos-27.3-26C5035r']['payload']['kernel_args']
            extra = [item for item in a.extra.split(',') if item]
            # 与构建流程（payload.py）一致：追加的 NAME=VALUE 顶掉板级配置里的同名项，并且排在前
            names = {item.split('=', 1)[0] for item in extra}
            want = extra + [item for item in board if item.split('=', 1)[0] not in names]
            print(f'  预期：板级配置 {len(board)} 条，构建时追加 {len(extra)} 项（{"、".join(extra) or "无"}），合并后 {len(want)} 条')
        print(f"  菜单：默认项 {menu['boot']['default']}，等待 {menu['boot'].get('timeout')} 秒；条目：" +
              '、'.join(f"{e['id']}（{e.get('title', '')}{'，需确认' if e.get('confirm') else ''}）" for e in menu['entry']))
        for entry in menu['entry']:
            if 'args' not in entry:
                continue
            args = entry['args'].split(' ')
            extra = [f'{k}={v}' for k, v in (confirm.split('=', 1) for confirm in entry.get('confirm_args', []))] if entry.get('confirm_args') else []
            print(f"  条目 {entry['id']}：{len(args)} 条，{len(entry['args'].encode())} 字节（上限 1000）" +
                  (f"；确认后追加 {extra}" if extra else ''))
            if len(entry['args'].encode()) > 1000:
                problems.append(f"条目 {entry['id']} 的启动参数超过 1000 字节")
            if entry['id'] == menu['boot']['default']:
                for name in ('native-ufs-root=1', 'data-persist=2'):
                    print(f"    {'有' if name in args else '没有'}  {name}")
            if want is not None and entry['id'] == 'xnu':
                same = args == want
                print(f"    与“板级配置＋追加参数”逐条比对：{'一致' if same else '不一致'}")
                if not same:
                    problems.append('启动参数与板级配置＋追加参数不一致')
                    print('      只在负载里：', [x for x in args if x not in want], '；只在预期里：', [x for x in want if x not in args])
            if entry['id'] == 'xnu' and 'aks-keybag=' in entry['args']:
                # 新版板级配置默认 aks-keybag=1：会让钥匙串换包装格式，旧镜像读不了，退不回现役系统
                keybag = [x for x in entry['args'].split(' ') if x.startswith('aks-keybag=')]
                print(f'    钥匙串包装：{keybag}（{"保持旧格式，能退回现役" if keybag == ["aks-keybag=0"] else "会换格式，退不回现役！"}）')
                if keybag != ['aks-keybag=0']:
                    problems.append('启动参数里 aks-keybag 不是 0：新系统会换钥匙串包装格式，退不回现役')
            if entry['id'] == 'xnu':
                print('    ' + ' '.join(args))

    # 6. GPU 附加件清单
    print('\n== GPU 附加件（开机时内核写进 macOS 数据区的文件）==')
    if addon is not None:
        try:
            entries = addon_entries(addon)
            top = {}
            for name, size in entries:
                head = name.split('/')[0] if '/' in name else name
                top[head] = top.get(head, 0) + size
            print(f'  {len(addon)} 字节，{len(entries)} 个文件')
            for head, size in sorted(top.items()):
                print(f'    {head:36s} {size:11d}')
            current = None
            if a.current and a.current.exists():
                cur_raw = a.current.read_bytes()
                cur_fat = Fat(unpack_payload(load_split_tool().parse_vendor_boot(cur_raw)['ramdisk']))
                current = addon_entries(cur_fat.read(PAYLOADS + 'kernel.macho.gpuaddon'))
            if current is not None:
                old, new = {n for n, _ in current}, {n for n, _ in entries}
                added, gone = sorted(new - old), sorted(old - new)
                print(f'  与现役对比：相同路径 {len(old & new)} 个；这次新增 {len(added)} 个；现役有而这次没有 {len(gone)} 个')
                if a.dump:
                    a.dump.mkdir(parents=True, exist_ok=True)
                    (a.dump / 'addon-added.txt').write_text('\n'.join(added) + '\n')
                    (a.dump / 'addon-removed.txt').write_text('\n'.join(gone) + '\n')
                    print(f'  新增与移除的完整清单写到 {a.dump}/addon-added.txt、addon-removed.txt')
                    # 开机自启的服务最要紧：单独列出来
                    jobs = [n for n in added if 'LaunchDaemons/' in n or 'LaunchAgents/' in n]
                    print(f'  其中这次新增的开机自启服务 {len(jobs)} 个：')
                    for name in jobs:
                        print('    ' + name)
        except AssertionError as error:
            print(f'  读不出来：{error}')
    if a.dump:
        a.dump.mkdir(parents=True, exist_ok=True)
        for path, ent in files.items():
            if not ent['dir']:
                target = a.dump / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(fs.read(path))
        print(f'\n已把负载里的文件解到 {a.dump}')
    if a.extract_addon and addon is not None:
        a.extract_addon.mkdir(parents=True, exist_ok=True)
        names = []
        for name, size, body, mode in addon_entries(addon, content=True):
            relative = pathlib.PurePosixPath(name)
            assert not relative.is_absolute() and '..' not in relative.parts, f'附加件里的路径不对：{name}'
            target = a.extract_addon / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            target.chmod(mode)
            names.append(name)
        print(f'\n已把 GPU 附加件的 {len(names)} 个文件解到 {a.extract_addon}')

    print('\n结论：' + ('通过' if not problems else '不通过'))
    for item in problems:
        print('  !! ' + item)
    sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()
