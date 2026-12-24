#!/opt/homebrew/bin/python3.13
"""把幻梦分支的设备仓适配到我们这台平板（16GB 内存＋1TB，安卓＋macOS 双系统，系统已装好）。

    hm_adapt.py <幻梦源码目录> <现役策略目录> [--tree-scripts <构建树的 scripts 目录>] [--window upstream|huanmeng] [--check]

幻梦源码目录按工作区锁定清单摆放（UniXNU-sheng/ 在其下）；现役策略目录是
上游设备仓的 preserved/policies（现役那次的公钥与三个签名头）。
--check 只核对不改，有没改到位的就以非零退出。重复跑没有副作用：已经改到位的项直接跳过。
--tree-scripts：构建树的 scripts 目录（tree 阶段拷进去的副本）。本脚本管的那几个脚本改了仓库里的，就把副本
一并同步；--check 时核对副本与仓库一致。

改的内容（每一项都有断言，改完重新解析 board.toml 核对）：
  1. 分区几何：[userdata] first_lba/last_lba 换成我们 macos 分区的真实起止
  2. 数据区大小：macOS 27.3 的 data_gib 210 → 820
  3. 负载卷大小：macOS 27.3 的 size_mib 200 → 256（现役值）
  4. skip_setup false → true（现役值；沿用已装好的数据种子时它不起作用）
  5. 内存窗口：
     upstream  —— 换成现役值（6 GiB 通用窗口、无起点、排除表 64 项、只保留低地址 DMA 区），
                  并去掉与 9 GiB 窗口配套的 vm_compression_limit=163840。与现役固件配套验证过，最容易启动。
     huanmeng  —— 幻梦的原值一个字不动（9 GiB 窗口 @ 0x8C0000000）。现役固件里的加载器支持窗口起点。
  6. 根卷分区名：ShengUfs 的 RootLayout.h 找 "userdata" → 找 "macos"
  7. 键盘盖属性（装着键盘盖时认不出新插的充电器，上游 #195）：这台平板固件是 OS3.0.306.0，原厂充电模块用的属性是 0xe4
     （从线刷包的 vendor_boot 内存盘取出 qti_battery_charger.ko 反汇编看到的，操作码 0x51＋属性 0xe4）。#195 的 0xdc 是给
     OS1.0.1.0 的，在这台上是错的（12-23 实测：0xdc 时装着盖子，67W 充电器插上没有任何事件；拿掉盖子才充电）。
     所以保持幻梦原来的 0xe4；已改成 0xdc 的改回去
  8. 根卷策略：幻梦的板级配置直接读设备仓 scripts/policies/macos-27.3-26C5035r，
                把里面的 9 个文件换成现役那次的，新内核才认平板上已装好的系统卷
  9. 内核编译目标（补编译器版本的差）：本机 Xcode 26.3 的 clang 默认按 ARMv8.0 编 iOS 目标，而云端现役那次用的
     Xcode 26.6（作者用的 27.3）默认在 ARMv8.2 以上——内核源码（sched_clutch.c、cswitch.s、machine_routines_asm.s）
     是按这个写的，ARMv8.0 下直接 #error。做法：在设备仓补丁序列末尾加一条本地补丁（makedefs/MakeInc.def，由环境变量
     XNU_LOCAL_ARMV8_2=1 打开，hm_build.sh 的 build 阶段会设），把目标定到 ARMv8.2（LSE、UAO），C 和汇编都生效。
     换成 Xcode 26.6 或更新后应关掉它（见 hm_build.sh）
  10. 警告选项（同样是编译器版本的差）：-Wno-unnecessary-virtual-specifier 是新 clang 才有的，13 个脚本写死了它且带 -Werror。
     在它后面紧跟 -Wno-error=unknown-warning-option：不认识的 -Wno- 选项只报警告；新编译器上无影响
  11. 入口后面的对齐填充（还是编译器版本的差）：给内核副本画进度条和 panic 画面的脚本 patch-xnu-entry-probe.py 要求
     内核入口 _start 之后那段对齐填充全零。汇编源码写的是 .align 12, 0（对齐并填零），实测本机 Xcode 26.3 的汇编器
     不理会"填零"、一律填 NOP（d503201f），brew LLVM 23 和云端的 Xcode 26.6 按要求填零。这段只占位、从不执行，
     两种都算空地：脚本里五处"必须全零"改成"全零或全是 NOP 指令"
     另外空地的末端：脚本固定在参考内核入口后 0xB68 字节处（参考内核里是异常向量表前 16 字节；折算到本机内核只剩
     8 字节，因为入口在页内的位置差 8 字节）。Xcode 26.3 编出的 panic 画面比云端 26.6 的大十几字节，差 6 字节放不下。
     空地后面紧跟的就是 4 KiB 对齐的异常向量表 _LowExceptionVectorBase，中间没有别的东西：下一个符号是它的时候，
     空地用到向量表为止（写之前照样逐字节核对全是填充）
 12. 16GB 机型的两处调整（各自带开关才做；不带时核对"没做"。两个开关互相独立）：
       --tune16g  kern.maxvnodes 32768 → 98304——幻梦按 12GB 机型定的值；Chrome/微信/Electron 多开时文件句柄顶满，开文件全被卡住；
                  16GB 不差那常驻的一两百 MiB（同机型另一位用户实测 98304）
       --no-als   去掉 als=2——环境光传感器走 fast_rpc 的那一档；同机型用户记录它与 Wi-Fi 抢 SMMU、Wi-Fi 起不来（自动亮度随之没有）。
                  依据是 meqinxi-hub/mi6spro 的说明、上游 UniXNU-sheng #256、幻梦仓 #2（12-20，都还没人回复）。
                  本机开着 als=2 时 Wi-Fi 正常，所以默认不去掉
"""
import argparse
import hashlib
import pathlib
import re
import shutil
import sys
import tomllib

PROFILE = 'macos-27.3-26C5035r'
FIRST_LBA, LAST_LBA = 36649024, 257741818
DATA_GIB, SIZE_MIB = 820, 256
MAXVNODES_16G = 98304        # 第 12 项
POLICY_FILES = ('manifest.header.bin', 'trusted-key.bin', 'verification.json')
# 第 9 项：本地补丁（贴在全部补丁之后，改 XNU 的 makedefs/MakeInc.def）
ARCH_PATCH = 'zzzzzzzzz-local-armv8-2-target.patch'
ARCH_PATCH_TEXT = '''--- a/makedefs/MakeInc.def
+++ b/makedefs/MakeInc.def
@@ -55,6 +55,13 @@
 
 ARM64_EXTRA_BUILD_FLAGS =
 
+# Local build on a compiler whose iOS default target is ARMv8.0 (Xcode 26.3): the kernel sources
+# (sched_clutch.c, cswitch.s, machine_routines_asm.s) are written for ARMv8.2 (LSE atomics, UAO),
+# which Xcode 26.6 and later provide by default. Off unless XNU_LOCAL_ARMV8_2=1 is in the environment.
+ifeq ($(XNU_LOCAL_ARMV8_2),1)
+ARM64_EXTRA_BUILD_FLAGS += -march=armv8.2-a+crypto -D__ARM_ARCH_8_2__=1
+endif
+
 # Enable BTI by default for all ARM64 targets
 BTI_BUILD = 1
 
'''
# 第 10 项：写死了新 clang 才有的警告选项的脚本（相对幻梦源码目录；都是 clang 参数列表里的一个元素）。
# 改法统一：该元素后面紧跟一个容错项。幂等：已跟着的不再加
TOLERANT = '-Wno-error=unknown-warning-option'
WARNING_FLAG = '-Wno-unnecessary-virtual-specifier'
WARNING_SCRIPTS = (
    'UniXNU/scripts/build-arm-driver.py',
    'UniXNU/scripts/build-adreno740-accelerator.py',
    'UniXNU/scripts/audit-storage-interface.py',
    'UniXNU/scripts/build-native-ioa2-audio.py',
    'UniXNU/scripts/build-sheng-source-drivers.py',
    'UniXNU-sheng/scripts/build-adreno740-kits.py',
    'UniXNU-sheng/scripts/build-gop-framebuffer.py',
    'UniXNU-sheng/scripts/build-gop-legacy-display-27.py',
    'UniXNU-sheng/scripts/build-gop-legacy-display.py',
    'UniXNU-sheng/scripts/build-native-accelerator-abi.py',
    'UniXNU-sheng/scripts/build-offline-gpu-broker.py',
    'UniXNU-sheng/scripts/build-original-gpu-provider-probe.py',
    'UniXNU-sheng/scripts/build-sheng-platform-power.py',
)
WARNING_PATTERN = re.compile(r"'%s'(?!,\s*'%s')" % (re.escape(WARNING_FLAG), re.escape(TOLERANT)))
# 第 11 项：判断函数插在 assemble() 之前；下面每一行各出现一次，逐行替换
PROBE_SCRIPT = 'UniXNU/scripts/patch-xnu-entry-probe.py'
PROBE_ANCHOR = 'def assemble(source, va, symbols, workdir):\n'
PROBE_HELPER = '''NOP = 0xD503201F   # how Xcode 26.3's assembler pads `.align 12, 0` in text (newer ones and LLVM pad with zeros)


def filled_with_padding(region):
    """True when the bytes are only zeros or NOP instructions (a cut-off NOP may end the range); none is executed."""
    region = bytes(region)
    if not any(region):
        return True
    whole, tail = region[:len(region) // 4 * 4], region[len(region) // 4 * 4:]
    if any(word not in (0, NOP) for (word,) in struct.iter_unpack('<I', whole)):
        return False
    return not any(tail) or NOP.to_bytes(4, 'little').startswith(tail)


'''
PROBE_EDITS = (
    ("if len(data[offset:offset + len(code)]) != len(code) or any(data[offset:offset + len(code)]):",
     "if len(data[offset:offset + len(code)]) != len(code) or not filled_with_padding(data[offset:offset + len(code)]):"),
    ("if any(data[file_offset(va):file_offset(va) + CAVE_SIZE]):",
     "if not filled_with_padding(data[file_offset(va):file_offset(va) + CAVE_SIZE]):"),
    ("while scan + 0x10 <= limit - 0x10 and not any(data[file_offset(scan):file_offset(scan) + 0x10]):",
     "while scan + 0x10 <= limit - 0x10 and filled_with_padding(data[file_offset(scan):file_offset(scan) + 0x10]):"),
    ("or any(data[file_offset(PANIC_CAVE):file_offset(cave_end)]):",
     "or not filled_with_padding(data[file_offset(PANIC_CAVE):file_offset(cave_end)]):"),
    ("if any(data[file_offset(load):file_offset(load) + len(code)]):",
     "if not filled_with_padding(data[file_offset(load):file_offset(load) + len(code)]):"),
    ("        limit = min(seg_end, next_sym)\n",
     "        limit = min(seg_end, next_sym)\n"
     "        if next_sym == kernel_names.get('_LowExceptionVectorBase'):\n"
     "            # The padding is the alignment fill right before the 4 KiB-aligned exception vector table and runs up to\n"
     "            # the table itself; how large the panic screen comes out varies with the compiler and the kernel's addresses.\n"
     "            cave_end = max(cave_end, limit)\n"),
)


def say(text):
    print(text, flush=True)


def table_span(text, table_regex):
    """某个表头之后、下一个表头之前的文本范围。"""
    match = re.search(table_regex, text, re.M)
    if not match:
        raise SystemExit(f'!! 找不到表头 {table_regex}')
    following = re.search(r'^\[', text[match.end():], re.M)
    end = match.end() + (following.start() if following else len(text) - match.end())
    return match.end(), end


def set_key(text, table_regex, key, old, new):
    """把某个表里的 "key" = old 改成 new；已经是 new 就跳过。返回 (文本, 是否改动)。"""
    start, end = table_span(text, table_regex)
    segment = text[start:end]
    have_new = re.search(r'^"%s"\s*=\s*%s\s*(#.*)?$' % (re.escape(key), re.escape(new)), segment, re.M)
    if have_new:
        return text, False
    pattern = re.compile(r'^("%s"\s*=\s*)%s(\s*(#.*)?)$' % (re.escape(key), re.escape(old)), re.M)
    if len(pattern.findall(segment)) != 1:
        raise SystemExit(f'!! {key}：在 {table_regex} 里应恰好有一处 = {old}，实际 {len(pattern.findall(segment))} 处')
    return text[:start] + pattern.sub(lambda m: m.group(1) + new + m.group(2), segment) + text[end:], True


def drop_key(text, table_regex, key):
    start, end = table_span(text, table_regex)
    segment = text[start:end]
    pattern = re.compile(r'^"%s"\s*=\s*[^\n]*\n' % re.escape(key), re.M)
    if not pattern.search(segment):
        return text, False
    return text[:start] + pattern.sub('', segment, count=1) + text[end:], True


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=pathlib.Path)
    parser.add_argument('policies', type=pathlib.Path)
    parser.add_argument('--window', choices=('auto', 'keep', 'upstream', 'huanmeng'), default='auto',
                        help='内存窗口：auto 按板级配置自动判断（12-18 旧版换成现役值，20261223 版保持不动）；keep 保持不动；'
                             'upstream 换成现役值；huanmeng 用幻梦 12GB 机型的原值')
    parser.add_argument('--tune16g', action='store_true', help='第 12 项：文件句柄上限 32768 → 98304（16GB 机型）')
    parser.add_argument('--no-als', action='store_true', help='第 12 项：启动参数去掉 als=2（同机型用户记录它与 Wi-Fi 冲突）')
    parser.add_argument('--tree-scripts', type=pathlib.Path, help='构建树的 scripts 目录：同步/核对本脚本管的那些脚本的副本')
    parser.add_argument('--check', action='store_true', help='只核对不改')
    args = parser.parse_args()

    device = args.source / 'UniXNU-sheng'
    board = device / 'board.toml'
    if not board.is_file():
        raise SystemExit(f'!! 找不到 {board}（幻梦设备仓还没到位？）')
    original = board.read_text()
    text = original
    changed = []     # 这次改了的板级配置项
    applied = []     # 这次改了的其它文件
    missing = []     # --check 时发现的没改到位的项（有就以非零退出）

    macro = r'^\["os_overrides"\s*\.\s*"%s"' % re.escape(PROFILE)
    adt = macro + r'\s*\.\s*"payload"\s*\.\s*"adt"\s*\]'
    # 两版板级配置的区别：12-18 的旧版（作者 12GB 机型专用）在 macOS 档里有"窗口起点"；
    # 同步上游后的 20261223 版没有，窗口已是"通用 6 GiB、8/12/16 GiB 机型通用"的方案
    # 旧版的"窗口起点"一经适配就会被删掉，所以再用只有新版才有的 spotlight_off 一起判断
    _start, _end = table_span(text, adt)
    _has_floor = bool(re.search(r'^"owned_memory_floor"', text[_start:_end], re.M))
    _start, _end = table_span(text, macro + r'\s*\.\s*"payload"\s*\.\s*"runtime"\s*\]')
    _has_spotlight = bool(re.search(r'^"spotlight_off"', text[_start:_end], re.M))
    snapshot = 'old' if (_has_floor or not _has_spotlight) else 'new'
    window = args.window
    if window == 'auto':
        window = 'upstream' if snapshot == 'old' else 'keep'
    if snapshot == 'old' and window == 'keep':
        raise SystemExit('!! 这是 12-18 的旧版板级配置（窗口按 12GB 机型设的），不能保持不动：用 --window upstream 或 --window huanmeng')
    if snapshot == 'new' and window in ('upstream', 'huanmeng'):
        raise SystemExit('!! 这是 20261223 版的板级配置，窗口已是通用方案，不要再用 --window upstream/huanmeng 改它')

    steps = [
        ('分区起点', lambda t: set_key(t, r'^\["userdata"\]', 'first_lba', '3094592', str(FIRST_LBA))),
        ('分区终点', lambda t: set_key(t, r'^\["userdata"\]', 'last_lba', '64007162', str(LAST_LBA))),
        ('数据区大小', lambda t: set_key(t, macro + r'\s*\.\s*"payload"\s*\.\s*"runtime"\s*\]', 'data_gib', '210', str(DATA_GIB))),
        ('负载卷大小', lambda t: set_key(t, macro + r'\s*\.\s*"payload"\s*\]', 'size_mib', '200', str(SIZE_MIB))),
        ('跳过开机设置', lambda t: set_key(t, macro + r'\s*\.\s*"payload"\s*\.\s*"runtime"\s*\]', 'skip_setup', 'false', 'true')),
    ]
    if window == 'upstream':
        steps += [
            ('内存窗口大小', lambda t: set_key(t, adt, 'owned_memory_size', '"0x240000000"', '"0x180000000"')),
            ('窗口起点（删除）', lambda t: drop_key(t, adt, 'owned_memory_floor')),
            ('窗口外排除表容量', lambda t: set_key(t, adt, 'owned_memory_outside_ranges', '16', '64')),
            ('窗口外保留区', lambda t: set_key(t, adt, 'owned_memory_outside_reserved',
                                                '["0xd0000000:0x14000", "0x880000000:0x280000000"]', '["0xd0000000:0x11000"]')),
        ]
    for name, step in steps:
        text, done = step(text)
        if done:
            changed.append(name)
    vnode_table = r'^\["adt"\s*\.\s*"defaults"\s*\.\s*"u32"\]'
    payload_table = macro + r'\s*\.\s*"payload"\s*\]'
    if args.tune16g:
        text, done = set_key(text, vnode_table, 'kern.maxvnodes', '32768', str(MAXVNODES_16G))
        if done:
            changed.append(f'文件句柄上限 32768 → {MAXVNODES_16G}')
    if args.no_als:
        start, end = table_span(text, payload_table)
        segment = text[start:end]
        if '"als=2"' in segment:
            assert segment.count('"als=2"') == 1, 'als=2 在启动参数里应恰好有一条'
            text = text[:start] + segment.replace('"als=2", ', '', 1) + text[end:]
            changed.append('去掉 als=2')
    if window == 'upstream':
        # 压缩池上限与幻梦的 9 GiB 窗口配套，现役底座那一版没有这一项：从 macOS 的启动参数里去掉。
        #（20261223 版与现役底座一样带着 vm_compression_limit=163840，保持不动）
        payload_table = macro + r'\s*\.\s*"payload"\s*\]'
        start, end = table_span(text, payload_table)
        segment = text[start:end]
        if '"vm_compression_limit=163840", ' in segment:
            assert segment.count('"vm_compression_limit=') == 1
            text = text[:start] + segment.replace('"vm_compression_limit=163840", ', '', 1) + text[end:]
            changed.append('去掉 vm_compression_limit')

    # 重新解析，逐项核对
    data = tomllib.loads(text)
    mac = ('os_overrides', PROFILE)
    want = {
        ('userdata', 'first_lba'): FIRST_LBA, ('userdata', 'last_lba'): LAST_LBA,
        mac + ('payload', 'runtime', 'data_gib'): DATA_GIB,
        mac + ('payload', 'size_mib'): SIZE_MIB,
        mac + ('payload', 'runtime', 'skip_setup'): True,
    }
    if snapshot == 'new':
        # 20261223 版作者保留 Spotlight（上游默认的开机任务会对所有卷执行 mdutil -a -i off，外接盘也包括）
        want[mac + ('payload', 'runtime', 'spotlight_off')] = False
    adt_table = data['os_overrides'][PROFILE]['payload']['adt']
    args_now = data['os_overrides'][PROFILE]['payload']['kernel_args']
    if args.tune16g:
        want[('adt', 'defaults', 'u32', 'kern.maxvnodes')] = MAXVNODES_16G
    elif data['adt']['defaults']['u32'].get('kern.maxvnodes') == MAXVNODES_16G:
        missing.append('板级配置的文件句柄上限已是 98304，但这次没带 --tune16g')
    if not args.no_als and 'als=2' not in args_now:
        missing.append('板级配置的启动参数里没有 als=2，但这次没带 --no-als')
    if window in ('keep', 'upstream'):
        want[mac + ('payload', 'adt', 'owned_memory_size')] = '0x180000000'
        want[mac + ('payload', 'adt', 'owned_memory_outside_ranges')] = 64
        assert 'owned_memory_floor' not in adt_table, 'owned_memory_floor 还在'
    if window == 'keep':
        reserved = adt_table['owned_memory_outside_reserved']
        # 现役固件配的保留区是 0xd0000000:0x11000；新版多留了两块快_rpc用的页，只要把现役那一段盖住就行
        assert reserved in (['0xd0000000:0x11000'], ['0xd0000000:0x70000']), f'窗口外保留区不认识：{reserved}'
        want[mac + ('payload', 'adt', 'owned_memory_outside_reserved')] = reserved
    elif window == 'upstream':
        want[mac + ('payload', 'adt', 'owned_memory_outside_reserved')] = ['0xd0000000:0x11000']
        assert 'vm_compression_limit' not in ' '.join(args_now), 'vm_compression_limit 还在'
    else:
        want[mac + ('payload', 'adt', 'owned_memory_size')] = '0x240000000'
    for path, expected in want.items():
        node = data
        for part in path:
            node = node[part]
        assert node == expected, f'{".".join(path)}: {node!r}，应为 {expected!r}'
    assert len(args_now) >= 50, '启动参数条数不对'
    # 新版默认 aks-keybag=1 会让钥匙串换包装格式、退不回旧镜像；这一项在构建时用 --kernel-arg 覆盖成 0，这里只提示
    line_bytes = len(' '.join(args_now).encode())
    say(f'  板级配置是{"12-18 旧版" if snapshot == "old" else "20261223 版"}；启动参数 {len(args_now)} 条、{line_bytes} 字节（上限 1000，构建时还要追加几项）'
        + ('；其中 aks-keybag=' + next((a.split("=", 1)[1] for a in args_now if a.startswith("aks-keybag=")), "未设") if snapshot == 'new' else ''))

    if changed and not args.check:
        board.write_text(text)
    for name in changed:
        say(f'  板级配置：{name}')
    if not changed:
        say('  板级配置：已到位，无需改动')
    if args.check and changed:
        # --check 不写文件，所以这些"要改"的项在盘上其实还没改
        missing.extend(f'板级配置：{name}' for name in changed)
    say(f'  窗口方案 {window}')

    # 源码两处
    root_layout = device / 'drivers/ShengUfs/RootLayout.h'
    text = root_layout.read_text()
    old, new = 'static const char wanted[] = "userdata";', 'static const char wanted[] = "macos";'
    if old in text:
        assert text.count(old) == 1
        if not args.check:
            root_layout.write_text(text.replace(old, new))
        say('  根卷分区名：userdata → macos')
    else:
        assert new in text, 'RootLayout.h 里找不到 wanted 的定义'
        say('  根卷分区名：已是 macos')

    # 第 7 项（12-23 18:3x 改判）：这台平板的固件是 OS3.0.306.0。从它的线刷包 vendor_boot 内存盘里取出 qti_battery_charger.ko 反汇编，
    # qti_set_keyboard_plugin 发的是 操作码 0x51 ＋ 属性 0xe4 ＋ 值——就是幻梦原来的写法。上游 #195 的 0xdc 是给 OS1.0.1.0 的，
    # 在这台上是错的：电源管理固件收不到"盖子装着"，装着键盘盖时新插的充电器一律认不出（12-23 18:1x 实测：拿掉盖子才充电）。
    # 所以保持 0xe4；以前按 #195 改成 0xdc 的改回去
    battmgr = device / 'package/ShengBattmgr.h'
    text = battmgr.read_text()
    stock = '#define SHENG_BATTMGR_KEYBOARD_PLUGIN 0xe4u'
    if re.search(re.escape(stock) + r'\s*$', text, re.M):
        say('  键盘盖属性：0xe4（这台平板固件的原厂值）')
    elif re.search(r'^#define SHENG_BATTMGR_KEYBOARD_PLUGIN 0xdcu', text, re.M):
        if args.check:
            say('  键盘盖属性：是 0xdc（上游 #195 的值，这台平板上不对；--check 没改）')
            missing.append('键盘盖属性应从 0xdc 改回 0xe4')
        else:
            battmgr.write_text(re.sub(r'^#define SHENG_BATTMGR_KEYBOARD_PLUGIN 0xdcu[^\n]*$', stock, text, count=1, flags=re.M))
            applied.append('键盘盖属性改回 0xe4')
            say('  键盘盖属性：0xdc → 0xe4（改回这台平板固件的原厂值）')
    else:
        raise SystemExit('!! ShengBattmgr.h 里的键盘盖属性既不是 0xe4 也不是 0xdc')

    # 根卷策略
    shipped = device / 'scripts' / 'policies' / PROFILE
    assert shipped.is_dir(), f'幻梦设备仓没有 {shipped}'
    for window in ('OS', 'SystemOS', 'App'):
        for name in POLICY_FILES:
            source, target = args.policies / window / name, shipped / window / name
            assert source.is_file(), f'现役策略缺 {source}'
            assert target.is_file(), f'幻梦设备仓缺 {target}'
            if sha256(source) != sha256(target):
                if args.check:
                    say(f'  策略 {window}/{name}：与现役不同（--check 没改）')
                    missing.append(f'策略 {window}/{name}')
                else:
                    shutil.copyfile(source, target)
                    applied.append(f'策略 {window}/{name}')
                    say(f'  策略 {window}/{name}：已换成现役那次的')
    key = (shipped / 'OS/trusted-key.bin').read_bytes()
    for window in ('SystemOS', 'App'):
        assert key == (shipped / window / 'trusted-key.bin').read_bytes(), f'{window} 的公钥与 OS 的不一样'
    # 摘要的算法与 extract_policies.py 相同：公钥文件 sha256 的前 16 位
    digest = hashlib.sha256(key).hexdigest()[:16]
    if digest == 'bef7eb8f61ae5016':
        say(f'  公钥摘要 {digest}：是现役那把')
    elif args.check:
        say(f'  公钥摘要 {digest}：不是现役那把（--check 没换）')
    else:
        raise SystemExit(f'!! 换完策略后公钥摘要仍是 {digest}，不是现役的 bef7eb8f61ae5016')

    # 第 9 项：本地补丁在、排在设备仓补丁序列的最后。
    # 只比较补丁正文（头两行是文件名和时间戳）：构建流程按补丁文件的哈希判断内核要不要重建，已贴着的文件不要为时间戳去改写
    patch = device / 'patches' / 'xnu-12377' / ARCH_PATCH
    series = device / 'patches' / 'xnu-12377' / 'series'
    lines = [line for line in series.read_text().splitlines() if line.strip() and not line.startswith('#')]
    pending = []
    body = lambda text: text.split('\n', 2)[2] if text.count('\n') >= 2 else ''   # noqa: E731
    if not patch.is_file() or body(patch.read_text()) != body(ARCH_PATCH_TEXT):
        if args.check:
            say(f'  本地补丁 {ARCH_PATCH}：缺或内容不同（--check 没改）')
        else:
            patch.write_text(ARCH_PATCH_TEXT)
            pending.append('写入本地补丁')
            applied.append('本地补丁')
    if not lines or lines[-1] != ARCH_PATCH:
        if args.check:
            say('  本地补丁：没排在补丁序列最后（--check 没改）')
            missing.append('本地补丁没排在补丁序列最后')
        else:
            with series.open('a') as stream:
                stream.write(('' if series.read_text().endswith('\n') else '\n') + ARCH_PATCH + '\n')
            pending.append('补丁序列末尾登记')
            applied.append('补丁序列')
            lines.append(ARCH_PATCH)
    say('  内核编译目标补丁：' + ('已到位，排在序列最后（共 %d 条）' % len(lines) if lines[-1] == ARCH_PATCH
                                else '、'.join(pending)))

    # 第 10 项：这些脚本里，不认识的警告选项只报警告
    pending = []
    for relative in WARNING_SCRIPTS:
        path = args.source / relative
        body, count = WARNING_PATTERN.subn("'%s','%s'" % (WARNING_FLAG, TOLERANT), path.read_text())
        if not count:
            continue
        compile(body, relative, 'exec')
        if args.check:
            pending.append(f'{relative}（{count} 处）')
            missing.append(f'警告选项 {relative}')
        else:
            path.write_text(body)
            applied.append(f'警告选项 {relative}')
            say(f'  警告选项：{relative} {count} 处')
    if pending:
        say('  警告选项容错：还没改的有 ' + '、'.join(pending))
    else:
        say(f'  警告选项容错：{len(WARNING_SCRIPTS)} 个脚本已到位')

    # 第 11 项：入口补丁脚本把"填充必须全零"放宽为"全零或全是 NOP"
    path = args.source / PROBE_SCRIPT
    text = path.read_text()
    todo = [] if PROBE_HELPER in text else ['加/换判断函数']
    for old, new in PROBE_EDITS:
        if new not in text:
            todo.append(old)
    if todo:
        if args.check:
            say(f'  入口补丁的空地判断：还没改（{len(todo)} 处）')
            missing.append(f'入口补丁的空地判断（{len(todo)} 处）')
        else:
            assert text.count(PROBE_ANCHOR) == 1, f'{PROBE_SCRIPT}：找不到插入判断函数的位置'
            for old, new in PROBE_EDITS:
                if new in text:
                    continue
                assert text.count(old) == 1, f'{PROBE_SCRIPT}：这一行应恰好出现一次：{old}'
                text = text.replace(old, new)
            if PROBE_HELPER not in text:
                # 判断函数不在就插在 assemble() 之前；在但是旧版（从 NOP 常量到 assemble() 之前）就整段换掉
                start = text.find('NOP = 0xD503201F')
                if start < 0:
                    text = text.replace(PROBE_ANCHOR, PROBE_HELPER + PROBE_ANCHOR)
                else:
                    end = text.index(PROBE_ANCHOR)
                    assert start < end, f'{PROBE_SCRIPT}：旧版判断函数的位置不对'
                    text = text[:start] + PROBE_HELPER + text[end:]
            compile(text, PROBE_SCRIPT, 'exec')
            path.write_text(text)
            applied.append('入口补丁的空地判断')
            say(f'  入口补丁的空地判断：改了 {len(todo)} 处')
    else:
        say('  入口补丁的空地判断：已到位')

    # 构建树里的脚本副本不会自己跟上（只有 tree 阶段才重拷）
    if args.tree_scripts:
        for relative in list(WARNING_SCRIPTS) + [PROBE_SCRIPT]:
            source, copy = args.source / relative, args.tree_scripts / pathlib.Path(relative).name
            if not copy.is_file():
                say(f'  构建树缺副本 {copy.name}')
                missing.append(f'构建树缺 {copy.name}')
            elif source.read_bytes() != copy.read_bytes():
                if args.check:
                    say(f'  构建树副本 {copy.name} 与仓库不同')
                    missing.append(f'构建树副本 {copy.name}')
                else:
                    shutil.copyfile(source, copy)
                    applied.append(f'同步构建树 {copy.name}')
                    say(f'  构建树副本 {copy.name}：已同步')
        if not any(name.startswith('构建树') for name in applied) and not any(name.startswith('构建树') for name in missing):
            say(f'  构建树副本：{len(WARNING_SCRIPTS) + 1} 个与本脚本有关的一致')

    if args.check:
        if missing:
            raise SystemExit('!! 核对不过：' + '、'.join(missing))
        say('核对通过')
    else:
        total = len(changed) + len(applied)
        say(f'改了 {total} 处，已核对' if total else '已是适配后的状态，已核对')


if __name__ == '__main__':
    main()
