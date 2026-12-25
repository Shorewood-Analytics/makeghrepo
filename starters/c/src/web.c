#define _POSIX_C_SOURCE 200809L
#include "app.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

static volatile sig_atomic_t stopping;

static void stop(int signal_number) {
    (void)signal_number;
    stopping = 1;
}

static const struct {
    const char *route;
    const char *file;
    const char *mime;
} assets[] = {
    {"/", APP_ROOT "/web/index.html", "text/html; charset=utf-8"},
    {"/index.html", APP_ROOT "/web/index.html", "text/html; charset=utf-8"},
    {"/app.js", APP_ROOT "/web/app.js", "text/javascript; charset=utf-8"},
    {"/style.css", APP_ROOT "/web/style.css", "text/css; charset=utf-8"},
    {"/app.wasm", APP_ROOT "/web/app.wasm", "application/wasm"},
    {"/openapi.json", APP_ROOT "/openapi.json", "application/json"},
};

static void reply(FILE *out, const char *path) {
    if (strcmp(path, "/api/status") == 0) {
        fprintf(out, "HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n%s", app_status());
        return;
    }
    if (strncmp(path, "/web/", 5) == 0) path += 4;
    for (size_t i = 0; i < sizeof assets / sizeof assets[0]; ++i) {
        if (strcmp(path, assets[i].route) != 0) continue;
        FILE *file = fopen(assets[i].file, "rb");
        if (!file) {
            fputs("HTTP/1.0 500 Missing web asset\r\n\r\n", out);
            return;
        }
        fprintf(out, "HTTP/1.0 200 OK\r\nContent-Type: %s\r\n\r\n", assets[i].mime);
        char buffer[8192];
        size_t n;
        while ((n = fread(buffer, 1, sizeof buffer, file)) > 0)
            if (fwrite(buffer, 1, n, out) != n) break;
        fclose(file);
        return;
    }
    fputs("HTTP/1.0 404 Not Found\r\n\r\n", out);
}

static void handle(int client) {
    struct timeval timeout = {.tv_sec = 5};
    setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
    setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
    char headers[8192] = {0};
    size_t used = 0;
    while (!strstr(headers, "\r\n\r\n")) {
        ssize_t received = read(client, headers + used, sizeof headers - used - 1);
        if (received <= 0) return;
        used += (size_t)received;
    }
    FILE *out = fdopen(dup(client), "w");
    if (!out) return;
    if (strncmp(headers, "GET ", 4) == 0) {
        char *path = headers + 4;
        path[strcspn(path, " ?\r\n")] = '\0';
        reply(out, path);
    } else {
        fputs("HTTP/1.0 405 Method Not Allowed\r\nAllow: GET\r\n\r\n", out);
    }
    fclose(out);
}

int serve(const char *path) {
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    if (strlen(path) >= sizeof address.sun_path) {
        fputs("APP_SOCKET path is too long\n", stderr);
        return 1;
    }
    memcpy(address.sun_path, path, strlen(path) + 1);
    int server = socket(AF_UNIX, SOCK_STREAM, 0);
    if (server < 0 || bind(server, (struct sockaddr *)&address, sizeof address)) {
        perror(path);
        if (server >= 0) close(server);
        return 1;
    }
    struct stat bound, current;
    if (lstat(path, &bound)) {
        perror(path);
        close(server);
        return 1;
    }
    struct sigaction action = {.sa_handler = stop};
    sigemptyset(&action.sa_mask);
    sigaction(SIGINT, &action, NULL);
    sigaction(SIGTERM, &action, NULL);
    signal(SIGPIPE, SIG_IGN);
    int result = listen(server, 16);
    while (!stopping && result == 0) {
        int client = accept(server, NULL, NULL);
        if (client < 0) {
            if (errno == EINTR) continue;
            result = -1;
            break;
        }
        handle(client);
        close(client);
    }
    if (result) perror("serve");
    close(server);
    if (!lstat(path, &current) && current.st_dev == bound.st_dev && current.st_ino == bound.st_ino)
        unlink(path);
    return result ? 1 : 0;
}
