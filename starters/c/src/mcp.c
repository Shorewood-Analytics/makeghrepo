#define _POSIX_C_SOURCE 200809L
#include "app.h"
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Use SQLite's JSON parser for MCP requests and response escaping. */
static const char *field(sqlite3_stmt *row, int column) {
    const unsigned char *text = sqlite3_column_text(row, column);
    return text ? (const char *)text : "";
}

static void respond(sqlite3_stmt *row) {
    const char *id = field(row, 0);
    const char *method = field(row, 1);
    if (strcmp(field(row, 2), "2.0") != 0) {
        puts("{\"jsonrpc\":\"2.0\",\"id\":null,\"error\":{\"code\":-32600,\"message\":\"Invalid request\"}}");
        return;
    }
    if (!*id) return; /* notification */
    printf("{\"jsonrpc\":\"2.0\",\"id\":%s,", id);
    if (strcmp(method, "initialize") == 0) {
        const char *version = field(row, 3);
        if (strcmp(version, "2025-06-18") && strcmp(version, "2025-03-26") &&
            strcmp(version, "2024-11-05")) version = "2025-11-25";
        printf("\"result\":{\"protocolVersion\":\"%s\",\"capabilities\":{\"tools\":{}},"
               "\"serverInfo\":{\"name\":\"quiet-otter\",\"version\":\"0.1.0\"}}", version);
    } else if (strcmp(method, "ping") == 0) {
        fputs("\"result\":{}", stdout);
    } else if (strcmp(method, "tools/list") == 0) {
        fputs("\"result\":{\"tools\":[{\"name\":\"app_status\",\"description\":\"Report status\","
              "\"inputSchema\":{\"type\":\"object\",\"properties\":{},\"additionalProperties\":false}}]}",
              stdout);
    } else if (strcmp(method, "tools/call") == 0) {
        const char *args = field(row, 5);
        if (strcmp(field(row, 4), "app_status") || (*args && strcmp(args, "{}"))) {
            fputs("\"error\":{\"code\":-32602,\"message\":\"Unknown tool or invalid arguments\"}", stdout);
        } else {
            printf("\"result\":{\"content\":[{\"type\":\"text\",\"text\":%s}]}", field(row, 6));
        }
    } else {
        fputs("\"error\":{\"code\":-32601,\"message\":\"Method not found\"}", stdout);
    }
    puts("}");
}

int mcp(void) {
    sqlite3 *db = NULL;
    sqlite3_stmt *row = NULL;
    const char *query =
        "SELECT ?1->'id',?1->>'method',?1->>'jsonrpc',?1->>'$.params.protocolVersion',"
        "?1->>'$.params.name',?1->'$.params.arguments',json_quote(?2)";
    if (sqlite3_open(":memory:", &db) != SQLITE_OK ||
        sqlite3_prepare_v2(db, query, -1, &row, NULL) != SQLITE_OK) {
        fprintf(stderr, "MCP requires SQLite 3.38+ with JSON: %s\n", sqlite3_errmsg(db));
        sqlite3_close(db);
        return 1;
    }
    sqlite3_bind_text(row, 2, app_status(), -1, SQLITE_STATIC);
    char *line = NULL;
    size_t capacity = 0;
    while (getline(&line, &capacity, stdin) != -1) {
        sqlite3_bind_text(row, 1, line, -1, SQLITE_TRANSIENT);
        if (sqlite3_step(row) == SQLITE_ROW) respond(row);
        else puts("{\"jsonrpc\":\"2.0\",\"id\":null,\"error\":{\"code\":-32700,\"message\":\"Parse error\"}}");
        sqlite3_reset(row);
        fflush(stdout);
    }
    free(line);
    sqlite3_finalize(row);
    sqlite3_close(db);
    return ferror(stdin) ? 1 : 0;
}
