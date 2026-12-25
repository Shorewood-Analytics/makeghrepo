#define _POSIX_C_SOURCE 200809L
#include "app.h"
#include <errno.h>
#include <limits.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

/* Put new operations here so the CLI, HTTP and MCP interfaces can share them. */
const char *app_status(void) {
    return "{\"name\":\"quiet-otter\",\"ready\":true}";
}

static int initialize(const char *path) {
    sqlite3 *db = NULL;
    sqlite3_stmt *query = NULL;
    int rc = 1;
    if (sqlite3_open(path, &db) != SQLITE_OK) goto error;
    sqlite3_busy_timeout(db, 5000);
    if (sqlite3_exec(db, "BEGIN IMMEDIATE", NULL, NULL, NULL) != SQLITE_OK) goto error;
    if (sqlite3_prepare_v2(db, "PRAGMA user_version", -1, &query, NULL) != SQLITE_OK) goto error;
    if (sqlite3_step(query) != SQLITE_ROW) goto error;
    int version = sqlite3_column_int(query, 0);
    sqlite3_finalize(query);
    query = NULL;
    if (version > 1) {
        fputs("A newer application is required for this database\n", stderr);
        goto done;
    }
    /* Add migrations before incrementing the schema version. */
    if (version == 0 && sqlite3_exec(db, "PRAGMA user_version=1", NULL, NULL, NULL) != SQLITE_OK)
        goto error;
    if (sqlite3_exec(db, "COMMIT", NULL, NULL, NULL) != SQLITE_OK) goto error;
    if (sqlite3_prepare_v2(db, "SELECT json_object('database', ?)", -1, &query, NULL) != SQLITE_OK)
        goto error;
    sqlite3_bind_text(query, 1, path, -1, SQLITE_STATIC);
    if (sqlite3_step(query) != SQLITE_ROW) goto error;
    puts((const char *)sqlite3_column_text(query, 0));
    rc = 0;
    goto done;
error:
    fprintf(stderr, "SQLite: %s\n", sqlite3_errmsg(db));
done:
    sqlite3_finalize(query);
    sqlite3_close(db);
    return rc;
}

static int storage_path(char *path, int socket) {
    const char *explicit_path = socket ? getenv("APP_SOCKET") : NULL;
    const char *directory = getenv("APP_DATA");
    const char *name = socket ? "app.sock" : "app.db";
    const char *xdg = getenv("XDG_DATA_HOME");
    const char *home = getenv("HOME");
    int count;
    if (explicit_path && *explicit_path)
        count = snprintf(path, PATH_MAX, "%s", explicit_path);
    else if (directory && *directory)
        count = snprintf(path, PATH_MAX, "%s/%s", directory, name);
    else if (xdg && *xdg)
        count = snprintf(path, PATH_MAX, "%s/quiet-otter/%s", xdg, name);
    else if (home && *home)
        count = snprintf(path, PATH_MAX, "%s/.local/share/quiet-otter/%s", home, name);
    else {
        fputs("Set APP_DATA to a writable directory\n", stderr);
        return 1;
    }
    if (count < 1 || count >= PATH_MAX) {
        fputs("Storage path is too long\n", stderr);
        return 1;
    }
    for (char *p = path + 1; *p; ++p) {
        if (*p != '/') continue;
        *p = '\0';
        if (mkdir(path, 0700) && errno != EEXIST) {
            perror(path);
            return 1;
        }
        *p = '/';
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *command = argc > 1 ? argv[1] : "status";
    const char *usage = "Usage: quiet-otter [status|db-init|mcp|serve]";
    char path[PATH_MAX];
    umask(0077);
    if (argc > 2) {
        fprintf(stderr, "%s\n", usage);
        return 2;
    }
    if (strcmp(command, "status") == 0) puts(app_status());
    else if (strcmp(command, "mcp") == 0) return mcp();
    else if (strcmp(command, "serve") == 0) return storage_path(path, 1) || serve(path);
    else if (strcmp(command, "db-init") == 0) return storage_path(path, 0) || initialize(path);
    else if (strcmp(command, "--help") == 0 || strcmp(command, "-h") == 0) puts(usage);
    else {
        fprintf(stderr, "%s\n", usage);
        return 2;
    }
    return 0;
}
