#!/usr/bin/python3 -I
# -*- coding: utf-8 -*-
"""只改现役负载里的一份文件（EFI/UniXNU/unixnu.toml 的启动参数），其余逐字节不动。不重编内核、不走云端。

启动参数在负载 UNXNFAT1 → FAT32 里的 EFI/UniXNU/unixnu.toml（两条启动项各有一行 args）。负载格式照上游核心仓
scripts/unixnu/ramdisk.py：头（"UNXNFAT1"＋FAT 总大小＋块大小 1MiB＋块数）＋块表，FAT 按 1MiB 切块，每块用
TianoCompress -e --uefi 压。这里解码用上游那个模块；重新打包只压内容变了的块，其余块的压缩数据原样照搬。

  payload_args.py show   <vendor_boot-a-macos.img> <现役 package.manifest.json> <上游 scripts/unixnu 目录>
  payload_args.py patch  <vendor_boot-a-macos.img> <现役 package.manifest.json> <上游 scripts/unixnu 目录>
                         <make_split_pair.py 所在目录> <boot-v4-16gb.img> <输出目录> <标签>

patch 做的事：在两行 args 的 `gpu-dcvs=1` 后面插入 `gpu-dcvs-boost-ms=1000 gpu-dcvs-hid-boost=1`（各多 44 字节，在文件
已有的簇里放得下）→ 改目录项里的文件大小 → 只重压变了的两块 → 写回一份新的 vendor_boot（头里的内存盘大小同步改）
→ 每一步都回读核对，任何一项不对就不留成品。
"""
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

OLD = ' gpu-dcvs=1 gpu-addon=1 '
NEW = ' gpu-dcvs=1 gpu-dcvs-boost-ms=1000 gpu-dcvs-hid-boost=1 gpu-addon=1 '
ADDED = ['gpu-dcvs-boost-ms=1000', 'gpu-dcvs-hid-boost=1']


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Fat:
    """够用的 FAT32 读取：簇链、目录项（含长文件名）。"""
    def __init__(self, img):
        self.img = img
        self.bps = struct.unpack_from('<H', img, 11)[0]
        self.spc = img[13]
        self.reserved = struct.unpack_from('<H', img, 14)[0]
        self.nfats = img[16]
        self.spf = struct.unpack_from('<I', img, 36)[0]
        self.rootclus = struct.unpack_from('<I', img, 44)[0]
        self.fat_off = self.reserved * self.bps
        self.data_start = (self.reserved + self.nfats * self.spf) * self.bps
        self.cluster_size = self.bps * self.spc
        assert 512 <= self.bps <= 4096 and self.cluster_size == 2048, '簇大小不是 2048：%d' % self.cluster_size

    def fat_entry(self, c):
        return struct.unpack_from('<I', self.img, self.fat_off + c * 4)[0] & 0x0FFFFFFF

    def chain(self, first):
        out, seen = [], set()
        c = first
        while 2 <= c < 0x0FFFFFF8:
            assert c not in seen, '簇链成环'
            seen.add(c)
            out.append(c)
            c = self.fat_entry(c)
        return out

    def cluster_off(self, c):
        return self.data_start + (c - 2) * self.cluster_size

    def read(self, first, size):
        data = b''.join(bytes(self.img[self.cluster_off(c):self.cluster_off(c) + self.cluster_size]) for c in self.chain(first))
        assert len(data) >= size, '簇链比文件短'
        return data[:size]

    def entries(self, dir_clus):
        """产出 (目录项偏移, 短名, 长文件名或 None, 属性, 首簇, 大小)。0x00 表示目录结束。"""
        off = self.cluster_off(dir_clus)
        end = off + len(self.chain(dir_clus)) * self.cluster_size
        lfn = {}
        while off + 32 <= end:
            e = self.img[off:off + 32]
            if e[0] == 0:
                break
            off += 32
            if e[0] == 0xE5:
                continue
            if e[11] & 0x0F == 0x0F:                  # 长文件名的一段
                lfn[e[0] & 0x1F] = bytes(e[1:11] + e[14:26] + e[28:32]).decode('utf-16-le', 'replace')
                continue
            name = (bytes(e[:8]).decode('ascii', 'replace').rstrip() + '.' + bytes(e[8:11]).decode('ascii', 'replace').rstrip()).rstrip('.')
            first = (struct.unpack_from('<H', e, 20)[0] << 16) | struct.unpack_from('<H', e, 26)[0]
            long_name = ''.join(lfn[k] for k in sorted(lfn)).split('\0', 1)[0] if lfn else None
            lfn = {}
            yield off - 32, name, long_name, e[11], first, struct.unpack_from('<I', e, 28)[0]

    def find(self, parts):
        clus, hit = self.rootclus, None
        for part in parts:
            hit = None
            for ent in self.entries(clus):
                names = [ent[1].lower()] + ([ent[2].lower()] if ent[2] else [])
                if part.lower() in names:
                    hit = ent
                    break
            assert hit is not None, '找不到 %s' % '/'.join(parts)
            clus = hit[4]
        return hit


def find_command_line(o):
    if isinstance(o, dict):
        for key, value in o.items():
            if key == 'kernel_command_line' and isinstance(value, str):
                return value
            got = find_command_line(value)
            if got:
                return got
    elif isinstance(o, list):
        for value in o:
            got = find_command_line(value)
            if got:
                return got
    return None


def load(vb, scripts):
    """按 vendor_boot 头里的内存盘大小取负载（含尾部补零），解码成 FAT。"""
    sys.path.insert(0, str(scripts))                 # 上游 scripts/unixnu 目录（只放 __init__.py、ramdisk.py）
    import ramdisk
    assert vb[:8] == b'VNDRBOOT' and struct.unpack_from('<I', vb, 8)[0] == 4 and struct.unpack_from('<I', vb, 12)[0] == 4096
    size = struct.unpack_from('<I', vb, 24)[0]
    packed = vb[4096:4096 + size]
    assert packed[:8] == b'UNXNFAT1' and vb.find(b'UNXNFAT1', 4096 + size) < 0, '内存盘段开头不是 UNXNFAT1，或后面还有一处'
    magic, fat_size, chunk, count = ramdisk.HEADER.unpack_from(packed, 0)
    assert chunk == ramdisk.CHUNK and count == (fat_size + chunk - 1) // chunk, '负载头的块几何不对'
    table = [ramdisk.ENTRY.unpack_from(packed, ramdisk.HEADER.size + 8 * k) for k in range(count)]
    body = max(o + l for o, l in table)
    assert body <= len(packed) < body + 8 and len(packed) % 8 == 0, '内存盘大小和块表对不上：%d 对 %d' % (len(packed), body)
    return ramdisk, packed, dict(fat_size=fat_size, count=count, table=table)


def arg_lines(text):
    lines = text.split('\n')
    hits = [l for l in lines if l.startswith('args = "')]
    assert hits and all(l.endswith('"') for l in hits), 'args 行的写法和预期不同'
    return hits


def main():
    mode = sys.argv[1]
    vb = Path(sys.argv[2]).read_bytes()
    manifest = Path(sys.argv[3])
    scripts = Path(sys.argv[4])
    ramdisk, packed, info = load(vb, scripts)
    print('vendor_boot %s  %d 字节  sha256 %s' % (Path(sys.argv[2]).name, len(vb), sha(vb)[:16]))
    print('内存盘：UNXNFAT1 %d 字节，FAT %d MiB、%d 块' % (len(packed), info['fat_size'] >> 20, info['count']))
    out = Path(sys.argv[7]) if mode == 'patch' else None
    if out:
        assert not out.exists(), '输出目录已存在：%s' % out
    with tempfile.TemporaryDirectory(prefix='payload-args-', dir=str(out.parent if out else '/tmp')) as tmp:
        tmp = Path(tmp)
        if out:
            out.mkdir()
        packed_path, fat_path = tmp / 'payload.bin', tmp / 'payload.fat'
        packed_path.write_bytes(packed)
        ramdisk.decode(packed_path, fat_path)
        old_fat = fat_path.read_bytes()
        assert len(old_fat) == info['fat_size'], '解出来的 FAT 大小不对'
        fat = Fat(old_fat)
        ent = fat.find(['EFI', 'UniXNU', 'unixnu.toml'])
        ent_off, first, old_size = ent[0], ent[4], ent[5]
        chain = fat.chain(first)
        old_toml = fat.read(first, old_size)
        text = old_toml.decode('utf-8')
        print('FAT32：每簇 %d 字节；unixnu.toml %d 字节  sha256 %s  簇链 %s（容量 %d，余量 %d）' % (
            fat.cluster_size, old_size, sha(old_toml)[:16], chain, len(chain) * fat.cluster_size, len(chain) * fat.cluster_size - old_size))
        lines = arg_lines(text)
        assert len(lines) == 2 and lines[0] == lines[1], 'unixnu.toml 里的 args 行是 %d 行，或两行内容不同' % len(lines)
        old_args = lines[0][len('args = "'):-1]
        want = find_command_line(json.loads(manifest.read_text(encoding='utf-8')))
        assert old_args == want, 'unixnu.toml 里的启动参数和平板上现役清单里的命令行不是逐字相同'
        assert not any(x in old_args.split() for x in ADDED), '现役的启动参数里已经有要加的项'
        print('启动参数：两行相同，%d 字节，与现役清单逐字相同' % len(old_args.encode()))
        if mode == 'show':
            return

        # ---------- 改文件内容 ----------
        assert text.count(OLD) == 2, '要替换的那段在文件里命中 %d 次，应为 2' % text.count(OLD)
        new_text = text.replace(OLD, NEW)
        new_lines = arg_lines(new_text)
        new_args_list = [l[len('args = "'):-1] for l in new_lines]
        old_list = old_args.split()
        cut = old_list.index('gpu-dcvs=1') + 1
        assert [a.split() for a in new_args_list] == [old_list[:cut] + ADDED + old_list[cut:]] * 2, '改后的两行 args 不是"原参数中间插入这两项"'
        new_args = new_args_list[0]
        assert new_args.split().count('gpu-dcvs=1') == old_args.split().count('gpu-dcvs=1') and len(new_args.encode()) == len(old_args.encode()) + 44
        assert new_text.replace(NEW, OLD) == text and len(new_text.encode()) == len(old_toml) + 88
        new_toml = new_text.encode('utf-8')
        print('改后：两行 args 各多 %s，命令行 %d 字节（上限 1000）' % ('、'.join(ADDED), len(new_args.encode())))
        assert len(new_args.encode()) <= 1000

        # ---------- 写回 FAT：文件内容和目录项大小 ----------
        new_fat = bytearray(old_fat)
        pos = 0
        for c in chain:
            off, n = fat.cluster_off(c), min(fat.cluster_size, max(0, len(new_toml) - pos))
            new_fat[off:off + n] = new_toml[pos:pos + n]
            pos += n
        assert pos >= len(new_toml)
        struct.pack_into('<I', new_fat, ent_off + 28, len(new_toml))
        fat2 = Fat(new_fat)
        assert fat2.read(*fat2.find(['EFI', 'UniXNU', 'unixnu.toml'])[4:6]) == new_toml
        allowed = set(range(ent_off + 28, ent_off + 32))
        for c in chain:
            allowed |= set(range(fat.cluster_off(c), fat.cluster_off(c) + max(old_size, len(new_toml))))
        chunk = ramdisk.CHUNK
        changed_blocks = [k for k in range(info['count']) if old_fat[k * chunk:(k + 1) * chunk] != bytes(new_fat[k * chunk:(k + 1) * chunk])]
        moved = set()
        for k in changed_blocks:
            a, b = old_fat[k * chunk:(k + 1) * chunk], bytes(new_fat[k * chunk:(k + 1) * chunk])
            moved |= {k * chunk + i for i in range(chunk) if a[i] != b[i]}
        assert moved <= allowed, 'FAT 里有不该变的地方变了：%d 处' % len(moved - allowed)
        print('FAT：改动的块 %s，改动的字节 %d 处，都在 unixnu.toml 的簇和它的目录项大小里' % (changed_blocks, len(moved)))

        # ---------- 重新打包：只压变了的块 ----------
        tool = ramdisk.compressor()
        new_packed = bytearray(ramdisk.HEADER.pack(b'UNXNFAT1', info['fat_size'], chunk, info['count']))
        new_packed += bytes(8 * info['count'])
        table = []
        for k, (o, l) in enumerate(info['table']):
            if k in changed_blocks:
                (tmp / 'chunk').write_bytes(bytes(new_fat[k * chunk:(k + 1) * chunk]))
                subprocess.run([str(tool), '-e', '--uefi', '-q', '-o', str(tmp / 'compressed'), str(tmp / 'chunk')], check=True, capture_output=True)
                data = (tmp / 'compressed').read_bytes()
                print('  块 %d 重新压缩：%d → %d 字节（原来 %d 字节）' % (k, chunk, len(data), l))
            else:
                data = packed[o:o + l]
            table.append((len(new_packed), len(data)))
            new_packed += data
            new_packed += bytes(-len(new_packed) % 8)
        for k, e in enumerate(table):
            ramdisk.ENTRY.pack_into(new_packed, ramdisk.HEADER.size + 8 * k, *e)
        new_packed = bytes(new_packed)
        again = tmp / 'new-payload.bin'
        again.write_bytes(new_packed)
        back = tmp / 'back.fat'
        ramdisk.decode(again, back)
        assert back.read_bytes() == bytes(new_fat), '新负载解码回来和改好的 FAT 不一样'
        kept = 0
        for k, (o, l) in enumerate(info['table']):
            if k not in changed_blocks:
                no, nl = table[k]
                assert new_packed[no:no + nl] == packed[o:o + l], '没改的块 %d 的压缩数据和原来不同' % k
                kept += 1
        # 只供参考：拿一个没改的块用本机的压缩器再压一遍，看和云端当初压出来的是不是逐字节相同
        k0 = next(k for k in range(info['count']) if k not in changed_blocks)
        (tmp / 'chunk').write_bytes(old_fat[k0 * chunk:(k0 + 1) * chunk])
        subprocess.run([str(tool), '-e', '--uefi', '-q', '-o', str(tmp / 'compressed'), str(tmp / 'chunk')], check=True, capture_output=True)
        o0, l0 = info['table'][k0]
        print('压缩器对照：没改的块 %d 本机重压 %d 字节，云端原来 %d 字节，%s' % (
            k0, (tmp / 'compressed').stat().st_size, l0, '逐字节相同' if (tmp / 'compressed').read_bytes() == packed[o0:o0 + l0] else '不相同（不影响：没改的块照搬原数据）'))
        print('负载：%d → %d 字节；%d 块原样照搬、%d 块重压；解码回来与改好的 FAT 逐字节相同' % (len(packed), len(new_packed), kept, len(changed_blocks)))

        # ---------- 写回 vendor_boot ----------
        sys.path.insert(0, sys.argv[5])
        import make_split_pair as ms
        parts = ms.parse_vendor_boot(vb)
        assert parts['ramdisk'] == packed, '内存盘段和取出来的负载不同'
        # 这份 vendor_boot 沿用原厂的签名数据和页脚（make_split_pair 的做法）；内存盘换掉后它们本就对不上，下面只核对它们原样没动
        new_vb, _ = ms.pack_vendor_boot(parts, new_packed, parts['ramdisk_address'])
        p2 = ms.parse_vendor_boot(new_vb)
        assert p2['ramdisk'] == new_packed and p2['dtb'] == parts['dtb'] and p2['bootconfig'] == parts['bootconfig'] and len(new_vb) == len(vb)
        head_diff = [i for i in range(4096) if new_vb[i] != vb[i]]
        assert set(head_diff) <= set(range(24, 28)), 'vendor_boot 头里改了内存盘大小以外的字节：%s' % head_diff
        old_table = [struct.unpack_from('<2I', parts['table'], i * parts['table_entry']) for i in range(parts['table_count'])]
        new_table = [struct.unpack_from('<2I', p2['table'], i * p2['table_entry']) for i in range(p2['table_count'])]
        assert [t[0] for t in new_table] == [len(new_packed)] * parts['table_count'] and [t[1] for t in new_table] == [t[1] for t in old_table]
        moved_vb = sum(1 for i in range(4096, len(vb)) if new_vb[i] != vb[i])
        print('vendor_boot：头里只改了偏移 %s（内存盘大小 %d → %d），表项大小同步，数据区有 %d 字节不同' % (head_diff, len(packed), len(new_packed), moved_vb))

        (out / 'split').mkdir()
        (out / 'split' / 'vendor_boot-a-macos.img').write_bytes(new_vb)
        shutil.copyfile(sys.argv[6], out / 'split' / 'boot-v4-16gb.img')
        report = dict(tag=sys.argv[8], source_vendor_boot_sha256=sha(vb), new_vendor_boot_sha256=sha(new_vb), vendor_boot_bytes=len(new_vb),
                      boot_v4_sha256=sha(Path(sys.argv[6]).read_bytes()), payload_bytes_old=len(packed), payload_bytes_new=len(new_packed),
                      payload_sha256_old=sha(packed), payload_sha256_new=sha(new_packed), recompressed_blocks=changed_blocks, copied_blocks=kept,
                      unixnu_toml_bytes_old=old_size, unixnu_toml_bytes_new=len(new_toml), unixnu_toml_sha256_old=sha(old_toml), unixnu_toml_sha256_new=sha(new_toml),
                      added=ADDED, kernel_command_line_bytes=len(new_args.encode()), everything_else_identical=True, hardware_tested=False)
        (out / 'payload-args.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        for key, value in report.items():
            print('%-28s %s' % (key, value))
        print('完成：%s' % (out / 'split' / 'vendor_boot-a-macos.img'))


def verify():
    """成品 recovery 镜像（没包 AVB 的那份）对照现役那份：头里只许改内存盘大小，内核段和负载之后逐字节相同，
    解码后的 FAT 里只有 unixnu.toml 的簇和它的目录项不同，配置文件去掉新增两项后与现役逐字相同。"""
    new = Path(sys.argv[2]).read_bytes()
    old = Path(sys.argv[3]).read_bytes()
    scripts = Path(sys.argv[4])
    sys.path.insert(0, str(scripts))
    import ramdisk
    assert new[:8] == old[:8] == b'ANDROID!' and len(new) == len(old), '两个镜像大小不同或头魔数不对'
    page = struct.unpack_from('<I', new, 36)[0]
    assert page == struct.unpack_from('<I', old, 36)[0]
    head = [i for i in range(page) if new[i] != old[i]]
    sizes = struct.unpack_from('<I', old, 16)[0], struct.unpack_from('<I', new, 16)[0]
    assert set(head) <= set(range(16, 20)) and new[8:16] == old[8:16] and new[20:page] == old[20:page], '头里改了内存盘大小以外的字节：%s' % head
    kernel = page + ((struct.unpack_from('<I', new, 8)[0] + page - 1) // page) * page
    assert new[page:kernel] == old[page:kernel], '内核（固件）段不同'
    # 负载段之后补零到页边界，再放设备树区等；两边补零后的结束位置必须相同，后面才好逐字节比
    after = [kernel + -(-s // page) * page for s in sizes]
    assert after[0] == after[1], '负载补零后的结束位置不同：%s' % after
    assert not any(new[kernel + sizes[1]:after[1]]) and not any(old[kernel + sizes[0]:after[0]]), '负载段之后的补零区里有非零内容'
    assert new[after[1]:] == old[after[0]:], '负载之后（设备树区等）不同'
    assert new[kernel:kernel + 8] == b'UNXNFAT1'
    print('头：只改了内存盘大小 %d → %d；内核段 %d 字节逐字节相同；负载之后 %d 字节逐字节相同' % (
        sizes[0], sizes[1], kernel - page, len(new) - after[1]))
    import tempfile
    tomls, fats = {}, {}
    with tempfile.TemporaryDirectory(prefix='payload-verify-', dir='/tmp') as tmp:
        tmp = Path(tmp)
        for name, img, size in (('new', new, sizes[1]), ('old', old, sizes[0])):
            (tmp / (name + '.bin')).write_bytes(img[kernel:kernel + size])
            ramdisk.decode(tmp / (name + '.bin'), tmp / (name + '.fat'))
            fats[name] = (tmp / (name + '.fat')).read_bytes()
            fat = Fat(fats[name])
            ent = fat.find(['EFI', 'UniXNU', 'unixnu.toml'])
            tomls[name] = fat.read(ent[4], ent[5])
            print('%s：unixnu.toml %d 字节 sha256 %s，首簇 %d 簇链 %s，目录项在 0x%x' % (name, ent[5], sha(tomls[name])[:16], ent[4], fat.chain(ent[4]), ent[0]))
    nf, of = fats['new'], fats['old']
    assert len(nf) == len(of)
    fat = Fat(of)
    ent = fat.find(['EFI', 'UniXNU', 'unixnu.toml'])
    allowed = bytearray(len(of))
    allowed[ent[0] + 28:ent[0] + 32] = b'\1' * 4
    for c in fat.chain(ent[4]):
        allowed[fat.cluster_off(c):fat.cluster_off(c) + max(ent[5], len(tomls['new']))] = b'\1' * fat.cluster_size
    step = fat.cluster_size
    changed = [i for i in range(0, len(of), step) if nf[i:i + step] != of[i:i + step]]
    assert changed and all(allowed[i:i + step].count(1) for i in changed) and nf[len(of) - step:] == of[len(of) - step:], 'FAT 里有 unixnu.toml 和它的目录项以外的地方变了'
    a_new = arg_lines(tomls['new'].decode('utf-8'))
    a_old = arg_lines(tomls['old'].decode('utf-8'))
    extra = sorted(set(a_new[0][len('args = "'):-1].split()) - set(a_old[0][len('args = "'):-1].split()))
    missing = sorted(set(a_old[0][len('args = "'):-1].split()) - set(a_new[0][len('args = "'):-1].split()))
    assert extra == ADDED and not missing and len(a_new) == len(a_old) == 2, '启动参数的差别不对：多 %s 少 %s' % (extra, missing)
    assert tomls['new'].decode('utf-8').replace(NEW, OLD) == tomls['old'].decode('utf-8'), '配置文件去掉新增两项后与现役不同'
    print('FAT：不同的簇 %d 个（%s），都在 unixnu.toml 的簇和它的目录项里；配置文件去掉新增的 %s 后与现役逐字相同' % (
        len(changed), ' '.join('0x%x' % i for i in changed), '、'.join(ADDED)))
    print('结论：通过')


if __name__ == '__main__':
    verify() if sys.argv[1] == 'verify' else main()
