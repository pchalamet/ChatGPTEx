// Set Chromium's profile before Electron/JavaScript initializes.
#include <mach-o/dyld.h>
#include <sys/types.h>
#include <pwd.h>
#include <unistd.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <limits.h>
#ifndef APP_NAME
#error APP_NAME is required
#endif
#ifndef ORIGINAL_EXECUTABLE
#error ORIGINAL_EXECUTABLE is required
#endif
int main(int argc, char **argv) {
    char executable[PATH_MAX], resolved[PATH_MAX], profile[PATH_MAX], flag[PATH_MAX + 32];
    uint32_t size = sizeof(executable);
    if (_NSGetExecutablePath(executable, &size) || !realpath(executable, resolved)) return 1;
    char *slash = strrchr(resolved, '/');
    if (!slash) return 1;
    *slash = '\0';
    if (snprintf(executable, sizeof(executable), "%s/%s", resolved, ORIGINAL_EXECUTABLE) >= sizeof(executable)) return 1;
    const char *home = getenv("HOME");
    if (!home) { struct passwd *pw = getpwuid(getuid()); if (!pw) return 1; home = pw->pw_dir; }
    if (snprintf(profile, sizeof(profile), "%s/Library/Application Support/%s", home, APP_NAME) >= sizeof(profile)) return 1;
    snprintf(flag, sizeof(flag), "--user-data-dir=%s", profile);
    setenv("CODEX_ELECTRON_USER_DATA_PATH", profile, 1);
    setenv("CODEX_SPARKLE_ENABLED", "false", 1);
    char **args = calloc((size_t)argc + 2, sizeof(char *));
    if (!args) return 1;
    args[0] = executable;
    args[1] = flag;
    for (int i = 1; i < argc; ++i) {
        // Profile separation is mandatory, including when launched from Terminal.
        if (!strncmp(argv[i], "--user-data-dir", 15)) { fprintf(stderr, "Profile overrides are disabled.\n"); return 1; }
        args[i + 1] = argv[i];
    }
    execv(executable, args);
    perror("Launching focused app");
    return 1;
}
