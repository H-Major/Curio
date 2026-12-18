// Compile once as an ordinary bookmark sender and once as the sandboxed app.
// No file chooser, access to the CLI's home, or newly signed copy of the CLI.
#import <Foundation/Foundation.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int failure(void) {
    write(STDOUT_FILENO, "CT-FAILED\n", 10);
    return 1;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc < 3 || argv[1][0] != '/') return failure();
        BOOL accountQuery = argc == 4 &&
            ((!strcmp(argv[2], "login") && !strcmp(argv[3], "--status")) ||
             (!strcmp(argv[2], "usage") && !strcmp(argv[3], "--json")));
        if (!accountQuery && strcmp(argv[2], "--version") && strcmp(argv[2], "serve") &&
            strcmp(argv[2], "acp") && strcmp(argv[2], "--ct-probe")) return failure();
        for (NSString *key in @[@"CT_WORKSPACE", @"CT_DATABASE"]) {
            const char *value = getenv(key.UTF8String);
            if (!value) continue;
            NSString *name = [key stringByAppendingString:@"_BOOKMARK"];
#ifdef CT_SENDER
            NSURL *path = [NSURL fileURLWithPath:@(value) isDirectory:YES];
            NSData *grant = [path bookmarkDataWithOptions:0
                includingResourceValuesForKeys:nil relativeToURL:nil error:nil];
            if (!grant || setenv(name.UTF8String, [grant base64EncodedStringWithOptions:0].UTF8String, 1))
                return failure();
#else
            const char *encoded = getenv(name.UTF8String);
            if (!encoded) return failure();
            NSData *grant = [[NSData alloc] initWithBase64EncodedString:@(encoded) options:0];
            BOOL stale = NO;
            NSURL *path = [NSURL URLByResolvingBookmarkData:grant
                options:NSURLBookmarkResolutionWithoutUI | NSURLBookmarkResolutionWithoutMounting
                relativeToURL:nil bookmarkDataIsStale:&stale error:nil];
            if (!path || stale || strcmp(path.fileSystemRepresentation, value)) return failure();
            unsetenv(name.UTF8String);
#endif
        }
#ifdef CT_SENDER
        NSString *bin = [[[NSString stringWithUTF8String:argv[0]] stringByDeletingLastPathComponent]
            stringByAppendingPathComponent:@"CurioTreeSandbox"];
        argv[0] = (char *)bin.fileSystemRepresentation;
        execv(argv[0], argv);
        return failure();
#else
        if (!getenv("CT_WORKSPACE") || !getenv("CT_DENY")) return failure();
        NSString *workspace = @(getenv("CT_WORKSPACE"));
        NSString *privatePath = @(getenv("CT_DENY"));
        if (!access(privatePath.fileSystemRepresentation, R_OK)) return failure();
        if (chdir(workspace.fileSystemRepresentation) || chdir("work") || access(".", R_OK)) return failure();
        // macOS rewrites HOME for an App Sandbox process. The selected CLI must
        // use only the per-process scratch home and the granted account database.
        if (setenv("HOME", workspace.fileSystemRepresentation, 1) ||
            setenv("TMPDIR", workspace.fileSystemRepresentation, 1)) return failure();
        unsetenv("CT_WORKSPACE");
        unsetenv("CT_DATABASE");
        unsetenv("CT_DENY");
        if (!strcmp(argv[2], "--ct-probe")) {
            if (![[@"yes" dataUsingEncoding:NSUTF8StringEncoding] writeToFile:@"ready" atomically:NO])
                return failure();
            // Check a real descendant, not only the app's entitlement.
            NSTask *child = [[NSTask alloc] init];
            child.executableURL = [NSURL fileURLWithPath:@"/usr/bin/test"];
            child.arguments = @[@"!", @"-r", privatePath];
            if (![child launchAndReturnError:nil]) return failure();
            [child waitUntilExit];
            if (child.terminationStatus != 0) return failure();
        } else if (access(argv[1], X_OK)) {
            return failure();
        }
        write(STDOUT_FILENO, "CT-SANDBOX\n", 11);
        if (!strcmp(argv[2], "--ct-probe")) return 0;
        execv(argv[1], &argv[1]);
        return 1;
#endif
    }
}
