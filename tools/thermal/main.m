// SPDX-License-Identifier: BSD-2-Clause-Patent
// ShengThermal — 小米平板 6S Pro（sheng, SM8550）macOS 移植的菜单栏温控。
// 温度来自本机移植驱动的诊断 sysctl：kern.unixnu_disp_diag 的 [thermal] 行（当前温度/降频点，°C）
// 与 kern.unixnu_charger_diag 的电池 temp（0.01 °C）。这些只有文本形式，ErhaiStatus 读不了整数源，
// 故由本工具直接解析显示。菜单栏标题是最热的 CPU 簇，下拉菜单看全部分区。
//
// 构建：clang -fobjc-arc -framework AppKit main.m -o ShengThermal
// 测试：ShengThermal -once   （打印解析结果后退出）

#import <AppKit/AppKit.h>
#include <sys/sysctl.h>
#include <string.h>

// ---------- 数据源 ----------

// 读一个字符串型 sysctl，返回 malloc 的 NUL 结尾缓冲，失败返回 NULL。
static char *ReadSysctl(const char *name)
{
    size_t len = 0;
    if (sysctlbyname(name, NULL, &len, NULL, 0) != 0 || len == 0) return NULL;
    char *buf = (char *)malloc(len + 1);
    if (!buf) return NULL;
    if (sysctlbyname(name, buf, &len, NULL, 0) != 0) { free(buf); return NULL; }
    buf[len] = '\0';
    return buf;
}

typedef struct {
    float cur;      // 当前温度 °C
    float limit;    // 降频点 °C
    BOOL ok;
} Zone;

// 从 disp_diag 的 "[thermal]" 行解析一个分区："cpu0-2 83.3/91.1"。区域键唯一，strstr 定位安全。
static Zone ParseZone(const char *thermal, const char *key)
{
    Zone z = {0, 0, NO};
    if (!thermal) return z;
    char pat[64];
    snprintf(pat, sizeof pat, "%s ", key);
    const char *p = strstr(thermal, pat);
    if (!p) return z;
    p += strlen(pat);
    // 键后紧跟 "当前/降频点"
    if (sscanf(p, "%f/%f", &z.cur, &z.limit) == 2) z.ok = YES;
    return z;
}

// 电池温度：charger_diag 的 "battery: … temp=3700"（0.01 °C）。失败返回 -273。
static float ParseBatteryTemp(const char *diag)
{
    if (!diag) return -273.0f;
    const char *b = strstr(diag, "battery:");
    if (!b) return -273.0f;
    const char *t = strstr(b, "temp=");
    if (!t) return -273.0f;
    int milli = 0;
    if (sscanf(t, "temp=%d", &milli) != 1) return -273.0f;
    return milli / 100.0f;
}

static const char *g_zoneKeys[] = {"cpu0-2", "cpu3-6", "cpu7", "cpuss", "gpu", "modem", "other", "unnamed"};
static NSString *g_zoneLabels[] = {
    @"CPU 小核 ×3", @"CPU 大核 ×4", @"CPU 超大核", @"CPU 系统",
    @"GPU", @"基带", @"其他", @"未命名",
};
#define kZoneCount 8

// 采样一次：填 zones[kZoneCount]，返回电池温度，*hottest 写最热 CPU 簇温度（无 CPU 读数时 -273）。
static float SampleAll(Zone zones[kZoneCount], float *hottest)
{
    char *diag = ReadSysctl("kern.unixnu_disp_diag");
    const char *thermal = diag ? strstr(diag, "[thermal]") : NULL;
    float hot = -273.0f;
    for (int i = 0; i < kZoneCount; i++) {
        zones[i] = ParseZone(thermal, g_zoneKeys[i]);
        if (zones[i].ok && strncmp(g_zoneKeys[i], "cpu", 3) == 0 && zones[i].cur > hot)
            hot = zones[i].cur;
    }
    free(diag);

    char *chg = ReadSysctl("kern.unixnu_charger_diag");
    float battery = ParseBatteryTemp(chg);
    free(chg);
    if (hottest) *hottest = hot;
    return battery;
}

// ---------- 状态项 ----------

@interface Delegate : NSObject <NSApplicationDelegate>
@property(strong) NSStatusItem *item;
@property(strong) NSMenu *menu;
@property(strong) NSMutableArray<NSMenuItem *> *rows;   // 与分区一一对应
@property(strong) NSMenuItem *batteryRow;
@end

@implementation Delegate

- (void)applicationDidFinishLaunching:(NSNotification *)note
{
    (void)note;

    self.rows = [NSMutableArray arrayWithCapacity:kZoneCount];
    self.item = [[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength];

    self.menu = [[NSMenu alloc] initWithTitle:@"ShengThermal"];
    for (int i = 0; i < kZoneCount; i++) {
        NSMenuItem *row = [[NSMenuItem alloc] initWithTitle:@"—" action:NULL keyEquivalent:@""];
        row.enabled = NO;
        [self.rows addObject:row];
        [self.menu addItem:row];
    }
    [self.menu addItem:[NSMenuItem separatorItem]];
    self.batteryRow = [[NSMenuItem alloc] initWithTitle:@"—" action:NULL keyEquivalent:@""];
    self.batteryRow.enabled = NO;
    [self.menu addItem:self.batteryRow];
    [self.menu addItem:[NSMenuItem separatorItem]];
    NSMenuItem *about = [[NSMenuItem alloc] initWithTitle:@"ShengThermal · SM8550 tsens"
                                                   action:NULL keyEquivalent:@""];
    about.enabled = NO;
    [self.menu addItem:about];
    NSMenuItem *erhai = [[NSMenuItem alloc] initWithTitle:@"电池温度也在 ErhaiStatus 面板"
                                                   action:NULL keyEquivalent:@""];
    erhai.enabled = NO;
    [self.menu addItem:erhai];
    [self.menu addItem:[NSMenuItem separatorItem]];
    NSMenuItem *quit = [[NSMenuItem alloc] initWithTitle:@"退出 ShengThermal"
                                                  action:@selector(terminate:) keyEquivalent:@"q"];
    quit.target = NSApp;
    [self.menu addItem:quit];

    self.item.menu = self.menu;
    [self refreshUI];
    [NSTimer scheduledTimerWithTimeInterval:2.0 target:self selector:@selector(refreshUI)
                                    userInfo:nil repeats:YES];
}

// 命令行测试：解析一次打印到 stdout 后退出，不碰 AppKit。返回 0 表示有 CPU 读数。
static int RunOnce(void)
{
    Zone zones[kZoneCount];
    float hottest = -273.0f;
    float battery = SampleAll(zones, &hottest);
    for (int i = 0; i < kZoneCount; i++) {
        if (zones[i].ok)
            printf("%-9s %5.1f / %5.1f\n", g_zoneKeys[i], zones[i].cur, zones[i].limit);
        else
            printf("%-9s --\n", g_zoneKeys[i]);
    }
    printf("battery  %5.1f\n", battery);
    printf("hottest  %5.1f\n", hottest);
    return (zones[0].ok || zones[2].ok) ? 0 : 1;
}

- (void)refreshUI
{
    Zone zones[kZoneCount];
    float hottest = -273.0f;
    float battery = SampleAll(zones, &hottest);
    for (int i = 0; i < kZoneCount; i++) {
        NSMenuItem *row = self.rows[i];
        if (zones[i].ok)
            row.title = [NSString stringWithFormat:@"%@：%.1f°（降频点 %.1f°）",
                         g_zoneLabels[i], zones[i].cur, zones[i].limit];
        else
            row.title = [NSString stringWithFormat:@"%@：--", g_zoneLabels[i]];
    }
    self.batteryRow.title = battery > -100.0f
        ? [NSString stringWithFormat:@"电池：%.1f°", battery]
        : @"电池：--";

    // 标题：最热 CPU 簇，按阈值着色（<70 绿，70–85 橙，≥85 红）
    NSButton *button = self.item.button;
    if (hottest > -100.0f) {
        NSString *text = [NSString stringWithFormat:@"%.0f°", hottest];
        NSColor *color = [NSColor systemGreenColor];
        if (hottest >= 85.0f) color = [NSColor systemRedColor];
        else if (hottest >= 70.0f) color = [NSColor systemOrangeColor];
        button.attributedTitle = [[NSAttributedString alloc] initWithString:text
            attributes:@{ NSFontAttributeName: [NSFont menuBarFontOfSize:0],
                          NSForegroundColorAttributeName: color }];
        button.toolTip = @"SM8550 温度（最热 CPU 簇）";
    } else {
        button.attributedTitle = [[NSAttributedString alloc] initWithString:@"--°"
            attributes:@{ NSFontAttributeName: [NSFont menuBarFontOfSize:0] }];
    }
}

@end

int main(int argc, const char **argv)
{
    // 测试模式：在任何 AppKit 初始化之前处理，避免 GUI 事件循环。
    for (int i = 1; i < argc; i++)
        if (strcmp(argv[i], "-once") == 0) return RunOnce();

    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Delegate *d = [Delegate new];
        app.delegate = d;
        [app run];
    }
    return 0;
}
