// pathcheck.m — 同一个文件用两种路径写法去问一圈系统接口，看各自给出哪种写法。
//
// 构建：clang -fobjc-arc -fblocks -Wno-deprecated-declarations -framework Foundation \
//           -framework CoreServices pathcheck.m -o pathcheck
// 用法：pathcheck <应用包路径>        例：pathcheck /Applications/WeChat.app
//
// 只读：不写任何文件，不改启动服务的数据库。对象是包里的 Contents/Info.plist。
// 写法 1 是 /Applications/…，写法 2 是同一个文件的 /System/Volumes/Data/Applications/…。
// "相同"表示这一行的接口对两种输入给出字面上一样的结果。

#import <Foundation/Foundation.h>
#include <CoreServices/CoreServices.h>
#include <fcntl.h>
#include <sys/attr.h>
#include <sys/mount.h>
#include <sys/param.h>
#include <sys/stat.h>
#include <unistd.h>

// ---------- 各接口 ----------

static NSString *RealPath(NSString *p)
{
    char buf[PATH_MAX * 2];
    if (!realpath(p.fileSystemRepresentation, buf)) return @"(失败)";
    return [NSString stringWithUTF8String:buf];
}

static NSString *FGetPath(NSString *p)
{
    int fd = open(p.fileSystemRepresentation, O_RDONLY);
    if (fd < 0) return @"(打不开)";
    char buf[MAXPATHLEN * 2] = {0};
    ssize_t n = fcntl(fd, F_GETPATH, buf);
    close(fd);
    if (n < 0) return @"(失败)";
    return [NSString stringWithUTF8String:buf];
}

static NSString *AttrListFullPath(NSString *p)
{
    struct attrlist al;
    memset(&al, 0, sizeof al);
    al.bitmapcount = ATTR_BIT_MAP_COUNT;
    al.commonattr = ATTR_CMN_FULLPATH;      // 返回"对象所在卷上的完整路径"
    unsigned char buf[4096] = {0};
    if (getattrlist(p.fileSystemRepresentation, &al, buf, sizeof buf, 0) != 0) return @"(失败)";
    // 实测的返回布局：[4 字节总长][attrreference_t{数据偏移, 数据长度}][字符串]。
    // 偏移是从 attrreference_t 自己的位置算起的。偏移或长度不合理时按"解析不了"报出来。
    uint32_t off, len;
    memcpy(&off, buf + 4, 4);
    memcpy(&len, buf + 8, 4);
    if (off >= 8 && off + len < sizeof buf - 4 && len > 0 && len < 1024)
        return [NSString stringWithUTF8String:(const char *)buf + 4 + off] ?: @"(解析不了)";
    return [NSString stringWithFormat:@"(解析不了：偏移 %u 长度 %u)", off, len];
}

static NSString *MountInfo(NSString *p)
{
    struct statfs sf;
    if (statfs(p.fileSystemRepresentation, &sf) != 0) return @"(失败)";
    struct stat st;
    if (stat(p.fileSystemRepresentation, &st) != 0) return @"(失败)";
    return [NSString stringWithFormat:@"%@ ← %@ (%@) 标志 0x%x st_dev %d",
            [NSString stringWithUTF8String:sf.f_mntonname],
            [NSString stringWithUTF8String:sf.f_mntfromname],
            [NSString stringWithUTF8String:sf.f_fstypename],
            (unsigned)sf.f_flags, (int)st.st_dev];
}

static NSString *FsRefPath(NSString *p)
{
    FSRef ref;
    OSStatus st = FSPathMakeRef((const UInt8 *)p.fileSystemRepresentation, &ref, NULL);
    if (st != noErr) return @"(失败)";
    UInt8 buf[PATH_MAX * 2] = {0};
    if (FSRefMakePath(&ref, buf, sizeof buf) != noErr) return @"(失败)";
    return [NSString stringWithUTF8String:(const char *)buf];
}

static NSString *FileReferenceURLPath(NSString *p)
{
    NSURL *u = [NSURL fileURLWithPath:p];
    CFURLRef fru = CFURLCreateFileReferenceURL(NULL, (__bridge CFURLRef)u, NULL);
    if (!fru) return @"(失败)";
    NSString *s = CFBridgingRelease(CFURLCopyFileSystemPath(fru, kCFURLPOSIXPathStyle));
    CFRelease(fru);
    return s ?: @"(空)";
}

// Spotlight 索引的是应用包本身，所以这一项问的是包，不是包里的文件。
static NSString *SpotlightPath(NSString *file, NSString *app)
{
    (void)file;
    MDItemRef item = MDItemCreate(kCFAllocatorDefault, (__bridge CFStringRef)app);
    if (!item) return @"(没有条目)";
    NSString *s = CFBridgingRelease(MDItemCopyAttribute(item, kMDItemPath));
    CFRelease(item);
    return s ?: @"(没有条目)";
}

// ---------- 主程序 ----------

static NSString *ResolvingSymlinks(NSString *p) { return [p stringByResolvingSymlinksInPath]; }
static NSString *StandardizingPath(NSString *p) { return [p stringByStandardizingPath]; }
static NSString *URLResolvingSymlinks(NSString *p) { return [[NSURL fileURLWithPath:p] URLByResolvingSymlinksInPath].path; }

// 每个探针收到（包里的文件，应用包），各自按两种写法传入。绝大多数只看文件，Spotlight 看应用包。
typedef struct { const char *name; NSString * (^fn)(NSString *file, NSString *app); } Probe;
#define FN(f)   ^NSString *(NSString *file, NSString *app) { (void)app; return f(file); }
#define FN2(f)  ^NSString *(NSString *file, NSString *app) { return f(file, app); }

int main(int argc, const char **argv)
{
    @autoreleasepool {
        if (argc != 2) {
            fprintf(stderr, "用法：pathcheck <应用包路径>   例：pathcheck /Applications/WeChat.app\n");
            return 2;
        }
        NSString *apps[2];
        apps[0] = [NSString stringWithUTF8String:argv[1]];
        apps[1] = [@"/System/Volumes/Data" stringByAppendingString:apps[0]];
        NSString *files[2];
        for (int f = 0; f < 2; f++) files[f] = [apps[f] stringByAppendingString:@"/Contents/Info.plist"];

        Probe probes[] = {
            { "realpath()", FN(RealPath) },
            { "fcntl(F_GETPATH)", FN(FGetPath) },
            { "getattrlist(ATTR_CMN_FULLPATH)", FN(AttrListFullPath) },
            { "statfs()", FN(MountInfo) },
            { "FSPathMakeRef + FSRefMakePath", FN(FsRefPath) },
            { "CFURLCreateFileReferenceURL", FN(FileReferenceURLPath) },
            { "stringByResolvingSymlinksInPath", FN(ResolvingSymlinks) },
            { "stringByStandardizingPath", FN(StandardizingPath) },
            { "NSURL URLByResolvingSymlinksInPath", FN(URLResolvingSymlinks) },
            { "Spotlight kMDItemPath（问应用包）", FN2(SpotlightPath) },
        };

        printf("系统：%s\n", [[NSProcessInfo processInfo] operatingSystemVersionString].UTF8String);
        printf("对象：%s\n", apps[0].UTF8String);
        for (int f = 0; f < 2; f++)
            printf("写法%d：%s%s\n", f + 1, files[f].UTF8String,
                   access(files[f].fileSystemRepresentation, R_OK) == 0 ? "" : "   （这个写法打不开）");

        printf("\n%-38s | %-44s | %-44s | %s\n", "接口", "写法1 进去", "写法2 进去", "结果是否相同");
        printf("%-38s-+-%-44s-+-%-44s-+-%s\n", "--------------------------------------", "--------------------------------------------",
               "--------------------------------------------", "----------");
        for (size_t i = 0; i < sizeof probes / sizeof probes[0]; i++) {
            NSString *a = probes[i].fn(files[0], apps[0]);
            NSString *b = probes[i].fn(files[1], apps[1]);
            // "相同"指两个结果字面上一样；statfs 一行照原样给出挂载信息。
            printf("%-38s | %-44s | %-44s | %s\n", probes[i].name, a.UTF8String, b.UTF8String,
                   [a isEqualToString:b] ? "相同" : "不同");
        }

        // 启动服务：问它"这个标识的应用在哪"。
        NSBundle *bundle = [NSBundle bundleWithPath:apps[0]];
        NSString *bid = bundle.bundleIdentifier;
        printf("\n启动服务登记的路径（标识 %s）：\n", bid.UTF8String ?: "(读不到)");
        if (bid) {
            CFArrayRef urls = LSCopyApplicationURLsForBundleIdentifier((__bridge CFStringRef)bid, NULL);
            NSArray *list = CFBridgingRelease(urls) ?: @[];
            for (NSURL *u in list) printf("    %s\n", u.path.UTF8String ?: "(空)");
            if (!list.count) printf("    (没有登记)\n");
        }
    }
    return 0;
}
