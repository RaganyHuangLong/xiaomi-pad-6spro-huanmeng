#!/opt/homebrew/bin/python3.13
"""把幻梦底座编出来的负载和现役固件组成"拆开的一对"，供 recovery 镜像流程使用。不碰平板。

    hm_assemble.py --payload <payload.img> --firmware <现役 boot-v4-16gb.img> --stock-vendor-boot <原厂 vendor_boot.img> --out <目录>

做法与现役、mc 完全同一种：
  负载（FAT 卷，里面装着内核 kernel.macho 等）→ 按 UNXNFAT1 打包（FAT 按 1 MiB 切块，每块 TianoCompress，
  与上游 scripts/unixnu/ramdisk.py 的 encode 相同）→ 放进原厂 vendor_boot 的 vendor ramdisk 槽
  （其余部分原样，头里只改 ramdisk 大小与地址，与 make_split_pair.py 的 pack 相同）。
固件那半直接用现役那份，一个字节不动。
做完逐项核对，任何一项不对就不留成品：
  打包后的负载解码回来等于原文件；vendor_boot 里的负载、设备树、启动配置、签名数据都与预期一致；
  头里只有偏移 20–27 变了；输出目录里原本不能有同名文件。
"""
import argparse
import hashlib
import importlib.util
import os
import pathlib
import struct
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
PAGE = 4096
RAMDISK_ADDRESS = 0x1000000          # 现役与 mc 用的负载地址
# 压缩工具 TianoCompress 在这里（tools/bin/）；ramdisk.compressor 先找 PATH 上的，所以把它加到本进程的 PATH 最前面
TOOLS_BIN = HERE.parent / 'bin'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--payload', required=True, type=pathlib.Path, help='幻梦构建产出的 payload.img（FAT 卷，未打包）')
    parser.add_argument('--firmware', required=True, type=pathlib.Path, help='现役固件 boot-v4-16gb.img')
    parser.add_argument('--firmware-sha256', default='7d19efd7fb221b693e0da3c29afed40b4f64699a837bb72e3b38bed2a127dba0')
    parser.add_argument('--stock-vendor-boot', required=True, type=pathlib.Path)
    parser.add_argument('--ramdisk', help='工具模块 ramdisk.py（上游核心仓 scripts/unixnu/ramdisk.py，两边逐字节相同）',
                        default=str(pathlib.Path.home() / 'src/unixnu-local/UniXNU/scripts/unixnu/ramdisk.py'))
    parser.add_argument('--split-tool', help='make_split_pair.py（取其中的 vendor_boot 解析与打包函数）',
                        default=str(HERE / 'make_split_pair.py'))
    parser.add_argument('--out', required=True, type=pathlib.Path)
    args = parser.parse_args()

    if not (TOOLS_BIN / 'TianoCompress').is_file():
        raise SystemExit(f'缺压缩工具 {TOOLS_BIN / "TianoCompress"}（从 edk2 的 BaseTools/Source/C 编：make TianoCompress）')
    os.environ['PATH'] = str(TOOLS_BIN) + os.pathsep + os.environ.get('PATH', '')
    ramdisk = load_module('unixnu_ramdisk', args.ramdisk)
    split = load_module('make_split_pair', args.split_tool)

    payload = args.payload.read_bytes()
    if ramdisk.packed(args.payload):
        raise SystemExit('payload.img 已经是 UNXNFAT1 打包格式，这里要的是未打包的 FAT 卷')
    if len(payload) % 512 or not 512 <= len(payload) <= 1024 ** 3:
        raise SystemExit(f'负载大小 {len(payload)} 不是 512 的整数倍')
    if payload[510:512] != b'\x55\xaa' or payload[82:90] not in (b'FAT32   ', b'FAT16   ', b'FAT12   ', b'FAT     '):
        raise SystemExit('payload.img 不像 FAT 卷（引导扇区标志或文件系统类型不对）')
    print(f'负载：{len(payload)} 字节（{len(payload) / 1048576:.0f} MiB）FAT 卷，sha256 {sha(payload)[:16]}…')

    firmware = args.firmware.read_bytes()
    if sha(firmware) != args.firmware_sha256:
        raise SystemExit(f'固件校验值不对：{sha(firmware)}，应为现役的 {args.firmware_sha256}')
    print(f'固件：{len(firmware)} 字节，现役那份（sha256 {sha(firmware)[:16]}…）')

    args.out.mkdir(parents=True, exist_ok=True)
    out_boot, out_vb, packed_path = args.out / 'boot-v4-16gb.img', args.out / 'vendor_boot-a-macos.img', args.out / 'payload.unxnfat1'
    for path in (out_boot, out_vb, packed_path, args.out / 'decode-check.bin'):
        if path.exists():
            if path.name in ('payload.unxnfat1', 'decode-check.bin'):
                path.unlink()          # 上一次失败留下的半成品
            else:
                raise SystemExit(f'输出已存在：{path}')

    # ① 打包负载
    ramdisk.encode(args.payload, packed_path, TOOLS_BIN)
    packed = packed_path.read_bytes()
    magic, logical, chunk, count = ramdisk.HEADER.unpack_from(packed, 0)
    if magic != ramdisk.MAGIC or logical != len(payload) or chunk != ramdisk.CHUNK:
        raise SystemExit('打包后的负载头不对')
    check = args.out / 'decode-check.bin'
    ramdisk.decode(packed_path, check, TOOLS_BIN)
    if check.read_bytes() != payload:
        raise SystemExit('打包后的负载解码回来与原文件不同')
    check.unlink()
    print(f'打包后：{len(packed)} 字节（{len(packed) / 1048576:.1f} MiB），{count} 块，解码回来与原文件一致')

    # ② 放进原厂 vendor_boot 的 ramdisk 槽
    stock = args.stock_vendor_boot.read_bytes()
    parts = split.parse_vendor_boot(stock)
    rebuilt, _ = split.pack_vendor_boot(parts, parts['ramdisk'], parts['ramdisk_address'])
    if rebuilt != stock:
        raise SystemExit('用原厂 ramdisk 重建出的 vendor_boot 与原厂不逐字节相同，停')
    kernel_addr, _ = struct.unpack_from('<2I', stock, 16)
    tags_addr = struct.unpack_from('<I', stock, 2076)[0]
    dtb_addr = struct.unpack_from('<Q', stock, 2104)[0]
    end = RAMDISK_ADDRESS + len(packed)
    overlap = [n for (n, s, l) in (('kernel', kernel_addr, split.FD_TOTAL), ('dtb', dtb_addr, len(parts['dtb'])), ('tags', tags_addr, 2 << 20))
               if s < end and RAMDISK_ADDRESS < s + l]
    if overlap:
        # 与现役、mc 同样的情形：原厂头里的设备树地址落在这个区间内，但引导程序进 recovery 时不按它取设备树，
        # 现役一直这么用（make_split_pair.py 对此也只提示不中止）
        print(f'提示：负载区间与原厂 vendor_boot 头里的 {overlap} 地址重叠（现役、mc 也是这样）')
    vb, report = split.pack_vendor_boot(parts, packed, RAMDISK_ADDRESS)
    back = split.parse_vendor_boot(vb)
    if back['ramdisk'] != packed or back['dtb'] != parts['dtb'] or back['bootconfig'] != parts['bootconfig'] or back['vbmeta'] != parts['vbmeta']:
        raise SystemExit('vendor_boot 成品里 ramdisk/dtb/bootconfig/vbmeta 核对不过')
    if len(vb) != len(stock):
        raise SystemExit('vendor_boot 成品大小不对')
    head_diff = [i for i in range(PAGE) if vb[i] != stock[i]]
    if not set(head_diff) <= set(range(20, 28)):
        raise SystemExit(f'vendor_boot 头里改动了 ramdisk_addr/size 以外的字节：{head_diff}')
    print(f'vendor_boot：{len(vb)} 字节，头里只改了偏移 {head_diff[0]}–{head_diff[-1]}；负载 @0x{RAMDISK_ADDRESS:X}')

    out_boot.write_bytes(firmware)
    out_vb.write_bytes(vb)
    packed_path.unlink()
    print('== 拆开的一对 ==')
    for path in (out_boot, out_vb):
        print(f'  {path.name:28s} {path.stat().st_size:11d}  {sha(path.read_bytes())}')
    print(f'下一步：bash pad6spro/preserved/after_local.sh {args.out} <标签>')


if __name__ == '__main__':
    main()
